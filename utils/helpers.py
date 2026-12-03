"""Small, dependency-free helpers and shared constants."""
from __future__ import annotations

import base64
import hashlib
import json
from datetime import datetime, timezone

LANGUAGES = [
    "Python", "C", "C++", "Java", "JavaScript", "Assembly",
    "Arduino C/C++", "Verilog", "VHDL",
]

# Language names understood by st.code() for syntax highlighting (None = plain text).
CODE_HIGHLIGHT = {
    "Python": "python", "C": "c", "C++": "cpp", "Java": "java",
    "JavaScript": "javascript", "Assembly": "nasm", "Arduino C/C++": "cpp",
    "Verilog": "verilog", "VHDL": "vhdl",
}

SUGGESTED_TOPICS = [
    "How does a for loop work in C?",
    "Explain pointers in C like I'm a beginner",
    "What is the difference between a latch and a flip-flop?",
    "How does pipelining improve CPU performance?",
    "How do I read a button with an ESP32?",
    "What is Big-O notation and why does it matter?",
]

QUESTION_TYPES = {
    "multiple_choice": "Multiple Choice",
    "identification": "Identification",
    "true_false": "True or False",
    "programming": "Programming Exercise",
    "debugging": "Debugging Exercise",
    "logic": "Logic Problem",
    "electronics": "Electronics Problem",
    "conceptual": "Conceptual Question",
}

# Allowed values for saved_outputs.output_type (must match database/schema.sql).
OUTPUT_TYPES = [
    "Code Explanation", "Code Debugging", "Code Improvement", "Study Reviewer", "Quiz",
    "Concept Explanation", "Electronics Assistance", "Other Learning Materials",
]


def decode_jwt_claims(token: str) -> dict:
    """Decode (WITHOUT verifying) a JWT payload. Used only to read `exp` / `role`."""
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return {}
        payload = parts[1]
        payload += "=" * (-len(payload) % 4)
        return json.loads(base64.urlsafe_b64decode(payload.encode()))
    except Exception:
        return {}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def short_date(iso: str | None) -> str:
    """'2026-12-03T10:15:00+00:00' -> '3 Dec 2026'. Returns '' on bad input."""
    if not iso:
        return ""
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return f"{dt.day} {dt.strftime('%b %Y')}"
    except ValueError:
        return ""


def truncate(text: str, limit: int, suffix: str = "…") -> str:
    text = text or ""
    return text if len(text) <= limit else text[: max(0, limit - len(suffix))] + suffix


def stable_hash(obj) -> str:
    """Stable hash of JSON-serialisable data (used to detect repeated tool calls)."""
    raw = json.dumps(obj, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def title_from_text(text: str, limit: int = 60) -> str:
    first = " ".join((text or "").split())
    return truncate(first, limit) or "New conversation"
