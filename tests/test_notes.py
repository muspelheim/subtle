import io
import json
import random
import re
import threading
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from subtle import llm, models, notes, store
from fakes import choose

FIXTURE = json.loads((Path(__file__).parent / "notes_meeting.json").read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "data_dir", lambda: tmp_path)
    return tmp_path


def said(*lines, start=10.0):
    """Sentences from (speaker, text) pairs, 5 s apart."""
    return [{"sid": i, "start_s": start + 5 * i, "end_s": start + 5 * i + 4, "speaker": who, "lang": "en-US",
             "text": text, "translation": None} for i, (who, text) in enumerate(lines)]


MEETING = said(
    ("1", "Let's start with the release."),
    ("2", "The payment fix needs a review before we ship."),
    ("me", "I'll review the payment fix today."),
    ("1", "Then we move the release to January twenty second."),
    ("2", "I'll send you the load test results by Wednesday."),
    (None, "Do we need a new App Store review for this?"),
    ("1", "Nobody knows yet, Anna will check with Apple."),
)


def answer(**lists) -> str:
    """The model's JSON with every list present."""
    body = {"summary": "We moved the release.", "decisions": [], "mine": [], "theirs": [], "questions": []}
    return json.dumps({**body, **lists})


@pytest.fixture
def model(monkeypatch):
    """llm.complete answering from a list of replies (or a function of the prompt); records calls."""
    calls = []

    def use(*replies):
        def complete(system, user, max_tokens=512, temperature=0.2, timeout=60, schema=None, effort="low"):
            calls.append(SimpleNamespace(system=system, user=user, max_tokens=max_tokens,
                                         temperature=temperature, schema=schema, effort=effort))
            reply = replies[min(len(calls), len(replies)) - 1]
            return reply(user) if callable(reply) else reply
        monkeypatch.setattr(llm, "complete", complete)
        return calls
    return use


# ---- the prompt ------------------------------------------------------------------

def test_lines_are_numbered_with_who_said_them():
    lines = notes.lines(said(("me", "Hi  there,\nall."), ("3", "Hello."), (None, "Who's that?")))
    assert lines == ["[1] Me: Hi there, all.", "[2] Speaker 3: Hello.", "[3] Unknown: Who's that?"]


def test_prompt_has_the_part_and_says_when_my_mic_was_not_recorded():
    numbered = notes.lines(MEETING)
    whole = notes.prompt(numbered, range(len(numbered)), 1, 1, has_me=True)
    assert whole.startswith("\nTranscript:\n[1] Speaker 1: Let's start") and "part" not in whole
    second = notes.prompt(numbered, range(3, 7), 2, 3, has_me=False)
    assert second.startswith("This is part 2 of 3 of a long meeting")
    assert "no lines by Me" in second and "[3] Me" not in second
    assert second.endswith("[4] Speaker 1: Then we move the release to January twenty second.\n"
                           "[5] Speaker 2: I'll send you the load test results by Wednesday.\n"
                           "[6] Unknown: Do we need a new App Store review for this?\n"
                           "[7] Speaker 1: Nobody knows yet, Anna will check with Apple.")


def test_later_parts_are_told_what_the_earlier_ones_noted():
    numbered = notes.lines(MEETING)
    earlier = {"decisions": [{"text": "Release moves to January 22", "at": 25.0}], "mine": [],
               "theirs": [{"text": "Send the results", "who": "Speaker 2", "at": 30.0, "due": None}], "questions": []}
    p = notes.prompt(numbered, range(4, 7), 2, 2, True, earlier)
    assert ("Noted in the parts before (do not note these again, even when they are repeated):\n"
            "- decisions: Release moves to January 22\n- theirs: Send the results\n\nTranscript:\n[5]") in p
    nothing = {key: [] for key in notes.LISTS}
    assert "Noted" not in notes.prompt(numbered, range(4, 7), 2, 2, True, nothing)


def test_system_prompt_names_the_notes_language(model):
    calls = model(answer())
    notes.generate(MEETING, "ru")
    assert "Write every text in Russian." in calls[0].system and "{lang}" not in calls[0].system
    assert calls[0].schema == notes.SCHEMA and calls[0].max_tokens == notes.ANSWER_TOKENS


