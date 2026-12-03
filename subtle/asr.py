"""Speech to text in two passes, both through transcribe.cpp.

Audio is cut into stretches of speech at pauses (Silero VAD). While a stretch
is being spoken, Nemotron 3.5 Streaming shows it live. When it ends, a more
accurate offline model listens to the whole stretch again ("final pass"): with
the user's vocabulary, the language, and word timestamps. Only final text is
translated, diarized and saved.
"""

from __future__ import annotations

import queue
import threading
import time
from collections import Counter
from dataclasses import dataclass, field

import numpy as np
import transcribe_cpp

from . import models as catalog
from .segmenter import LANG_TAG, sentences

SAMPLE_RATE = 16000
BLOCK = SAMPLE_RATE // 10             # audio is handled in 100 ms blocks
SILENCE_AFTER_S = 0.3                 # no audio this long -> feed silence...
SILENCE_FOR_S = 3.0                   # ...for this long, so the last stretch can end
SPEECH_P = 0.5                        # VAD probability that counts as speech
END_PAUSE_S = 0.5                     # a pause this long ends a stretch of speech
MAX_STRETCH_S = 8.0                   # a longer stretch is cut at its quietest moment...
CUT_WITHIN_S = 3.0                    # ...within its last 3 s
PREROLL_S = 0.3                       # a stretch starts this long before speech is heard
SPEECH_LEVEL = 0.05                   # speech RMS the models get (-26 dBFS)...
MAX_GAIN = 50.0                       # ...boosting quiet audio by up to +34 dB


class Models:
    """The loaded models: live preview and final pass on the GPU when there is
    one, VAD on CPU (it is tiny), diarization on the GPU."""

    def __init__(self, final: str = catalog.DEFAULT_FINAL, backend: str = "auto",
                 progress=lambda spec, done, total: None):
        def load(model_id, device):
            spec = catalog.BY_ID[model_id]
            file = catalog.ensure(spec, lambda d, t: progress(spec, d, t))
            return transcribe_cpp.Model(str(file), backend=device)

        self.final_id = final
        self.live = load(catalog.LIVE, backend)
        self.final = load(final, backend)
        self.vad = load(catalog.VAD, "cpu")
        self.diar = load(catalog.DIAR, backend)

    @property
    def backend(self) -> str:
        return self.live.backend

    def close(self) -> None:
        """Free the models' memory (GPU included)."""
        for model in (self.live, self.final, self.vad, self.diar):
            model.close()


@dataclass
class Stretch:
    id: int
    start: int                                  # timeline position of audio[0]
    audio: list = field(default_factory=list)   # 100 ms blocks
    frames: list = field(default_factory=list)  # (vad frame index, speech probability)
    stream: object = None
    preview: str = ""

    def pcm(self) -> np.ndarray:
        return np.concatenate(self.audio) if self.audio else np.zeros(0, np.float32)


