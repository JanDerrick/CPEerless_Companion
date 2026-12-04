"""Shared UI helpers for all views (no database queries live in the view files themselves)."""
from __future__ import annotations

import json
import logging

import streamlit as st

import config
from agents.tool_registry import ToolArgumentError, ToolPrecondition
from auth import session
from database import learning_progress, saved_outputs
from database.client import DatabaseError, SessionExpiredError
from tools.base import ToolOutput
from utils import gemini_client as ai
from utils.validators import ValidationError

log = logging.getLogger(__name__)


def goto(page: str, **state) -> None:
    """Request navigation. app.py applies it before the sidebar radio is created. Call st.rerun() after it
    when used outside a button callback."""
    st.session_state["_goto"] = page
    st.session_state.update(state)


def keep(*keys: str) -> None:
    """Keep widget values alive when the student switches pages and comes back (Streamlit drops unrendered widgets)."""
    for key in keys:
        if key in st.session_state:
            st.session_state[key] = st.session_state[key]


def level_selector(where: str) -> str:
    current = st.session_state.get("level", "Beginner")
    choice = st.selectbox("Explanation level", config.LEVELS, index=config.LEVELS.index(current), key=f"level_{where}")
    st.session_state["level"] = choice
    return choice


def show_error(exc: Exception) -> None:
    """Show a friendly message for any failure. Never display raw exceptions or stack traces."""
    if isinstance(exc, SessionExpiredError):
        session.sign_out("Your session expired. Please log in again.")
        st.rerun()
    if isinstance(exc, (ai.AIServiceError, DatabaseError)):
        st.error(exc.user_message)
    elif isinstance(exc, (ValidationError, ToolPrecondition)):
        st.warning(str(exc))
    elif isinstance(exc, ToolArgumentError):
        st.error("That request could not be understood. Please rephrase it.")
    else:
        log.exception("Unexpected UI error")
        st.error("Something unexpected went wrong. Please try again.")


def user_id() -> str:
    return session.current_user().get("id", "")


def record_activity(activity_type: str, topic: str = "", details: dict | None = None) -> None:
    db = session.get_db()
    if db:
        learning_progress.log_activity(db, user_id(), activity_type, topic, details)


def save_material(output_type: str, title: str, content: str, metadata: dict | None = None) -> bool:
    """Save to the library and tell the student ONLY if the database confirmed it."""
    try:
        saved_outputs.save_output(session.get_db(), user_id(), output_type, title, content, metadata)
    except Exception as exc:
        show_error(exc)
        return False
    record_activity("saved_material", title, {"type": output_type})
    st.success("Saved to **My Saved Materials**.")
    return True


def save_button(output: ToolOutput, key: str, label: str = "💾 Save to my library") -> None:
    if st.button(label, key=f"save_{key}"):
        content = json.dumps(output.data["quiz"]) if "quiz" in output.data else output.content
        meta = {k: v for k, v in output.data.items() if k in ("mode", "language", "problems", "topic")}
        save_material(output.output_type, output.title, content, meta)


def render_output(output: ToolOutput, key: str, *, save: bool = True) -> None:
    for warning in output.warnings:
        st.warning(warning)
    st.markdown(output.content)
    if save:
        save_button(output, key)


def activity_summary(events: list[dict]) -> None:
    """Small 'what did CPEerless Companion do' panel so students can follow the agent's steps."""
    if not events:
        return
    icons = {"ok": "✅", "error": "⚠️", "skipped": "⏭️"}
    with st.expander("What CPEerless Companion did", expanded=False):
        for e in events:
            st.markdown(f"{icons.get(e['status'], '•')} **{e['step']}**: {e['detail']}")
