"""Dashboard: real data from the database only (no fabricated statistics)."""
from __future__ import annotations

import streamlit as st

from auth import session
from database import conversations, learning_progress, saved_outputs
from utils.helpers import SUGGESTED_TOPICS, short_date
from views._common import goto, show_error


def _topic_click(topic: str) -> None:
    goto("AI Learning Buddy", buddy_prefill=topic)


def render() -> None:
    user, db = session.current_user(), session.get_db()
    st.title(f"Welcome, {user.get('display_name', 'Student')}!")
    st.caption("Pick up where you left off, or start something new.")

    a, b, c = st.columns(3)
    a.button("💬 AI Learning Buddy", on_click=goto, args=("AI Learning Buddy",), type="primary", key="dash_buddy")
    b.button("🧑‍💻 Code Analyzer", on_click=goto, args=("Code Analyzer",), type="primary", key="dash_code")
    c.button("📝 Take a quiz", on_click=goto, args=("Quiz and Practice",), key="dash_quiz")

    try:
        overview = learning_progress.get_overview(db)
        recent_convs = conversations.list_conversations(db, limit=5)
        recent_saved = saved_outputs.list_outputs(db, limit=5)
    except Exception as exc:
        show_error(exc)
        overview, recent_convs, recent_saved = None, [], []

    if overview:
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Conversations", overview["conversations"])
        m2.metric("Saved materials", overview["saved_materials"])
        m3.metric("Quizzes completed", overview["quizzes_completed"])
        avg = overview["average_score_pct"]
        m4.metric("Average quiz score", f"{avg}%" if avg is not None else "—")
        if not (overview["conversations"] or overview["saved_materials"] or overview["quizzes_completed"]):
            st.info("Nothing here yet. Ask the AI Learning Buddy a question or paste code into the Code Analyzer to get started.")

    left, right = st.columns(2)
    with left:
        st.subheader("Recent conversations")
        if not recent_convs:
            st.caption("No conversations yet.")
        for conv in recent_convs:
            st.markdown(f"- **{conv['title']}** · {short_date(conv['updated_at'])}")
        st.subheader("Recent quiz results")
        attempts = (overview or {}).get("recent_attempts", [])
        if not attempts:
            st.caption("No quizzes completed yet.")
        for att in attempts:
            topic = (att.get("quiz_snapshot") or {}).get("topic", "Quiz")
            st.markdown(f"- {topic}: **{att['score']}/{att['total_questions']}** · {short_date(att['completed_at'])}")
    with right:
        st.subheader("Recently saved")
        if not recent_saved:
            st.caption("Nothing saved yet. Use the 💾 buttons to keep useful explanations.")
        for item in recent_saved:
            st.markdown(f"- **{item['title']}** _({item['output_type']})_ · {short_date(item['created_at'])}")
        st.subheader("Suggested topics")
        for i, topic in enumerate(SUGGESTED_TOPICS[:4]):
            st.button(topic, key=f"sugg_{i}", on_click=_topic_click, args=(topic,))