class Transcriber:
    """Feed it 16 kHz mono float32; it calls back from its own threads:

    on_partial(stretch_id, text)           live text of the stretch being spoken
    on_sentence(text, lang, start, end)    a final sentence; start/end on the on_audio timeline
    on_final(stretch_id)                   that stretch's sentences are all out
    on_audio(pcm)                          the audio exactly as the recognizer heard it
    on_error(message)
    """

    def __init__(self, models: Models, language, vocabulary, on_partial, on_sentence,
                 on_final, on_audio, on_error, att_right=13):
        self.models = models
        self.language = language  # a locale such as "en-US", or None to detect it
        self.att_right = att_right
        self.on_partial, self.on_audio, self.on_error = on_partial, on_audio, on_error
        self.final = FinalPass(models.final, vocabulary, on_sentence, on_final, on_error)
        self.audio: queue.Queue = queue.Queue()
        self.stopping = threading.Event()
        self.last_audio = time.monotonic()
        self.fill_gaps = True                    # off for a source that keeps time (see _next_audio)
        self.pos = 0                             # samples heard so far: the timeline
        self.recent = np.zeros(0, np.float32)    # the audio just before `pos`, for preroll
        self.level = 0.0                         # running RMS of speech, 0 until speech is heard
        self.stretches = 0
        self.heard: Counter = Counter()          # language tags of the stretches so far
        self.last_tag = None
        self.thread = threading.Thread(target=self._run, name="asr", daemon=True)

    def start(self) -> None:
        self.final.start()
        self.thread.start()

    def feed(self, pcm: np.ndarray) -> None:
        self.audio.put(pcm)

    def stop(self) -> None:
        self.stopping.set()
        self.thread.join(timeout=60)
        if self.thread.is_alive():
            self.on_error("The recognizer did not stop in time; the end of the meeting may be missing")
        self.final.stop()

    # ---- the live thread ----------------------------------------------------

    def _run(self) -> None:
        try:
            with self.models.live.session() as live, self.models.vad.vad_session() as vad:
                stretch = None
                buf: list[np.ndarray] = []
                while not (self.stopping.is_set() and self.audio.empty()):
                    if (pcm := self._next_audio()) is not None:
                        buf.append(pcm)
                    while sum(map(len, buf)) >= BLOCK:
                        pcm = np.concatenate(buf)
                        buf = [pcm[BLOCK:]]
                        try:
                            stretch = self._block(pcm[:BLOCK], stretch, live, vad)
                        except Exception as e:  # lose this stretch, not the meeting
                            self.on_error(f"Recognizer: {type(e).__name__}: {e}")
                            stretch = self._abandon(stretch)
                if stretch:
                    self._close(stretch)
        except Exception as e:
            self.on_error(f"Recognizer stopped: {type(e).__name__}: {e}")
            while not self.stopping.is_set():  # keep the queue from growing all meeting
                self._next_audio()

    def _next_audio(self) -> np.ndarray | None:
        try:
            pcm = self.audio.get(timeout=0.1)
            self.last_audio = time.monotonic()
            return pcm
        except queue.Empty:
            idle = time.monotonic() - self.last_audio
            # Loopback capture delivers nothing while nothing plays; feed
            # silence for a moment so the last stretch of speech can end. A mic
            # never goes quiet: silence added there would only shift the timeline.
            if self.fill_gaps and SILENCE_AFTER_S <= idle < SILENCE_AFTER_S + SILENCE_FOR_S:
                return np.zeros(BLOCK, np.float32)
            return None

    def _block(self, block: np.ndarray, stretch: Stretch | None, live, vad) -> Stretch | None:
        result = vad.stream_feed(block)
        frames = [(result.first_frame + i, p) for i, p in enumerate(result.probs)]
        speech = any(p >= SPEECH_P for _, p in frames)
        block = self._leveled(block, speech)
        self.on_audio(block)
        if stretch is None and speech:
            stretch = self._open(self.pos - len(self.recent), [self.recent], live)
        self.pos += len(block)
        self.recent = np.concatenate([self.recent, block])[-int(PREROLL_S * SAMPLE_RATE):]
        if stretch is None:
            return None

        stretch.audio.append(block)
        stretch.frames += frames
        update = stretch.stream.feed(block)
        if update.committed_changed or update.tentative_changed:
            text = stretch.stream.text()
            stretch.preview = LANG_TAG.sub(" ", text.committed + text.tentative).strip()
            self.on_partial(stretch.id, stretch.preview)

        quiet = 0
        for _, p in reversed(stretch.frames):
            if p >= SPEECH_P:
                break
            quiet += 1
        frame = self.models.vad.vad_info.frame_samples
        if quiet * frame >= END_PAUSE_S * SAMPLE_RATE:
            self._close(stretch)
            return None
        if self.pos - stretch.start >= MAX_STRETCH_S * SAMPLE_RATE:
            return self._cut(stretch, frame, live)
        return stretch

    def _open(self, start: int, audio: list, live) -> Stretch:
        self.stretches += 1
        stretch = Stretch(self.stretches, start, [a for a in audio if len(a)])
        stretch.stream = live.stream(
            language=self.language,
            keep_special_tags=True,  # "<de-DE>" tags tell the final pass the language
            family=transcribe_cpp.ParakeetStreamOptions(att_context_right=self.att_right),
        )
        if stretch.audio:
            stretch.stream.feed(stretch.pcm())
        return stretch

    def _cut(self, stretch: Stretch, frame: int, live) -> Stretch:
        """End an overlong stretch at its quietest frame near the end; the rest
        begins the next one."""
        since = self.pos - int(CUT_WITHIN_S * SAMPLE_RATE)
        candidates = [(p, f) for f, p in stretch.frames if f * frame >= since] or [(0, self.pos // frame)]
        _, f = min(candidates)
        at = min(max(f * frame + frame // 2 - stretch.start, BLOCK), self.pos - stretch.start)
        pcm = stretch.pcm()
        self._close(stretch, at)
        rest = self._open(stretch.start + at, [pcm[at:]], live)
        rest.frames = [(g, p) for g, p in stretch.frames if g * frame >= stretch.start + at]
        return rest

    def _close(self, stretch: Stretch, length: int | None = None) -> None:
        stretch.stream.finalize()
        tags = LANG_TAG.findall(stretch.stream.text().full)
        stretch.stream.reset()
        lang = self.language or self._language(tags[-1] if tags else None)
        frame = self.models.vad.vad_info.frame_samples
        end = stretch.start + (length if length is not None else len(stretch.pcm()))
        speech = any(p >= SPEECH_P for f, p in stretch.frames if f * frame < end)
        # A stretch with no speech left (the silent rest of a cut) only clears its live text.
        pcm = stretch.pcm()[:length] if speech else None
        self.final.submit(stretch.id, pcm, stretch.start, lang)

    def _language(self, tag: str | None) -> str | None:
        """A stretch's language when the user chose none. Its own tag counts only if
        the meeting is in that language or the last stretch had it too: one stretch
        tagged German in an English call is a misheard phrase, and handing "de" on
        made the final model write German ("very good" came out "Wäre gut")."""
        common = self.heard.most_common(1)[0][0] if self.heard else None
        previous, self.last_tag = self.last_tag, tag
        if tag:
            self.heard[tag] += 1
        if tag and (tag == common or tag == previous or sum(self.heard.values()) <= 3):
            return tag
        return common

    def _abandon(self, stretch: Stretch | None) -> None:
        if stretch:
            try:
                stretch.stream.reset()
            except Exception:
                pass
            self.final.submit(stretch.id, None, stretch.start, None)
        return None

    def _leveled(self, block: np.ndarray, speech: bool) -> np.ndarray:
        """Bring speech to SPEECH_LEVEL: meeting audio is often far quieter than what
        the models were trained on, and accuracy drops sharply with level. The level
        is measured on speech only, so pauses don't pump the noise up."""
        if speech:
            rms = float(np.sqrt(np.mean(block ** 2)))
            self.level = rms if not self.level else 0.95 * self.level + 0.05 * rms
        if not self.level:
            return block
        gain = min(MAX_GAIN, max(1.0, SPEECH_LEVEL / self.level))
        return np.clip(block * gain, -1.0, 1.0)


class FinalPass:
    """Listens to each finished stretch again with the final model, in order."""

    def __init__(self, model, vocabulary, on_sentence, on_final, on_error):
        self.model = model
        self.vocabulary = list(vocabulary or [])
        self.on_sentence, self.on_final, self.on_error = on_sentence, on_final, on_error
        self.jobs: queue.Queue = queue.Queue()
        self.thread = threading.Thread(target=self._run, name="final-pass", daemon=True)

    def start(self) -> None:
        self.thread.start()

    def submit(self, stretch_id: int, pcm: np.ndarray | None, start: int, lang: str | None) -> None:
        """pcm None: nothing to transcribe, just report the stretch as done."""
        self.jobs.put((stretch_id, pcm, start, lang))

    def stop(self) -> None:
        self.jobs.put(None)
        self.thread.join(timeout=60)

    def _run(self) -> None:
        try:
            session = self.model.session()
        except Exception as e:
            self.on_error(f"Final pass unavailable: {type(e).__name__}: {e}")
            session = None
        try:
            while (job := self.jobs.get()) is not None:
                stretch_id, pcm, start, lang = job
                if session is not None and pcm is not None:
                    try:
                        for s in transcribe(session, self.model, pcm, lang, self.vocabulary, start):
                            self.on_sentence(s.text, s.lang, s.start, s.end)
                    except Exception as e:
                        self.on_error(f"Final pass: {type(e).__name__}: {e}")
                self.on_final(stretch_id)
        finally:
            if session is not None:
                session.close()


def transcribe(session, model, pcm: np.ndarray, lang: str | None, vocabulary, start: int = 0):
    """One stretch through an offline model -> sentences with timeline spans.
    `lang` is a locale ("en-US"), a code ("en") or None to let the model detect it."""
    caps = model.capabilities
    kwargs = {}
    if hint := _supported(lang, caps.languages):
        kwargs["language"] = hint
    if vocabulary and model.supports("vocabulary"):
        kwargs["vocabulary"] = vocabulary
    timed = caps.max_timestamp_kind in ("word", "token")
    limit = caps.max_audio_ms * 16 - SAMPLE_RATE if caps.max_audio_ms else len(pcm)  # Whisper: 30 s
    out = []
    for at in range(0, len(pcm), max(limit, SAMPLE_RATE)):
        piece = pcm[at:at + limit]
        result = session.run(piece, timestamps="word" if timed else "none", **kwargs)
        words = [(w.text, w.t0_ms * 16, w.t1_ms * 16) for w in result.words]
        out += sentences(result.text, words, start + at, start + at + len(piece), result.language or lang)
    return out


def _supported(lang: str | None, available) -> str | None:
    """The model's own name for `lang`: the locale itself or its base code."""
    if not lang:
        return None
    available = set(available)
    for name in (lang, lang.split("-")[0].lower()):
        if name in available:
            return name
    return None