def test_parts_stay_in_budget_overlap_and_cover_everything():
    numbered = [f"[{i}] Speaker 1: " + "word " * (5 + i % 7) for i in range(1, 200)]
    split = notes.parts(numbered, budget=200)
    assert len(split) > 3
    assert split[0].start == 0 and split[-1].stop == len(numbered)
    for a, b in zip(split, split[1:]):
        assert b.start == a.stop - notes.OVERLAP
    for part in split:
        assert sum(notes.tokens(numbered[i]) for i in part) <= 200


def test_bytes_not_characters_count_toward_the_budget():
    # Same characters, three bytes each: CJK takes about a token per character.
    latin, cjk = ["a" * 60] * 10, ["会" * 60] * 10
    assert len(notes.parts(latin, budget=210)) == 1
    assert len(notes.parts(cjk, budget=210)) > 1
    # Gemma has a token for each digit: a line's "[1234]" is five of them.
    assert notes.tokens("[1234] Me: Да.") == 9 and notes.tokens("[abcd] Me: Да.") == 6


def test_the_newest_earlier_items_are_told_within_their_budget(monkeypatch):
    monkeypatch.setattr(notes, "EARLIER_TOKENS", 20)
    earlier = {"decisions": [{"text": "Old decision", "at": 10.0}, {"text": "New decision", "at": 500.0}],
               "mine": [], "theirs": [{"text": "Send the results", "at": 400.0, "who": None, "due": None}],
               "questions": [{"text": "Who pays?", "at": None}]}
    assert notes.recap(earlier) == "- decisions: New decision\n- theirs: Send the results\n"


def test_a_line_over_the_budget_is_a_part_of_its_own():
    numbered = ["short", "x" * 3000, "short"]
    split = notes.parts(numbered, budget=100)
    assert [list(p) for p in split] == [[0], [1], [2]]


def test_one_part_for_a_whole_meeting_like_the_fixture():
    assert len(notes.parts(notes.lines(FIXTURE["sentences"]), notes.room(notes.SYSTEM))) == 1


def test_no_request_of_a_four_hour_meeting_is_over_the_limit(model):
    """Every list full of the longest items in CJK, every summary as long as it may be:
    the earlier parts' items and the summaries are cut to fit, not the request."""
    rnd = random.Random(7)

    def cjk(n):
        return "".join(chr(0x4E00 + rnd.randrange(20000)) for _ in range(n))

    talk = ["Okay.", "Да.", "好的。", "Let's go through the budget for the next quarter, line by line, please.",
            "Я пришлю презентацию до пятницы и проверю договор с поставщиком.", "我们把上线时间推迟到一月二十二号。"]
    meeting = said(*[(rnd.choice(["me", "1", "2", "3", None]), rnd.choice(talk)) for _ in range(4 * 720)])

    def full(user):
        cited = [int(n) for n in re.findall(r"^\[(\d+)\]", user, re.M)][notes.OVERLAP:]
        lines = iter(cited)  # each item on a line of its own, none in the overlap: none is merged away
        return json.dumps({"summary": cjk(1500), **{key: [
            {"line": next(lines), "text": cjk(notes.MAX_TEXT), "who": "Speaker 1", "due": None}
            for _ in range(notes.MAX_ITEMS)] for key in notes.LISTS}})

    calls = model(lambda user: "The whole meeting." if user.startswith("Part 1:") else full(user))
    got = notes.generate(meeting, "zh-Hans")
    parts = [c for c in calls if c.schema is not None]
    assert len(parts) >= 6 and got["summary"] == "The whole meeting." and len(got["decisions"]) > 50
    assert notes.REQUEST_TOKENS < llm.CONTEXT - 2000  # room for live translation
    for c in calls:
        assert notes.tokens(c.system) + notes.tokens(c.user) + c.max_tokens <= notes.REQUEST_TOKENS
    told = parts[-1].user.count("\n- ")
    assert 0 < told < sum(len(got[key]) for key in notes.LISTS)  # the newest of what came before


# ---- reading the answer --------------------------------------------------------------

@pytest.mark.parametrize("text", [
    '{"summary": "x"}',
    '```json\n{"summary": "x"}\n```',
    'Here are the notes:\n{"summary": "x"}\nHope this helps.',
])
def test_parse_finds_the_object(text):
    assert notes.parse(text) == {"summary": "x"}


