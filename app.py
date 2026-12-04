"""CPEerless Companion entry point:  streamlit run app.py

Why `views/` and not `pages/`: Streamlit auto-builds a public multipage menu from a `pages/` folder, which would bypass
our login gate. A custom `views/` package keeps every page behind authentication.
"""
from __future__ import annotations

import streamlit as st

import config
from utils.formatting import APP_CSS

st.set_page_config(page_title=config.APP_NAME, page_icon="🎓", layout="wide")
st.markdown(APP_CSS, unsafe_allow_html=True)

PAGE_NAMES = ["Dashboard", "AI Learning Buddy", "Code Analyzer", "Electronics and Hardware", "Digital Logic and Architecture",
              "PDF Learning Assistant", "Quiz and Practice", "Study Reviewer", "My Saved Materials", "Chat History",
              "Learning Progress", "Account Settings"]


def _load_pages() -> dict:
    from views import (ai_buddy, chat_history, code_analyzer, dashboard, digital_logic, electronics, learning_progress,
                       pdf_assistant, quizzes, reviewer, saved_materials, settings)
    modules = [dashboard, ai_buddy, code_analyzer, electronics, digital_logic, pdf_assistant, quizzes, reviewer,
               saved_materials, chat_history, learning_progress, settings]
    return dict(zip(PAGE_NAMES, modules))


def _config_problem() -> None:
    st.title(f"🎓 {config.APP_NAME}")
    missing = config.missing_config()
    if missing:
        st.error("The app is not configured yet. Missing settings: " + ", ".join(f"`{m}`" for m in missing))
        st.markdown("Add them to `.streamlit/secrets.toml` (local) or **App settings → Secrets** (Streamlit Community Cloud). "
                    "See `.streamlit/secrets.toml.example` and the README.")
    else:
        st.error("`SUPABASE_ANON_KEY` holds a privileged (service-role/secret) key. Use the **public anon/publishable key** only.")
    st.stop()


def _auth_screen() -> None:
    from auth import login, register

    st.title(f"🎓 {config.APP_NAME}")
    st.caption(config.APP_TAGLINE + " · learn to solve problems yourself, with a tutor beside you.")
    if flash := st.session_state.pop("flash", None):
        st.info(flash)
    left, mid, _ = st.columns([1, 1.4, 1])
    with mid:
        tab_login, tab_register = st.tabs(["Log in", "Create account"])
        with tab_login:
            login.render()
        with tab_register:
            register.render()
    st.stop()


def main() -> None:
    if config.missing_config() or config.anon_key_is_unsafe():
        _config_problem()
    from auth import session

    session.init_state()
    if not session.is_authenticated():
        _auth_screen()
    session.ensure_fresh_session()

    if target := st.session_state.pop("_goto", None):       # programmatic navigation (set by views.goto)
        st.session_state["nav"] = target
    st.session_state.setdefault("nav", PAGE_NAMES[0])
    st.session_state.setdefault("level", "Beginner")

    with st.sidebar:
        st.markdown(f"### 🎓 {config.APP_NAME}")
        st.caption(f"Signed in as **{session.current_user().get('display_name', 'Student')}**")
        st.radio("Navigate", PAGE_NAMES, key="nav", label_visibility="collapsed")
        st.divider()
        if st.button("Log out"):
            session.sign_out("You have been logged out.")
            st.rerun()
        st.caption("AI answers can contain mistakes. Verify important results with your instructor or textbook.")

    _load_pages()[st.session_state["nav"]].render()


main()
