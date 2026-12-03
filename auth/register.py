"""Registration form."""
from __future__ import annotations

import streamlit as st

from auth import session
from database.client import DatabaseError
from utils.guardrails import contains_profanity
from utils.validators import ValidationError


def render() -> None:
    with st.form("register_form"):
        name = st.text_input("Display name", key="reg_name")
        email = st.text_input("Email", key="reg_email")
        password = st.text_input("Password (at least 8 characters)", type="password", key="reg_password")
        confirm = st.text_input("Confirm password", type="password", key="reg_confirm")
        submitted = st.form_submit_button("Create account", type="primary", use_container_width=True)
    if not submitted:
        return
    try:
        if contains_profanity(name):
            raise ValidationError("Please choose a different display name.")
        if password != confirm:
            raise ValidationError("The two passwords do not match.")
        with st.spinner("Creating your account..."):
            result = session.sign_up(email, password, name)
        if result == "signed_in":
            st.rerun()
        else:
            st.success("Account created! Check your email and click the confirmation link, then log in.")
    except (ValidationError, session.AuthError, DatabaseError) as exc:
        st.error(getattr(exc, "user_message", None) or str(exc))
