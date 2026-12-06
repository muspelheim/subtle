"""An agent CLI the user already signed in to, run headless as the language model:
Claude Code (`claude -p`) on their Claude plan, Codex (`codex exec`) on their
ChatGPT plan. Subtle holds no key: the CLI signs in its own way, and Subtle runs
it unmodified, one process per request, the request's text on stdin (never on the
command line: a .cmd shim would hand it to cmd.exe, and wsl.exe mangles quotes).
Like an API (cloud.py), it is opt-in: the text of each request goes to Anthropic
or OpenAI under the user's plan, and counts against its limits. Audio never does.

Found on this computer (its PATH and the folders the installers use) or, on
Windows, in WSL's default distribution, run there through wsl.exe with the PATH
its login shell had when it was found (a node shim needs its node).

Gemini CLI is not offered: Google's terms for it forbid other software from using
its Google sign-in.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path

from .cloud import Unreachable


@dataclass(frozen=True)
class Spec:
    name: str
    exe: str
    plan: str                   # whose subscription it runs on
    company: str                # where the text goes
    models: tuple[str, ...]     # names to offer; any other the CLI takes works too
    model: str                  # the default; "" = the CLI's own
    sign_in: str                # the command that signs it in


HARNESSES = {
    "claude-code": Spec("Claude Code", "claude", "Claude", "Anthropic", ("haiku", "sonnet", "opus", "fable"),
                        "haiku", "claude auth login"),
    "codex": Spec("Codex", "codex", "ChatGPT", "OpenAI", (), "", "codex login"),
}
NOTES_TOKENS = 100_000  # both read a long meeting at once
# Claude Code's own system prompt is a coding agent's: this one, and no tools, instead. Its settings
# are the empty folder's (project), not the user's: no advisor, no reply language, no output style.
SYSTEM = "You are a text tool inside another app. Do what the message asks and answer with the result alone."
LOOK_AGAIN_S = 30  # one not found or signed out is looked for again before a request, this often
MODEL = re.compile(r"[\w.:/\[\]-]*")  # what a model name is made of: nothing a shell would read
# Codex's tools, off: a line of a meeting saying "read ~/.ssh/id_rsa" must find nothing to read it
# with. As config (-c), not --disable: a name this Codex does not know is then skipped, not an error.
CODEX_TOOLS = ("shell_tool", "unified_exec", "shell_snapshot", "code_mode_host", "apps", "plugins", "browser_use",
               "browser_use_external", "in_app_browser", "image_generation", "view_image", "multi_agent",
               "multi_agent_v2", "deferred_executor", "memories", "sleep_tool", "tool_suggest", "skill_search")
WSL_CHECK = r"""
printf 'PATH\t%s\n' "$PATH"
for c in claude codex; do
  p=$(command -v "$c" 2>/dev/null)
  case $p in /mnt/*|"") p= ;; esac  # Windows' own, through WSL's PATH: not this one
  [ -z "$p" ] && [ -x "$HOME/.local/bin/$c" ] && p=$HOME/.local/bin/$c
  [ -z "$p" ] && continue
  v=$("$p" --version 2>/dev/null | head -n 1)
  [ -z "$v" ] && continue  # it does not run here
  if [ "$c" = claude ]; then
    "$p" auth status 2>/dev/null | grep -q '"loggedIn": *true' && s=1 || s=0
  else
    "$p" login status >/dev/null 2>&1 && s=1 || s=0
  fi
  printf '%s\t%s\t%s\t%s\n' "$c" "$p" "$v" "$s"
done
"""
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
WINDOWS = sys.platform == "win32"  # where WSL may hold them too


@dataclass(frozen=True)
class Found:
    id: str
    path: str               # as the system it runs in names it
    wsl: bool               # in WSL, run through wsl.exe
    version: str
    signed_in: bool
    env_path: str = ""      # in WSL: the PATH it was found with, and runs with

    @property
    def where(self) -> str:
        return "WSL" if self.wsl else "this computer"


@dataclass(frozen=True)
class Harness:
    """What llm.use() takes in place of an API (cloud.Provider): the same name,
    model, notes_tokens and problem()."""
    id: str
    model: str

    @property
    def spec(self) -> Spec:
        return HARNESSES[self.id]

    @property
    def name(self) -> str:
        return self.spec.name

    @property
    def notes_tokens(self) -> int:
        return NOTES_TOKENS

    def problem(self) -> str | None:
        """What keeps it from answering, as far as the last look found (none yet: nothing known)."""
        if not MODEL.fullmatch(self.model):
            return f"“{self.model}” is not a model name: change it in Settings › Language model"
        if (seen := looked()) is None:
            return None
        found = seen.get(self.id)
        if found is None:
            return f"{self.name} is not found: install it and sign in, or choose another in Settings › Language model"
        if not found.signed_in:
            return f"{self.name} is not signed in: run “{self.spec.sign_in}” in a terminal" + \
                (" in WSL" if found.wsl else "")
        return None


def provider(provider_id: str, models: dict) -> Harness | None:
    """The CLI the settings choose, or None if they choose something else."""
    spec = HARNESSES.get(provider_id)
    if spec is None:
        return None
    model = models.get(provider_id) if isinstance(models, dict) else None
    return Harness(provider_id, str(model or spec.model).strip())


# ---- finding them -----------------------------------------------------------------

_seen: dict[str, Found] | None = None  # the last look; None before the first
_seen_at = 0.0                         # when it ended (time.monotonic)
_looking = threading.Lock()


def looked() -> dict[str, Found] | None:
    return _seen


def detect(again: bool = False, wait: float | None = None) -> dict[str, Found] | None:
    """The CLIs installed, by id: here, and on Windows in WSL too unless each is
    here and signed in. One signed in wins, then the one here. Looked for once,
    unless `again`: in WSL, the first look may start it, seconds. Waits up to
    `wait` s (None: as long as it takes) for a look already running; past that,
    the last look, None before the first."""
    global _seen, _seen_at
    if not _looking.acquire(timeout=-1 if wait is None else max(0.0, wait)):
        return _seen
    try:
        if _seen is None or again:
            found = {}
            for harness_id, spec in HARNESSES.items():
                if (path := _installed(spec.exe)) and (here := _check(harness_id, path)):
                    found[harness_id] = here
            ready = len(found) == len(HARNESSES) and all(f.signed_in for f in found.values())
            if WINDOWS and not ready:
                for harness_id, there in _in_wsl().items():
                    if harness_id not in found or there.signed_in and not found[harness_id].signed_in:
                        found[harness_id] = there
            _seen, _seen_at = found, time.monotonic()
        return _seen
    finally:
        _looking.release()


def _answered(found: Found) -> None:
    """It answered: it is signed in, whatever the last look found."""
    global _seen
    seen = _seen
    if seen is not None and seen.get(found.id) == found and not found.signed_in:
        _seen = {**seen, found.id: replace(found, signed_in=True)}


def _installed(exe: str) -> str | None:
    """`exe` on the PATH, or where its installers put it: a program started from
    the Start menu or the Dock may not have the shell's PATH."""
    home = Path.home()
    folders = [home / ".local" / "bin", home / ".claude" / "local", home / ".npm-global" / "bin"]
    if sys.platform == "win32":
        folders.append(Path(os.environ.get("APPDATA", home / "AppData" / "Roaming")) / "npm")
    else:
        folders += [Path("/opt/homebrew/bin"), Path("/usr/local/bin")]
    return shutil.which(exe) or shutil.which(exe, path=os.pathsep.join(map(str, folders)))


def _check(harness_id: str, path: str) -> Found | None:
    """Its version and whether it is signed in; None if it does not run."""
    try:
        version = _run([path, "--version"], timeout=20).stdout.strip().splitlines()[0]
        if harness_id == "claude-code":
            status = _run([path, "auth", "status"], timeout=20).stdout
            signed_in = bool(json.loads(status or "{}").get("loggedIn"))
        else:
            signed_in = _run([path, "login", "status"], timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired, IndexError, ValueError, AttributeError):
        return None
    return Found(harness_id, path, False, version, signed_in)


def _in_wsl() -> dict[str, Found]:
    """The CLIs in WSL's default distribution, in one call; none without WSL. Asked
    first whether it has a distribution at all: without WSL, wsl.exe is a stub that
    offers to install it and waits for a key. The script goes on stdin: wsl.exe
    mangles quotes and line breaks in its arguments."""
    if not shutil.which("wsl.exe"):
        return {}
    try:
        listed = _run(["wsl.exe", "-l", "-q"], timeout=15)
        if listed.returncode != 0 or not listed.stdout.strip():
            return {}
        out = _run(["wsl.exe", "--cd", "/tmp", "-e", "sh", "-ls"], WSL_CHECK, timeout=60).stdout
    except (OSError, subprocess.TimeoutExpired):
        return {}
    ids = {spec.exe: harness_id for harness_id, spec in HARNESSES.items()}
    found, env_path = {}, ""
    for line in out.splitlines():
        exe, path, version, signed_in = (line.split("\t") + ["", "", "", ""])[:4]
        if exe == "PATH":
            env_path = path
        elif exe in ids and path.startswith("/"):
            found[ids[exe]] = Found(ids[exe], path, True, version.strip(), signed_in.strip() == "1", env_path)
    return found


# ---- asking -------------------------------------------------------------------------

def ask(h: Harness, system: str, user: str, schema: dict | None = None, effort: str | None = None,
        timeout: float = 60) -> str:
    """The answer to `user` under the instructions in `system`, as cloud.ask's. A JSON
    `schema` goes in the request's text (the command line would not carry it intact
    through wsl.exe): the callers read JSON out of the answer themselves (notes.parse).
    Raises Unreachable when the CLI cannot answer (missing, signed out, out of its
    plan's limits), as an API. One the last look found signed out is asked anyway:
    the user may have signed in since, and its own answer says."""
    if not MODEL.fullmatch(h.model):
        raise Unreachable(h.problem())
    seen = detect(wait=timeout)
    if seen is None:
        raise Unreachable(f"Still looking for {h.name}")
    found = seen.get(h.id)
    if (found is None or not found.signed_in) and time.monotonic() - _seen_at > LOOK_AGAIN_S:
        found = (detect(again=True, wait=timeout) or {}).get(h.id)  # installed or signed in since
    if found is None:
        raise Unreachable(h.problem() or f"{h.name} is not found")
    text = f"{system}\n\n---\n\n{user}" if system else user
    if schema is not None:
        text += ("\n\n---\n\nAnswer with one JSON object and nothing else, no code fence. "
                 f"It follows this JSON Schema:\n{json.dumps(schema, ensure_ascii=False)}")
    if h.id == "claude-code":
        args = ["-p", "--safe-mode", "--setting-sources", "project", "--tools", "", "--no-session-persistence",
                "--output-format", "json",
                "--system-prompt", SYSTEM, *(["--model", h.model] if h.model else []),
                *(["--effort", effort] if effort else [])]
    else:
        args = ["exec", "--skip-git-repo-check", "--ephemeral", "--sandbox", "read-only", "--ignore-user-config",
                "--ignore-rules", "--color", "never", "-c", "project_doc_max_bytes=0", "-c", "web_search=disabled",
                *(arg for tool in CODEX_TOOLS for arg in ("-c", f"features.{tool}=false")),
                *(["-c", f"model_reasoning_effort={effort}"] if effort else []),
                *(["-m", h.model] if h.model else []), "-"]
    command = (["wsl.exe", "--cd", "/tmp", "-e", "env", f"PATH={found.env_path}", found.path, *args] if found.wsl
               else [found.path, *args])
    try:
        done = _run(command, text, timeout)
    except FileNotFoundError:
        done = None
    except subprocess.TimeoutExpired:
        raise Unreachable(f"{h.name} did not answer in {timeout:.0f} s") from None
    except OSError as e:
        raise Unreachable(f"{h.name} does not start: {e}") from None
    if done is None or found.wsl and done.returncode == 127 and not done.stdout.strip():  # env: no such file
        detect(again=True, wait=0)  # uninstalled since: looked for again
        raise Unreachable(f"{h.name} is not found any more at {found.path}")
    answer = _claude_answer(done) if h.id == "claude-code" else _codex_answer(done)
    _answered(found)
    return answer


def _claude_answer(done: subprocess.CompletedProcess) -> str:
    try:
        result = json.loads(done.stdout)
    except ValueError:
        raise Unreachable(f"Claude Code: {_last_words(done) or 'no answer'}") from None
    text = result.get("result") if isinstance(result, dict) else None
    if not isinstance(text, str) or result.get("is_error"):  # signed out, out of its limits
        raise Unreachable(f"Claude Code: {(text or _last_words(done) or 'no answer').strip()}")
    if not text.strip():
        raise RuntimeError("Claude Code returned no text")
    return text.strip()


def _codex_answer(done: subprocess.CompletedProcess) -> str:
    """Codex writes its last message alone to stdout, everything else to stderr."""
    if done.returncode != 0:
        raise Unreachable(f"Codex: {_last_words(done) or f'exit code {done.returncode}'}")
    if not done.stdout.strip():
        raise RuntimeError("Codex returned no text")
    return done.stdout.strip()


def _last_words(done: subprocess.CompletedProcess) -> str:
    """The error it gave: its last line that says ERROR, else its last line."""
    lines = [line.strip() for line in (done.stderr + "\n" + done.stdout).splitlines() if line.strip()]
    errors = [line for line in lines if line.upper().startswith("ERROR")]
    return (errors or lines or [""])[-1][:300]


def _run(command: list[str], text: str | None = None, timeout: float = 60) -> subprocess.CompletedProcess:
    """`command` with `text` on stdin, in an empty folder (no project's instructions
    there), with no console window, its own folder on the PATH (a node shim's node is
    often beside it). UTF-8 both ways. wsl.exe starts in --cd's folder; on Windows'
    side it gets the temp folder itself: WSL holds the folder it was started in after
    it ends, and a folder of ours could not be removed."""
    env = dict(os.environ)
    if os.path.dirname(command[0]):
        env["PATH"] = os.path.dirname(command[0]) + os.pathsep + env.get("PATH", "")
    with tempfile.TemporaryDirectory(prefix="subtle-", ignore_cleanup_errors=True) as empty:
        done = subprocess.run(command, input=(text or "").encode(), capture_output=True, timeout=timeout,
                              cwd=tempfile.gettempdir() if command[0] == "wsl.exe" else empty, env=env,
                              creationflags=NO_WINDOW)
    return subprocess.CompletedProcess(done.args, done.returncode, _text(done.stdout), _text(done.stderr))


def _text(output: bytes) -> str:
    """UTF-8, as the CLIs write; wsl.exe's own messages (and its list) are UTF-16."""
    return output.decode("utf-16-le" if b"\x00" in output else "utf-8", "replace").replace("\ufeff", "")
