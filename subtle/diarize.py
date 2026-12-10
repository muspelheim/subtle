"""Who said each sentence: Streaming Sortformer over a sliding window of recent audio.

transcribe.cpp diarizes a whole buffer per call and numbers speakers in order
of appearance within it. Every few seconds the last two minutes are diarized,
so each round costs the same however long the meeting runs. A round's labels
become meeting-wide speaker numbers by how they overlap the previous round's
(consecutive windows share almost all their audio). Voice samples of known
speakers not talking in the window are diarized in front of it, so someone
silent for longer than the window gets their number back.
"""

from __future__ import annotations

import threading

import numpy as np
import transcribe_cpp

SAMPLE_RATE = 16000
WINDOW = 120 * SAMPLE_RATE      # recent audio diarized each round
STEP_S = 5.0                    # pause between rounds
SETTLE = SAMPLE_RATE            # a sentence is labelled once it ended this long before the audio end
RELABEL = 30 * SAMPLE_RATE      # later rounds may still correct labels this recent
VOICE = 6 * SAMPLE_RATE         # voice sample kept per speaker...
MIN_VOICE = 2 * SAMPLE_RATE     # ...once this much of their speech is heard with nobody over it
NEW_SPEAKER = SAMPLE_RATE       # a label needs this much speech to become a new speaker
MATCH = SAMPLE_RATE // 2        # overlap that ties a round's label to a known speaker
GAP = SAMPLE_RATE // 2          # silence between the clips of one round
OPTIONS = transcribe_cpp.SortformerDiarizeOptions(preset="very_high_latency")


