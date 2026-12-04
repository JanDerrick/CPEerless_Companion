"""Chat History: reopen or delete past conversations."""
from __future__ import annotations

import streamlit as st

from auth import session
from database import conversations, messages
from utils.helpers import short_date
from views._common import goto, show_error


def _open(conv_id: str) -> None:
    try:
        rows = messages.get_messages(session.get_db(), conv_id)
    except Exception as exc:
        st.session_state["flash_err"] = exc
        return
    msgs = [{"role": r["role"], "content": r["content"], "meta": r.get("metadata") or {}} for r in rows if r["role"] in ("user", "assistant")]
    if not msgs:
        st.session_state["flash_info"] = "That conversation has no saved messages, so there is nothing to open. You can delete it."
        return
    goto("AI Learning Buddy", buddy_conv=conv_id, buddy_msgs=msgs)


def _delete(conv_id: str) -> None:
    try:
        conversations.delete_conversation(session.get_db(), conv_id)
        if st.session_state.get("buddy_conv") == conv_id:
            st.session_state.pop("buddy_conv", None)
            st.session_state.pop("buddy_msgs", None)
        st.session_state["flash_ok"] = "Conversation deleted."
    except Exception as exc:
        st.session_state["flash_err"] = exc


def render() -> None:
    st.title("Chat History")
    if msg := st.session_state.pop("flash_ok", None):
        st.success(msg)
    if msg := st.session_state.pop("flash_info", None):
        st.info(msg)
    if err := st.session_state.pop("flash_err", None):
        show_error(err)
    try:
        convs = conversations.list_conversations(session.get_db(), limit=100)
    except Exception as exc:
        show_error(exc)
        return
    if not convs:
        st.info("No conversations yet. Start one in the AI Learning Buddy.")
        return
    for c in convs:
        cols = st.columns([5, 1, 1])
        cols[0].markdown(f"**{c['title']}**")
        cols[0].caption(short_date(c["updated_at"]))
        cols[1].button("Open", key=f"ch_open_{c['id']}", on_click=_open, args=(c["id"],))
        cols[2].button("Delete", key=f"ch_del_{c['id']}", on_click=_delete, args=(c["id"],))
