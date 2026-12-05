import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from subtle import cloud, llm, models, notes


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(cloud, "_unsupported", {})
    yield tmp_path
    llm.use(None)


class Api:
    """An HTTP server standing in for a provider: records each request and answers
    with the next of `replies` ((status, body) or a function of the request)."""

    def __init__(self):
        self.requests, self.replies = [], []
        api = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def answer(self, body):
                api.requests.append({"method": self.command, "path": self.path,
                                     "headers": {k.lower(): v for k, v in self.headers.items()},
                                     "body": json.loads(body) if body else None})
                reply = api.replies.pop(0) if api.replies else (500, {"error": {"message": "no reply left"}})
                status, answer, *headers = reply(api.requests[-1]) if callable(reply) else reply
                data = json.dumps(answer).encode()
                self.send_response(status)
                for name, value in (headers[0] if headers else {}).items():
                    self.send_header(name, value)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                self.answer(self.rfile.read(int(self.headers["Content-Length"])))

            def do_GET(self):
                self.answer(b"")

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()


@pytest.fixture
def api():
    server = Api()
    yield server
    server.httpd.shutdown()


def claude(text="Guten Morgen.", stop="end_turn"):
    return 200, {"content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": text}],
                 "stop_reason": stop}


def gpt(text="Guten Morgen.", finish="stop", **message):
    return 200, {"choices": [{"message": {"role": "assistant", "content": text, **message}, "finish_reason": finish}]}


def anthropic(api, model="claude-opus-5-5", key="sk-ant-secret"):
    return cloud.Provider("anthropic", api.url, model, key)


def openai(api, model="gpt-6.1-terra", key="sk-secret", id="openai"):
    return cloud.Provider(id, api.url, model, key)


# ---- Anthropic ------------------------------------------------------------------------

def test_claude_is_asked_with_the_messages_api(api):
    api.replies = [claude("  Guten Morgen. \n")]
    assert cloud.ask(anthropic(api), "Translate.", "Good morning", effort="low") == "Guten Morgen."
    req = api.requests[0]
    assert req["path"] == "/v1/messages"
    assert req["headers"]["x-api-key"] == "sk-ant-secret"
    assert req["headers"]["anthropic-version"] == "2026-10-21"
    assert req["headers"]["anthropic-beta"] == "server-side-fallback-2026-07-01"
    assert req["body"] == {"model": "claude-opus-5-5", "max_tokens": cloud.MAX_TOKENS, "system": "Translate.",
                           "messages": [{"role": "user", "content": "Good morning"}],
                           "output_config": {"effort": "low"},  # no temperature: the API rejects it
                           "fallbacks": "default"}  # a declined line is answered by the model Anthropic picks


def test_claude_gets_the_notes_schema_without_what_it_rejects(api):
    api.replies = [claude("{}")]
    cloud.ask(anthropic(api), "Notes.", "Transcript", schema=notes.SCHEMA)
    sent = api.requests[0]["body"]
    assert "system" in sent and "effort" not in sent["output_config"]
    assert sent["output_config"]["format"] == {"type": "json_schema", "schema": cloud.portable(notes.SCHEMA)}
    assert "maxItems" in json.dumps(notes.SCHEMA) and "maxItems" not in json.dumps(sent)


def test_a_portable_schema_names_its_types_one_by_one():
    assert cloud.portable({"type": "object", "properties": {"due": {"type": ["string", "null"]}},
                           "required": ["due"], "additionalProperties": False}) == {
        "type": "object", "properties": {"due": {"anyOf": [{"type": "string"}, {"type": "null"}]}},
        "required": ["due"], "additionalProperties": False}


def test_a_model_without_fallbacks_is_asked_without_them(api):
    api.replies = [(400, {"error": {"message": "fallbacks: not supported for this model"}}), claude()]
    assert cloud.ask(anthropic(api, "claude-haiku-4-5"), "", "Good morning") == "Guten Morgen."
    assert "fallbacks" not in api.requests[1]["body"] and "anthropic-beta" not in api.requests[1]["headers"]


@pytest.mark.parametrize("stop, why", [("refusal", "declined"), ("max_tokens", "cut short")])
def test_an_answer_claude_did_not_finish_is_an_error(api, stop, why):
    api.replies = [claude("Gut", stop)]
    with pytest.raises(RuntimeError, match=why):
        cloud.ask(anthropic(api), "", "Good morning")


