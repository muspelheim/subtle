from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from subtle import dictation, llm, models, store
from subtle.dictation import Dictation
from subtle.overlay import Overlay, premultiplied_bgra, render

from fakes import FakeModels


@pytest.mark.parametrize("kind", ["listening", "working", "done", "error"])
def test_every_state_draws_a_pill(kind):
    img = render(kind, "Listening", levels=[0.2, 0.8], phase=1)
    assert img.mode == "RGBA" and img.height == 40
    assert img.getpixel((0, 0))[3] == 0 and img.getpixel((img.width // 2, 20))[3] > 200  # round, solid


def test_the_pill_grows_with_the_text_and_the_screen_scale():
    short, long = render("done", "Pasted"), render("done", "Nothing heard at all")
    assert long.width > short.width
    assert render("done", "Pasted", scale=1.5).height == 60


def test_details_follow_the_text_dimmer():
    assert render("done", "Pasted in 0.5 s", detail="recognize 0.1 s · polish 0.4 s").width > \
        render("done", "Pasted in 0.5 s").width


def test_the_seconds_count_from_listening_then_from_the_first_step():
    o = Overlay()
    o.show("listening", "Listening")
    spoke = o.since
    o.show("working", "Recognizing")
    waited = o.since
    o.show("working", "Polishing")  # the next step: the same wait goes on
    assert waited >= spoke and o.since == waited


def test_the_bars_follow_the_mic():
    quiet, loud = render("listening", "Listening", [0.0] * 5), render("listening", "Listening", [1.0] * 5)
    assert np.asarray(quiet).tobytes() != np.asarray(loud).tobytes()


def test_pixels_go_to_windows_premultiplied_in_bgra():
    img = Image.new("RGBA", (1, 1), (200, 100, 50, 128))
    assert premultiplied_bgra(img) == bytes([50 * 128 // 255, 100 * 128 // 255, 200 * 128 // 255, 128])


class Recorded(Overlay):
    def __init__(self):
        super().__init__()
        self.seen = []

    def show(self, kind, text, hide_after=None, detail=""):
        self.seen.append((kind, text, hide_after, detail) if detail else (kind, text, hide_after))

    def hide(self):
        self.seen.append("hide")


@pytest.mark.parametrize("events, expected", [
    ([{"state": "listening"}], [("listening", "Listening", None)]),
    ([{"state": "working", "step": "Recognizing"}, {"state": "working", "step": "Polishing"}],
     [("working", "Recognizing", None), ("working", "Polishing", None)]),
    ([{"state": "working", "error": "Not polished: timeout"}], []),  # a recovered step: keep going
    ([{"state": "ready", "result": {"typed": "Hi", "timings": {"total": 0.54}, "summary": "polish 0.4 s"}}],
     [("done", "Pasted in 0.54 s", 3.0, "polish 0.4 s")]),
    ([{"state": "ready", "note": "Nothing heard"}], [("done", "Nothing heard", 1.5)]),
    ([{"state": "ready", "error": "No sound from Mic (X): it is muted. Unmute it."}],
     [("error", "No sound from Mic (X): it is muted", 4.0)]),
    ([{"state": "ready"}], ["hide"]),  # a mis-press: nothing to say
])
def test_dictation_events_drive_the_pill(events, expected):
    o = Recorded()
    for e in events:
        o.on_event({"type": "dictation", **e}, enabled=True)
    assert o.seen == expected


def test_a_switched_off_pill_stays_down_and_other_events_are_ignored():
    o = Recorded()
    o.on_event({"type": "dictation", "state": "listening"}, enabled=False)
    o.on_event({"type": "status", "models": "ready"}, enabled=True)
    assert o.seen == ["hide"]


class FakeController:
    def __init__(self, **settings):
        self.settings = {"dictation_language": None, "dictation_target": "en", "dictation_style": "polish",
                         "vocabulary": [], "replacements": [], "keep_dictations": False, **settings}
        self.events = []
        self.models = FakeModels()
        self.llm_started = 0

    def emit(self, kind, **data):
        self.events.append(data)

    def models_for_use(self):
        return self.models

    def prepare_llm(self):
        self.llm_started += 1

    def after_use(self):
        pass


def test_dictation_reports_the_mic_level_and_its_steps(monkeypatch):
    monkeypatch.setattr(dictation, "transcribe", lambda *a: [SimpleNamespace(text="Ну, привет.", lang="ru-RU")])
    monkeypatch.setattr(llm, "complete", lambda *a, **k: "Hi.")
    c = FakeController()
    d = Dictation(c, paste=lambda text: None)
    levels = []
    d.on_level = levels.append
    d._heard(np.full(800, 0.1, np.float32))
    assert d.chunks and levels == [pytest.approx(0.1)]
    monkeypatch.setattr(llm, "running", lambda: True)
    monkeypatch.setattr(llm, "on_cpu", lambda: None)
    d._finish(np.full(16000, 0.1, np.float32))
    steps = [e.get("step") for e in c.events if e["state"] == "working"]
    result = c.events[-1]["result"]
    assert steps == ["Recognizing", "Polishing"] and result["typed"] == "Hi." and c.llm_started == 0
    assert result["timings"].keys() >= {"speech", "recognize", "polish", "total"}
    assert result["timings"]["speech"] == 1.0 and result["timings"]["llm_device"] == "gpu"
    assert result["summary"].startswith("recognize ") and "polish" in result["summary"]


def test_after_an_unload_the_wait_is_named_and_timed(monkeypatch):
    monkeypatch.setattr(dictation, "transcribe", lambda *a: [SimpleNamespace(text="Hello there.", lang="en-US")])
    monkeypatch.setattr(llm, "complete", lambda *a, **k: "Hello there.")
    monkeypatch.setattr(llm, "running", lambda: False)  # unloaded with the speech models
    c = FakeController(dictation_target=None)
    c.models = FakeModels(loaded=False, backend="CPU")
    Dictation(c, paste=lambda text: None)._finish(np.full(16000, 0.1, np.float32))
    steps = [e.get("step") for e in c.events if e["state"] == "working"]
    assert steps == ["Loading speech models", "Recognizing", "Starting the language model", "Polishing"]
    result = c.events[-1]["result"]
    assert c.llm_started == 1 and {"load", "start_llm"} <= result["timings"].keys()
    assert "load models" in result["summary"] and "speech model on the CPU" in result["summary"]


def test_a_failed_polish_is_said_in_the_summary(monkeypatch):
    monkeypatch.setattr(dictation, "transcribe", lambda *a: [SimpleNamespace(text="Hello there.", lang="en-US")])

    def down(*a, **k):
        raise llm.Unavailable("The language model is not running")

    monkeypatch.setattr(llm, "complete", down)
    monkeypatch.setattr(llm, "running", lambda: False)
    c = FakeController(dictation_target=None)
    Dictation(c, paste=lambda text: None)._finish(np.full(16000, 0.1, np.float32))
    assert c.events[-1]["result"]["summary"].endswith("not polished")


def test_each_dictation_is_kept_with_its_audio_and_can_be_cleared(monkeypatch, tmp_path):
    monkeypatch.setattr(models, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(dictation, "transcribe", lambda *a: [SimpleNamespace(text="So um I go there.", lang="en-US")])
    monkeypatch.setattr(llm, "complete", lambda *a, **k: "So I went there.")
    monkeypatch.setattr(llm, "running", lambda: True)
    monkeypatch.setattr(llm, "on_cpu", lambda: None)
    c = FakeController(dictation_target=None, keep_dictations=True)
    pcm = np.full(24000, 0.1, np.float32)
    Dictation(c, paste=lambda text: None)._finish(pcm)
    [kept] = store.list_dictations()
    assert (kept["heard"], kept["text"], kept["typed"]) == ("So um I go there.", "So I go there.", "So I went there.")
    assert kept["style"] == "polish" and kept["target"] is None and kept["lang"] == "en-US"
    assert kept["timings"]["recognize"] >= 0 and kept["timings"]["total"] >= 0
    import wave
    with wave.open(str(dictation.audio_dir() / kept["audio"])) as w:
        assert (w.getframerate(), w.getnframes()) == (16000, len(pcm))  # as heard: before the gain
    dictation.clear_history()
    assert store.list_dictations() == [] and not dictation.audio_dir().exists()


def test_nothing_is_kept_when_the_history_is_off(monkeypatch, tmp_path):
    monkeypatch.setattr(models, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(dictation, "transcribe", lambda *a: [SimpleNamespace(text="Hello there.", lang="en-US")])
    monkeypatch.setattr(llm, "complete", lambda *a, **k: "Hello there.")
    monkeypatch.setattr(llm, "running", lambda: True)
    Dictation(FakeController(), paste=lambda text: None)._finish(np.full(16000, 0.1, np.float32))
    assert store.list_dictations() == [] and not dictation.audio_dir().exists()


def test_nothing_heard_and_cancel_say_so(monkeypatch):
    monkeypatch.setattr(dictation, "transcribe", lambda *a: [])
    c = FakeController()
    d = Dictation(c, paste=lambda text: None)
    d._finish(np.full(16000, 0.1, np.float32))
    assert c.events[-1] == {"state": "ready", "result": None, "note": "Nothing heard"}
    d.capture = SimpleNamespace(stop=lambda: None)
    d.cancel()
    assert c.events[-1] == {"state": "ready", "note": "Cancelled"}
