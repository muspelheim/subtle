"""Every session in one SQLite file, written while it runs, searchable.

`data_dir()/subtle.db` in WAL mode: other processes (an MCP server) read it
while Subtle writes. Each write commits at once, so a crash keeps everything
heard so far. Session folders keep audio.wav and transcript.md (an export
written at the end); the database is what History, search and Claude read.

Schema (PRAGMA user_version = 2):

    sessions
      id          TEXT PRIMARY KEY  folder name, e.g. 2026-12-02_18-29-19 (files: ..._file)
      kind        TEXT NOT NULL     'meeting' | 'file'
      started     TEXT NOT NULL     local time, ISO: 2026-12-02T18:29:19
      duration_s  REAL              length of audio.wav; NULL while running (or after a crash)
      title       TEXT              NULL for now
      about       TEXT NOT NULL     header lines, one per line ("Subtle meeting ...", devices, languages)
      folder      TEXT NOT NULL     absolute path of the folder with audio.wav and transcript.md
      source      TEXT              file mode: the transcribed file's path
      hidden      INTEGER NOT NULL DEFAULT 0   1 = keep away from Claude/MCP
      notes       TEXT              JSON from the after-call notes, or NULL

    sentences
      id          INTEGER PRIMARY KEY   rowid of sentences_fts
      session     TEXT NOT NULL REFERENCES sessions(id)
      sid         INTEGER NOT NULL  the pipeline's sentence id; unique per session
                                    (ids restart every process; imported ones are 1..n)
      start_s     REAL NOT NULL     position in audio.wav, seconds
      end_s       REAL NOT NULL
      speaker     TEXT              'me' (own mic), '1', '2'... (meeting voices), NULL = unknown
      lang        TEXT              locale such as en-US, NULL = unknown
      text        TEXT NOT NULL
      translation TEXT              NULL = none (off, skipped, failed, or not yet there)
      UNIQUE (session, sid); INDEX sentences_by_time (session, start_s)

    sentences_fts  FTS5(text, translation), unicode61 remove_diacritics 2,
                   rowid = sentences.id, kept in sync by triggers on sentences.
                   It holds its own copy with ё folded to е (Russian writes both),
                   so queries fold ё too, and snippets show е.

    dictations     every dictation, kept unless the user turns it off; not searched, never shown to Claude
      id          INTEGER PRIMARY KEY
      at          TEXT NOT NULL     local time, ISO with milliseconds
      lang        TEXT              the locale it was spoken in, NULL = unknown
      heard       TEXT NOT NULL     word for word, as recognized
      text        TEXT NOT NULL     fillers and stutters out, corrections applied
      typed       TEXT NOT NULL     what was pasted: polished or translated, or `text`
      style       TEXT NOT NULL     'polish' | 'exact'
      target      TEXT              the language it was typed in, NULL = as spoken
      audio       TEXT              file name of its 16 kHz wav in data_dir()/dictations, NULL = not kept
      timings     TEXT NOT NULL     JSON: seconds each step took, and on which device (dictation.py)

search() snippets wrap matched words in MARK (U+0002 … U+0003): escape the
text for HTML first, then turn the markers into <mark> tags.
"""

from __future__ import annotations

import json
import re
import sqlite3
import sys
import threading
import wave
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from . import models

MARK = ("\x02", "\x03")  # around matched words in search snippets: escape the text, then mark these