def test_a_model_without_effort_is_asked_again_without_it_and_not_again_with_it(api):
    unsupported = "output_config.effort: not supported on this model"
    api.replies = [(400, {"type": "error", "error": {"type": "invalid_request_error", "message": unsupported}}),
                   claude(), claude()]
    p = anthropic(api, "claude-haiku-4-5")
    assert cloud.ask(p, "", "Good morning", effort="low") == "Guten Morgen."
    cloud.ask(p, "", "Good evening", effort="low")
    assert [("output_config" in r["body"]) for r in api.requests] == [True, False, False]


# ---- OpenAI-compatible ------------------------------------------------------------------

def test_an_openai_compatible_api_is_asked_for_chat_completions(api):
    api.replies = [gpt()]
    assert cloud.ask(openai(api), "Translate.", "Good morning", effort="low") == "Guten Morgen."
    req = api.requests[0]
    assert req["path"] == "/v1/chat/completions"
    assert req["headers"]["authorization"] == "Bearer sk-secret"
    # Neither temperature nor a token cap: reasoning models reject one and count their thinking in the other.
    assert req["body"] == {"model": "gpt-6.1-terra", "reasoning_effort": "low",
                           "messages": [{"role": "system", "content": "Translate."},
                                        {"role": "user", "content": "Good morning"}]}


def test_the_notes_schema_goes_as_a_strict_response_format(api):
    api.replies = [gpt("{}")]
    cloud.ask(openai(api), "Notes.", "Transcript", schema=notes.SCHEMA)
    schema = {"name": "answer", "strict": True, "schema": cloud.portable(notes.SCHEMA)}
    assert api.requests[0]["body"]["response_format"] == {"type": "json_schema", "json_schema": schema}


def test_a_server_without_json_schemas_is_asked_for_plain_text(api):
    api.replies = [(400, [{"error": {"message": "This response_format type is unavailable now"}}]), gpt("{}")]
    assert cloud.ask(openai(api), "Notes.", "Transcript", schema=notes.SCHEMA) == "{}"
    assert "response_format" not in api.requests[1]["body"]


def test_a_local_server_needs_no_key(api):
    api.replies = [gpt()]
    cloud.ask(openai(api, "llama3", key="", id="custom"), "", "Good morning")
    assert "authorization" not in api.requests[0]["headers"]


@pytest.mark.parametrize("reply, why", [(gpt(None, refusal="I can't help with that."), "declined"),
                                        (gpt("Gut", "length"), "cut short"),
                                        (gpt(""), "no text")])
def test_an_unfinished_chat_answer_is_an_error(api, reply, why):
    api.replies = [reply]
    with pytest.raises(RuntimeError, match=why):
        cloud.ask(openai(api), "", "Good morning")


# ---- failures ---------------------------------------------------------------------------

def test_a_refused_key_makes_the_api_unreachable_and_is_not_repeated_in_the_message(api):
    api.replies = [(401, {"error": {"message": "invalid x-api-key"}})]
    with pytest.raises(cloud.Unreachable, match="Anthropic refused the API key") as refused:
        cloud.ask(anthropic(api), "", "Good morning")
    assert "sk-ant-secret" not in str(refused.value)


def test_a_bad_request_fails_that_request_only(api):
    api.replies = [(400, {"error": {"message": "messages: text content blocks must be non-empty"}})]
    with pytest.raises(RuntimeError, match="OpenAI: messages: text content") as failed:
        cloud.ask(openai(api), "", "")
    assert not isinstance(failed.value, cloud.Unreachable) and len(api.requests) == 1


def test_a_busy_api_is_asked_once_more(api):
    api.replies = [(529, {"error": {"message": "Overloaded"}}, {"Retry-After": "0"}), claude()]
    assert cloud.ask(anthropic(api), "", "Good morning") == "Guten Morgen."
    api.replies = [(429, {"error": {"message": "Rate limited"}}, {"Retry-After": "0"})] * 2
    with pytest.raises(cloud.Unreachable, match="Rate limited"):
        cloud.ask(anthropic(api), "", "Good morning")
    assert len(api.requests) == 4


@pytest.mark.parametrize("through_proxy_opener", [False, True])
def test_a_redirect_is_not_followed_with_the_key(api, monkeypatch, through_proxy_opener):
    if through_proxy_opener:  # as a provider's address goes
        monkeypatch.setattr(cloud, "LOOPBACK", set())
        monkeypatch.setenv("no_proxy", "127.0.0.1")
    p = anthropic(api)
    api.replies = [(302, {}, {"Location": f"{api.url}/elsewhere"})] * 2
    with pytest.raises(cloud.Unreachable, match="302"):
        cloud.ask(p, "", "Good morning")
    with pytest.raises(cloud.Unreachable, match="302"):
        cloud.models(p)
    assert [r["path"] for r in api.requests] == ["/v1/messages", "/v1/models?limit=1000"]  # none to /elsewhere


