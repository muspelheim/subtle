"""One live session: audio source -> streaming ASR -> translation, speakers, recording."""

from __future__ import annotations

import itertools
import threading
import time
from array import array

import numpy as np

from . import languages, rules
from .asr import PREROLL_S, SAMPLE_RATE, SPEECH_LEVEL, Transcriber
from .audio import Mixer
from .cleanup import clean
from .diarize import Diarizer
from .record import Recorder
from .segmenter import Joiner
from .translate import Translator

# Sentence ids stay unique across sessions: the window keeps earlier sessions'
# lines, and a translation or speaker label must land on its own sentence.
_ids = itertools.count(1)


def next_id() -> int:
    return next(_ids)


JOIN_PAUSE = int(1.5 * SAMPLE_RATE)  # an unfinished sentence takes on what follows this soon
CALL_SENTENCES = 10                  # the others said this many: it is a call, not a notification or a video's ad
HELD = 0                             # its live text's key in "partial" events (stretches start at 1)


BIN = SAMPLE_RATE // 10  # track energy is kept per 100 ms
# A sentence is yours when your mic carried 10x (+10 dB) the meeting's energy over
# it, and more than hiss. Both tracks are levelled to the same speech level, so
# the call's echo in your mic (speakers, no headset) comes out about as loud as the
# call itself; your voice over a quiet call is 20 dB and more above it.
ME_OVER_THEM = 10.0
ME_FLOOR = (SPEECH_LEVEL / 10) ** 2  # mean square: -46 dBFS


class Tracks:
    """Energy of the meeting's audio and of your mic per 100 ms since the session
    began, at the recognizer's positions: tells your sentences from theirs."""

    def __init__(self):
        self.lock = threading.Lock()
        self.meeting, self.mic = array("d"), array("d")  # sums of squares per BIN
        self.pos = 0

    def add(self, meeting: np.ndarray, mic: np.ndarray) -> None:
        with self.lock:
            at = 0
            while at < len(mic):
                if self.pos % BIN == 0:
                    self.meeting.append(0.0)
                    self.mic.append(0.0)
                n = min(BIN - self.pos % BIN, len(mic) - at)
                self.meeting[-1] += float(np.dot(meeting[at:at + n], meeting[at:at + n]))
                self.mic[-1] += float(np.dot(mic[at:at + n], mic[at:at + n]))
                at += n
                self.pos += n

    def mine(self, start: int, end: int) -> bool:
        """Was [start, end) said into your mic?"""
        a, b = start // BIN, -(-end // BIN)  # the bins it touches
        with self.lock:
            meeting, mic = self.meeting[a:b], self.mic[a:b]
        return sum(mic) > max(ME_OVER_THEM * sum(meeting), ME_FLOOR * len(mic) * BIN)


