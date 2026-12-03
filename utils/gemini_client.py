"""Thin wrapper around the official Google Gen AI SDK (google-genai).

All other modules call this wrapper, never the SDK directly. It adds: lazy client creation, retries with
backoff for transient errors, friendly error messages (AIServiceError), JSON parsing and output redaction.
Tests replace generate_text / generate_json / generate_with_tools with fakes.
"""
from __future__ import annotations

import logging
import time
from functools import lru_cache
from typing import Any

import config
from utils.guardrails import redact_secrets
from utils.validators import ValidationError, parse_json_response

log = logging.getLogger(__name__)


class AIServiceError(Exception):
    """An AI failure with a message that is safe to show to students."""

    def __init__(self, user_message: str, *, retryable: bool = False):
        super().__init__(user_message)
        self.user_message = user_message
        self.retryable = retryable


@lru_cache(maxsize=2)
def _client_for(api_key: str):
    from google import genai
    from google.genai import types

    return genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=config.AI_TIMEOUT_SECONDS * 1000))


def get_client():
    key = config.gemini_api_key()
    if not key:
        raise AIServiceError("The AI service is not configured yet. Please contact your administrator.")
    return _client_for(key)


def _translate_error(exc: Exception) -> AIServiceError:
    """Map SDK / network exceptions to a friendly message. Never include raw error text."""
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    text = str(exc).lower()
    if code in (401, 403) or "api key" in text or "permission_denied" in text:
        return AIServiceError("The AI service rejected our credentials. Please contact your administrator.")
    if code == 429 or "resource_exhausted" in text or "quota" in text:
        return AIServiceError("The AI service is busy or its usage limit was reached. Please wait a minute and try again.", retryable=True)
    if code in (500, 502, 503, 504) or "unavailable" in text or "overloaded" in text:
        return AIServiceError("The AI service is temporarily unavailable. Please try again shortly.", retryable=True)
    if code == 404 or "not found" in text:
        return AIServiceError("The configured AI model is not available. Please contact your administrator (check GEMINI_MODEL).")
    if code == 400:
        return AIServiceError("The AI could not process that request. Try shortening your input and ask again.")
    if "timeout" in text or "timed out" in text:
        return AIServiceError("The AI took too long to respond. Please try again.", retryable=True)
    if any(k in text for k in ("connect", "network", "dns", "resolve")):
        return AIServiceError("Could not reach the AI service. Please check your internet connection and try again.", retryable=True)
    return AIServiceError("Something went wrong while contacting the AI. Please try again.", retryable=True)


def _call(contents: Any, cfg: Any, retries: int = 2):
    client = get_client()
    delay = 1.5
    for attempt in range(retries + 1):
        try:
            return client.models.generate_content(model=config.gemini_model(), contents=contents, config=cfg)
        except AIServiceError:
            raise
        except Exception as exc:  # SDK/network errors: translate, log type only (no payloads or keys)
            err = _translate_error(exc)
            log.warning("Gemini call failed (%s, attempt %d)", type(exc).__name__, attempt + 1)
            if err.retryable and attempt < retries:
                time.sleep(delay)
                delay *= 2
                continue
            raise err from None
    raise AIServiceError("The AI service is unavailable.")  # pragma: no cover


def _text_of(resp: Any) -> str:
    try:
        text = resp.text
    except Exception:
        text = None
    if not text or not text.strip():
        feedback = getattr(resp, "prompt_feedback", None)
        if feedback and getattr(feedback, "block_reason", None):
            raise AIServiceError("The AI could not answer that request. Please rephrase it and try again.")
        raise AIServiceError("The AI returned an empty answer. Please try again.", retryable=True)
    return redact_secrets(text.strip())


def _build_contents(prompt: str, history: list[dict] | None, images: list[tuple[bytes, str]] | None):
    from google.genai import types

    contents = []
    for msg in history or []:
        role = "model" if msg.get("role") == "assistant" else "user"
        text = (msg.get("content") or "").strip()
        if not text or (not contents and role == "model"):
            continue  # conversations must start with a user turn
        contents.append(types.Content(role=role, parts=[types.Part.from_text(text=text)]))
    parts = [types.Part.from_text(text=prompt)]
    for data, mime in images or []:
        parts.append(types.Part.from_bytes(data=data, mime_type=mime))
    contents.append(types.Content(role="user", parts=parts))
    return contents


def generate_text(prompt: str, *, system: str | None = None, history: list[dict] | None = None,
                  images: list[tuple[bytes, str]] | None = None, temperature: float = 0.4) -> str:
    """Plain-text generation. `images` is a list of (bytes, mime_type)."""
    from google.genai import types

    cfg = types.GenerateContentConfig(system_instruction=system, temperature=temperature)
    return _text_of(_call(_build_contents(prompt, history, images), cfg))


def generate_json(prompt: str, *, system: str | None = None, images: list[tuple[bytes, str]] | None = None,
                  temperature: float = 0.2) -> Any:
    """JSON generation: asks for application/json, parses it, retries once if it is malformed."""
    from google.genai import types

    cfg = types.GenerateContentConfig(system_instruction=system, temperature=temperature,
                                      response_mime_type="application/json")
    last_error: Exception | None = None
    for attempt in range(2):
        text_prompt = prompt if attempt == 0 else prompt + "\n\nYour previous reply was not valid JSON. Return only valid JSON."
        raw = _text_of(_call(_build_contents(text_prompt, None, images), cfg))
        try:
            return parse_json_response(raw)
        except ValidationError as exc:
            last_error = exc
    raise AIServiceError("The AI's answer was malformed. Please try again.", retryable=True) from last_error


def generate_with_tools(contents: list, *, system: str, function_declarations: list, temperature: float = 0.2):
    """One model turn with function calling. Automatic execution is DISABLED: the orchestrator runs tools itself."""
    from google.genai import types

    cfg = types.GenerateContentConfig(
        system_instruction=system, temperature=temperature,
        tools=[types.Tool(function_declarations=function_declarations)],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )
    return _call(contents, cfg)
