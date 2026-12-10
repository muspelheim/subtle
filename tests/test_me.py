import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from subtle import diarize
from subtle.audio import Mixer
from subtle.diarize import Diarizer
from subtle.pipeline import BIN, LiveSession, Tracks

SR = 16000
CHUNK = 800  # 50 ms, what a WASAPI callback delivers


class FakeSource:
    def __init__(self, on_pcm):
        self.on_pcm = on_pcm

    def start(self):
        pass

    def stop(self):
        pass


def voice(seconds, seed, level=0.1):
    """Speech-like: a tone whose loudness comes and goes like syllables."""
    t = np.arange(int(seconds * SR)) / SR
    rng = np.random.default_rng(seed)
    syllables = np.abs(np.sin(2 * np.pi * rng.uniform(3, 5) * t))
    return (level * syllables * np.sin(2 * np.pi * rng.uniform(150, 250) * t)).astype(np.float32)


def play(mixer, meeting, mic):
    """Both tracks through the mixer in callback-sized chunks, meeting audio first."""
    for at in range(0, len(mic), CHUNK):
        if meeting is not None:
            mixer.meeting.on_pcm(meeting[at:at + CHUNK])
        mixer.mic.on_pcm(mic[at:at + CHUNK])


def mixed(meeting, mic):
    """The tracks' energy (and the mix) after the real mixer, levelling included."""
    tracks, out = Tracks(), []
    mixer = Mixer(FakeSource, FakeSource, out.append)
    mixer.on_tracks = tracks.add
    play(mixer, meeting, mic)
    return tracks, out


def hiss(seconds):
    return np.random.default_rng(0).normal(0, 1e-4, int(seconds * SR)).astype(np.float32)


def late(x, gain):
    """What a mic picks up from speakers: `x` 20 ms later, at `gain`."""
    return gain * np.concatenate([np.zeros(320, np.float32), x[:-320]])


def test_your_voice_over_a_quiet_call_is_yours():
    tracks, _ = mixed(np.zeros(10 * SR, np.float32), voice(10, 1, 0.01) + hiss(10))
    assert tracks.mine(2 * SR, 9 * SR)


def test_the_call_is_not_yours():
    tracks, _ = mixed(voice(10, 1), hiss(10))
    assert not tracks.mine(2 * SR, 9 * SR)