_FOLD = "replace(replace({}, 'ё', 'е'), 'Ё', 'Е')"
SCHEMA = f"""
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    started TEXT NOT NULL,
    duration_s REAL,
    title TEXT,
    about TEXT NOT NULL,
    folder TEXT NOT NULL,
    source TEXT,
    hidden INTEGER NOT NULL DEFAULT 0,
    notes TEXT
);
CREATE TABLE IF NOT EXISTS sentences (
    id INTEGER PRIMARY KEY,
    session TEXT NOT NULL REFERENCES sessions(id),
    sid INTEGER NOT NULL,
    start_s REAL NOT NULL,
    end_s REAL NOT NULL,
    speaker TEXT,
    lang TEXT,
    text TEXT NOT NULL,
    translation TEXT,
    UNIQUE (session, sid)
);
CREATE INDEX IF NOT EXISTS sentences_by_time ON sentences(session, start_s);
CREATE VIRTUAL TABLE IF NOT EXISTS sentences_fts USING fts5(
    text, translation, tokenize = 'unicode61 remove_diacritics 2'
);
CREATE TRIGGER IF NOT EXISTS sentences_insert AFTER INSERT ON sentences BEGIN
    INSERT INTO sentences_fts(rowid, text, translation)
    VALUES (new.id, {_FOLD.format('new.text')}, {_FOLD.format('new.translation')});
END;
-- not on speaker: relabels arrive every few seconds and change nothing searchable
CREATE TRIGGER IF NOT EXISTS sentences_update AFTER UPDATE OF text, translation ON sentences BEGIN
    UPDATE sentences_fts SET text = {_FOLD.format('new.text')}, translation = {_FOLD.format('new.translation')}
    WHERE rowid = new.id;
END;
CREATE TRIGGER IF NOT EXISTS sentences_delete AFTER DELETE ON sentences BEGIN
    DELETE FROM sentences_fts WHERE rowid = old.id;
END;
CREATE TABLE IF NOT EXISTS dictations (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL,
    lang TEXT,
    heard TEXT NOT NULL,
    text TEXT NOT NULL,
    typed TEXT NOT NULL,
    style TEXT NOT NULL,
    target TEXT,
    audio TEXT,
    timings TEXT NOT NULL
);
PRAGMA user_version = 2;
"""

_lock = threading.Lock()  # one connection per process, shared by the pipeline's threads
_conn: sqlite3.Connection | None = None
_path: Path | None = None


def _db() -> sqlite3.Connection:
    """The connection, opened on first use (call with `_lock` held)."""
    global _conn, _path
    path = models.data_dir() / "subtle.db"
    if _conn is None or path != _path:  # tests move data_dir()
        if _conn is not None:
            _conn.close()
        path.parent.mkdir(parents=True, exist_ok=True)
        _conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)  # autocommit
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA journal_mode = WAL")
        _conn.execute("PRAGMA synchronous = NORMAL")  # an app crash loses no commit; a power cut, the last few
        _conn.execute("PRAGMA busy_timeout = 5000")
        _conn.execute("PRAGMA foreign_keys = ON")
        _conn.executescript(SCHEMA)
        _path = path
    return _conn


def _write(sql: str, *args) -> None:
    with _lock:
        _db().execute(sql, args)


@contextmanager
def _transaction():
    with _lock:
        db = _db()
        db.execute("BEGIN IMMEDIATE")
        try:
            yield db
        except BaseException:
            db.execute("ROLLBACK")
            raise
        db.execute("COMMIT")


def _speaker(value) -> str | None:
    return None if value is None else str(value)


# ---- writing a session ----------------------------------------------------

def create_session(id: str, kind: str, started: str, about: str, folder: str,
                   source: str | None = None) -> None:
    _write("INSERT INTO sessions (id, kind, started, about, folder, source) VALUES (?, ?, ?, ?, ?, ?)",
           id, kind, started, about, folder, source)


def add_sentence(session: str, sid: int, start_s: float, end_s: float, text: str,
                 lang: str | None = None, speaker=None, translation: str | None = None) -> None:
    _write("INSERT INTO sentences (session, sid, start_s, end_s, speaker, lang, text, translation) "
           "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
           session, sid, start_s, end_s, _speaker(speaker), lang, text, translation)


def set_text(session: str, sid: int, text: str) -> None:
    """A corrected sentence (the user's edit); the search index follows."""
    _write("UPDATE sentences SET text = ? WHERE session = ? AND sid = ?", text, session, sid)


def set_translation(session: str, sid: int, translation: str | None, source: str) -> bool:
    """`translation` of the text `source`, kept only while the sentence still says
    `source`: a translation of a line corrected since is out of date. True if kept."""
    with _lock:
        return _db().execute("UPDATE sentences SET translation = ? WHERE session = ? AND sid = ? AND text = ?",
                             (translation, session, sid, source)).rowcount > 0