class Diarizer:
    """Feed it the audio to diarize (the meeting's, without your mic) on the
    recognizer's timeline; `add` sentences by their sample span on that same
    timeline; it calls `on_speaker(sentence_id, number)` with speakers numbered
    1, 2, ... by first appearance, again if a number changes. `model()` gives
    the diarization model, loading it if need be."""

    def __init__(self, model, on_speaker, on_error):
        self.model = model
        self.on_speaker = on_speaker
        self.on_error = on_error
        self.lock = threading.Lock()
        self.recent = np.zeros(0, np.float32)
        self.fresh: list[np.ndarray] = []  # fed since `recent` was last brought up to date
        self.heard = 0
        self.sentences: dict[int, list] = {}  # id -> [start, end, speaker | None]
        # Diarizer-thread state:
        self.turns: list[tuple[int, int, int]] = []  # last round's (start, end, speaker)
        self.voices: dict[int, np.ndarray] = {}
        self.last_heard: dict[int, int] = {}
        self.speakers = 0
        self.shown: dict[int, int] = {}  # speaker -> number given out, in order of first sentences:
        # blips the model hears as voices say nothing, and must not use numbers up
        self.stopping = threading.Event()
        self.thread = threading.Thread(target=self._run, name="diarizer", daemon=True)

    def start(self) -> None:
        self.thread.start()

    def feed(self, pcm: np.ndarray) -> None:
        # Called from the mic's audio thread 20 times a second: it only appends, the
        # window is joined once per round (or when a stalled round lets chunks pile up).
        with self.lock:
            self.fresh.append(pcm)
            self.heard += len(pcm)
            if len(self.fresh) >= 200:
                self._window()

    def _window(self) -> np.ndarray:
        """The last WINDOW of audio fed; the lock must be held."""
        if self.fresh:
            self.recent = np.concatenate([self.recent, *self.fresh])[-WINDOW:]
            self.fresh = []
        return self.recent

    def add(self, sentence_id: int, start: int, end: int) -> None:
        with self.lock:
            self.sentences[sentence_id] = [start, end, None]

    def stop(self) -> None:
        self.stopping.set()
        self.thread.join(timeout=30)

    def _run(self) -> None:
        try:
            with self.model().diarize_session() as session:
                while not self.stopping.wait(STEP_S):
                    self.step(session, final=False)
                self.step(session, final=True)
        except Exception as e:
            self.on_error(f"diarization: {type(e).__name__}: {e}")

    def step(self, session, final: bool) -> None:
        """One round over the audio fed so far (the meeting thread calls it every
        STEP_S; file transcription drives it directly)."""
        with self.lock:
            window, w1 = self._window(), self.heard
            # The last token's timestamp can round past the audio's end: a final round takes all.
            ready = {sid: list(s) for sid, s in self.sentences.items()
                     if final or s[1] <= w1 - SETTLE}
        if not ready or not len(window):
            return
        w0 = w1 - len(window)

        # [voice] gap [voice] gap ... [window]
        pcm, spans, at = [], {}, 0
        for n in self._voices_for(w0):
            pcm += [self.voices[n], np.zeros(GAP, np.float32)]
            spans[n] = (at, at + len(self.voices[n]))
            at += len(self.voices[n]) + GAP
        pcm.append(window)
        segments = [(s.t0_ms * 16, s.t1_ms * 16, s.speaker_id)
                    for s in session.run(np.concatenate(pcm), family=OPTIONS)]
        local = [(max(t0, at) - at + w0, t1 - at + w0, label)
                 for t0, t1, label in segments if t1 > at]

        number = self._match(local, segments, spans)
        talk: dict[int, int] = {}
        for t0, t1, label in local:
            talk[label] = talk.get(label, 0) + t1 - t0
        for label in sorted(talk):
            if label not in number and talk[label] >= NEW_SPEAKER:
                self.speakers += 1
                number[label] = self.speakers
        self.turns = [(t0, t1, number[label]) for t0, t1, label in local if label in number]
        for n in set(number.values()):
            mine = [(t0, t1) for t0, t1, m in self.turns if m == n]
            if mine:
                self.last_heard[n] = max(t1 for _, t1 in mine)
            if n not in self.voices:
                voice = _solo_speech(self.turns, n, window, w0)
                if len(voice) >= MIN_VOICE:
                    self.voices[n] = voice[:VOICE]

        settled = []
        for sentence_id, (start, end, speaker) in ready.items():
            n = _dominant(self.turns, start, end)
            if n is not None and n != speaker:
                with self.lock:
                    self.sentences[sentence_id][2] = n
                self.on_speaker(sentence_id, self.shown.setdefault(n, len(self.shown) + 1))
            if final or end < w1 - RELABEL:
                settled.append(sentence_id)
        with self.lock:
            for sentence_id in settled:
                del self.sentences[sentence_id]

    def _voices_for(self, w0: int) -> list[int]:
        """Speakers whose voice sample goes in front of the window: those not
        already talking in it (the previous round's view), most recent first,
        as many as the model has speaker slots left."""
        talk: dict[int, int] = {}
        for t0, t1, n in self.turns:
            talk[n] = talk.get(n, 0) + max(0, t1 - max(t0, w0))
        present = {n for n, s in talk.items() if s >= MIN_VOICE}
        absent = sorted((n for n in self.voices if n not in present),
                        key=lambda n: self.last_heard[n], reverse=True)
        return absent[:max(0, self.model().diarize_info.max_speakers - len(present))]

    def _match(self, local, segments, spans) -> dict[int, int]:
        """This round's label -> speaker number, one to one, strongest evidence first:
        how long the label overlaps the speaker in the previous round (on the audio
        both saw) plus how much of the speaker's voice sample it covers. A sample is
        seconds of one voice, so it outweighs a blip the previous round gave that
        number, and minutes of overlap outweigh a sample the model got wrong."""
        evidence: dict[tuple[int, int], int] = {}
        pairs = [(local, self.turns)] + [(segments, [(a, b, n)]) for n, (a, b) in spans.items()]
        for ours, theirs in pairs:
            for t0, t1, label in ours:
                for p0, p1, n in theirs:
                    o = min(t1, p1) - max(t0, p0)
                    if o > 0:
                        evidence[label, n] = evidence.get((label, n), 0) + o
        number: dict[int, int] = {}
        for (label, n), o in sorted(evidence.items(), key=lambda kv: -kv[1]):
            if o >= MATCH and label not in number and n not in number.values():
                number[label] = n
        return number


def _dominant(segments, a: int, b: int):
    """The label speaking most within [a, b), or None."""
    talk: dict[int, int] = {}
    for t0, t1, label in segments:
        overlap = min(b, t1) - max(a, t0)
        if overlap > 0:
            talk[label] = talk.get(label, 0) + overlap
    return max(talk, key=talk.get) if talk else None


def _solo_speech(turns, speaker: int, window: np.ndarray, w0: int) -> np.ndarray:
    """`speaker`'s speech in the window with nobody over it, longest stretch first."""
    others = [(t0, t1) for t0, t1, n in turns if n != speaker]
    pieces = [window[t0 - w0:t1 - w0] for t0, t1, n in turns
              if n == speaker and not any(o0 < t1 and t0 < o1 for o0, o1 in others)]
    pieces.sort(key=len, reverse=True)
    return np.concatenate(pieces) if pieces else np.zeros(0, np.float32)