@pytest.mark.parametrize("text", ['{"summary": "x", "decisions": [', "[1, 2]", "no notes", ""])
def test_parse_refuses_what_is_not_an_object(text):
    assert notes.parse(text) is None


def check(raw, sentences=MEETING, part=None):
    part = range(len(sentences)) if part is None else part
    return notes.check(raw, sentences, part, any(s["speaker"] == "me" for s in sentences))


def test_malformed_items_are_dropped_and_lines_become_times():
    out = check({"summary": "  Short\n meeting. ", "decisions": [
        {"line": 4, "text": "Release   moves to the 22nd"},
        {"line": "4", "text": "Line as a string"},
        {"line": 99, "text": "Line outside the transcript"},
        {"line": True, "text": "A boolean is no line"},
        {"line": 4},
        {"line": 4, "text": "   "},
        "just a string",
        {"line": 4, "text": 42},
    ], "questions": "not a list"})
    assert out["summary"] == "Short meeting."
    assert out["decisions"] == [{"text": "Release moves to the 22nd", "at": 25.0},
                                {"text": "Line as a string", "at": 25.0},
                                {"text": "Line outside the transcript", "at": None},
                                {"text": "A boolean is no line", "at": None}]
    assert out["questions"] == [] and out["mine"] == [] and out["theirs"] == []


def test_a_line_outside_the_part_has_no_time():
    out = check({"decisions": [{"line": 2, "text": "Before this part"}, {"line": 5, "text": "In it"}]},
                part=range(3, 7))
    assert [d["at"] for d in out["decisions"]] == [None, 30.0]


def test_long_text_is_cut_and_missing_summary_is_empty():
    out = check({"decisions": [{"line": 1, "text": "word " * 200}]})
    assert len(out["decisions"][0]["text"]) == notes.MAX_TEXT and out["decisions"][0]["text"].endswith("…")
    assert out["summary"] == ""


def test_mine_needs_something_i_said():
    out = check({"mine": [
        {"line": 3, "text": "Review the payment fix today", "due": "today"},  # my line
        {"line": 2, "text": "Review the fix (asked, I answered next)", "due": None},  # a request I took on
        {"line": 7, "text": "Check with Apple", "due": 5},  # nothing of mine near it
        {"line": None, "text": "No line", "due": None},
    ]})
    assert out["mine"] == [{"text": "Review the payment fix today", "at": 20.0, "due": "today"},
                           {"text": "Review the fix (asked, I answered next)", "at": 15.0, "due": None}]


def test_no_mine_without_my_microphone():
    theirs_only = [dict(s, speaker="1" if s["speaker"] == "me" else s["speaker"]) for s in MEETING]
    out = check({"mine": [{"line": 3, "text": "Review the payment fix", "due": None}]}, theirs_only)
    assert out["mine"] == []


def test_who_is_a_speaker_or_a_name_from_the_transcript():
    out = check({"theirs": [
        {"line": 5, "who": "speaker 2", "text": "Send the load test results by Wednesday", "due": "Wednesday"},
        {"line": 7, "who": "Anna", "text": "Check with Apple", "due": None},
        {"line": 7, "who": "Boris", "text": "Invented person", "due": None},
        {"line": 6, "who": "Unknown", "text": "Somebody", "due": None},
        {"line": 7, "who": "Speaker 4", "text": "Speaker not in the meeting", "due": None},
        {"line": 3, "who": "Me", "text": "My own promise, misfiled", "due": None},
    ]})
    assert [(t["who"], t["text"]) for t in out["theirs"]] == [
        ("Speaker 2", "Send the load test results by Wednesday"), ("Anna", "Check with Apple"),
        (None, "Invented person"), (None, "Somebody"), (None, "Speaker not in the meeting")]
    assert out["theirs"][0] == {"text": "Send the load test results by Wednesday", "who": "Speaker 2",
                                "at": 30.0, "due": "Wednesday"}


def test_who_is_not_said_twice():
    out = check({"theirs": [
        {"line": 5, "who": "Speaker 2", "text": "Speaker 2 will send the results", "due": None},
        {"line": 7, "who": "Anna", "text": "anna: проверит с Apple", "due": None},
        {"line": 7, "who": "Boris", "text": "Boris will check", "due": None},  # no such person: kept whole
        {"line": 5, "who": "Speaker 2", "text": "Speaker 2", "due": None},
    ]})
    assert [(t["who"], t["text"]) for t in out["theirs"]] == [
        ("Speaker 2", "Will send the results"), ("Anna", "Проверит с Apple"), (None, "Boris will check"),
        ("Speaker 2", "Speaker 2")]


