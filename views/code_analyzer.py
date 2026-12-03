"""Code Analyzer workspace (highest-priority module). Code is analysed, never executed."""
from __future__ import annotations

import streamlit as st

from agents.orchestrator import Orchestrator
from agents.tool_registry import ToolContext
from auth import session
from tools import code_analyzer, code_debugger, code_improver, code_tracer
from tools.base import ToolOutput
from utils.guardrails import check_code_submission, check_user_text
from utils.helpers import CODE_HIGHLIGHT, LANGUAGES
from utils.validators import ValidationError, validate_code
from views._common import activity_summary, keep, level_selector, record_activity, save_button, show_error, user_id

MODES = ["Explain My Code", "Debug My Code", "Trace My Code", "Improve My Code", "Teach Me This Concept", "Generate Practice Problems"]
STATE = ("ca_code", "ca_lang", "ca_mode", "ca_extra", "ca_lines", "ca_count")


def _clear() -> None:
    for key in ("ca_code", "ca_extra", "ca_result", "ca_chat"):
        st.session_state.pop(key, None)
    st.session_state["ca_code"] = ""


def _analyze(mode: str, code: str, lang: str, level: str, extra: str) -> ToolOutput:
    guard = check_user_text(extra, has_context=True)
    if not guard.allowed:
        raise ValidationError(guard.message)
    check_code_submission(code)                      # code is never rejected for resembling blocked words
    if mode == "Teach Me This Concept":
        if not extra.strip() and not code.strip():
            raise ValidationError("Type the concept you want to learn (or paste code that uses it).")
        return code_analyzer.teach_concept(extra, level, code=code, language=lang)
    code = validate_code(code, lang)
    if mode == "Explain My Code":
        return code_analyzer.explain_code(code, lang, level, question=extra, line_by_line=st.session_state.get("ca_lines", False))
    if mode == "Debug My Code":
        return code_debugger.debug_code(code, lang, level, focus=extra)
    if mode == "Trace My Code":
        return code_tracer.trace_code(code, lang, level, focus=extra)
    if mode == "Improve My Code":
        return code_improver.improve_code(code, lang, level, goal=extra)
    return code_analyzer.practice_problems(code, lang, level, count=st.session_state.get("ca_count", 3), concept=extra)


def _show_result(out: ToolOutput, lang: str) -> None:
    corrected, problems = out.data.get("corrected_code"), out.data.get("problems")
    tabs = st.tabs(["Analysis"] + (["Original vs. suggested code"] if corrected else []) + (["Practice with hints"] if problems else []))
    with tabs[0]:
        for w in out.warnings:
            st.warning(w)
        st.markdown(out.content)
    i = 1
    if corrected:
        with tabs[i]:
            st.caption("Your original is never changed. Compare, understand each difference, then decide what to use. (Use the copy icon on a code block.)")
            left, right = st.columns(2)
            left.markdown("**Your original**")
            left.code(out.data.get("original_code", ""), language=CODE_HIGHLIGHT.get(lang), line_numbers=True)
            right.markdown("**Suggested**")
            right.code(corrected, language=CODE_HIGHLIGHT.get(lang), line_numbers=True)
        i += 1
    if problems:
        with tabs[i]:
            st.caption("Try each problem first. Open hints one at a time, and the solution last.")
            for n, p in enumerate(problems, 1):
                with st.expander(f"Problem {n}: {p['title']} ({p['difficulty']})", expanded=(n == 1)):
                    st.markdown(p["statement"])
                    for h, hint in enumerate(p["hints"], 1):
                        with st.expander(f"Hint {h}"):
                            st.markdown(hint)
                    if p["solution"]:
                        with st.expander("Show solution (try first!)"):
                            st.markdown(p["solution"])
                            if p["solution_explanation"]:
                                st.markdown(p["solution_explanation"])
    save_button(out, "ca", "💾 Save analysis")


def _followups(code: str, lang: str, level: str) -> None:
    st.subheader("Follow-up conversation")
    st.caption("Ask anything about this code, or several things at once, e.g. “trace it, then give me 2 practice problems”.")
    chat = st.session_state.setdefault("ca_chat", [])
    for m in chat:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
            activity_summary(m.get("activity", []))
    question = st.chat_input("Ask a follow-up about your code…", key="ca_followup")
    if not question:
        return
    st.chat_message("user").markdown(question)
    ctx = ToolContext(level=level, language=lang, code=code, history=[{"role": m["role"], "content": m["content"]} for m in chat[-8:]],
                      db=session.get_db(), user_id=user_id())
    with st.chat_message("assistant"):
        with st.status("Working on it…") as status:
            try:
                result = Orchestrator().run(question, ctx, progress=lambda m: status.update(label=m))
            except Exception as exc:
                status.update(label="Something went wrong", state="error")
                show_error(exc)
                return
            status.update(label="Done", state="complete")
    chat.append({"role": "user", "content": question})
    chat.append({"role": "assistant", "content": result.text,
                 "activity": [{"step": e.step, "detail": e.detail, "status": e.status} for e in result.activity]})
    st.rerun()


def render() -> None:
    keep(*STATE)
    st.title("Code Analyzer")
    st.info("🔒 Your code is **analysed, never executed** on our servers. Python syntax is checked with Python's parser; everything else is "
            "AI-assisted guidance, not compiler-verified.")
    c1, c2, c3 = st.columns(3)
    lang = c1.selectbox("Programming language", LANGUAGES, key="ca_lang")
    mode = c2.selectbox("Analysis mode", MODES, key="ca_mode")
    with c3:
        level = level_selector("code")

    code = st.text_area("Your source code", height=300, key="ca_code", placeholder="Paste your code here…")
    extra = st.text_input("Question or focus (optional)", key="ca_extra",
                          placeholder="e.g. I don't understand how the for loop works" if mode != "Teach Me This Concept" else "Which concept? e.g. pointers")
    if mode == "Explain My Code":
        st.checkbox("Explain every line", key="ca_lines")
    if mode == "Generate Practice Problems":
        st.session_state.setdefault("ca_count", 3)
        st.slider("Number of problems", 1, 6, key="ca_count")
    if code.strip():
        with st.expander("Preview with syntax highlighting (and copy button)"):
            st.code(code, language=CODE_HIGHLIGHT.get(lang), line_numbers=True)

    go, clear, _ = st.columns([1, 1, 4])
    analyze = go.button("Analyze", type="primary", key="ca_go")
    clear.button("Clear", on_click=_clear, key="ca_clear")
    if analyze:
        try:
            with st.spinner("Analyzing your code…"):
                out = _analyze(mode, code, lang, level, extra)
            st.session_state["ca_result"] = out
            st.session_state["ca_result_lang"] = lang
            st.session_state["ca_chat"] = []
            record_activity("code_" + mode.split()[0].lower(), f"{lang}: {mode}", {"language": lang})
        except Exception as exc:
            show_error(exc)
    if out := st.session_state.get("ca_result"):
        st.divider()
        _show_result(out, st.session_state.get("ca_result_lang", lang))
        if code.strip():
            st.divider()
            _followups(code, lang, level)
