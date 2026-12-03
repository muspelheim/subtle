"""Transcribing a recorded file at the best quality the models give.

The file is cut into stretches of speech at pauses, each goes through the
final model, speakers are found over the whole file with the same windowed
diarizer meetings use, sentences are translated, and everything is saved like
a meeting (audio.wav + transcript.md) under History.
"""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np

from . import rules
from .asr import SAMPLE_RATE, SPEECH_LEVEL, transcribe
from .cleanup import clean
from .diarize import Diarizer
from .pipeline import JOIN_PAUSE, next_id
from .record import Recorder
from .segmenter import Joiner
from .translate import Translator

MAX_STRETCH = 20 * SAMPLE_RATE   # stretches are at most this long...
JOIN_GAP = SAMPLE_RATE // 2      # ...joining speech segments less than this apart
PAD = SAMPLE_RATE // 5           # each stretch starts and ends 0.2 s outside its speech
DIARIZE_STEP = 15 * SAMPLE_RATE  # audio added per diarization round


def decode(path: str, progress=lambda share: None) -> np.ndarray:
    """Any audio or video file -> 16 kHz mono float32 (PyAV bundles FFmpeg)."""
    import av

    chunks = []
    with av.open(path) as container:
        stream = container.streams.audio[0]
        duration = float(stream.duration * stream.time_base) if stream.duration else 0.0
        resampler = av.AudioResampler(format="flt", layout="mono", rate=SAMPLE_RATE)
        for frame in container.decode(stream):
            for out in resampler.resample(frame):
                chunks.append(out.to_ndarray().reshape(-1))
            if duration and frame.time is not None:
                progress(min(frame.time / duration, 1.0))
        for out in resampler.resample(None):
            chunks.append(out.to_ndarray().reshape(-1))
    return np.concatenate(chunks).astype(np.float32) if chunks else np.zeros(0, np.float32)


def stretches(vad_model, pcm: np.ndarray) -> list[tuple[int, int]]:
    """Speech segments joined across short pauses, at most MAX_STRETCH long."""
    with vad_model.vad_session() as vad:
        segments = [(s.start_sample, s.end_sample) for s in vad.run(pcm).segments]
    out: list[list[int]] = []
    for a, b in segments:
        while b - a > MAX_STRETCH:  # one long segment: split it evenly
            out.append([a, a + MAX_STRETCH])
            a += MAX_STRETCH
        if out and a - out[-1][1] < JOIN_GAP and b - out[-1][0] <= MAX_STRETCH:
            out[-1][1] = b
        else:
            out.append([a, b])
    # Pad into the pauses, never into the neighbouring stretch (a forced split has no pause).
    ends = [0] + [b for _, b in out]
    starts = [a for a, _ in out] + [len(pcm)]
    return [(max(ends[i], a - PAD), min(starts[i + 1], b + PAD)) for i, (a, b) in enumerate(out)]


def level(pcm: np.ndarray, speech: list[tuple[int, int]]) -> np.ndarray:
    """Scale the file so its speech sits at the level the models want."""
    if not speech:
        return pcm
    voiced = np.concatenate([pcm[a:b] for a, b in speech])
    rms = float(np.sqrt(np.mean(voiced ** 2))) or 1.0
    return np.clip(pcm * min(50.0, max(1.0, SPEECH_LEVEL / rms)), -1.0, 1.0)


def transcribe_file(path: str, models, language, target, vocabulary, folder: Path, emit, replacements=()) -> None:
    """Run the whole file; `emit(kind, **data)` reports progress, lines, translations, speakers."""
    emit("file", stage="Reading the file", progress=0.0)
    pcm = decode(path, lambda share: emit("file", progress=0.1 * share))
    if not len(pcm):
        raise RuntimeError("No audio in this file")
    emit("file", stage="Finding speech", progress=0.1)
    spans = stretches(models.vad, pcm)
    pcm = level(pcm, spans)

    recorder = Recorder(folder, [
        f"Subtle file transcription {time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"File: {path}",
        f"Speech: {language or 'auto'} · Translate to: {target or 'off'} · Final pass: {models.final_id}",
        "audio.wav: the file as 16 kHz mono; times are positions in it",
    ], kind="file", source=str(path))
    recorder.audio(pcm)

    def save(kind, *args) -> bool:
        """As the meeting's events are saved (pipeline.LiveSession): False for the
        translation of a line corrected since; a failed write is reported, not fatal."""
        try:
            return recorder.event(kind, *args)
        except Exception as e:
            emit("error", message=f"Not saved to History: {type(e).__name__}: {e}")
            return True

    def on_translation(sentence_id, text, error):
        if save("translation", sentence_id, text, error):
            emit("translation", id=sentence_id, text=text, error=error)

    def on_speaker(sentence_id, number):
        if save("speaker", sentence_id, number):
            emit("speaker", id=sentence_id, speaker=number)

    translator = Translator(target, on_translation, vocabulary) if target else None
    try:
        lines = _transcribe(pcm, spans, models, language, vocabulary, replacements, translator, recorder, emit)
        _diarize(pcm, lines, models, on_speaker, emit)
    finally:  # whatever happened, save what was done
        if translator:
            emit("file", stage="Finishing translation", progress=0.95)
            translator.close()
            translator.thread.join(timeout=300)
        recorder.close()


def _transcribe(pcm, spans, models, language, vocabulary, replacements, translator, recorder, emit) -> list:
    lines = []
    joiner = Joiner(JOIN_PAUSE)  # a sentence cut at a pause, glued back to its rest

    def put(text, lang, start, end):
        sentence_id = next_id()
        line = {"id": sentence_id, "session": recorder.id, "text": text, "lang": lang, "speaker": None,
                "translation": "" if translator else None, "at": start / SAMPLE_RATE}
        lines.append((sentence_id, start, end))
        recorder.sentence(sentence_id, text, lang, start, end)
        emit("file", line=line)
        if translator:
            translator.submit(sentence_id, text, lang)

    with models.final.session() as session:
        for i, (a, b) in enumerate(spans):
            emit("file", stage=f"Transcribing {i + 1} of {len(spans)}", progress=0.1 + 0.75 * i / len(spans))
            try:
                found = transcribe(session, models.final, pcm[a:b], language, vocabulary, a)
            except Exception as e:  # one bad stretch, not the whole file
                emit("error", message=f"{a / SAMPLE_RATE:.0f}s: {type(e).__name__}: {e}")
                continue
            for s in found:
                if text := clean(s.text, s.lang):
                    for done in joiner.add(rules.apply(text, replacements), s.lang, s.start, s.end):
                        put(*done)
    for done in joiner.flush():
        put(*done)
    return lines


def _diarize(pcm, lines, models, on_speaker, emit) -> None:
    emit("file", stage="Finding speakers", progress=0.85)
    diarizer = Diarizer(lambda: models.diar, on_speaker, lambda msg: emit("error", message=msg))
    with models.diar.diarize_session() as session:
        added = 0
        for at in range(0, len(pcm), DIARIZE_STEP):
            diarizer.feed(pcm[at:at + DIARIZE_STEP])
            while added < len(lines) and lines[added][2] <= diarizer.heard:
                diarizer.add(*lines[added])
                added += 1
            diarizer.step(session, final=False)
            emit("file", progress=0.85 + 0.1 * min(1.0, (at + DIARIZE_STEP) / len(pcm)))
        for sentence_id, start, end in lines[added:]:
            diarizer.add(sentence_id, start, end)
        diarizer.step(session, final=True)
