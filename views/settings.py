"""Account settings: display name, password, privacy notes."""
from __future__ import annotations

import streamlit as st

from auth import session
from database import profiles
from utils.validators import ValidationError, validate_display_name
from views._common import show_error, user_id


def render() -> None:
    st.title("Account Settings")
    user = session.current_user()
    st.markdown(f"**Email:** {user.get('email', '')}")
    with st.form("name_form"):
        name = st.text_input("Display name", value=user.get("display_name", ""))
        if st.form_submit_button("Save name"):
            try:
                clean = validate_display_name(name)
                profiles.update_display_name(session.get_db(), user_id(), clean)
                st.session_state["auth_user"]["display_name"] = clean
                st.success("Display name updated.")
            except Exception as exc:
                show_error(exc)
    with st.form("password_form"):
        new = st.text_input("New password (at least 8 characters)", type="password")
        again = st.text_input("Repeat new password", type="password")
        if st.form_submit_button("Change password"):
            try:
                if new != again:
                    raise ValidationError("The two passwords do not match.")
                session.change_password(new)
                st.success("Password changed.")
            except (ValidationError, session.AuthError) as exc:
                st.error(str(exc))
            except Exception as exc:
                show_error(exc)
    st.subheader("Your data")
    st.markdown("- Conversations, saved materials and quiz results are visible **only to you** (database Row Level Security).\n"
                "- Uploaded PDFs are never stored. They exist in this browser session only.\n"
                "- You can delete conversations (Chat History) and saved items (My Saved Materials) at any time.\n"
                "- To delete your whole account, contact your administrator.")
    if st.button("Log out", key="settings_logout"):
        session.sign_out("You have been logged out.")
        st.rerun()
