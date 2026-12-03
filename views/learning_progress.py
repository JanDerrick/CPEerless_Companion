"""Learning Progress: simple, honest statistics (counts and averages, not a mastery measure)."""
from __future__ import annotations

import streamlit as st

from auth import session
from database import learning_progress
from utils.helpers import short_date
from views._common import show_error

LABELS = {"chat": "Chat", "saved_material": "Saved material", "quiz_completed": "Quiz completed", "quiz_generated": "Quiz created",
          "reviewer": "Reviewer", "electronics": "Electronics", "digital_logic": "Digital logic", "pdf_question": "PDF question",
          "pdf_summary": "PDF summary", "pdf_definitions": "PDF definitions", "pdf_formulas": "PDF formulas"}


def render() -> None:
    st.title("Learning Progress")
    st.caption("These are simple activity counts. They do not measure how well you have mastered a subject.")
    try:
        o = learning_progress.get_overview(session.get_db())
    except Exception as exc:
        show_error(exc)
        return
    a, b, c = st.columns(3)
    a.metric("Quizzes completed", o["quizzes_completed"])
    b.metric("Average quiz score", f"{o['average_score_pct']}%" if o["average_score_pct"] is not None else "—")
    c.metric("Saved materials", o["saved_materials"])
    st.subheader("Frequently studied topics")
    st.markdown("\n".join(f"- {t}" for t in o["frequent_topics"]) if o["frequent_topics"] else "_Nothing yet. Topics appear as you use the tools._")
    st.subheader("Recent learning activity")
    if not o["recent_activity"]:
        st.caption("No activity recorded yet.")
    for act in o["recent_activity"]:
        st.markdown(f"- {LABELS.get(act['activity_type'], act['activity_type'].replace('_', ' ').title())}: {act['topic'] or '—'} · {short_date(act['created_at'])}")
