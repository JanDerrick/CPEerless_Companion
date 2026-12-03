"""Quiz and Practice: generate, take (answers hidden until submit), grade, explain, record."""
from __future__ import annotations

import json
import uuid

import streamlit as st

from auth import session
from database import quiz_attempts, saved_outputs
from database.client import DatabaseError
from tools import quiz_generator
from utils.document_retrieval import build_context
from utils.guardrails import check_user_text
from utils.helpers import QUESTION_TYPES
from utils.validators import ValidationError
from views._common import keep, level_selector, record_activity, show_error, user_id

STATE = ("qz_topic", "qz_n", "qz_diff", "qz_types", "qz_source")


def _apply_prefill() -> None:
    pre = st.session_state.pop("quiz_prefill", None)
    if pre:
        st.session_state["qz_topic"] = pre.get("topic", "")
        st.session_state["qz_source"] = pre.get("source", "topic")
        if pre.get("types"):
            st.session_state["qz_types"] = [t for t in pre["types"] if t in QUESTION_TYPES]


def _reset() -> None:
    for key in ("quiz_active", "quiz_result", "quiz_saved_id", "quiz_status"):
        st.session_state.pop(key, None)


def _retake() -> None:
    quiz = st.session_state["quiz_active"]
    quiz["id"] = uuid.uuid4().hex[:8]                       # fresh widget keys -> blank answers
    for key in ("quiz_result", "quiz_status"):
        st.session_state.pop(key, None)


def _setup(level: str) -> None:
    st.session_state.setdefault("qz_n", 5)
    st.session_state.setdefault("qz_types", ["multiple_choice", "true_false", "identification"])
    docs = st.session_state.get("doc_store")
    has_docs = bool(docs and not docs.is_empty)
    topic = st.text_input("Topic", key="qz_topic", placeholder="e.g. Flip-flops and counters, C pointers, Ohm's law")
    c1, c2 = st.columns(2)
    c1.slider("Number of questions", 3, 15, key="qz_n")
    st.session_state.setdefault("qz_diff", "Medium")
    diff = c2.selectbox("Difficulty", quiz_generator.DIFFICULTIES, key="qz_diff")
    types = st.multiselect("Question types", list(QUESTION_TYPES), format_func=QUESTION_TYPES.get, key="qz_types")
    source = st.radio("Base the quiz on", ["topic", "documents"], horizontal=True, key="qz_source",
                      format_func=lambda s: "The topic above" if s == "topic" else "My uploaded PDFs", disabled=not has_docs)
    if not has_docs and source == "documents":
        source = "topic"
    if st.button("Generate quiz", type="primary", key="qz_go"):
        try:
            guard = check_user_text(topic or "x", has_context=has_docs)
            if not guard.allowed:
                raise ValidationError(guard.message)
            material = build_context(docs.sample(8000)) if source == "documents" else ""
            with st.spinner("Writing your quiz…"):
                out = quiz_generator.generate_quiz(topic or "Computer Engineering", n=st.session_state["qz_n"], difficulty=diff,
                                                   qtypes=types, source_text=material, level=level)
            for w in out.warnings:
                st.warning(w)
            quiz = out.data["quiz"]
            quiz["id"] = uuid.uuid4().hex[:8]
            st.session_state.update(quiz_active=quiz, quiz_result=None, quiz_saved_id=None)
            record_activity("quiz_generated", quiz["topic"], {"questions": len(quiz["questions"])})
            st.rerun()
        except Exception as exc:
            show_error(exc)