def set_speaker(session: str, sid: int, speaker) -> None:
    """`speaker`: 1, 2, ... for meeting voices, "me" for the user's mic."""
    _write("UPDATE sentences SET speaker = ? WHERE session = ? AND sid = ?", _speaker(speaker), session, sid)


def finish_session(session: str, duration_s: float) -> None:
    _write("UPDATE sessions SET duration_s = ? WHERE id = ?", duration_s, session)


def set_hidden(session: str, hidden: bool) -> None:
    _write("UPDATE sessions SET hidden = ? WHERE id = ?", int(bool(hidden)), session)


def set_notes(session: str, notes) -> None:
    """`notes`: anything JSON can hold; None clears them."""
    _write("UPDATE sessions SET notes = ? WHERE id = ?",
           None if notes is None else json.dumps(notes, ensure_ascii=False), session)


def delete_session(session: str) -> None:
    with _transaction() as db:
        db.execute("DELETE FROM sentences WHERE session = ?", (session,))
        db.execute("DELETE FROM sessions WHERE id = ?", (session,))


# ---- reading ----------------------------------------------------------------

def add_dictation(at: str, lang: str | None, heard: str, text: str, typed: str, style: str,
                  target: str | None, audio: str | None, timings: dict) -> None:
    _write("INSERT INTO dictations (at, lang, heard, text, typed, style, target, audio, timings) "
           "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", at, lang, heard, text, typed, style, target, audio, json.dumps(timings))


