"""Study Reviewer generator (from a topic, PDFs, a past conversation or saved materials)."""
from __future__ import annotations

import streamlit as st

from auth import session
from database import conversations, messages, saved_outputs
from tools import reviewer_generator
from utils.document_retrieval import build_context
from utils.guardrails import check_user_text
from utils.helpers import short_date, truncate
from utils.validators import ValidationError
from views._common import keep, level_selector, record_activity, render_output, show_error

SOURCES = ["A topic", "My uploaded PDFs", "A previous conversation", "Saved materials"]


def render() -> None:
    keep("rev_topic", "rev_source")
    st.title("Study Reviewer")
    level = level_selector("reviewer")
    if pre := st.session_state.pop("rev_prefill", None):
        st.session_state["rev_topic"] = pre.get("topic", "")
        st.session_state["rev_source"] = SOURCES[1] if pre.get("source") == "documents" else SOURCES[0]
    source = st.radio("Build the reviewer from", SOURCES, key="rev_source", horizontal=True)
    topic = st.text_input("Topic / title", key="rev_topic", placeholder="e.g. Pipelining and hazards")
    db, material, label = session.get_db(), "", ""
    try:
        if source == SOURCES[1]:
            docs = st.session_state.get("doc_store")
            if not docs or docs.is_empty:
                st.info("Upload a PDF in the PDF Learning Assistant first.")
            else:
                material, label = build_context(docs.sample(10000)), "uploaded PDF excerpts"
        elif source == SOURCES[2]:
            convs = conversations.list_conversations(db, 30)
            pick = st.selectbox("Conversation", convs, format_func=lambda c: f"{c['title']} · {short_date(c['updated_at'])}") if convs else None
            if pick:
                msgs = messages.get_messages(db, pick["id"])
                material, label = "\n".join(f"{m['role']}: {m['content']}" for m in msgs)[:14000], "conversation"
            else:
                st.info("You have no saved conversations yet.")
        elif source == SOURCES[3]:
            items = saved_outputs.list_outputs(db, limit=50)
            chosen = st.multiselect("Saved materials", items, format_func=lambda i: f"{i['title']} ({i['output_type']})") if items else []
            if not items:
                st.info("You have no saved materials yet.")
            material, label = "\n\n".join(f"## {i['title']}\n{truncate(i['content'], 3500)}" for i in chosen), "saved materials"
    except Exception as exc:
        show_error(exc)
    if st.button("Generate reviewer", type="primary", key="rev_go"):
        try:
            guard = check_user_text(topic, has_context=bool(material))
            if not guard.allowed:
                raise ValidationError(guard.message)
            if source != SOURCES[0] and not material.strip():
                raise ValidationError("Choose some material to build the reviewer from first.")
            with st.spinner("Building your reviewer…"):
                st.session_state["rev_result"] = reviewer_generator.generate_reviewer(topic or "Computer Engineering", level,
                                                                                      material=material, material_label=label)
            record_activity("reviewer", topic[:100], {"source": source})
        except Exception as exc:
            show_error(exc)
    if out := st.session_state.get("rev_result"):
        st.divider()
        render_output(out, "rev")
        st.download_button("⬇️ Download as Markdown", out.content, file_name="reviewer.md", mime="text/markdown", key="rev_dl")