# ---- generating ------------------------------------------------------------------------

def test_notes_have_the_contract_shape(model):
    model(answer(decisions=[{"line": 4, "text": "Release moves to January 22"}],
                 mine=[{"line": 3, "text": "Review the payment fix", "due": "today"}],
                 theirs=[{"line": 5, "who": "Speaker 2", "text": "Send the load test results", "due": "Wednesday"}],
                 questions=[{"line": 6, "text": "Is a new App Store review needed?"}]))
    got = notes.generate(MEETING, "ru")
    assert list(got) == ["version", "lang", "summary", "decisions", "mine", "theirs", "questions", "model", "created"]
    assert got["version"] == 1 and got["lang"] == "ru" and got["model"] == "Gemma 4 E4B"
    assert got["summary"] == "We moved the release."
    assert got["decisions"] == [{"text": "Release moves to January 22", "at": 25.0}]
    assert got["mine"] == [{"text": "Review the payment fix", "at": 20.0, "due": "today"}]
    assert got["theirs"] == [{"text": "Send the load test results", "who": "Speaker 2", "at": 30.0, "due": "Wednesday"}]
    assert got["questions"] == [{"text": "Is a new App Store review needed?", "at": 35.0}]
    datetime.fromisoformat(got["created"])
    json.dumps(got)  # storable as it is


def test_english_without_a_translation_target(model):
    calls = model(answer())
    assert notes.generate(MEETING, None)["lang"] == "en"
    assert "Write every text in English." in calls[0].system


def test_too_little_said_asks_nothing(model):
    calls = model(answer())
    with pytest.raises(ValueError):
        notes.generate(said(("1", "Hello?"), ("me", "Hi.")), "ru")
    assert calls == []


def test_invalid_json_is_asked_again_once(model):
    calls = model('{"summary": "cut off', answer())
    assert notes.generate(MEETING, "ru")["summary"] == "We moved the release."
    assert [c.temperature for c in calls] == [0.2, 0.6] and calls[0].user == calls[1].user


def test_invalid_twice_fails(model):
    calls = model("not json", '{"summary": ')
    with pytest.raises(RuntimeError, match="no valid notes"):
        notes.generate(MEETING, "ru")
    assert len(calls) == 2


def test_long_meetings_go_in_parts_with_one_summary(model, monkeypatch):
    monkeypatch.setattr(notes, "room", lambda system: 450)
    meeting = said(*[("1" if i % 3 else "me", f"Sentence number {i} about the release plan and the budget.")
                     for i in range(60)])

    decided = iter(["Hire two QA engineers", "Move the office to Berlin", "Freeze prices until March",
                    "Switch logging to Loki", "Cancel the Tokyo trip", "Ship the audit fixes first"])

    def per_part(user):
        cited = [int(n) for n in re.findall(r"^\[(\d+)\]", user, re.M)]
        first, last = cited[0], cited[-1]
        return answer(summary=f"Lines {first} to {last}.",
                      decisions=[{"line": first, "text": next(decided)},
                                 {"line": last, "text": "The budget stays as it is"}])  # said in every part

    calls = model(lambda user: "One summary of everything." if user.startswith("Part 1:") else per_part(user))
    got = notes.generate(meeting, "en")
    parts = [c for c in calls if c.schema is not None]
    assert len(parts) >= 3 and all(f"of {len(parts)} of a long meeting" in c.user for c in parts)
    assert "Noted" not in parts[0].user and "- decisions: Hire two QA engineers\n" in parts[1].user
    combine = calls[-1]
    assert combine.schema is None and "Part 1: Lines 1 to" in combine.user and f"Part {len(parts)}:" in combine.user
    assert got["summary"] == "One summary of everything."
    texts = [d["text"] for d in got["decisions"]]
    assert texts.count("The budget stays as it is") == 1  # the same item from every part, once
    assert texts[0] == "Hire two QA engineers" and len(texts) == len(parts) + 1
    times = [d["at"] for d in got["decisions"]]
    assert times == sorted(times)