def list_dictations(limit: int = 50) -> list[dict]:
    """The newest dictations first."""
    with _lock:
        rows = _db().execute("SELECT * FROM dictations ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [{**dict(row), "timings": json.loads(row["timings"])} for row in rows]


def clear_dictations() -> None:
    _write("DELETE FROM dictations")


def list_sessions(limit: int | None = None) -> list[dict]:
    """Newest first, with `minutes` and a `preview` (the first two sentences)."""
    with _lock:
        db = _db()
        rows = db.execute(
            "SELECT id, kind, started, title, folder, source, hidden, "
            "COALESCE(duration_s, (SELECT MAX(end_s) FROM sentences WHERE session = sessions.id), 0) AS seconds "
            "FROM sessions ORDER BY started DESC, id DESC LIMIT ?", (-1 if limit is None else limit,)).fetchall()
        out = []
        for row in rows:
            first = db.execute("SELECT text FROM sentences WHERE session = ? ORDER BY start_s, sid LIMIT 2",
                               (row["id"],)).fetchall()
            session = dict(row)
            session["hidden"] = bool(session["hidden"])
            session["minutes"] = round(session.pop("seconds") / 60, 1)
            session["preview"] = " ".join(t["text"] for t in first)[:160]
            out.append(session)
    return out


def get_session(session: str) -> dict | None:
    """The session's row with `sentences` in time order, or None."""
    with _lock:
        db = _db()
        row = db.execute("SELECT * FROM sessions WHERE id = ?", (session,)).fetchone()
        if row is None:
            return None
        sentences = db.execute(
            "SELECT sid, start_s, end_s, speaker, lang, text, translation FROM sentences "
            "WHERE session = ? ORDER BY start_s, sid", (session,)).fetchall()
    out = dict(row)
    out["hidden"] = bool(out["hidden"])
    out["notes"] = json.loads(out["notes"]) if out["notes"] else None
    out["sentences"] = [dict(s) for s in sentences]
    return out


def search(query: str, limit: int = 50) -> list[dict]:
    """Sentences matching every word of `query` (as a prefix, in the text or its
    translation), best first. `snippet` wraps matched words in MARK."""
    if not (match := _match(query)):
        return []
    with _lock:
        rows = _db().execute(
            "SELECT s.session, s.sid, s.start_s, s.speaker, "
            "snippet(sentences_fts, -1, ?, ?, '…', 16) AS snippet "
            "FROM sentences_fts JOIN sentences s ON s.id = sentences_fts.rowid "
            "WHERE sentences_fts MATCH ? ORDER BY rank LIMIT ?", (*MARK, match, limit)).fetchall()
    return [dict(r) for r in rows]


def _match(query: str) -> str:
    """Each word as a quoted prefix term, so nothing the user types is FTS syntax."""
    words = query.replace("ё", "е").replace("Ё", "Е").split()
    return " ".join('"' + w.replace('"', '""') + '"*' for w in words)


# ---- sessions recorded before the database ------------------------------------

_ENTRY = re.compile(r"\*\*\[(\d+):(\d+(?:\.\d+)?)–(\d+):(\d+(?:\.\d+)?)\] (.+?)\*\* · (\S+)")


def import_folders(root: Path) -> list[str]:
    """Add session folders the database doesn't have yet (recorded before it), from
    their transcript.md and audio.wav. The folders are only read."""
    if not root.is_dir():
        return []
    with _lock:
        known = {r[0] for r in _db().execute("SELECT id FROM sessions")}
    added = []
    for folder in sorted(p for p in root.iterdir() if p.is_dir() and p.name not in known):
        try:
            session, sentences = _read_folder(folder)
            with _transaction() as db:
                db.execute("INSERT INTO sessions (id, kind, started, duration_s, about, folder, source) "
                           "VALUES (:id, :kind, :started, :duration_s, :about, :folder, :source)", session)
                db.executemany("INSERT INTO sentences (session, sid, start_s, end_s, speaker, lang, text, "
                               "translation) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                               [(session["id"], sid, *s) for sid, s in enumerate(sentences, 1)])
            added.append(folder.name)
        except (OSError, ValueError, sqlite3.Error) as e:  # one odd folder must not stop the app
            print(f"Not imported: {folder}: {e}", file=sys.stderr)
    return added


def _read_folder(folder: Path) -> tuple[dict, list[tuple]]:
    transcript = folder / "transcript.md"
    about, sentences = _read_transcript(transcript.read_text(encoding="utf-8")) if transcript.exists() else ([], [])
    source = folder / "source.txt"  # file sessions saved their source here before the database
    kind = "file" if source.exists() or (about and about[0].startswith("Subtle file")) else "meeting"
    if source.exists():
        source = source.read_text(encoding="utf-8").strip()
    else:
        source = next((a.removeprefix("File: ") for a in about if a.startswith("File: ")), None)
    try:
        with wave.open(str(folder / "audio.wav")) as w:
            duration_s = w.getnframes() / w.getframerate()
    except (OSError, EOFError, wave.Error):
        duration_s = None
    try:  # the folder's name is when it started; a suffix (_file, -2) may follow
        started = datetime.strptime(folder.name[:19], "%Y-%m-%d_%H-%M-%S")
    except ValueError:
        started = datetime.fromtimestamp(folder.stat().st_mtime)
    return {"id": folder.name, "kind": kind, "started": started.isoformat(timespec="seconds"),
            "duration_s": duration_s, "about": "\n".join(about), "folder": str(folder), "source": source}, sentences


def _read_transcript(md: str) -> tuple[list[str], list[tuple]]:
    """transcript.md as record.py writes it -> header lines, and per sentence
    (start_s, end_s, speaker, lang, text, translation)."""
    about, sentences, entry = [], [], None
    for line in md.splitlines():
        line = line.rstrip()  # two trailing spaces are a Markdown line break
        if m := _ENTRY.fullmatch(line):
            who, lang = m[5], m[6]
            speaker = "me" if who == "Me" else who.removeprefix("Speaker ").replace("?", "") or None
            entry = {"start": int(m[1]) * 60 + float(m[2]), "end": int(m[3]) * 60 + float(m[4]),
                     "speaker": speaker, "lang": None if lang == "?" else lang, "text": [], "translation": None}
            sentences.append(entry)
        elif not sentences:
            if line.startswith(("# ", "- ")):
                about.append(line[2:])
        elif entry is None or not line:
            entry = None  # a blank line ends the entry
        elif line.startswith("→ "):
            entry["translation"] = line[2:]
        elif entry["translation"] is not None:
            entry["translation"] += "\n" + line
        else:
            entry["text"].append(line)
    rows = [(e["start"], e["end"], e["speaker"], e["lang"], "\n".join(e["text"]), e["translation"])
            for e in sentences]
    return about, rows
