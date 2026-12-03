"""Supabase client factory + error translation.

IMPORTANT: a Supabase client holds the signed-in user's session. Never share one client between students
(never wrap it in st.cache_resource). Each Streamlit session builds its own and keeps it in session_state.
Only the public anon key is ever used, so Row Level Security protects every query.
"""
from __future__ import annotations

import logging
from typing import Any

import config

log = logging.getLogger(__name__)


class DatabaseError(Exception):
    """A database failure with a message that is safe to show to students."""

    def __init__(self, user_message: str):
        super().__init__(user_message)
        self.user_message = user_message


class SessionExpiredError(DatabaseError):
    """The access token expired and could not be refreshed."""


def create_base_client():
    """A fresh, unauthenticated client (used for sign-up / sign-in)."""
    if config.anon_key_is_unsafe():
        raise DatabaseError("The database key is misconfigured: a privileged key was supplied. Use the public anon key only.")
    url, key = config.supabase_url(), config.supabase_anon_key()
    if not url or not key:
        raise DatabaseError("The database is not configured yet. Please contact your administrator.")
    from supabase import create_client

    try:
        return create_client(url, key)
    except Exception:
        log.warning("Supabase client creation failed")
        raise DatabaseError("Could not connect to the database. Please try again later.") from None


def apply_token(client, access_token: str) -> None:
    """Make PostgREST requests run as the signed-in user so RLS applies."""
    client.postgrest.auth(access_token)


def run(query: Any, action: str = "complete that action") -> list[dict]:
    """Execute a PostgREST query and return its rows, translating failures into DatabaseError."""
    try:
        result = query.execute()
        return list(result.data or [])
    except Exception as exc:
        code = str(getattr(exc, "code", "") or "")
        text = str(exc).lower()
        log.warning("Database error during '%s' (%s %s)", action, type(exc).__name__, code)
        if code == "PGRST301" or "jwt expired" in text or "jwt" in text and "expired" in text:
            raise SessionExpiredError("Your session has expired. Please log in again.") from None
        if code in ("42501", "PGRST116") or "row-level security" in text or "permission denied" in text:
            raise DatabaseError("You don't have permission to do that.") from None
        if any(k in text for k in ("connect", "timeout", "timed out", "network", "name or service")):
            raise DatabaseError("Can't reach the database right now. Please check your connection and try again.") from None
        raise DatabaseError(f"Couldn't {action}. Please try again.") from None


def first_row(rows: list[dict], action: str = "save that") -> dict:
    """The database confirmed the write only if it returned the row. Otherwise report failure (never claim success)."""
    if not rows:
        raise DatabaseError(f"Couldn't {action}: the database did not confirm the change. Please try again.")
    return rows[0]


def count_rows(client, table: str, **filters) -> int:
    """Exact row count for the current user (RLS limits it to their own rows)."""
    try:
        query = client.table(table).select("id", count="exact").limit(1)
        for column, value in filters.items():
            query = query.eq(column, value)
        return int(query.execute().count or 0)
    except Exception as exc:
        log.warning("Count failed on %s (%s)", table, type(exc).__name__)
        raise DatabaseError("Couldn't load your statistics. Please try again.") from None