def test_a_perfect_answer_on_the_fixture_gives_back_its_key(model):
    """The fixture's answer key, cited by line, comes back as items at those lines' times."""
    sentences, key = FIXTURE["sentences"], FIXTURE["key"]
    reply = {cat: [{"line": k["lines"][0], "text": k["text"], "who": None, "due": None} for k in key[cat]]
             for cat in notes.LISTS}
    reply["decisions"] = [{"line": k["line"], "text": k["text"]} for k in reply["decisions"]]
    reply["questions"] = [{"line": k["line"], "text": k["text"]} for k in reply["questions"]]
    for k in reply["mine"]:
        del k["who"]
    model(json.dumps({"summary": "Weekly sync.", **reply}))
    got = notes.generate(sentences, "en")
    for cat in notes.LISTS:
        assert [(i["text"], i["at"]) for i in got[cat]] == sorted(  # in time order
            ((k["text"], sentences[k["lines"][0] - 1]["start_s"]) for k in key[cat]), key=lambda i: i[1])


def test_markdown_lists_what_there_is():
    md = notes.markdown({"summary": "We moved the release.", "decisions": [{"text": "Ship on the 22nd", "at": 812.4}],
                         "mine": [{"text": "Review the fix", "at": 61.0, "due": "today"}],
                         "theirs": [{"text": "Send results", "who": "Speaker 2", "at": None, "due": None}],
                         "questions": [], "model": "claude-opus-5-5 · Anthropic", "created": "2026-12-02T21:00:00"},
                        "Subtle meeting 2026-12-02 20:00:00")
    assert md == ("# Notes: Subtle meeting 2026-12-02 20:00:00\n\nWe moved the release.\n\n"
                  "## Decisions\n\n- [13:32] Ship on the 22nd\n\n"
                  "## My promises\n\n- [01:01] Review the fix (due: today)\n\n"
                  "## Their promises\n\n- Speaker 2: Send results\n\n"
                  "_claude-opus-5-5 · Anthropic, 2026-12-02 21:00:00_\n")


def test_notes_made_before_the_model_name_was_kept_name_it_all_the_same():
    md = notes.markdown({"summary": "", "decisions": [], "mine": [], "theirs": [], "questions": [],
                         "model": llm.MODEL.id, "created": "2026-12-02T21:00:00"}, "Meeting")
    assert md.endswith(f"_{llm.MODEL.name}, 2026-12-02 21:00:00_\n")


def test_a_schema_reaches_the_server_and_nothing_else_changes(monkeypatch):
    sent = []

    def urlopen(req, timeout):
        sent.append(json.loads(req.data))
        return io.BytesIO(json.dumps({"choices": [{"message": {"content": " {} "}}]}).encode())

    monkeypatch.setattr(llm, "_direct", SimpleNamespace(open=urlopen))
    monkeypatch.setattr(llm, "_state", "ready")
    monkeypatch.setattr(llm, "_server", SimpleNamespace(url="http://127.0.0.1:1", key="k"))
    assert llm.complete("Notes.", "Transcript", schema=notes.SCHEMA) == "{}"
    assert llm.complete("", "Translate this") == "{}"
    assert sent[0]["response_format"] == {"type": "json_schema",
                                          "json_schema": {"name": "answer", "schema": notes.SCHEMA}}
    assert list(sent[1]) == ["messages", "max_tokens", "temperature", "stream"]  # translation asks as before


# ---- in the app ------------------------------------------------------------------------

@pytest.fixture
def app(data, monkeypatch):
    """A controller with a finished meeting in the store, the language model faked as up."""
    from subtle.controller import Controller

    choose(data)
    c = Controller()
    events = []
    c.listeners.append(events.append)
    c.models_for_use = lambda: None
    monkeypatch.setattr(llm, "running", lambda: True)
    folder = data / "sessions" / "2026-12-02_20-00-00"
    folder.mkdir(parents=True)
    store.create_session(folder.name, "meeting", "2026-12-02T20:00:00", "Subtle meeting 2026-12-02 20:00:00",
                         str(folder))
    for s in MEETING:
        store.add_sentence(folder.name, s["sid"], s["start_s"], s["end_s"], s["text"], s["lang"], s["speaker"])
    c.session = SimpleNamespace(stop=lambda: store.finish_session(folder.name, 60.0),
                                recorder=SimpleNamespace(id=folder.name, folder=folder))
    return SimpleNamespace(c=c, events=events, id=folder.name, folder=folder)


