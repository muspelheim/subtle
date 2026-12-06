"""Agent CLIs as the language model (harness.py): found, run headless with the text on
stdin, their answers and failures read; against stand-ins that answer as Claude Code
and Codex do."""

import json
import subprocess
import sys

import pytest

from subtle import cloud, harness, llm, models
from subtle.controller import Controller

from fakes import choose

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the stand-ins are shell scripts")

CLAUDE = r"""#!/bin/sh
case "$1" in
  --version) echo "9.9.9 (Claude Code)"; exit 0 ;;
  auth) echo "{\"loggedIn\": ${SIGNED_IN:-true}, \"email\": \"someone@example.com\"}"; exit 0 ;;
esac
printf '%s\n' "$@" > "$LOG/args"
pwd > "$LOG/cwd"; ls -A > "$LOG/files"
cat > "$LOG/stdin"
if [ -n "$FAIL" ]; then
  printf '{"type":"result","is_error":true,"result":"%s"}\n' "$FAIL"; exit 1
fi
printf '%s\n' '{"type":"result","is_error":false,"result":"  Guten Morgen  \n"}'
"""
CODEX = r"""#!/bin/sh
case "$1" in
  --version) echo "codex-cli 9.9"; exit 0 ;;
  login) [ "${SIGNED_IN:-true}" = true ]; exit $? ;;
esac
printf '%s\n' "$@" > "$LOG/args"
cat > "$LOG/stdin"
echo "OpenAI Codex v9.9 -------- model: x" >&2
if [ -n "$FAIL" ]; then echo "ERROR: $FAIL" >&2; exit 1; fi
cat "$LOG/stdin"
"""


@pytest.fixture(autouse=True)
def cli(tmp_path, monkeypatch):
    """Both stand-ins on the PATH (and nothing else from this machine), nothing looked for yet."""
    bin_, log = tmp_path / "bin", tmp_path / "log"
    bin_.mkdir()
    log.mkdir()
    for name, script in (("claude", CLAUDE), ("codex", CODEX)):
        (bin_ / name).write_text(script)
        (bin_ / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_}:/usr/bin:/bin")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("LOG", str(log))
    monkeypatch.setattr(harness, "_seen", None)
    monkeypatch.setattr(models, "data_dir", lambda: tmp_path / "data")
    return log


def args(log) -> list[str]:
    return (log / "args").read_text().splitlines()


def test_both_are_found_with_their_version_and_sign_in(cli):
    found = harness.detect()
    assert {k: (f.version, f.signed_in, f.wsl, f.path.endswith(k.split("-")[0])) for k, f in found.items()} == {
        "claude-code": ("9.9.9 (Claude Code)", True, False, True), "codex": ("codex-cli 9.9", True, False, True)}
    assert found["codex"].where == "this computer"


def test_one_signed_out_says_how_to_sign_in(cli, monkeypatch):
    monkeypatch.setenv("SIGNED_IN", "false")
    harness.detect()
    assert harness.Harness("claude-code", "haiku").problem() == \
        "Claude Code is not signed in: run “claude auth login” in a terminal"
    assert "codex login" in harness.Harness("codex", "").problem()


def test_found_once_then_again_when_asked(cli, monkeypatch, tmp_path):
    harness.detect()
    (tmp_path / "bin" / "codex").unlink()
    assert "codex" in harness.detect()  # the first look stands
    assert "codex" not in harness.detect(again=True)
    assert harness.Harness("codex", "").problem().startswith("Codex is not found: install it and sign in")


def test_nothing_is_said_against_one_before_looking(cli):
    assert harness.Harness("codex", "").problem() is None


def test_a_model_name_is_a_name(cli):
    assert "is not a model name" in harness.Harness("claude-code", "haiku & calc").problem()
    assert harness.Harness("claude-code", "claude-opus-5-5[1m]").problem() is None