class LiveSession:
    """Calls `on_event(kind, *args)` from worker threads:

    ("partial", stretch, text)             live text of the stretch being spoken
    ("final", stretch)                     its final sentences are out; drop the live text
    ("sentence", id, text, lang)           a final sentence
    ("translation", id, text, error)       text is None when skipped or failed
    ("speaker", id, who)                   "me" for your mic, else 1, 2, ... in order of
                                           appearance in the meeting's audio
    ("error", message)

    With a `recorder`, the session's audio and transcript are saved too.
    `replacements()` gives the corrections (rules.py) for each final sentence:
    asked every time, so one added mid-meeting applies at once. The models load
    on the session's threads as they need them; `translator_ready()` returns once
    the language model is up, and translations wait for it.
    """

    def __init__(self, models, make_source, language, target, on_event,
                 recorder: Recorder | None = None, vocabulary=(), replacements=lambda: (),
                 translator_ready=lambda: None, preferred=()):
        self.translator_ready = translator_ready
        self.recorder = recorder
        self.replacements = replacements
        self.vocabulary = tuple(vocabulary)
        if recorder:
            def on_event(kind, *args, _ui=on_event):
                try:
                    current = recorder.event(kind, *args)
                except Exception as e:  # a full disk, say: shown, not saved, and the workers go on
                    _ui("error", f"Not saved to History: {type(e).__name__}: {e}")
                    current = True
                if current:  # not the translation of a line corrected since
                    _ui(kind, *args)
        self.on_event = on_event
        self.target = target
        self.translator: Translator | None = None
        self.joiner = Joiner(JOIN_PAUSE)
        self.joining = threading.Lock()
        self.closed = threading.Event()
        self.others_at = time.monotonic()  # when the others last spoke
        self.others_said = 0               # sentences
        self.diarizer = Diarizer(
            lambda: models.diar,  # loaded on the diarizer's thread: the meeting starts at once
            on_speaker=lambda i, n: on_event("speaker", i, n),
            on_error=lambda msg: on_event("error", msg),
        )
        self.asr = Transcriber(
            models,
            language,
            vocabulary,
            on_partial=self._partial,
            on_sentence=self._sentence,
            on_final=lambda stretch: on_event("final", stretch),
            on_audio=self._audio,
            on_error=lambda msg: on_event("error", msg),
            preferred=preferred,
        )
        self.source = make_source(self.asr.feed)
        # With your mic the mixer hands over both tracks: the diarizer hears only the
        # meeting, and each sentence is first checked for being yours.
        self.tracks = Tracks() if isinstance(self.source, Mixer) else None
        if self.tracks:
            self.source.on_tracks = self._tracks
            self.asr.fill_gaps = False  # the mic keeps time; the tracks are on its positions

    def _tracks(self, meeting, mic) -> None:
        self.tracks.add(meeting, mic)
        self.diarizer.feed(meeting)

    def _audio(self, pcm) -> None:
        if self.tracks is None:
            self.diarizer.feed(pcm)  # no mic: all of it is the meeting
        if self.recorder:
            self.recorder.audio(pcm)

    def _partial(self, stretch: int, text: str) -> None:
        spoken = languages.spoken(self.asr.language, self.asr.preferred)
        self.on_event("partial", stretch, clean(text, spoken))

    def _sentence(self, text: str, lang: str | None, start: int, end: int) -> None:
        if not (text := clean(text, lang)):
            return  # it was only "uh"
        text = rules.apply(text, self.replacements())
        side = self.tracks.mine(start, end) if self.tracks else None  # never join you to them
        with self.joining:
            done = self.joiner.add(text, lang, start, end, side)
            waiting = self.joiner.waiting
        self._out(done, waiting)

    def _out(self, done: list, waiting: str | None) -> None:
        for sentence in done:
            self._emit(*sentence)
        if waiting:  # shown as live text until the rest of it comes
            self.on_event("partial", HELD, waiting)
        elif done:
            self.on_event("final", HELD)

    def _settle(self) -> None:
        """A sentence left open goes out alone once nothing can follow it any more: the
        audio heard is past the pause, and no stretch that began within it is still
        being spoken or recognized. By the audio's clock: live text comes a second and
        more after the voice, so waiting for it by the wall's cut sentences in two."""
        while not self.closed.wait(0.25):
            with self.joining:
                if (end := self.joiner.held_end) is None or self._may_go_on(end):
                    continue
                done = self.joiner.flush()
            self._out(done, None)

    def _may_go_on(self, end: int) -> bool:
        """Can what is said next still join a sentence that ended at `end`?"""
        by = end + JOIN_PAUSE
        return (self.asr.pos < by + int(PREROLL_S * SAMPLE_RATE)
                or any(start <= by for start in list(self.asr.undone.values())))

    def _emit(self, text: str, lang: str | None, start: int, end: int) -> None:
        sentence_id = next_id()
        if self.recorder:
            self.recorder.sentence(sentence_id, text, lang, start, end)
        self.on_event("sentence", sentence_id, text, lang)
        if self.tracks and self.tracks.mine(start, end):
            self.on_event("speaker", sentence_id, "me")
        else:
            self.others_said += 1
            self.others_at = time.monotonic()
            self.diarizer.add(sentence_id, start, end)
        if translator := self.translator:  # the UI may switch translation off meanwhile
            translator.submit(sentence_id, text, lang)

    def others_last(self) -> float | None:
        """When the others were last heard to speak (time.monotonic). None if this is no
        call (you alone, or a room your mic hears), or no text comes to tell by."""
        if self.others_said < CALL_SENTENCES or self.asr.failed or self.asr.final.failing:
            return None
        return self.others_at

    def others_here(self) -> None:
        """The user says the call goes on: as if the others had just spoken."""
        self.others_at = time.monotonic()

    def start(self) -> None:
        try:
            self.source.start()  # first: if the device fails, no thread is left running
        except Exception:
            self.source.stop()
            raise
        self.translate()
        self.diarizer.start()
        self.asr.start()
        threading.Thread(target=self._settle, name="joiner", daemon=True).start()

    def translate(self) -> bool:
        """Translate the sentences from now on, if there is a target and no translator:
        at the start, or after one was dropped (its language model failed) when another
        can answer. Whether it does now."""
        if self.target and self.translator is None:
            self.translator = Translator(
                self.target, lambda i, t, e: self.on_event("translation", i, t, e), self.vocabulary,
                self.translator_ready,
            )
        return self.translator is not None

    def stop(self) -> None:
        self.source.stop()
        self.asr.stop()  # the last stretch goes through the final pass; its sentences still get translated
        self.closed.set()
        with self.joining:
            done = self.joiner.flush()
        self._out(done, None)
        self.diarizer.stop()  # a last round labels them
        if translator := self.translator:
            translator.close()
            translator.thread.join(timeout=30)
        if self.recorder:
            self.recorder.close()