def wait(c):
    """Until the notes queue is done (the worker may be done already)."""
    if job := c.notes_job:
        job.join(5)
    assert c.notes_job is None


def notes_events(events):
    return [(e["session"], e["state"], e["error"]) for e in events if e["type"] == "notes"]


def test_stop_returns_at_once_and_notes_follow(app, model):
    release = threading.Event()

    def slow(user):
        release.wait(5)
        return answer(decisions=[{"line": 4, "text": "Release moves to January 22"}])

    model(slow)
    app.c.api_stop()
    assert app.c.notes_job.is_alive() and app.c._busy()  # Stop did not wait; the unload timer would
    assert notes_events(app.events) == [(app.id, "working", None)]
    assert app.c.api_notes(app.id) == {"state": "working"}  # no second job
    release.set()
    wait(app.c)
    assert notes_events(app.events) == [(app.id, "working", None), (app.id, "ready", None)]
    ready = app.events[-1]["notes"]
    assert ready["decisions"] == [{"text": "Release moves to January 22", "at": 25.0}]
    assert store.get_session(app.id)["notes"] == ready
    assert (app.folder / "notes.md").read_text(encoding="utf-8").startswith(
        "# Notes: Subtle meeting 2026-12-02 20:00:00\n\nWe moved the release.\n\n## Decisions\n\n- [00:25] Release")
    assert not app.c._busy() and app.c.notes_job is None
    assert app.c.api_notes(app.id) == ready  # stored: no new job


def test_the_language_is_said_again_after_the_transcript(app, model):
    calls = model(answer())
    notes.generate(store.get_session(app.id)["sentences"], "ru")
    assert calls[0].user.endswith("\n\nWrite every text in Russian.")


def test_a_short_recording_gets_notes_only_when_asked(app, model):
    model(answer())
    app.c.session.stop = lambda: store.finish_session(app.id, 27.0)  # started again at once, say
    app.c.api_stop()
    assert app.c.notes_job is None and not notes_events(app.events)
    assert app.c.api_notes(app.id) == {"state": "working"}
    wait(app.c)
    assert notes_events(app.events)[-1] == (app.id, "ready", None)


def test_failure_is_an_event_and_the_next_call_retries(app, model):
    model("garbage", "garbage", answer())
    app.c.api_stop()
    wait(app.c)
    assert notes_events(app.events)[-1] == (app.id, "error", "The language model gave no valid notes")
    assert store.get_session(app.id)["notes"] is None and not (app.folder / "notes.md").exists()
    assert app.c.api_notes(app.id) == {"state": "working"}
    wait(app.c)
    assert notes_events(app.events)[-1] == (app.id, "ready", None)


def test_notes_md_that_cannot_be_written_is_its_own_error(app, model):
    model(answer())
    (app.folder / "notes.md").mkdir()  # writing it fails, as when another program has it open
    app.c.api_stop()
    wait(app.c)
    assert notes_events(app.events) == [(app.id, "working", None), (app.id, "ready", None)]
    assert store.get_session(app.id)["notes"]["summary"] == "We moved the release."
    [error] = [e["message"] for e in app.events if e["type"] == "error"]
    assert error.startswith("notes.md not written: ")


def test_regenerate_replaces_the_notes(app, model):
    model(answer(summary="First."), answer(summary="Second."))
    app.c.api_stop()
    wait(app.c)
    assert app.c.api_notes(app.id)["summary"] == "First."
    assert app.c.api_notes(app.id, regenerate=True) == {"state": "working"}
    wait(app.c)
    assert app.c.api_notes(app.id)["summary"] == "Second."


def test_no_notes_while_recording_for_unknown_or_near_empty_sessions(app, model):
    calls = model(answer())
    with pytest.raises(RuntimeError, match="when the recording ends"):
        app.c.api_notes(app.id)  # still recording
    with pytest.raises(LookupError):
        app.c.api_notes("2020-01-01_00-00-00")
    store.create_session("2026-12-02_21-00-00", "meeting", "2026-12-02T21:00:00", "Subtle meeting", "/nowhere")
    store.add_sentence("2026-12-02_21-00-00", 1, 0.0, 1.0, "Hello?")
    store.finish_session("2026-12-02_21-00-00", 1.0)
    with pytest.raises(RuntimeError, match="Too little"):
        app.c.api_notes("2026-12-02_21-00-00")
    app.c.session = SimpleNamespace(stop=lambda: None, recorder=SimpleNamespace(
        id="2026-12-02_21-00-00", folder=Path("/nowhere")))
    app.c.api_stop()  # a meeting stopped right away: no notes, no error
    assert app.c.notes_job is None and notes_events(app.events) == [] and calls == []


