"""Input and output validation. Every function raises ValidationError with a student-safe message."""
from __future__ import annotations

import json
import re
from typing import Any

import config
from utils.formatting import strip_code_fences
from utils.helpers import LANGUAGES, QUESTION_TYPES


class ValidationError(ValueError):
    """A problem with student input or AI output. The message is safe to show to students."""


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ------------------------------------------------------------------ account input
def validate_email(email: str) -> str:
    email = (email or "").strip().lower()
    if not EMAIL_RE.match(email) or len(email) > 254:
        raise ValidationError("Please enter a valid email address.")
    return email


def validate_password(password: str) -> str:
    if not password or len(password) < 8:
        raise ValidationError("Your password must be at least 8 characters long.")
    if len(password) > 128:
        raise ValidationError("Your password is too long (maximum 128 characters).")
    return password


def validate_display_name(name: str) -> str:
    name = " ".join((name or "").split())
    if not 2 <= len(name) <= 60:
        raise ValidationError("Your display name must be between 2 and 60 characters.")
    return name


# ------------------------------------------------------------------ learning input
def validate_message(text: str, max_chars: int | None = None) -> str:
    max_chars = max_chars or config.MAX_MESSAGE_CHARS
    text = (text or "").strip()
    if not text:
        raise ValidationError("Please type a question or message first.")
    if len(text) > max_chars:
        raise ValidationError(f"That message is too long ({len(text):,} characters). Please keep it under {max_chars:,}.")
    return text


def validate_code(code: str, language: str | None = None, max_chars: int | None = None) -> str:
    max_chars = max_chars or config.MAX_CODE_CHARS
    code = (code or "").replace("\r\n", "\n").strip("\n")
    if not code.strip():
        raise ValidationError("Please paste some source code first.")
    if "\x00" in code:
        raise ValidationError("That doesn't look like source code (it contains binary data).")
    if len(code) > max_chars:
        raise ValidationError(f"Your code is too long ({len(code):,} characters). Please submit up to {max_chars:,} characters at a time.")
    if language is not None and language not in LANGUAGES:
        raise ValidationError("Please choose one of the supported programming languages.")
    return code


def validate_pdf_upload(filename: str, data: bytes) -> None:
    """Cheap checks before parsing: extension, size, PDF magic bytes."""
    if not (filename or "").lower().endswith(".pdf"):
        raise ValidationError(f"'{filename}' is not a PDF file. Only .pdf files are supported.")
    if not data:
        raise ValidationError(f"'{filename}' is empty.")
    if len(data) > config.MAX_PDF_MB * 1024 * 1024:
        raise ValidationError(f"'{filename}' is larger than {config.MAX_PDF_MB} MB. Please upload a smaller file or split it.")
    if not data.lstrip()[:5] == b"%PDF-":
        raise ValidationError(f"'{filename}' does not look like a valid PDF.")


IMAGE_MAGIC = {b"\x89PNG": "image/png", b"\xff\xd8\xff": "image/jpeg", b"RIFF": "image/webp"}


def validate_image_upload(filename: str, data: bytes) -> str:
    """Return the verified MIME type from the file's magic bytes (never trust the extension)."""
    if not data:
        raise ValidationError("The image file is empty.")
    if len(data) > config.MAX_IMAGE_MB * 1024 * 1024:
        raise ValidationError(f"Images must be smaller than {config.MAX_IMAGE_MB} MB.")
    for magic, mime in IMAGE_MAGIC.items():
        if data.startswith(magic):
            if mime == "image/webp" and data[8:12] != b"WEBP":
                break
            return mime
    raise ValidationError("Unsupported image. Please upload a PNG, JPG or WEBP photo.")


# ------------------------------------------------------------------ AI output
def parse_json_response(text: str) -> Any:
    """Parse JSON from a model reply, tolerating code fences and stray prose around it."""
    cleaned = strip_code_fences(text or "")
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    start_candidates = [i for i in (cleaned.find("{"), cleaned.find("[")) if i != -1]
    if start_candidates:
        start = min(start_candidates)
        end = max(cleaned.rfind("}"), cleaned.rfind("]"))
        if end > start:
            try:
                return json.loads(cleaned[start : end + 1])
            except json.JSONDecodeError:
                pass
    raise ValidationError("The AI returned an answer in an unexpected format.")


def require_keys(data: Any, keys: list[str], where: str = "response") -> dict:
    if not isinstance(data, dict):
        raise ValidationError(f"The AI {where} was not structured as expected.")
    missing = [k for k in keys if k not in data]
    if missing:
        raise ValidationError(f"The AI {where} is missing: {', '.join(missing)}.")
    return data


def missing_sections(text: str, required: list[str]) -> list[str]:
    """Which required section titles do not appear in `text` (case-insensitive)?"""
    low = (text or "").lower()
    return [s for s in required if s.lower() not in low]


def validate_quiz(data: Any, expected: int | None = None) -> list[dict]:
    """Normalise AI quiz JSON into a list of valid questions.

    Choice questions (multiple_choice / true_false) get `choices` + `answer_index`.
    Everything else is free-response with `answer` (model answer) and optional `accepted`.
    Invalid questions are dropped; if none are valid a ValidationError is raised.
    """
    items = data.get("questions") if isinstance(data, dict) else data
    if not isinstance(items, list) or not items:
        raise ValidationError("The AI did not return any quiz questions.")
    questions: list[dict] = []
    for raw in items:
        try:
            questions.append(_normalise_question(raw, len(questions) + 1))
        except (ValidationError, KeyError, TypeError, ValueError):
            continue
    if not questions:
        raise ValidationError("None of the generated questions had a valid structure.")
    if expected:
        questions = questions[:expected]
    return questions


def _normalise_question(raw: Any, number: int) -> dict:
    if not isinstance(raw, dict):
        raise ValidationError("bad question")
    qtype = str(raw.get("type", "conceptual")).strip().lower()
    if qtype not in QUESTION_TYPES:
        qtype = "conceptual"
    text = str(raw.get("question", "")).strip()
    explanation = str(raw.get("explanation", "")).strip()
    if not text or not explanation:
        raise ValidationError("question or explanation missing")
    q = {
        "id": f"q{number}", "type": qtype, "question": text, "explanation": explanation,
        "misconception": str(raw.get("misconception", "")).strip(),
        "example": str(raw.get("example", "")).strip(),
        "related_topic": str(raw.get("related_topic", "")).strip(),
        "topic": str(raw.get("topic", "")).strip(),
    }
    if qtype == "true_false":
        answer = raw.get("answer")
        if isinstance(answer, str):
            answer = answer.strip().lower() in ("true", "t", "yes")
        if not isinstance(answer, bool):
            raise ValidationError("true/false answer missing")
        q["choices"] = ["True", "False"]
        q["answer_index"] = 0 if answer else 1
    elif qtype == "multiple_choice":
        choices = [str(c).strip() for c in raw.get("choices", []) if str(c).strip()]
        idx = raw.get("answer_index")
        if len(choices) < 2 or not isinstance(idx, int) or isinstance(idx, bool) or not 0 <= idx < len(choices):
            raise ValidationError("multiple choice structure invalid")
        if len(set(c.lower() for c in choices)) != len(choices):
            raise ValidationError("duplicate choices")
        q["choices"], q["answer_index"] = choices, idx
    else:
        answer = str(raw.get("answer", "")).strip()
        if not answer:
            raise ValidationError("model answer missing")
        q["answer"] = answer
        q["accepted"] = [str(a).strip() for a in raw.get("accepted", []) if str(a).strip()][:6]
    return q
