import os
import sqlite3
import subprocess
import sys
import wave
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from subtle import models, store, translate
from subtle.pipeline import LiveSession
from subtle.record import SAMPLE_RATE, Recorder
from subtle.translate import Translator

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "data_dir", lambda: tmp_path)
    return tmp_path


def meeting(id="2026-03-04_10-00-00", sentences=(), **kw):
    store.create_session(id, kw.get("kind", "meeting"), kw.get("started", "2026-03-04T10:00:00"),
                         "Subtle meeting 2026-03-04 10:00:00", f"/sessions/{id}")
    for sid, (start, text, lang) in enumerate(sentences, 1):
        store.add_sentence(id, sid, start, start + 2, text, lang)
    return id


def read_only(data):
    """A second connection, as the MCP server opens it."""
    db = sqlite3.connect(f"file:{data / 'subtle.db'}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def test_round_trip():
    sid = meeting(sentences=[(5.0, "Second thing", "en-US"), (1.0, "Первое", "ru-RU")])
    assert store.set_translation(sid, 1, "Вторая вещь", "Second thing")
    assert not store.set_translation(sid, 1, "Первое", "First thing")  # of other text: not kept
    store.set_speaker(sid, 1, 2)
    store.set_speaker(sid, 2, "me")
    store.finish_session(sid, 125.0)
    store.set_hidden(sid, True)
    store.set_notes(sid, {"summary": "Итоги", "todo": ["a"]})

    got = store.get_session(sid)
    assert got["kind"] == "meeting" and got["hidden"] is True and got["duration_s"] == 125.0
    assert got["notes"] == {"summary": "Итоги", "todo": ["a"]}
    assert [(s["start_s"], s["text"], s["speaker"], s["translation"]) for s in got["sentences"]] == [
        (1.0, "Первое", "me", None), (5.0, "Second thing", "2", "Вторая вещь")]
    [listed] = store.list_sessions()
    assert listed["minutes"] == 2.1 and listed["preview"] == "Первое Second thing"
    assert store.get_session("nope") is None


def test_list_is_newest_first_and_counts_minutes_of_unfinished_sessions():
    meeting("2026-03-04_10-00-00", [(0.0, "old", None)])
    meeting("2026-03-05_09-00-00", [(0.0, "new", None), (178.0, "late", None)], started="2026-03-05T09:00:00")
    assert [(s["id"], s["minutes"]) for s in store.list_sessions()] == [
        ("2026-03-05_09-00-00", 3.0), ("2026-03-04_10-00-00", 0.0)]
    assert len(store.list_sessions(1)) == 1


def test_search_russian_and_english():
    sid = meeting(sentences=[
        (0.0, "Зелёная ёлка стоит в Москве.", "ru-RU"),
        (3.0, "We shipped Qwen3-ASR, don't worry about the \"price\".", "en-US"),
        (6.0, "Café prices went up", "en-US"),
    ])
    store.set_translation(sid, 2, "Мы выпустили Qwen3-ASR, не волнуйтесь о цене.",
                          "We shipped Qwen3-ASR, don't worry about the \"price\".")
    store.set_speaker(sid, 1, "me")

    def hits(query):
        return [r["sid"] for r in store.search(query)]

    assert hits("москв") == [1]                 # prefix, any case
    assert hits("зеленая елка") == [1]          # ё folds into е, both ways
    assert hits("ЁЛКА") == [1]
    assert hits("цене") == [2]                  # translations are searched too
    assert hits("qwen3-asr") == [2]
    assert hits("don't") == [2]
    assert hits('about "price"') == [2]
    assert hits("cafe") == [3]                  # Latin diacritics fold
    assert sorted(hits("pric")) == [2, 3]
    assert hits("shipped москве") == []         # every word must match in one sentence
    for nasty in ['"', "!!!", "AND", "OR NOT", "NEAR(", "*", "a:b", "(", "'", "-", "^x", ""]:
        store.search(nasty)                     # never an FTS syntax error

    [hit] = store.search("ёлка")
    assert hit["session"] == sid and hit["start_s"] == 0.0 and hit["speaker"] == "me"
    assert "\x02елка\x03" in hit["snippet"].lower()


def test_delete_keeps_the_index_consistent():
    gone = meeting("2026-03-04_10-00-00", [(0.0, "secret plan", "en-US")])
    kept = meeting("2026-03-04_11-00-00", [(0.0, "public plan", "en-US")])
    store.set_translation(gone, 1, "секретный план", "secret plan")
    store.delete_session(gone)
    assert store.search("secret") == [] and store.search("секретный") == []
    assert [r["session"] for r in store.search("plan")] == [kept]
    with store._lock:
        store._db().execute("INSERT INTO sentences_fts(sentences_fts) VALUES ('integrity-check')")
    assert [s["id"] for s in store.list_sessions()] == [kept]


def test_recorder_writes_as_it_goes_and_exports_on_close(data):
    folder = data / "sessions" / "2026-03-04_10-00-00"
    rec = Recorder(folder, ["Subtle meeting 2026-03-04 10:00:00", "Speech: auto"])
    rec.audio(np.zeros(SAMPLE_RATE * 3, np.float32))
    rec.sentence(901, "Hello there.", "en-US", 0, SAMPLE_RATE)
    rec.sentence(902, "Это я.", "ru-RU", SAMPLE_RATE * 6001, SAMPLE_RATE * 6003)  # past 100 minutes
    rec.event("partial", 7, "ignored")
    rec.event("translation", 901, "Привет.", None)
    rec.event("translation", 902, None, None)  # skipped
    rec.event("speaker", 901, 1)
    rec.event("speaker", 902, "me")

    # Before close(): already in the database, for another process too.
    rows = read_only(data).execute("SELECT sid, speaker, translation FROM sentences ORDER BY sid").fetchall()
    assert [tuple(r) for r in rows] == [(901, "1", "Привет."), (902, "me", None)]
    assert not (folder / "transcript.md").exists()

    rec.close()
    assert store.get_session(folder.name)["duration_s"] == 3.0
    assert (folder / "transcript.md").read_text(encoding="utf-8") == (
        "# Subtle meeting 2026-03-04 10:00:00\n\n- Speech: auto\n\n"
        "**[00:00.0–00:01.0] Speaker 1** · en-US  \nHello there.  \n→ Привет.\n\n"
        "**[100:01.0–100:03.0] Me** · ru-RU  \nЭто я.\n")


def test_a_crash_keeps_audio_and_sentences(data):
    """The app dies mid-meeting: audio.wav is still a valid WAV, every sentence is in the store."""
    script = (
        "import os, numpy as np\n"
        "from pathlib import Path\n"
        "from subtle import models\n"
        f"models.data_dir = lambda: Path({str(data)!r})\n"
        "from subtle.record import Recorder\n"
        f"rec = Recorder(Path({str(data / 'sessions' / 'crash')!r}), ['Subtle meeting x'])\n"
        "for i in range(5):\n"
        "    rec.audio(np.full(1600, 0.1, np.float32))\n"
        "    rec.sentence(i, f'line {i}', 'en-US', i * 1600, i * 1600 + 1600)\n"
        "rec.event('translation', 4, 'строка', None)\n"
        "os._exit(1)\n"
    )
    subprocess.run([sys.executable, "-c", script], cwd=ROOT, check=False, timeout=60)
    with wave.open(str(data / "sessions" / "crash" / "audio.wav")) as w:
        assert w.getnframes() == 5 * 1600
    rows = read_only(data).execute("SELECT text, translation FROM sentences ORDER BY sid").fetchall()
    assert [r["text"] for r in rows] == [f"line {i}" for i in range(5)] and rows[4]["translation"] == "строка"
    assert store.list_sessions()[0]["minutes"] == round(8000 / SAMPLE_RATE / 60, 1)


def test_discard_leaves_nothing(data):
    folder = data / "sessions" / "2026-03-04_10-00-00"
    Recorder(folder, ["Subtle meeting x"]).discard()
    assert not folder.exists() and store.list_sessions() == []


OLD = """# Subtle session 2026-01-02 15:00:22

- Listen to: Speakers: Headset
- Speech: English (US) · Translate to: Russian
- audio.wav: 16 kHz mono, as the recognizer heard it; times are positions in it

**[00:00.0–00:02.1] Speaker 1** · en-US
Good morning, everyone.
→ Всем доброе утро.

**[00:02.5–00:04.0] Speaker ?** · en-US
Let's start.
→ Начнём.
"""

NEW = """# Subtle meeting 2026-01-03 18:29:19

- Meeting audio: Speakers · My mic: Microphone
- Speech: auto · Translate to: Russian · Final pass: Parakeet Ultra
- audio.wav: 16 kHz mono, as the recognizer heard it; times are positions in it

**[00:00.2–00:01.9] Speaker 2** · ?
Привет, как дела?

**[123:04.5–123:06.0] Me** · en-US
Fine, thanks.
→ Хорошо, спасибо.
"""

FILE = """# Subtle file transcription 2026-01-04 09:00:00

- File: C:\\talks\\interview.mp4
- Speech: auto · Translate to: off · Final pass: parakeet-ultra
- audio.wav: the file as 16 kHz mono; times are positions in it

**[00:01.0–00:03.0] Speaker 1** · en-US
An interview.
"""


def write_folder(root, name, transcript=None, seconds=1.0, extra=None):
    folder = root / name
    folder.mkdir(parents=True)
    with wave.open(str(folder / "audio.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(b"\0\0" * int(seconds * SAMPLE_RATE))
    if transcript is not None:
        (folder / "transcript.md").write_text(transcript, encoding="utf-8")
    for file, text in (extra or {}).items():
        (folder / file).write_text(text, encoding="utf-8")
    return folder


def snapshot(root):
    return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in root.rglob("*") if p.is_file()}


def test_import_both_header_formats_and_files(data):
    root = data / "sessions"
    write_folder(root, "2026-01-02_15-00-22", OLD, seconds=6)
    write_folder(root, "2026-01-03_18-29-19", NEW, seconds=7410)
    write_folder(root, "2026-01-04_09-00-00_file", FILE)
    write_folder(root, "2026-01-05_08-00-00_file", FILE.replace("C:\\talks\\interview.mp4", "interview.mp4"),
                 extra={"source.txt": "D:\\full\\interview.mp4"})
    write_folder(root, "2026-01-06_08-00-00-2")  # crashed before transcript.md existed
    before = snapshot(root)

    assert len(store.import_folders(root)) == 5
    assert store.import_folders(root) == []     # once only
    assert snapshot(root) == before             # folders untouched

    old = store.get_session("2026-01-02_15-00-22")
    assert old["kind"] == "meeting" and old["started"] == "2026-01-02T15:00:22" and old["duration_s"] == 6
    assert old["about"].splitlines()[:2] == ["Subtle session 2026-01-02 15:00:22", "Listen to: Speakers: Headset"]
    assert [(s["sid"], s["start_s"], s["end_s"], s["speaker"], s["lang"], s["text"], s["translation"])
            for s in old["sentences"]] == [
        (1, 0.0, 2.1, "1", "en-US", "Good morning, everyone.", "Всем доброе утро."),
        (2, 2.5, 4.0, None, "en-US", "Let's start.", "Начнём.")]

    new = store.get_session("2026-01-03_18-29-19")
    assert [(s["start_s"], s["speaker"], s["lang"], s["text"], s["translation"]) for s in new["sentences"]] == [
        (0.2, "2", None, "Привет, как дела?", None), (123 * 60 + 4.5, "me", "en-US", "Fine, thanks.", "Хорошо, спасибо.")]

    assert store.get_session("2026-01-04_09-00-00_file")["source"] == "C:\\talks\\interview.mp4"
    second_file = store.get_session("2026-01-05_08-00-00_file")
    assert second_file["kind"] == "file" and second_file["source"] == "D:\\full\\interview.mp4"
    crashed = store.get_session("2026-01-06_08-00-00-2")
    assert crashed["kind"] == "meeting" and crashed["sentences"] == [] and crashed["duration_s"] == 1.0
    assert [r["session"] for r in store.search("утро")] == ["2026-01-02_15-00-22"]
    assert {s["id"]: s["minutes"] for s in store.list_sessions()}["2026-01-03_18-29-19"] == 123.5


def test_export_then_import_gives_the_same_rows(data):
    folder = data / "sessions" / "2026-03-04_10-00-00"
    rec = Recorder(folder, ["Subtle meeting 2026-03-04 10:00:00", "Speech: auto"])
    rec.audio(np.zeros(SAMPLE_RATE, np.float32))
    rec.sentence(41, "First, with “quotes” — and a dash.", "en-US", 1234, 40000)
    rec.sentence(42, "Второе.", None, SAMPLE_RATE * 6100, SAMPLE_RATE * 6102)
    rec.event("translation", 41, "Первое, с «кавычками» — и тире.", None)
    rec.event("speaker", 42, "me")
    rec.close()

    def rows():
        got = store.get_session(folder.name)
        return got["about"], [(round(s["start_s"], 1), round(s["end_s"], 1), s["speaker"], s["lang"], s["text"],
                               s["translation"]) for s in got["sentences"]]

    recorded = rows()
    store.delete_session(folder.name)
    assert store.import_folders(data / "sessions") == [folder.name]
    assert rows() == recorded


def test_controller_history_reads_the_store(data):
    from subtle.controller import Controller

    c = Controller()
    root = c.sessions_dir()
    write_folder(root, "2026-01-02_15-00-22", OLD, seconds=90)
    write_folder(root, "2026-01-03_18-29-19", NEW, seconds=7386)
    store.import_folders(root)

    history = c.api_sessions()
    assert history[0] == {"name": "2026-01-03_18-29-19", "path": str(root / "2026-01-03_18-29-19"),
                          "minutes": 123.1, "preview": "Привет, как дела? Fine, thanks.", "kind": "meeting",
                          "title": None, "hidden": False}
    assert history[1]["minutes"] == 1.5
    assert [r["session"] for r in c.api_search("good morning")] == ["2026-01-02_15-00-22"]

    c.api_delete_session(str(root / "2026-01-02_15-00-22"))
    assert not (root / "2026-01-02_15-00-22").exists()
    assert [s["name"] for s in c.api_sessions()] == ["2026-01-03_18-29-19"] and c.api_search("morning") == []
    with pytest.raises(PermissionError):
        c.api_delete_session(str(data))

    write_folder(root, "2026-01-01_00-00-00", OLD)
    store.import_folders(root)
    c.settings.update({"keep_sessions": 1})
    c._apply_retention()
    assert [s["name"] for s in c.api_sessions()] == ["2026-01-03_18-29-19"]
    assert sorted(p.name for p in root.iterdir()) == ["2026-01-03_18-29-19"]


def test_a_recording_is_not_deleted_until_it_ends(data):
    from subtle.controller import Controller

    c = Controller()
    root = c.sessions_dir()
    rec = Recorder(root / "2026-01-04_09-00-00_file", ["Subtle file transcription"], kind="file")
    with pytest.raises(PermissionError, match="still running"):
        c.api_delete_session(str(rec.folder))
    write_folder(root, "2099-01-01_00-00-00", NEW)  # newer: keeping one would drop the running file
    store.import_folders(root)
    c.settings.update({"keep_sessions": 1})
    c._apply_retention()
    assert {s["name"] for s in c.api_sessions()} == {"2099-01-01_00-00-00", rec.id} and rec.folder.exists()
    rec.sentence(1, "Still being written.", "en-US", 0, SAMPLE_RATE)
    rec.close()
    c._apply_retention()
    assert [s["name"] for s in c.api_sessions()] == ["2099-01-01_00-00-00"] and not rec.folder.exists()


def test_a_recording_deleted_meanwhile_still_closes(data):
    rec = Recorder(data / "sessions" / "2026-03-04_10-00-00", ["Subtle meeting x"])
    store.delete_session(rec.id)  # behind the app's back: it refuses (above)
    rec.close()
    assert not (rec.folder / "transcript.md").exists() and rec.id not in Recorder.running


FULL = "Not saved to History: OperationalError: database or disk is full"


def full(monkeypatch, name):
    """store.<name> fails once, as on a full disk."""
    real = getattr(store, name)

    def fail(*args):
        monkeypatch.setattr(store, name, real)
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(store, name, fail)


def english_to_russian(text, *more, **named):
    return {"First one.": "Первый.", "Second one.": "Второй."}[text]


def test_a_failed_write_in_a_meeting_is_reported_and_translation_and_speakers_go_on(data, monkeypatch):
    rec = Recorder(data / "sessions" / "2026-03-04_10-00-00", ["Subtle meeting x"])
    events = []
    s = LiveSession(SimpleNamespace(diar=None, final=None), lambda feed: None, "en-US", None,
                    lambda *e: events.append(e), rec)
    s._sentence("First one.", "en-US", 0, SAMPLE_RATE)
    s._sentence("Second one.", "en-US", SAMPLE_RATE, 2 * SAMPLE_RATE)
    first, second = [e[1] for e in events if e[0] == "sentence"]
    monkeypatch.setattr(translate, "translate", english_to_russian)
    full(monkeypatch, "set_translation")
    full(monkeypatch, "set_speaker")

    tr = Translator("ru", lambda i, text, error: s.on_event("translation", i, text, error))  # as in start()
    tr.submit(first, "First one.", "en-US")
    tr.submit(second, "Second one.", "en-US")
    tr.close()
    tr.thread.join(5)
    s.on_event("speaker", first, 1)  # what the diarizer calls
    s.on_event("speaker", second, 2)
    rec.close()
    assert [e for e in events if e[0] == "error"] == [("error", FULL)] * 2
    assert [e for e in events if e[0] in ("translation", "speaker")] == [  # shown all the same
        ("translation", first, "Первый.", None), ("translation", second, "Второй.", None),
        ("speaker", first, 1), ("speaker", second, 2)]
    assert [(x["translation"], x["speaker"]) for x in store.get_session(rec.id)["sentences"]] == [
        (None, None), ("Второй.", "2")]


def test_a_failed_write_in_a_file_is_reported_and_the_file_goes_on(data, monkeypatch):
    from subtle import files

    said = [SimpleNamespace(text="First one.", lang="en-US", start=0, end=SAMPLE_RATE),
            SimpleNamespace(text="Second one.", lang="en-US", start=SAMPLE_RATE, end=2 * SAMPLE_RATE)]
    monkeypatch.setattr(files, "decode", lambda path, progress: np.full(2 * SAMPLE_RATE, 0.1, np.float32))
    monkeypatch.setattr(files, "stretches", lambda vad, pcm: [(0, len(pcm))])
    monkeypatch.setattr(files, "transcribe", lambda *args: said)
    monkeypatch.setattr(files, "_diarize", lambda pcm, lines, models, on_speaker, emit: [
        on_speaker(sentence_id, n) for n, (sentence_id, _, _) in enumerate(lines, 1)])
    monkeypatch.setattr(translate, "translate", english_to_russian)
    full(monkeypatch, "set_translation")
    full(monkeypatch, "set_speaker")
    events = []
    folder = data / "sessions" / "2026-03-04_10-00-00_file"
    files.transcribe_file("call.mp3", SimpleNamespace(vad=None, final=SimpleNamespace(session=nullcontext),
                                                      final_id="parakeet"),
                          None, "ru", [], folder, lambda kind, **d: events.append((kind, d)))
    assert [d["message"] for kind, d in events if kind == "error"] == [FULL] * 2
    assert [(x["translation"], x["speaker"]) for x in store.get_session(folder.name)["sentences"]] == [
        (None, None), ("Второй.", "2")]
    assert (folder / "transcript.md").exists()


def test_store_path_follows_data_dir(data):
    meeting()
    assert (data / "subtle.db").exists()
    assert read_only(data).execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert os.path.getsize(data / "subtle.db") > 0