def test_the_language_model_is_started_when_it_was_unloaded(app, model, monkeypatch):
    model(answer())
    up = []
    monkeypatch.setattr(llm, "running", lambda: bool(up))
    monkeypatch.setattr(app.c, "_prepare_translator", lambda: up.append(1))
    app.c.api_stop()
    wait(app.c)
    assert up and notes_events(app.events)[-1] == (app.id, "ready", None)


def test_notes_that_cannot_start_the_model_say_why(app, model, monkeypatch):
    model(answer())
    monkeypatch.setattr(llm, "running", lambda: False)
    monkeypatch.setattr(app.c, "_prepare_translator", lambda: setattr(app.c, "translator", "out of memory"))
    app.c.api_stop()
    wait(app.c)
    assert notes_events(app.events)[-1] == (app.id, "error", "The language model is not available: out of memory")


def test_a_session_deleted_meanwhile_gets_no_folder_back(app, model):
    def delete_then_answer(user):
        import shutil
        shutil.rmtree(app.folder)
        return answer()

    model(delete_then_answer)
    app.c.api_stop()
    wait(app.c)
    assert not app.folder.exists()


def test_a_transcribed_file_gets_notes(app, model, monkeypatch, tmp_path):
    from subtle import files

    def transcribe_file(path, models, language, target, vocabulary, folder, emit, *more):
        folder.mkdir(parents=True)
        store.create_session(folder.name, "file", "2026-12-02T21:00:00", "Subtle file transcription", str(folder))
        for s in MEETING:
            store.add_sentence(folder.name, s["sid"], s["start_s"], s["end_s"], s["text"], s["lang"], s["speaker"])
        store.finish_session(folder.name, 60.0)

    model(answer(summary="A file."))
    monkeypatch.setattr(files, "transcribe_file", transcribe_file)
    (tmp_path / "call.mp3").write_bytes(b"")
    app.c.api_transcribe_file(str(tmp_path / "call.mp3"))
    app.c.file_job.join(5)
    wait(app.c)
    [session] = [s["id"] for s in store.list_sessions() if s["kind"] == "file"]
    assert notes_events(app.events) == [(session, "working", None), (session, "ready", None)]
    assert store.get_session(session)["notes"]["summary"] == "A file."
    assert (app.c.sessions_dir() / session / "notes.md").exists()


def test_quitting_drops_the_queue_and_starts_no_model(app, model, monkeypatch):
    gone, asked, started = threading.Event(), threading.Event(), []

    def first(user):
        asked.set()
        gone.wait(5)
        raise llm.Unavailable("The language model stopped")

    calls = model(first)
    app.c.api_stop()  # notes on this meeting start, and wait in the model
    store.create_session("2026-12-02_21-00-00", "meeting", "2026-12-02T21:00:00", "Subtle meeting", "/nowhere")
    for s in MEETING:
        store.add_sentence("2026-12-02_21-00-00", s["sid"], s["start_s"], s["end_s"], s["text"])
    store.finish_session("2026-12-02_21-00-00", 60.0)
    assert app.c.api_notes("2026-12-02_21-00-00") == {"state": "working"}  # queued behind it
    assert asked.wait(5)  # the worker is in the model: a worker yet to start would find the app quitting
    monkeypatch.setattr(llm, "stop", gone.set)
    monkeypatch.setattr(app.c, "_prepare_translator", lambda: started.append(1))
    app.c.shutdown()
    wait(app.c)
    assert notes_events(app.events) == [(app.id, "working", None), ("2026-12-02_21-00-00", "working", None),
                                        (app.id, "error", "The language model stopped")]
    assert len(calls) == 1 and started == [] and app.c.notes_queue == []


def test_quitting_writes_no_notes(app, model, monkeypatch):
    calls = model(answer())
    monkeypatch.setattr(llm, "stop", lambda: None)
    app.c.shutdown()
    assert app.c.notes_job is None and calls == []