def test_an_api_that_does_not_answer_is_unreachable(api):
    url = api.url
    api.httpd.shutdown()
    api.httpd.server_close()
    with pytest.raises(cloud.Unreachable, match="OpenAI does not answer"):
        cloud.ask(cloud.Provider("openai", url, "m", "k"), "", "Good morning", timeout=5)


@pytest.mark.parametrize("p, why", [(cloud.Provider("anthropic", "https://x", "m", ""), "Add your Anthropic API key"),
                                    (cloud.Provider("openai", "https://x", "", "k"), "Choose a model"),
                                    (cloud.Provider("custom", "", "m", ""), "Enter the API's address")])
def test_nothing_is_sent_without_what_it_needs(p, why):
    with pytest.raises(cloud.Unreachable, match=why):
        cloud.ask(p, "", "Good morning")


def test_models_are_listed_by_name(api):
    api.replies = [(200, {"data": [{"id": "models/gemini-3.8-flash"}, {"id": "gemini-3.8-pro"}]}),
                   (200, {"data": [{"id": "claude-opus-5-5"}], "has_more": False})]
    assert cloud.models(openai(api, id="gemini")) == ["gemini-3.8-flash", "gemini-3.8-pro"]
    assert cloud.models(anthropic(api)) == ["claude-opus-5-5"]
    assert [r["path"] for r in api.requests] == ["/v1/models", "/v1/models?limit=1000"]
    assert api.requests[1]["headers"]["x-api-key"] == "sk-ant-secret"


# ---- keys and settings --------------------------------------------------------------------

def test_keys_are_kept_apart_from_the_settings_and_shown_by_their_end(data):
    cloud.set_key("anthropic", "  sk-ant-api03-abcd1234 ")
    assert cloud.keys() == {"anthropic": "sk-ant-api03-abcd1234"}
    assert cloud.hints() == {"anthropic": "…1234"}
    assert not (data / "settings.json").exists()
    p = cloud.provider("anthropic", {}, "")
    assert (p.url, p.model, p.key) == ("https://api.anthropic.com/v1", "claude-opus-5-5", "sk-ant-api03-abcd1234")
    cloud.set_key("anthropic", "")
    assert cloud.keys() == {} and cloud.provider("anthropic", {}, "").key == ""
    cloud.set_key("custom", "token")
    assert cloud.hints() == {"custom": ""}  # four characters would be most of it
    if os.name == "posix":
        assert (data / "api_keys.json").stat().st_mode & 0o777 == 0o600


def test_a_keys_file_that_is_no_list_of_keys_reads_as_none(data):
    for text in ("[]", '"sk"', "{", ""):
        (data / "api_keys.json").write_text(text)
        assert cloud.keys() == {} and cloud.hints() == {}


def test_the_settings_choose_the_provider_its_model_and_address():
    assert cloud.provider("local", {}, "") is None
    assert cloud.provider("openai", {"openai": " gpt-6-luna "}, "").model == "gpt-6-luna"
    custom = cloud.provider("custom", {"custom": "llama3"}, "http://localhost:11434/v1/")
    assert (custom.url, custom.model, custom.problem()) == ("http://localhost:11434/v1", "llama3", None)
    assert "http://" in cloud.provider("custom", {"custom": "llama3"}, "localhost:11434/v1").problem()
    assert cloud.provider("openai", "garbage", None).model == "gpt-6.1-terra"  # whatever the window sent


# ---- llm.py and the app ---------------------------------------------------------------------

def test_an_api_answers_in_place_of_the_local_model(api, monkeypatch):
    monkeypatch.setattr(llm, "runtime", lambda progress=None: pytest.fail("the local model was started"))
    api.replies = [claude()]
    llm.use(anthropic(api))
    llm.start()  # nothing to start
    assert llm.running() and llm.on_cpu() is None and llm.name() == "claude-opus-5-5 · Anthropic"
    assert llm.complete("", "Good morning", max_tokens=7, temperature=0.6) == "Guten Morgen."
    api.replies = [(401, {"error": {"message": "invalid x-api-key"}})]
    with pytest.raises(llm.Unavailable, match="refused the API key"):  # dictation then types what was said
        llm.complete("", "Good morning")
    assert "refused the API key" in llm.failure()
    api.replies = [claude()]
    llm.complete("", "Good morning")
    assert llm.failure() is None
    llm.use(None)
    assert not llm.running() and llm.name() == llm.MODEL.name