def test_claude_code_runs_headless_with_the_text_on_stdin(cli):
    answer = harness.ask(harness.Harness("claude-code", "haiku"), "Translate into German.", "Good morning «всем»",
                         effort="low", timeout=20)
    assert answer == "Guten Morgen"
    a = args(cli)
    assert a[:3] == ["-p", "--safe-mode", "--tools"] and a[3] == ""  # no tools, no CLAUDE.md, hooks or MCP
    for flag in ("--no-session-persistence", "--system-prompt"):
        assert flag in a
    assert a[a.index("--output-format") + 1] == "json" and a[a.index("--model") + 1] == "haiku"
    assert a[a.index("--effort") + 1] == "low"
    assert (cli / "stdin").read_text() == "Translate into German.\n\n---\n\nGood morning «всем»"
    assert "subtle-" in (cli / "cwd").read_text() and (cli / "files").read_text() == ""  # an empty folder


def test_a_schema_goes_in_the_text(cli):
    schema = {"type": "object", "properties": {"summary": {"type": "string"}}}
    harness.ask(harness.Harness("claude-code", ""), "Notes.", "transcript", schema=schema, timeout=20)
    text = (cli / "stdin").read_text()
    assert text.startswith("Notes.\n\n---\n\ntranscript\n\n---\n\nAnswer with one JSON object")
    assert text.endswith(json.dumps(schema))
    assert "--model" not in args(cli) and "--effort" not in args(cli)  # the CLI's defaults


def test_claude_code_signed_out_or_out_of_its_limits_cannot_answer(cli, monkeypatch):
    monkeypatch.setenv("FAIL", "Not logged in · Please run /login")
    with pytest.raises(cloud.Unreachable, match="^Claude Code: Not logged in · Please run /login$"):
        harness.ask(harness.Harness("claude-code", "haiku"), "", "Hi", timeout=20)


def test_codex_runs_exec_with_its_answer_on_stdout(cli):
    answer = harness.ask(harness.Harness("codex", "gpt-6.2-sol"), "Translate.", "Hallo", effort="medium", timeout=20)
    assert answer == "Translate.\n\n---\n\nHallo"  # the stand-in echoes what it was given
    a = args(cli)
    assert a[0] == "exec" and a[-1] == "-"
    for flag in ("--skip-git-repo-check", "--ephemeral", "--ignore-user-config", "--ignore-rules", "project_doc_max_bytes=0",
                 "model_reasoning_effort=medium"):
        assert flag in a
    assert a[a.index("--sandbox") + 1] == "read-only" and a[a.index("-m") + 1] == "gpt-6.2-sol"


def test_codex_failing_gives_its_error(cli, monkeypatch):
    monkeypatch.setenv("FAIL", "You've hit your usage limit.")
    with pytest.raises(cloud.Unreachable, match="^Codex: ERROR: You've hit your usage limit.$"):
        harness.ask(harness.Harness("codex", ""), "", "Hi", timeout=20)


def test_one_that_does_not_answer_in_time(cli, tmp_path):
    (tmp_path / "bin" / "codex").write_text('#!/bin/sh\ncase "$1" in --version) echo 1;; login) ;; *) sleep 5;; esac\n')
    with pytest.raises(cloud.Unreachable, match="did not answer in 1 s"):
        harness.ask(harness.Harness("codex", ""), "", "Hi", timeout=1)


def test_one_uninstalled_since_it_was_found(cli, tmp_path):
    harness.detect()
    (tmp_path / "bin" / "claude").unlink()
    with pytest.raises(cloud.Unreachable, match="not found any more"):
        harness.ask(harness.Harness("claude-code", "haiku"), "", "Hi", timeout=20)
    assert "claude-code" not in harness.looked()  # the next request looks again


def test_in_wsl_it_runs_through_wsl_exe(cli, monkeypatch):
    monkeypatch.setattr(harness, "_seen", {"claude-code": harness.Found("claude-code", "/home/u/.local/bin/claude",
                                                                         True, "9.9.9", True)})
    ran = []

    def run(command, text=None, timeout=60):
        ran.append(command)
        return subprocess.CompletedProcess(command, 0, json.dumps({"result": "ok", "is_error": False}), "")

    monkeypatch.setattr(harness, "_run", run)
    assert harness.ask(harness.Harness("claude-code", "haiku"), "", "Hi", timeout=20) == "ok"
    assert ran[0][:5] == ["wsl.exe", "--cd", "/tmp", "-e", "/home/u/.local/bin/claude"] and ran[0][5] == "-p"


