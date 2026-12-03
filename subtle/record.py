"""Keeps each session: the audio the recognizer heard, and every sentence in the store."""

from __future__ import annotations

import shutil
import wave
from datetime import datetime
from pathlib import Path

import numpy as np

from . import store

SAMPLE_RATE = 16000


class Recorder:
    """Every sentence, translation and speaker label goes to the store as it
    happens, so a crash keeps everything heard so far. `folder/audio.wav`
    (16 kHz mono) grows as audio is heard; `close()` exports `folder/transcript.md`.
    Times are positions in audio.wav. The session's id is the folder's name."""

    running: set[str] = set()  # ids of the sessions being recorded: not to be deleted

    def __init__(self, folder: Path, about: list[str], kind: str = "meeting", source: str | None = None):
        folder.mkdir(parents=True, exist_ok=True)
        self.folder = folder
        self.id = folder.name
        self.about = about
        self.frames = 0
        self.said: dict[int, str] = {}  # each sentence as recorded, which is what gets translated
        # First: a taken id fails here, before another session's audio.wav is overwritten.
        store.create_session(self.id, kind, datetime.now().isoformat(timespec="seconds"),
                             "\n".join(about), str(folder), source)
        # wave rewrites the header's lengths after every write (the file is seekable),
        # so audio.wav stays playable if the app dies mid-meeting.
        self.wav = wave.open(str(folder / "audio.wav"), "wb")
        self.wav.setnchannels(1)
        self.wav.setsampwidth(2)
        self.wav.setframerate(SAMPLE_RATE)
        Recorder.running.add(self.id)

    def audio(self, pcm: np.ndarray) -> None:
        self.wav.writeframes((np.clip(pcm, -1, 1) * 32767).astype("<i2").tobytes())
        self.frames += len(pcm)

    def sentence(self, sentence_id: int, text: str, lang: str | None, start: int, end: int) -> None:
        store.add_sentence(self.id, sentence_id, start / SAMPLE_RATE, end / SAMPLE_RATE, text, lang)
        self.said[sentence_id] = text

    def event(self, kind: str, *args) -> bool:
        """Saves a translation or speaker label. False for the translation of a line
        the user has corrected since: it is out of date, so it is neither saved nor shown."""
        if kind == "translation":  # text None: skipped or failed
            return store.set_translation(self.id, args[0], args[1], self.said.get(args[0]))
        if kind == "speaker":
            store.set_speaker(self.id, args[0], args[1])
        return True

    def close(self) -> None:
        try:
            self.wav.close()
            store.finish_session(self.id, self.frames / SAMPLE_RATE)
            if (session := store.get_session(self.id)) is not None:  # None: deleted meanwhile
                (self.folder / "transcript.md").write_text(markdown(self.about, session["sentences"]),
                                                           encoding="utf-8")
        finally:
            Recorder.running.discard(self.id)

    def discard(self) -> None:
        """The session never started: remove its folder and rows."""
        self.wav.close()
        Recorder.running.discard(self.id)
        shutil.rmtree(self.folder, ignore_errors=True)
        store.delete_session(self.id)


def markdown(about: list[str], sentences: list[dict]) -> str:
    """transcript.md: the header lines, then each sentence with its time, speaker,
    language and translation (store.import_folders reads it back)."""
    out = [f"# {about[0]}", ""] + [f"- {a}" for a in about[1:]] + [""]
    for s in sentences:
        who = "Me" if s["speaker"] == "me" else f"Speaker {s['speaker'] or '?'}"
        out.append(f"**[{_clock(s['start_s'])}–{_clock(s['end_s'])}] {who}** · {s['lang'] or '?'}  ")
        out.append(s["text"] + ("  " if s["translation"] else ""))
        if s["translation"]:
            out.append(f"→ {s['translation']}")
        out.append("")
    return "\n".join(out)


def _clock(seconds: float) -> str:
    tenths = round(max(seconds, 0) * 10)  # round once, so 59.96 s is 01:00.0
    return f"{tenths // 600:02d}:{tenths % 600 // 10:02d}.{tenths % 10}"