@pytest.mark.parametrize("gain", [0.3, 2.0])
def test_echo_of_the_call_in_your_mic_is_not_yours(gain):
    # Speakers instead of a headset. A quiet echo is lifted by the mic's leveller to
    # the call's own level; a hot mic's echo (2x) stays 6 dB above the levelled call.
    call = np.concatenate([np.concatenate([voice(6, i), np.zeros(2 * SR, np.float32)]) for i in range(4)])
    tracks, _ = mixed(call, late(call, gain) + hiss(len(call) / SR))
    turns = [(k * 8 * SR + a, k * 8 * SR + a + 3 * SR) for k in range(4) for a in (0, 3 * SR)]
    assert not any(tracks.mine(a, b) for a, b in turns)
    a, b = turns[-1]
    assert sum(tracks.mic[a // BIN:b // BIN]) > 0.5 * sum(tracks.meeting[a // BIN:b // BIN])  # echo at parity or above


def test_your_voice_on_speakers_between_their_turns_is_yours():
    them, me, gap = voice(6, 1), voice(6, 2, 0.02), np.zeros(6 * SR, np.float32)
    call = np.concatenate([them, gap, them])
    tracks, _ = mixed(call, np.concatenate([gap, me, gap]) + late(call, 0.3) + hiss(18))
    assert not tracks.mine(SR, 5 * SR)
    assert tracks.mine(7 * SR, 11 * SR)
    assert not tracks.mine(13 * SR, 17 * SR)


def test_a_muted_mic_is_never_you():
    zeros = np.zeros(10 * SR, np.float32)
    tracks, _ = mixed(voice(10, 1), zeros)
    assert not tracks.mine(2 * SR, 9 * SR)
    tracks, _ = mixed(None, zeros)  # nothing playing either
    assert not tracks.mine(2 * SR, 9 * SR)


def test_hiss_over_a_silent_call_is_not_you():
    tracks, _ = mixed(None, hiss(5))
    assert not tracks.mine(SR, 4 * SR)


def test_mixer_hands_over_both_tracks_sample_for_sample():
    got, out = [], []
    mixer = Mixer(FakeSource, FakeSource, out.append)
    mixer.on_tracks = lambda meeting, mic: got.append((meeting.copy(), mic.copy()))
    mixer.meeting.on_pcm(np.full(500, 0.05, np.float32))  # less than the mic's chunk: padded
    mixer.mic.on_pcm(np.full(CHUNK, 0.05, np.float32))
    mixer.mic.on_pcm(np.full(CHUNK, 0.05, np.float32))
    assert [len(m) for m, _ in got] == [len(c) for _, c in got] == [len(c) for c in out] == [CHUNK, CHUNK]
    for (meeting, mic), mix in zip(got, out):
        assert np.array_equal(mix, np.clip(meeting + mic, -1, 1))
    assert got[0][0][:500].any() and not got[0][0][500:].any() and not got[1][0].any()


def session(make_source):
    events = []
    models = SimpleNamespace(diar=None, final=None)
    s = LiveSession(models, make_source, "en-US", None, lambda *e: events.append(e))
    return s, events


def test_your_lines_never_reach_the_diarizer():
    s, events = session(lambda feed: Mixer(FakeSource, FakeSource, feed))
    assert s.asr.fill_gaps is False  # the mic keeps time
    play(s.source, np.concatenate([np.zeros(3 * SR, np.float32), voice(3, 1)]),
         np.concatenate([voice(3, 2), np.zeros(3 * SR, np.float32)]))
    s._sentence("I think so.", "en-US", SR // 2, 2 * SR)
    assert s.others_last() is None  # only you so far
    s._sentence("They think so.", "en-US", 3 * SR + SR // 2, 5 * SR)
    mine, theirs = [e[1] for e in events if e[0] == "sentence"]
    assert s.others_last() is None  # one sentence is not a call yet
    s.others_said = 10
    assert s.others_last() is not None
    s.asr.final.failing = True  # no text comes any more: their silence means nothing
    assert s.others_last() is None
    assert ("speaker", mine, "me") in events
    assert not any(e[0] == "speaker" and e[1] == theirs for e in events)
    assert list(s.diarizer.sentences) == [theirs]
    # The diarizer hears the meeting's track only, on the same positions.
    heard = np.concatenate(s.diarizer.fresh)
    assert s.diarizer.heard == 6 * SR and not heard[:3 * SR].any() and heard[3 * SR:].any()


def test_without_a_mic_nothing_is_yours():
    s, events = session(FakeSource)
    assert s.tracks is None and s.asr.fill_gaps
    s._audio(voice(3, 2))
    s._sentence("I think so.", "en-US", SR // 2, 2 * SR)
    sentence_id = next(e[1] for e in events if e[0] == "sentence")
    assert not any(e[0] == "speaker" for e in events)
    assert list(s.diarizer.sentences) == [sentence_id] and s.diarizer.heard == 3 * SR


def test_diarizer_window_is_the_latest_audio_however_it_was_fed():
    d = Diarizer(lambda: None, lambda i, n: None, print)
    chunks = [np.full(CHUNK, i, np.float32) for i in range(5000)]  # 250 s in 50 ms chunks
    for c in chunks:
        d.feed(c)
    assert len(d.fresh) < 200  # joined as it goes, not kept forever
    with d.lock:
        window = d._window()
    assert d.heard == 5000 * CHUNK and np.array_equal(window, np.concatenate(chunks)[-diarize.WINDOW:])


class Seg(SimpleNamespace):
    pass


def test_a_voice_sample_outweighs_a_blip_the_last_round_numbered():
    # The previous round's only turn of speaker 1 was a 1 s blip that the model now
    # also hears as a second voice; speaker 1's sample and 8 s of speech get label 0.
    model = SimpleNamespace(diarize_info=SimpleNamespace(max_speakers=4))
    labelled = []
    d = Diarizer(lambda: model, lambda i, n: labelled.append((i, n)), print)
    d.speakers, d.turns = 1, [(2 * SR, 3 * SR, 1)]
    d.voices, d.last_heard = {1: np.zeros(5 * SR, np.float32)}, {1: 3 * SR}
    d.feed(np.zeros(20 * SR, np.float32))
    d.add(7, 10 * SR, 18 * SR)
    at = 5500  # ms: 5 s sample, 0.5 s gap, then the window
    segments = [Seg(t0_ms=0, t1_ms=5000, speaker_id=0),
                Seg(t0_ms=at + 2000, t1_ms=at + 2300, speaker_id=0),
                Seg(t0_ms=at + 10000, t1_ms=at + 18000, speaker_id=0),
                Seg(t0_ms=at + 2000, t1_ms=at + 2900, speaker_id=1)]
    d.step(SimpleNamespace(run=lambda pcm, family: segments), final=True)
    assert labelled == [(7, 1)] and d.speakers == 1


def test_voices_that_say_no_sentence_use_no_numbers_up():
    model = SimpleNamespace(diarize_info=SimpleNamespace(max_speakers=4))
    labelled = []
    d = Diarizer(lambda: model, lambda i, n: labelled.append((i, n)), print)
    d.feed(np.zeros(60 * SR, np.float32))
    d.add(1, 0, 4 * SR)
    d.add(2, 40 * SR, 48 * SR)
    segments = [Seg(t0_ms=0, t1_ms=4000, speaker_id=0),
                Seg(t0_ms=10000, t1_ms=12000, speaker_id=1),  # two voices that were nothing
                Seg(t0_ms=20000, t1_ms=22000, speaker_id=2),
                Seg(t0_ms=40000, t1_ms=48000, speaker_id=3)]
    d.step(SimpleNamespace(run=lambda pcm, family: segments), final=True)
    assert labelled == [(1, 1), (2, 2)] and d.speakers == 4


def test_a_sentence_cut_at_a_pause_comes_out_whole_and_shows_meanwhile():
    from subtle.pipeline import HELD
    s, events = session(FakeSource)
    s._sentence("So we need to see if there are", "en-US", 0, 2 * SR)
    assert ("partial", HELD, "So we need to see if there are") in events  # still on screen
    assert not any(e[0] == "sentence" for e in events)
    s._sentence("false positives.", "en-US", 2 * SR + SR // 2, 4 * SR)
    [sentence] = [e for e in events if e[0] == "sentence"]
    assert sentence[2] == "So we need to see if there are false positives."
    assert events[-1] == ("final", HELD)


def test_you_are_never_glued_to_them():
    s, events = session(lambda feed: Mixer(FakeSource, FakeSource, feed))
    play(s.source, np.concatenate([np.zeros(3 * SR, np.float32), voice(3, 1)]),
         np.concatenate([voice(3, 2), np.zeros(3 * SR, np.float32)]))
    s._sentence("I think we could", "en-US", SR // 2, 2 * SR + SR // 2)
    s._sentence("move it to Friday.", "en-US", 3 * SR + SR // 2, 5 * SR)  # their voice, right after
    texts = [e[2] for e in events if e[0] == "sentence"]
    assert texts == ["I think we could", "move it to Friday."]


def settle(s, seconds=0.6):
    """The joiner's thread, for a while."""
    threading.Thread(target=s._settle, daemon=True).start()
    time.sleep(seconds)
    s.closed.set()


def said(events):
    return [e[2] for e in events if e[0] == "sentence"]


def test_a_sentence_left_open_goes_out_when_nothing_more_is_said():
    s, events = session(FakeSource)
    s._sentence("and that is all from my side", "en-US", 0, SR)
    s.asr.pos = 4 * SR  # silence since
    settle(s)
    assert said(events) == ["and that is all from my side"]


def test_a_sentence_left_open_waits_for_the_rest_still_being_recognized():
    # The rest began within the pause, but its first text comes late: live text takes
    # the model over a second, however short the pause was.
    s, events = session(FakeSource)
    s._sentence("So we need to see if there are", "en-US", 0, 2 * SR)
    s.asr.pos = 6 * SR
    s.asr.undone[2] = 3 * SR - 4800  # the stretch they are speaking now
    threading.Thread(target=s._settle, daemon=True).start()
    time.sleep(2.2)
    assert said(events) == []
    s._sentence("false positives.", "en-US", 3 * SR, 5 * SR)
    s.asr.undone.clear()
    s.closed.set()
    assert said(events) == ["So we need to see if there are false positives."]


def test_a_sentence_left_open_does_not_wait_for_what_comes_too_late():
    s, events = session(FakeSource)
    s._sentence("and that is all from my side", "en-US", 0, SR)
    s.asr.pos = 9 * SR
    s.asr.undone[2] = 6 * SR  # someone speaks, long after
    settle(s)
    assert said(events) == ["and that is all from my side"]


def test_a_stretch_is_undone_until_its_sentences_are_out():
    s, _ = session(FakeSource)
    stream = SimpleNamespace(feed=lambda pcm: None, reset=lambda: None)
    live = SimpleNamespace(stream=lambda **kw: stream)
    stretch = s.asr._open(3 * SR, [], live)
    assert s.asr.undone == {stretch.id: 3 * SR}
    s.asr.final.submit(stretch.id, None, 0, None)
    s.asr.final.jobs.put(None)
    s.asr.final._run()  # the model cannot load: it still reports the stretch done
    assert s.asr.undone == {} and s.asr.final.failing
    s.asr._open(9 * SR, [], live)
    s.asr._abandon(None)  # the recognizer failed before it knew of the stretch it opened
    assert s.asr.undone == {}