def test_wsl_is_asked_once_for_both(monkeypatch):
    out = ("claude\t/home/u/.local/bin/claude\t2.1.337 (Claude Code)\t1\n"
           "codex\t/home/u/.local/bin/codex\tcodex-cli 0.172.0\t0\n"
           "codex\tnot a path\t\t\n")
    asked = []
    monkeypatch.setattr(harness.shutil, "which", lambda exe, path=None: "C:\\Windows\\system32\\wsl.exe")
    monkeypatch.setattr(harness, "_run", lambda command, text=None, timeout=60:
                        asked.append(command) or subprocess.CompletedProcess(command, 0, out, ""))
    found = harness._in_wsl()
    assert len(asked) == 1 and asked[0] == ["wsl.exe", "--cd", "/tmp", "-e", "sh", "-ls"]  # the script on stdin
    assert found["claude-code"] == harness.Found("claude-code", "/home/u/.local/bin/claude", True,
                                                 "2.1.337 (Claude Code)", True)
    assert found["codex"].signed_in is False and found["codex"].where == "WSL"


def test_on_windows_one_signed_in_in_wsl_wins_over_one_signed_out_here(cli, monkeypatch):
    monkeypatch.setenv("SIGNED_IN", "false")  # both here are signed out
    monkeypatch.setattr(harness, "WINDOWS", True)
    monkeypatch.setattr(harness, "_in_wsl", lambda: {
        "claude-code": harness.Found("claude-code", "/home/u/.local/bin/claude", True, "2.1.337", True),
        "codex": harness.Found("codex", "/home/u/.local/bin/codex", True, "0.172.0", False)})
    found = harness.detect()
    assert found["claude-code"].wsl and found["claude-code"].signed_in
    assert not found["codex"].wsl  # signed out in both: the one here


def test_on_windows_wsl_is_not_started_when_both_are_here_and_signed_in(cli, monkeypatch):
    monkeypatch.setattr(harness, "WINDOWS", True)
    monkeypatch.setattr(harness, "_in_wsl", lambda: pytest.fail("WSL was asked"))
    assert {f.wsl for f in harness.detect().values()} == {False}


def test_the_language_model_asks_the_chosen_cli(cli):
    llm.use(harness.Harness("claude-code", "haiku"))
    assert llm.complete("Translate into German.", "Good morning") == "Guten Morgen"
    assert llm.name() == "haiku · Claude Code" and llm.failure() is None
    llm.use(harness.Harness("claude-code", "haiku & calc"))
    with pytest.raises(llm.Unavailable, match="not a model name"):
        llm.complete("", "Hi")
    assert "not a model name" in llm.failure()


def test_chosen_in_settings_found_and_tested(cli, tmp_path):
    choose(tmp_path / "data", llm_provider="claude-code", llm_models={"claude-code": "sonnet"})
    c = Controller()
    assert llm.remote() == harness.Harness("claude-code", "sonnet") and c.status()["translator"] == "ready"
    names = {h["id"]: h["name"] for h in c.api_state()["harnesses"]}
    assert names == {"claude-code": "Claude Code", "codex": "Codex"}
    found = c.api_harnesses()
    assert found["claude-code"]["version"] == "9.9.9 (Claude Code)" and found["claude-code"]["where"] == "this computer"
    tested = c.api_llm_test()
    assert tested["error"] is None and tested["reply"] == "Guten Morgen"
    assert tested["models"] == ["haiku", "sonnet", "opus", "fable"]
    assert "sonnet" in args(cli)


def test_chosen_but_not_installed_says_so(cli, tmp_path):
    (tmp_path / "bin" / "codex").unlink()
    choose(tmp_path / "data", llm_provider="codex")
    c = Controller()
    tested = c.api_llm_test()
    assert tested["error"].startswith("Codex is not found") and tested["reply"] is None
    assert c.status()["translator"].startswith("Codex is not found")
