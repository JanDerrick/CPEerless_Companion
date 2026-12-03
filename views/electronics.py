"""Electronics and Hardware assistant (with optional circuit photo)."""
from __future__ import annotations

import streamlit as st

import config
from tools import electronics_assistant
from utils.guardrails import check_user_text
from utils.validators import ValidationError, validate_image_upload
from views._common import goto, keep, level_selector, record_activity, render_output, show_error


def _practice(topic: str) -> None:
    goto("Quiz and Practice", quiz_prefill={"topic": f"Electronics: {topic[:120]}", "types": ["electronics", "multiple_choice"]})


def render() -> None:
    keep("el_question", "el_mode")
    st.title("Electronics and Hardware")
    st.warning("⚠️ **Safety first:** disconnect power before inspecting or changing a circuit, and never work on mains-voltage wiring "
               "without proper training and supervision.")
    c1, c2 = st.columns(2)
    mode = c1.selectbox("What do you need?", electronics_assistant.MODES, key="el_mode")
    with c2:
        level = level_selector("electronics")
    question = st.text_area("Describe your question or problem", height=150, key="el_question",
                            placeholder="e.g. My ESP32 button reads HIGH all the time. Here is how I wired it…")
    photo = st.file_uploader("Optional: photo of your circuit (PNG, JPG or WEBP, max %d MB)" % config.MAX_IMAGE_MB,
                             type=["png", "jpg", "jpeg", "webp"], key="el_photo")
    if st.button("Ask", type="primary", key="el_go"):
        try:
            guard = check_user_text(question, has_context=photo is not None)
            if not guard.allowed:
                raise ValidationError(guard.message)
            image = None
            if photo is not None:
                data = photo.getvalue()
                image = (data, validate_image_upload(photo.name, data))
            with st.spinner("Thinking…"):
                st.session_state["el_result"] = electronics_assistant.answer_electronics(question, level, mode=mode, image=image)
            record_activity("electronics", question[:100], {"mode": mode, "image": image is not None})
        except Exception as exc:
            show_error(exc)
    if out := st.session_state.get("el_result"):
        st.divider()
        render_output(out, "el")
        if question.strip():
            st.button("📝 Generate practice questions on this", on_click=_practice, args=(question,), key="el_practice")
