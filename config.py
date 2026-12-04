"""Central configuration for CPEerless Companion.

Values are read from Streamlit secrets first (Streamlit Community Cloud), then from
environment variables or a local .env file. No secret is hard-coded anywhere.
"""
from __future__ import annotations

import os

try:  # optional: load a local .env file during development
    from dotenv import load_dotenv

    load_dotenv()
except Exception:  # pragma: no cover - dotenv is optional at runtime
    pass

from utils.helpers import decode_jwt_claims

APP_NAME = "CPEerless Companion"
APP_TAGLINE = "Your Computer Engineering learning companion"

# Verify current stable IDs at https://ai.google.dev/gemini-api/docs/models
# (the 2.5 family is restricted for new projects as of late 2026). Override with GEMINI_MODEL.
DEFAULT_MODEL = "gemini-3.8-flash"

LEVELS = ["Beginner", "Intermediate", "Advanced"]

# ---- Limits (kept in one place so they are easy to tune) ----
MAX_CODE_CHARS = 20_000
MAX_MESSAGE_CHARS = 4_000
MAX_PDF_MB = 15
MAX_PDF_PAGES = 150
MAX_PDF_FILES = 3
MAX_IMAGE_MB = 4
MAX_TOOL_CALLS = 6          # hard cap on tool executions per student request
MAX_AGENT_ROUNDS = 5        # hard cap on model <-> tool round trips
HISTORY_TURNS = 10          # chat messages sent back to the model for context
MAX_CONTEXT_CHARS = 14_000  # document text sent to the model per request
MIN_CHARS_PER_PAGE = 40     # below this average a PDF is treated as scanned
AI_TIMEOUT_SECONDS = 90


def get_setting(name: str, default: str | None = None) -> str | None:
    """Return a setting from st.secrets, then the environment, then `default`."""
    try:
        import streamlit as st

        if name in st.secrets:
            value = st.secrets[name]
            if value not in (None, ""):
                return str(value)
    except Exception:
        pass  # no secrets file configured -> fall back to environment
    value = os.getenv(name)
    return value if value else default


def gemini_api_key() -> str | None:
    return get_setting("GEMINI_API_KEY")


def gemini_model() -> str:
    return get_setting("GEMINI_MODEL", DEFAULT_MODEL) or DEFAULT_MODEL


def supabase_url() -> str | None:
    return get_setting("SUPABASE_URL")


def supabase_anon_key() -> str | None:
    return get_setting("SUPABASE_ANON_KEY")


def extra_blocked_words() -> list[str]:
    raw = get_setting("EXTRA_BLOCKED_WORDS", "") or ""
    return [w.strip().lower() for w in raw.split(",") if w.strip()]


def missing_config() -> list[str]:
    """Names of required settings that are not configured."""
    required = {
        "GEMINI_API_KEY": gemini_api_key(),
        "SUPABASE_URL": supabase_url(),
        "SUPABASE_ANON_KEY": supabase_anon_key(),
    }
    return [name for name, value in required.items() if not value]


def anon_key_is_unsafe() -> bool:
    """True if the 'anon' key is actually a privileged key (service role / secret).

    Student sessions must only ever hold the public key, so the app refuses to start otherwise.
    """
    key = supabase_anon_key() or ""
    if key.startswith("sb_secret_"):
        return True
    return decode_jwt_claims(key).get("role") == "service_role"
