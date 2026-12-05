"""Bring your own key: translation, polishing and notes by a language model behind
an API the user holds a key for, in place of the local one (llm.py).

Two protocols cover the providers: Anthropic's Messages API, and the OpenAI chat
completions API that OpenAI, Google Gemini, OpenRouter and local servers (Ollama,
LM Studio) speak. It is opt-in: the text of each request (a sentence, a dictation,
a transcript for notes) goes to the provider the user picked. Audio never does.

Keys live in api_keys.json in the data folder, apart from settings.json: the
settings go to the window and out in every settings event, a key never does.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from . import models as catalog


@dataclass(frozen=True)
class Preset:
    name: str
    url: str                    # base URL, without a trailing slash; "" = the user gives it
    model: str                  # the default model; "" = the user picks one
    notes_tokens: int | None    # tokens a request for notes may take; None = as much as the local model's


PROVIDERS = {
    "anthropic": Preset("Anthropic", "https://api.anthropic.com/v1", "claude-opus-5-5", 100_000),
    "openai": Preset("OpenAI", "https://api.openai.com/v1", "gpt-6.1-terra", 100_000),
    "gemini": Preset("Google Gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "gemini-3.8-flash",
                     100_000),
    # OpenRouter and other servers may route to a small model: its context is not assumed.
    "openrouter": Preset("OpenRouter", "https://openrouter.ai/api/v1", "", None),
    "custom": Preset("OpenAI-compatible API", "", "", None),
}
ANTHROPIC_VERSION = "2026-10-21"
# A request Claude's safety classifiers decline runs again on the model Anthropic picks for that.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
# Anthropic needs a cap. It covers thinking too, which Claude's newer models always do,
# so a cap sized to the answer (as the local model gets) could leave no room for the answer.
# Notes on a long meeting think and answer at length; a line or a dictation uses little of it.
MAX_TOKENS = 32_000
# What Anthropic's structured outputs reject, and OpenAI-compatible servers may.
# The notes check what comes back themselves (notes.check).
UNPORTABLE = {"maxItems", "minItems", "minimum", "maximum", "minLength", "maxLength"}
RETRY = {429, 500, 502, 503, 504, 529}  # busy or overloaded: worth one more try
# A server on this machine (Ollama, LM Studio) is never asked through a proxy: Windows'
# "<local>" exception skips names without a dot only, so 127.0.0.1 would go to one (llm.py).
LOOPBACK = {"localhost", "127.0.0.1", "::1"}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """An API answers where it is asked. urllib would follow a redirect with the key's
    header to wherever it points, another host included: it fails instead (HTTPError)."""

    def redirect_request(self, *args):
        return None


_direct = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)
_proxied = urllib.request.build_opener(_NoRedirect)  # the system's proxy, as urlopen's opener


class Unreachable(Exception):
    """The API cannot answer: no key, a key it refuses, no connection, out of quota.
    Whatever is asked next fails the same way."""


@dataclass(frozen=True)
class Provider:
    id: str      # a PROVIDERS key
    url: str
    model: str
    key: str     # "" for a server that needs none

    @property
    def name(self) -> str:
        return PROVIDERS[self.id].name

    @property
    def notes_tokens(self) -> int | None:
        return PROVIDERS[self.id].notes_tokens

    def problem(self) -> str | None:
        """What keeps it from answering at all, before anything is sent."""
        if urllib.parse.urlsplit(self.url).scheme not in ("http", "https"):
            return "Enter the API's address, http:// or https://…, in Settings › Language model"
        if not self.key and self.id != "custom":
            return f"Add your {self.name} API key in Settings › Language model"
        if not self.model:
            return "Choose a model in Settings › Language model"
        return None


def provider(provider_id: str, models: dict, url: str) -> Provider | None:
    """The API the settings choose (its key from api_keys.json), or None for the local model."""
    preset = PROVIDERS.get(provider_id)
    if preset is None:
        return None
    model = models.get(provider_id) if isinstance(models, dict) else None
    return Provider(provider_id, (preset.url or str(url or "").strip()).rstrip("/"),
                    str(model or preset.model).strip(), keys().get(provider_id, ""))


# ---- keys -------------------------------------------------------------------------

def _keys_file():
    return catalog.data_dir() / "api_keys.json"


def keys() -> dict[str, str]:
    try:
        saved = json.loads(_keys_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(saved, dict):  # edited by hand, say: no keys rather than no start
        return {}
    return {k: v for k, v in saved.items() if k in PROVIDERS and isinstance(v, str) and v}


def set_key(provider_id: str, key: str | None) -> None:
    """Keep `key` for the provider; empty or None forgets it."""
    if provider_id not in PROVIDERS:
        raise ValueError(f"No such provider: {provider_id}")
    saved = keys()
    if key and key.strip():
        saved[provider_id] = key.strip()
    else:
        saved.pop(provider_id, None)
    file = _keys_file()
    file.parent.mkdir(parents=True, exist_ok=True)
    part = file.with_suffix(".part")  # write then swap, as settings.json
    part.unlink(missing_ok=True)
    # Readable by the user alone from the start (POSIX; on Windows the data folder is the user's own).
    with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        json.dump(saved, f, indent=2)
    part.replace(file)


def hints() -> dict[str, str]:
    """What the window may show of each key: its last four characters, or nothing of a
    short one (a token for a server of one's own), where four would be most of it."""
    return {k: "…" + v[-4:] if len(v) >= 16 else "" for k, v in keys().items()}


# ---- requests ---------------------------------------------------------------------

# Features a model or server may turn down (an older Claude has no effort, a server no
# JSON schema), with the words its error message would name each by. A 400 naming one
# leaves it out of that request, asked again, and of the model's later requests.
FEATURES = {"effort": ("effort", "reasoning"),
            "schema": ("response_format", "output_config.format", "schema", "structured output"),
            "fallback": ("fallback",)}
_unsupported: dict[tuple[str, str, str], set[str]] = {}  # by provider, address and model


def ask(p: Provider, system: str, user: str, schema: dict | None = None, effort: str | None = None,
        timeout: float = 60) -> str:
    """The model's answer to `user` under the instructions in `system` (may be empty).
    With a JSON `schema` the answer is JSON shaped by it, where the model supports
    that. `effort` ("low"): how hard a reasoning model thinks; None = its default.
    Raises Unreachable when the API cannot answer, RuntimeError for this request."""
    if why := p.problem():
        raise Unreachable(why)
    off = _unsupported.setdefault((p.id, p.url, p.model), set())
    while True:
        wanted = {"effort": effort is not None, "schema": schema is not None, "fallback": p.id == "anthropic"}
        on = {k for k, yes in wanted.items() if yes and k not in off}
        build = _anthropic if p.id == "anthropic" else _openai
        url, headers, body = build(p, system, user, schema if "schema" in on else None,
                                   effort if "effort" in on else None, "fallback" in on)
        try:
            answer = _post(p, url, headers, body, timeout)
        except _Rejected as e:
            named = {k for k in on if any(word in e.message.lower() for word in FEATURES[k])}
            if not named:
                raise RuntimeError(f"{p.name}: {e.message}") from None
            print(f"{p.name} {p.model}: asked without {', '.join(sorted(named))} from now on: {e.message}",
                  file=sys.stderr, flush=True)  # subtle.log: why notes came back without a schema, say
            off |= named
            continue
        return (_anthropic_text if p.id == "anthropic" else _openai_text)(p, answer)


def models(p: Provider, timeout: float = 15) -> list[str]:
    """The models the key can use, as the API lists them."""
    if not p.url:
        raise Unreachable(p.problem())
    _, headers, _ = (_anthropic if p.id == "anthropic" else _openai)(p, "", "", None, None, False)
    answer = _get(p, f"{p.url}/models" + ("?limit=1000" if p.id == "anthropic" else ""), headers, timeout)
    found = [m.get("id") for m in answer.get("data", []) if isinstance(m, dict)]
    return sorted({m.removeprefix("models/") for m in found if isinstance(m, str) and m})


def portable(schema):
    """`schema` as every API takes it: without UNPORTABLE constraints, and a list
    of types ({"type": ["string", "null"]}, which llama.cpp reads) as anyOf."""
    if isinstance(schema, dict):
        out = {k: portable(v) for k, v in schema.items() if k not in UNPORTABLE}
        if isinstance(out.get("type"), list):
            out["anyOf"] = [{"type": t} for t in out.pop("type")]
        return out
    if isinstance(schema, list):
        return [portable(v) for v in schema]
    return schema


def _anthropic(p: Provider, system: str, user: str, schema, effort, fallback: bool):
    body = {"model": p.model, "max_tokens": MAX_TOKENS, "messages": [{"role": "user", "content": user}]}
    if system:
        body["system"] = system
    config = {}
    if effort:
        config["effort"] = effort
    if schema is not None:
        config["format"] = {"type": "json_schema", "schema": portable(schema)}
    if config:
        body["output_config"] = config
    headers = {"x-api-key": p.key, "anthropic-version": ANTHROPIC_VERSION, "Content-Type": "application/json"}
    if fallback:  # billed at the fallback model's rates when it runs
        body["fallbacks"] = "default"
        headers["anthropic-beta"] = FALLBACK_BETA
    return f"{p.url}/messages", headers, body


def _anthropic_text(p: Provider, answer: dict) -> str:
    stop = answer.get("stop_reason")
    if stop == "refusal":
        why = (answer.get("stop_details") or {}).get("explanation")
        raise RuntimeError(f"{p.model} declined to answer" + (f": {why}" if why else ""))
    if stop == "max_tokens":
        raise RuntimeError(f"{p.model}'s answer was cut short")
    text = "".join(b.get("text", "") for b in answer.get("content") or [] if b.get("type") == "text").strip()
    if not text:
        raise RuntimeError(f"{p.model} returned no text")
    return text


def _openai(p: Provider, system: str, user: str, schema, effort, fallback: bool):
    messages = [{"role": "system", "content": system}] if system else []
    body = {"model": p.model, "messages": [*messages, {"role": "user", "content": user}]}
    # No temperature and no token cap: reasoning models reject a temperature, and
    # their cap counts the reasoning, which no caller here can size.
    if effort:
        body["reasoning_effort"] = effort
    if schema is not None:
        body["response_format"] = {"type": "json_schema",
                                   "json_schema": {"name": "answer", "strict": True, "schema": portable(schema)}}
    headers = {"Content-Type": "application/json"}
    if p.key:
        headers["Authorization"] = f"Bearer {p.key}"
    return f"{p.url}/chat/completions", headers, body


def _openai_text(p: Provider, answer: dict) -> str:
    try:
        choice = answer["choices"][0]
        message = choice["message"]
    except (KeyError, IndexError, TypeError):
        raise RuntimeError(f"{p.name} returned no answer") from None
    if message.get("refusal"):
        raise RuntimeError(f"{p.model} declined to answer: {message['refusal']}")
    if choice.get("finish_reason") == "length":
        raise RuntimeError(f"{p.model}'s answer was cut short")
    text = message.get("content")
    if not isinstance(text, str) or not text.strip():
        raise RuntimeError(f"{p.model} returned no text")
    return text.strip()


class _Rejected(Exception):
    """A 400: the request itself, not the API, is at fault."""

    def __init__(self, message: str):
        self.message = message


def _post(p: Provider, url: str, headers: dict, body: dict, timeout: float) -> dict:
    return _send(p, urllib.request.Request(url, json.dumps(body).encode(), headers, method="POST"), timeout)


def _get(p: Provider, url: str, headers: dict, timeout: float) -> dict:
    return _send(p, urllib.request.Request(url, headers=headers), timeout)


def _send(p: Provider, req: urllib.request.Request, timeout: float) -> dict:
    """The JSON answer. Busy or overloaded, it is asked once more. Beyond this machine
    it goes through the system's proxy, which an office network may require to go out."""
    deadline = time.monotonic() + timeout
    retried = False
    local = urllib.parse.urlsplit(req.full_url).hostname in LOOPBACK
    while True:
        try:
            with (_direct if local else _proxied).open(
                    req, timeout=max(1.0, deadline - time.monotonic())) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            message, wait = _reason(e), _retry_after(e)
            if not retried and e.code in RETRY and time.monotonic() + wait < deadline - 1:
                retried = True
                time.sleep(wait)
                continue
            if e.code in (400, 422):
                raise _Rejected(message) from None
            if e.code in (401, 403):
                raise Unreachable(f"{p.name} refused the API key ({message}): "
                                  "check it in Settings › Language model") from None
            raise Unreachable(f"{p.name}: {message}") from None
        except (urllib.error.URLError, OSError) as e:  # no connection, a wrong address, a timeout
            raise Unreachable(f"{p.name} does not answer: {getattr(e, 'reason', e)}") from None
        except ValueError:
            raise RuntimeError(f"{p.name} answered something other than JSON") from None


def _retry_after(e: urllib.error.HTTPError) -> float:
    try:
        return min(5.0, max(0.5, float(e.headers.get("retry-after") or 1)))
    except ValueError:
        return 1.0


def _reason(e: urllib.error.HTTPError) -> str:
    """The error message the API gave (both protocols put it in error.message)."""
    try:
        error = json.load(e)
        if isinstance(error, list):  # Gemini wraps it in a list
            error = error[0]
        return str(error["error"]["message"])
    except (ValueError, KeyError, TypeError, IndexError, OSError):
        return f"HTTP {e.code}"
