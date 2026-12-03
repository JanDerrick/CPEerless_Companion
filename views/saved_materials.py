"""My Saved Materials: browse, search, reopen and delete."""
from __future__ import annotations

import json
import uuid

import streamlit as st

from auth import session
from database import saved_outputs
from utils.helpers import OUTPUT_TYPES, short_date
from views._common import goto, show_error


def _take_quiz(content: str) -> None:
    quiz = json.loads(content)
    quiz["id"] = uuid.uuid4().hex[:8]
    goto("Quiz and Practice", quiz_active=quiz, quiz_result=None, quiz_saved_id=None)


def _delete(output_id: str) -> None:
    try:
        saved_outputs.delete_output(session.get_db(), output_id)
        st.session_state["flash_ok"] = "Deleted."
    except Exception as exc:
        st.session_state["flash_err"] = exc


def render() -> None:
    st.title("My Saved Materials")
    if msg := st.session_state.pop("flash_ok", None):
        st.success(msg)
    if err := st.session_state.pop("flash_err", None):
        show_error(err)
    c1, c2 = st.columns([1, 2])
    category = c1.selectbox("Category", ["All", *OUTPUT_TYPES], key="sm_cat")
    search = c2.text_input("Search", key="sm_search", placeholder="Search titles and content")
    try:
        items = saved_outputs.list_outputs(session.get_db(), category, search)
    except Exception as exc:
        show_error(exc)
        return
    if not items:
        st.info("No saved materials match. Use the 💾 buttons in the other tools to save explanations, analyses, quizzes and reviewers.")
        return
    for item in items:
        with st.expander(f"{item['title']} · {item['output_type']} · {short_date(item['created_at'])}"):
            if item["output_type"] == "Quiz":
                try:
                    quiz = json.loads(item["content"])
                    st.markdown(f"**{quiz.get('topic', 'Quiz')}** · {len(quiz.get('questions', []))} questions")
                    st.button("📝 Take this quiz", key=f"sm_take_{item['id']}", on_click=_take_quiz, args=(item["content"],))
                except (json.JSONDecodeError, TypeError):
                    st.warning("This quiz could not be opened.")
            else:
                st.markdown(item["content"])
                if item["metadata"].get("problems"):
                    st.caption("This item includes practice problems with hints.")
            st.download_button("⬇️ Download", item["content"], file_name=f"{item['title'][:40]}.md", key=f"sm_dl_{item['id']}")
            st.button("🗑️ Delete", key=f"sm_del_{item['id']}", on_click=_delete, args=(item["id"],))