def _run(quiz: dict, level: str) -> None:
    st.subheader(f"{quiz['topic']} · {quiz['difficulty']}")
    st.caption("Answers and explanations stay hidden until you submit.")
    with st.form(f"quiz_form_{quiz['id']}"):
        answers: dict = {}
        for i, q in enumerate(quiz["questions"], 1):
            st.markdown(f"**{i}. {QUESTION_TYPES[q['type']]}**")
            st.markdown(q["question"])
            key = f"qa_{quiz['id']}_{q['id']}"
            if "choices" in q:
                answers[q["id"]] = st.radio("Your answer", range(len(q["choices"])), index=None, key=key, label_visibility="collapsed",
                                            format_func=lambda j, ch=q["choices"]: ch[j])
            else:
                answers[q["id"]] = st.text_area("Your answer", key=key, label_visibility="collapsed", height=90)
        submitted = st.form_submit_button("Submit quiz", type="primary")
    st.button("Discard this quiz", on_click=_reset, key="qz_discard")
    if not submitted:
        return
    try:
        with st.spinner("Grading…"):
            result = quiz_generator.evaluate_quiz(quiz["questions"], answers, level=level)
    except Exception as exc:
        show_error(exc)
        return
    try:   # the quiz-taking action itself authorises recording the attempt; we only report success if the DB confirms
        quiz_attempts.record_attempt(session.get_db(), user_id(), quiz, answers, result["score"], result["total"], st.session_state.get("quiz_saved_id"))
        st.session_state["quiz_status"] = ("success", "Your result was recorded in Learning Progress.")
    except DatabaseError as exc:
        st.session_state["quiz_status"] = ("warning", f"Your result could not be recorded ({exc.user_message}).")
    record_activity("quiz_completed", quiz["topic"], {"score": result["score"], "total": result["total"]})
    st.session_state["quiz_result"] = result
    st.rerun()


def _save_quiz(quiz: dict) -> None:
    try:
        row = saved_outputs.save_output(session.get_db(), user_id(), "Quiz", f"Quiz: {quiz['topic'][:60]}", json.dumps(quiz), {"topic": quiz["topic"]})
        st.session_state["quiz_saved_id"] = row["id"]
        st.success("Quiz saved to **My Saved Materials**.")
    except Exception as exc:
        show_error(exc)


def _results(quiz: dict, result: dict) -> None:
    score, total = result["score"], result["total"]
    st.subheader("Your results")
    st.metric("Score", f"{score}/{total}", f"{round(100 * score / total)}%")
    if status := st.session_state.get("quiz_status"):
        (st.success if status[0] == "success" else st.warning)(status[1])
    for i, r in enumerate(result["results"], 1):
        with st.expander(f"{'✅' if r['correct'] else '❌'} Question {i}", expanded=not r["correct"]):
            st.markdown(r["question"])
            st.markdown(f"**Your answer:** {r['your_answer'] or '_(no answer)_'}")
            st.markdown(f"**Correct answer:** {r['correct_answer']}")
            if r.get("feedback"):
                st.markdown(f"**Feedback:** {r['feedback']}")
            st.markdown(f"**Why:** {r['explanation']}")
            if not r["correct"]:
                if r["misconception"]:
                    st.markdown(f"**Common misconception:** {r['misconception']}")
                if r["example"]:
                    st.markdown(f"**Example:** {r['example']}")
            if r["related_topic"]:
                st.markdown(f"**Review:** {r['related_topic']}")
            if r["graded_by"] == "AI":
                st.caption("This written answer was graded by AI and may occasionally be wrong.")
    if result["review_topics"]:
        st.info("**Concepts to review:** " + ", ".join(result["review_topics"]))
    a, b, c = st.columns(3)
    if a.button("💾 Save this quiz", key="qz_save"):
        _save_quiz(quiz)
    b.button("🔁 Retake", on_click=_retake, key="qz_retake")
    c.button("➕ New quiz", on_click=_reset, key="qz_new")


def render() -> None:
    keep(*STATE)
    st.title("Quiz and Practice")
    level = level_selector("quiz")
    _apply_prefill()
    quiz, result = st.session_state.get("quiz_active"), st.session_state.get("quiz_result")
    if quiz and result:
        _results(quiz, result)
    elif quiz:
        _run(quiz, level)
    else:
        _setup(level)
