from contextlib import nullcontext
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from subtle import dictation, llm
from subtle.dictation import Dictation
from subtle.overlay import Overlay, premultiplied_bgra, render


@pytest.mark.parametrize("kind", ["listening", "working", "done", "error"])
def test_every_state_draws_a_pill(kind):
    img = render(kind, "Listening", levels=[0.2, 0.8], phase=1)
    assert img.mode == "RGBA" and img.height == 40
    assert img.getpixel((0, 0))[3] == 0 and img.getpixel((img.width // 2, 20))[3] > 200  # round, solid


def test_the_pill_grows_with_the_text_and_the_screen_scale():
    short, long = render("done", "Pasted"), render("done", "Nothing heard at all")
    assert long.width > short.width
    assert render("done", "Pasted", scale=1.5).height == 60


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

    def show(self, kind, text, hide_after=None):
        self.seen.append((kind, text, hide_after))

    def hide(self):
        self.seen.append("hide")


@pytest.mark.parametrize("events, expected", [
    ([{"state": "listening"}], [("listening", "Listening", None)]),
    ([{"state": "working"}, {"state": "working", "step": "Polishing"}],
     [("working", "Transcribing", None), ("working", "Polishing", None)]),
    ([{"state": "working", "error": "Not polished: timeout"}], []),  # a recovered step: keep going
    ([{"state": "ready", "result": {"typed": "Hi"}}], [("done", "Pasted", 1.2)]),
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
                         "vocabulary": [], "replacements": [], **settings}
        self.events = []

    def emit(self, kind, **data):
        self.events.append(data)

    def models_for_use(self):
        return SimpleNamespace(final=SimpleNamespace(session=nullcontext))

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
    d._finish(np.full(16000, 0.1, np.float32))
    steps = [e.get("step") for e in c.events if e["state"] == "working"]
    assert steps == [None, "Polishing"] and c.events[-1]["result"]["typed"] == "Hi."


def test_nothing_heard_and_cancel_say_so(monkeypatch):
    monkeypatch.setattr(dictation, "transcribe", lambda *a: [])
    c = FakeController()
    d = Dictation(c, paste=lambda text: None)
    d._finish(np.full(16000, 0.1, np.float32))
    assert c.events[-1] == {"state": "ready", "result": None, "note": "Nothing heard"}
    d.capture = SimpleNamespace(stop=lambda: None)
    d.cancel()
    assert c.events[-1] == {"state": "ready", "note": "Cancelled"}
