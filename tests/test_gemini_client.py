"""The Gemini wrapper: request building with the real SDK types, retries, and friendly error mapping (no network)."""
from types import SimpleNamespace

import pytest

from utils import gemini_client as gc


class FakeModels:
    def __init__(self, behaviours):
        self.behaviours, self.calls = list(behaviours), []

    def generate_content(self, *, model, contents, config):
        self.calls.append({"model": model, "contents": contents, "config": config})
        action = self.behaviours.pop(0)
        if isinstance(action, Exception):
            raise action
        return action


@pytest.fixture
def client(monkeypatch):
    def install(*behaviours):
        models = FakeModels(behaviours)
        monkeypatch.setattr(gc, "get_client", lambda: SimpleNamespace(models=models))
        monkeypatch.setattr(gc.time, "sleep", lambda s: None)
        return models

    return install


def reply(text):
    return SimpleNamespace(text=text, prompt_feedback=None)


class ApiError(Exception):
    def __init__(self, code, msg="boom"):
        super().__init__(f"{code} {msg}")
        self.code = code


def test_text_request_is_built_with_system_history_and_image(client):
    models = client(reply("  hello  "))
    out = gc.generate_text("question", system="SYS", history=[{"role": "assistant", "content": "dropped (starts conversation)"},
                                                              {"role": "user", "content": "earlier"}, {"role": "assistant", "content": "answer"}],
                           images=[(b"\x89PNG....", "image/png")])
    assert out == "hello"
    call = models.calls[0]
    assert call["model"] and call["config"].system_instruction == "SYS"
    roles = [c.role for c in call["contents"]]
    assert roles == ["user", "model", "user"]                       # leading assistant turn removed
    assert call["contents"][-1].parts[1].inline_data.mime_type == "image/png"


def test_json_request_sets_json_mime_and_retries_once_on_malformed_json(client):
    models = client(reply("not json"), reply('{"ok": true}'))
    assert gc.generate_json("give json", system="S") == {"ok": True}
    assert models.calls[0]["config"].response_mime_type == "application/json"
    assert "not valid JSON" in models.calls[1]["contents"][-1].parts[0].text
    client(reply("bad"), reply("still bad"))
    with pytest.raises(gc.AIServiceError):
        gc.generate_json("x")


def test_tool_request_disables_automatic_function_calling(client):
    from google.genai import types
    models = client(reply("ok"))
    decl = types.FunctionDeclaration(name="t", description="d", parameters_json_schema={"type": "object", "properties": {}})
    gc.generate_with_tools([types.Content(role="user", parts=[types.Part.from_text(text="hi")])], system="S", function_declarations=[decl])
    cfg = models.calls[0]["config"]
    assert cfg.automatic_function_calling.disable is True and cfg.tools[0].function_declarations[0].name == "t"


def test_transient_errors_are_retried_then_succeed(client):
    models = client(ApiError(503), ApiError(429), reply("finally"))
    assert gc.generate_text("x") == "finally" and len(models.calls) == 3


def test_retries_are_bounded_and_errors_are_friendly(client):
    models = client(ApiError(429, "quota exceeded for key AIzaSySecretSecretSecretSecret12345"), ApiError(429), ApiError(429))
    with pytest.raises(gc.AIServiceError) as info:
        gc.generate_text("x")
    assert len(models.calls) == 3 and "usage limit" in info.value.user_message and "AIza" not in info.value.user_message


@pytest.mark.parametrize("error,expected", [(ApiError(403, "API key not valid"), "credentials"), (ApiError(404, "model not found"), "GEMINI_MODEL"),
                                            (ApiError(400), "could not process"), (ConnectionError("dns resolve failed"), "internet"),
                                            (TimeoutError("timed out"), "too long"), (RuntimeError("???"), "Something went wrong")])
def test_error_translation_never_leaks_raw_text(client, error, expected):
    client(error, error, error)
    with pytest.raises(gc.AIServiceError) as info:
        gc.generate_text("x")
    assert expected in info.value.user_message and "boom" not in info.value.user_message


def test_non_retryable_errors_fail_immediately(client):
    models = client(ApiError(403, "API key not valid"), reply("never reached"))
    with pytest.raises(gc.AIServiceError):
        gc.generate_text("x")
    assert len(models.calls) == 1


def test_empty_and_blocked_answers(client):
    client(reply(""), reply(""), reply(""))
    with pytest.raises(gc.AIServiceError, match="empty"):
        gc.generate_text("x")
    blocked = SimpleNamespace(text=None, prompt_feedback=SimpleNamespace(block_reason="SAFETY"))
    client(blocked)
    with pytest.raises(gc.AIServiceError, match="rephrase"):
        gc.generate_text("x")


def test_secrets_in_model_output_are_redacted(client):
    client(reply("your key is test-gemini-key-0123456789 and AIza" + "B" * 35))
    out = gc.generate_text("x")
    assert "test-gemini-key" not in out and "AIzaBBB" not in out and out.count("[redacted]") == 2


def test_missing_key_is_a_friendly_error(monkeypatch):
    import config
    monkeypatch.setattr(config, "get_setting", lambda name, default=None: default)
    gc._client_for.cache_clear()
    with pytest.raises(gc.AIServiceError, match="not configured"):
        gc.get_client()
