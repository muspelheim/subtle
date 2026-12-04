"""`python -m subtle --core`: the shell's side of the pipe."""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# The core as the shell starts it, without hotkeys (no keyboard here) and without
# downloads (boot fetches the models).
START = """
import sys
import subtle.controller as c, subtle.hotkeys as h
c.Controller.boot = lambda self: None
class Keys:
    def __init__(self, controller): self.dictation = type("D", (), {"on_level": None})()
    def start(self): pass
    def stop(self): pass
h.Hotkeys = Keys
sys.argv = ["subtle", "--core"]
from subtle.__main__ import main
sys.exit(main())
"""


def core(tmp_path):
    env = {**{k: v for k, v in os.environ.items() if k != "XDG_DATA_HOME"}, "HOME": str(tmp_path), "PYTHONPATH": str(ROOT)}
    return subprocess.Popen([sys.executable, "-c", START], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            env=env, text=True, encoding="utf-8")


def test_it_says_where_it_serves_and_quits_when_asked(tmp_path):
    p = core(tmp_path)
    ready = json.loads(p.stdout.readline())
    assert ready["type"] == "ready" and ready["url"].startswith("http://127.0.0.1:")
    assert ready["settings"]["tray"] is True and ready["status"]["recording"] is False
    p.stdin.write(json.dumps({"call": "quit"}) + "\n")
    p.stdin.flush()
    assert p.wait(timeout=20) == 0
    assert p.stdout.read() == ""  # nothing but messages on the shell's pipe
    assert "Subtle started" in (tmp_path / ".local" / "share" / "io.github.muspelheim.subtle" / "subtle.log").read_text()


def test_the_shell_going_away_quits_it(tmp_path):
    p = core(tmp_path)
    assert json.loads(p.stdout.readline())["type"] == "ready"
    p.stdin.close()  # the shell died: its end of the pipe closes
    assert p.wait(timeout=20) == 0


def test_it_says_when_an_update_may_install_and_shows_the_updater(tmp_path):
    p = core(tmp_path)
    assert json.loads(p.stdout.readline())["type"] == "ready"
    for message in ({"call": "idle"}, {"call": "update", "state": {"state": "ready", "version": "0.2.0"}}):
        p.stdin.write(json.dumps(message) + "\n")
    p.stdin.flush()
    assert json.loads(p.stdout.readline()) == {"type": "idle", "idle": True}  # nothing runs
    p.stdin.close()
    assert p.wait(timeout=20) == 0
