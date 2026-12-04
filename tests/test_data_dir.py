import os
import sys
from pathlib import Path

import pytest

from subtle import models


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")  # only run.cmd's Subtle, on Windows, came before
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    old = tmp_path / "subtle"
    (old / "models").mkdir(parents=True)
    (old / "models" / "parakeet.gguf").write_bytes(b"weights")
    (old / "subtle.db").write_bytes(b"db")
    (old / "venv").mkdir()           # run.cmd's: stays
    (old / "Subtle.exe").write_bytes(b"the installed app")  # not data: stays
    return tmp_path, old


def test_an_earlier_subtles_data_moves_once_and_nothing_else(home):
    tmp, old = home
    new = models.data_dir()
    assert new == tmp / models.APP_ID
    models.migrate_data()
    assert (new / "models" / "parakeet.gguf").read_bytes() == b"weights" and (new / "subtle.db").exists()
    assert sorted(p.name for p in old.iterdir()) == ["Subtle.exe", "venv"]
    assert not new.with_name(new.name + ".moving").exists()
    (old / "subtle.db").write_bytes(b"made later by the old app")
    models.migrate_data()  # once: the new folder is there
    assert (new / "subtle.db").read_bytes() == b"db"


def test_something_in_use_moves_nothing(home, monkeypatch):
    tmp, old = home
    real = os.replace

    def locked(src, dst):
        if str(src).endswith("subtle.db"):
            raise PermissionError("in use by another process")
        real(src, dst)

    monkeypatch.setattr(models.os, "replace", locked)
    with pytest.raises(RuntimeError, match="Quit the Subtle that is running"):
        models.migrate_data()
    new = models.data_dir()
    assert (old / "models" / "parakeet.gguf").exists() and not new.exists()
    assert not new.with_name(new.name + ".moving").exists()


def test_what_could_not_go_back_moves_on_at_the_next_start(home, monkeypatch):
    tmp, old = home
    real = os.replace
    stuck = {"subtle.db"}

    def locked(src, dst):
        if Path(src).name in stuck or (Path(dst).parent == old and stuck):  # nothing goes back either
            raise PermissionError("in use by another process")
        real(src, dst)

    monkeypatch.setattr(models.os, "replace", locked)
    with pytest.raises(RuntimeError):
        models.migrate_data()
    new = models.data_dir()
    assert not new.exists()  # never half of it in the data folder
    stuck.clear()  # the old Subtle quit
    models.migrate_data()
    assert (new / "models" / "parakeet.gguf").read_bytes() == b"weights" and (new / "subtle.db").exists()
    assert not new.with_name(new.name + ".moving").exists()


def test_the_data_folder_on_each_os(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert models.data_dir() == tmp_path / models.APP_ID
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(models.Path, "home", lambda: tmp_path)
    assert models.data_dir() == tmp_path / "Library" / "Application Support" / models.APP_ID


def test_a_name_in_both_places_is_never_overwritten(home):
    tmp, old = home
    new = models.data_dir()
    moving = new.with_name(new.name + ".moving")
    moving.mkdir()
    (moving / "subtle.db").write_bytes(b"history moved by a start that stopped half way")
    with pytest.raises(RuntimeError, match="both"):
        models.migrate_data()
    assert (moving / "subtle.db").read_bytes() == b"history moved by a start that stopped half way"
    assert (old / "subtle.db").read_bytes() == b"db" and not new.exists()


def test_nothing_moves_outside_windows(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(models.Path, "home", lambda: tmp_path)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    (tmp_path / ".cache" / "subtle").mkdir(parents=True)
    (tmp_path / ".cache" / "subtle" / "subtle.db").write_bytes(b"db")
    models.migrate_data()
    assert not models.data_dir().exists()