def test_notes_take_a_long_meeting_at_once_from_a_cloud_api():
    assert notes.budget() == notes.REQUEST_TOKENS
    llm.use(cloud.Provider("anthropic", "https://x", "m", "k"))
    assert notes.budget() == 100_000
    llm.use(cloud.Provider("custom", "http://localhost:11434/v1", "llama3", ""))  # may be a small model
    assert notes.budget() == notes.REQUEST_TOKENS


@pytest.fixture
def app(monkeypatch):
    from subtle.controller import Controller

    c = Controller()
    events = []
    c.listeners.append(events.append)
    return c, events


def test_the_window_never_gets_a_key(app):
    c, events = app
    c.api_llm_key("anthropic", "sk-ant-api03-secret-wxyz")
    c.api_settings({"llm_provider": "anthropic"})
    seen = json.dumps([c.api_state(), events, c.public_settings()], ensure_ascii=False)
    assert "secret" not in seen and "…wxyz" in seen
    assert "sk-ant" not in (c.settings.file.read_text())
    assert c.status()["llm_api"] == "Anthropic" and c.status()["translator"] == "ready"


def test_an_api_that_stops_answering_shows_in_the_status_until_it_answers_again(app, api):
    c, events = app
    c.api_settings({"llm_provider": "custom", "llm_url": api.url, "llm_models": {"custom": "llama3"}})
    api.replies = [(429, {"error": {"message": "Quota exceeded"}})] * 2
    with pytest.raises(llm.Unavailable):
        llm.complete("", "Good morning")
    c._on_session_event("s", "translation", 2, None, "OpenAI-compatible API: Quota exceeded")
    assert events[-1]["type"] == "status" and events[-1]["translator"] == "OpenAI-compatible API: Quota exceeded"
    api.replies = [gpt()]
    llm.complete("", "Good morning")
    c._on_session_event("s", "translation", 3, "Guten Morgen.", None)
    assert events[-1]["type"] == "status" and events[-1]["translator"] == "ready"


def test_a_meeting_the_local_model_failed_is_translated_again_by_an_api(app):
    c, _ = app

    class Session:
        target, translator = "ru", None

        def translate(self):
            self.translator = "translator"
            return True

    c.session, c.translating = Session(), False
    c.api_settings({"llm_provider": "anthropic"})
    assert c.session.translator == "translator" and c.translating


def test_choosing_an_api_takes_over_and_the_local_model_needs_no_download(app, monkeypatch):
    c, _ = app
    monkeypatch.setattr(llm, "download", lambda progress: pytest.fail("Gemma was downloaded"))
    monkeypatch.setattr(llm, "downloaded", lambda: False)
    c.api_settings({"llm_provider": "openai"})
    assert llm.remote().id == "openai"
    assert c.status()["translator"] == "Add your OpenAI API key in Settings › Language model"
    c._fetch_llm = lambda: pytest.fail("Gemma was downloaded")
    monkeypatch.setattr(c, "models_for_use", lambda: None)
    monkeypatch.setattr(models, "ensure", lambda spec, progress: None)
    c._fetch()


def test_back_on_this_computer_the_local_model_is_fetched(app, monkeypatch):
    c, _ = app
    c.api_settings({"llm_provider": "anthropic"})
    fetched = threading.Event()
    monkeypatch.setattr(llm, "downloaded", lambda: False)
    monkeypatch.setattr(c, "_fetch_llm", fetched.set)
    c.api_settings({"llm_provider": "local"})
    assert llm.remote() is None and c.translator == "idle" and fetched.wait(5)


def test_the_test_lists_models_and_times_a_translation(app, api):
    c, _ = app
    api.replies = [(200, {"data": [{"id": "llama3"}]}), gpt("Guten Morgen, alle. Fangen wir an?")]
    c.api_settings({"llm_provider": "custom", "llm_url": api.url, "llm_models": {"custom": "llama3"}})
    got = c.api_llm_test()
    assert got["models"] == ["llama3"] and got["reply"] == "Guten Morgen, alle. Fangen wir an?"
    assert got["error"] is None and got["seconds"] >= 0
    c.api_settings({"llm_models": {}})
    api.replies = [(200, {"data": [{"id": "llama3"}]})]
    assert c.api_llm_test()["error"] == "Choose a model in Settings › Language model"
