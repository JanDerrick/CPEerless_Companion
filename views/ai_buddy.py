"""AI Learning Buddy: the main chat. Every message goes through the orchestrator."""
from __future__ import annotations

import streamlit as st

import config
from agents.orchestrator import Orchestrator
from agents.tool_registry import ToolContext
from auth import session
from database import conversations, messages
from database.client import DatabaseError
from utils.helpers import title_from_text
from utils.validators import ValidationError, validate_message
from views._common import activity_summary, goto, level_selector, record_activity, save_material, show_error, user_id


def _new_conversation() -> None:
    for key in ("buddy_conv", "buddy_msgs", "buddy_quiz", "buddy_failed"):
        st.session_state.pop(key, None)


def _follow_up(question: str) -> None:
    st.session_state["buddy_prefill"] = question


def _open_quiz() -> None:
    goto("Quiz and Practice", quiz_active=st.session_state["buddy_quiz"], quiz_result=None, quiz_saved_id=None)


def _persist(role: str, content: str, meta: dict, first_text: str) -> None:
    """Save a message. Failures are reported honestly; the chat keeps working without history."""
    db = session.get_db()
    try:
        if not st.session_state.get("buddy_conv"):
            conv = conversations.create_conversation(db, user_id(), title_from_text(first_text))
            st.session_state["buddy_conv"] = conv["id"]
        messages.add_message(db, st.session_state["buddy_conv"], user_id(), role, content, meta)
    except DatabaseError as exc:
        st.session_state["buddy_notice"] = f"This message could not be saved to your history ({exc.user_message}). The chat continues without saving."


def _handle(prompt: str, level: str) -> None:
    try:
        text = validate_message(prompt)
    except ValidationError as exc:
        show_error(exc)
        return
    st.session_state.pop("buddy_failed", None)
    msgs = st.session_state.setdefault("buddy_msgs", [])
    history = [{"role": m["role"], "content": m["content"]} for m in msgs[-config.HISTORY_TURNS:]]
    first_text = msgs[0]["content"] if msgs else text
    st.chat_message("user").markdown(text)
    ctx = ToolContext(level=level, history=history, documents=st.session_state.get("doc_store"), db=session.get_db(), user_id=user_id())
    with st.chat_message("assistant"):
        with st.status("Working on it…", expanded=False) as status:
            try:
                result = Orchestrator().run(text, ctx, progress=lambda m: status.update(label=m))
            except Exception as exc:  # the orchestrator reports tool errors itself; this is a last-resort guard
                status.update(label="Something went wrong", state="error")
                show_error(exc)
                return
            answered = any(o.tool != "save_learning_output" for o in result.outputs) or result.blocked
            status.update(label="Done" if answered else "Could not answer", state="complete" if answered else "error")
    if not answered:   # nothing useful was produced: show the problem, but do NOT store it as an assistant reply
        st.session_state["buddy_failed"] = {"q": text, "errors": result.errors or ["No answer was produced."]}
        st.rerun()
    events = [{"step": e.step, "detail": e.detail, "status": e.status} for e in result.activity]
    first = next((o for o in result.outputs if o.tool != "save_learning_output"), None)
    meta = {"activity": events, "output_type": first.output_type if first else "Concept Explanation",
            "title": first.title if first else "", "follow_ups": result.follow_ups}
    msgs.append({"role": "user", "content": text, "meta": {}})
    msgs.append({"role": "assistant", "content": result.text, "meta": meta})
    for out in result.outputs:
        if "quiz" in out.data:
            st.session_state["buddy_quiz"] = out.data["quiz"]
    _persist("user", text, {}, first_text)
    _persist("assistant", result.text, meta, first_text)
    if not result.blocked:
        record_activity("chat", title_from_text(text, 80), {"tools": [e["step"] for e in events]})
    st.rerun()


def render() -> None:
    st.title("AI Learning Buddy")
    top = st.columns([2, 1])
    with top[0]:
        level = level_selector("buddy")
    top[1].button("➕ New conversation", on_click=_new_conversation, key="buddy_new")
    st.caption("Ask about programming, electronics, digital logic, architecture and more. Paste code in a ``` block and I'll analyze it. "
               "Ask for several things at once (e.g. “explain, find errors, and give me 3 practice problems”).")

    if notice := st.session_state.pop("buddy_notice", None):
        st.warning(notice)
    msgs = st.session_state.get("buddy_msgs", [])
    for i, m in enumerate(msgs):
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
            if m["role"] == "assistant":
                activity_summary(m["meta"].get("activity", []))
                if st.button("💾 Save this answer", key=f"buddy_save_{i}"):
                    title = m["meta"].get("title") or title_from_text(m["content"], 60)
                    save_material(m["meta"].get("output_type", "Concept Explanation"), title, m["content"])
    if failed := st.session_state.get("buddy_failed"):
        with st.chat_message("user"):
            st.markdown(failed["q"])
        with st.chat_message("assistant"):
            st.error("I couldn't answer that just now.\n\n" + "\n".join(f"- {e}" for e in failed["errors"]))
            st.caption("This question was not added to your history. Try again in a moment.")
            st.button("🔁 Try again", key="buddy_retry", on_click=_follow_up, args=(failed["q"],))
    if msgs and msgs[-1]["role"] == "assistant":
        for j, q in enumerate(msgs[-1]["meta"].get("follow_ups", [])[:3]):
            st.button(f"↪ {q}", key=f"buddy_fu_{len(msgs)}_{j}", on_click=_follow_up, args=(q,))
        if st.session_state.get("buddy_quiz"):
            st.button("📝 Take this quiz now", key="buddy_take_quiz", on_click=_open_quiz, type="primary")

    prefill = st.session_state.pop("buddy_prefill", None)
    prompt = st.chat_input("Ask a Computer Engineering question…") or prefill
    if prompt:
        _handle(prompt, level)
