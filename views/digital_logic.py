"""Digital Logic and Computer Architecture tutor + deterministic Boolean lab and number-system converter."""
from __future__ import annotations

import streamlit as st

from tools import digital_logic
from utils.guardrails import check_user_text
from utils.validators import ValidationError
from views._common import keep, level_selector, record_activity, render_output, show_error


def _tutor(level: str) -> None:
    domain = st.radio("Area", ["digital_logic", "architecture"], horizontal=True, key="dl_domain",
                      format_func=lambda d: "Digital logic" if d == "digital_logic" else "Computer organisation & architecture")
    question = st.text_area("Your question", height=130, key="dl_question",
                            placeholder="e.g. How does a JK flip-flop avoid the invalid state of an SR latch?")
    if st.button("Ask the tutor", type="primary", key="dl_go"):
        try:
            guard = check_user_text(question)
            if not guard.allowed:
                raise ValidationError(guard.message)
            with st.spinner("Thinking…"):
                st.session_state["dl_result"] = digital_logic.answer_logic_question(question, level, domain=domain)
            record_activity("digital_logic", question[:100], {"domain": domain})
        except Exception as exc:
            show_error(exc)
    if out := st.session_state.get("dl_result"):
        render_output(out, "dl")


def _lab(level: str) -> None:
    st.caption("Type an expression using A–Z, `+` (OR), `*` or adjacent letters (AND), `'` or `!` (NOT), `^` (XOR); words like NAND, NOR, XNOR also work.")
    st.session_state.setdefault("dl_expr", "A'B + AB'")
    expr = st.text_input("Boolean expression", key="dl_expr")
    try:
        result = digital_logic.analyze_expression(expr)
    except ValidationError as exc:
        st.warning(str(exc))
        return
    st.markdown("**Truth table** (computed by the app, not the AI)")
    st.markdown(result["table_md"])
    st.markdown(f"**Minimal sum-of-products:** `F = {result['sop']}`")
    if result["kmap_md"]:
        st.markdown("**Karnaugh map**")
        st.markdown(result["kmap_md"])
    if st.button("Explain these steps with the tutor", key="dl_explain"):
        try:
            with st.spinner("Writing the explanation…"):
                st.session_state["dl_lab_out"] = digital_logic.explain_expression(expr, level)
        except Exception as exc:
            show_error(exc)
    if out := st.session_state.get("dl_lab_out"):
        render_output(out, "dl_lab")


def _numbers() -> None:
    c1, c2, c3 = st.columns([2, 1, 1])
    st.session_state.setdefault("dl_num", "1011")
    value = c1.text_input("Number", key="dl_num")
    src = c2.selectbox("From base", [2, 8, 10, 16], index=0, key="dl_from")
    dst = c3.selectbox("To base", [2, 8, 10, 16], index=2, key="dl_to")
    try:
        r = digital_logic.convert_number(value, src, dst)
    except ValidationError as exc:
        st.warning(str(exc))
        return
    st.success(f"{r['input']} (base {src}) = **{r['result']}** (base {dst})  ·  decimal value {r['decimal']}")
    for step in r["steps"]:
        st.markdown(step)


def render() -> None:
    keep("dl_question", "dl_expr", "dl_num", "dl_domain")
    st.title("Digital Logic and Architecture")
    level = level_selector("logic")
    tutor, lab, numbers = st.tabs(["Ask the tutor", "Boolean lab", "Number systems"])
    with tutor:
        _tutor(level)
    with lab:
        _lab(level)
    with numbers:
        _numbers()
