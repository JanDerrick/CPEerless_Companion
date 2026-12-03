"""Login form."""
from __future__ import annotations

import streamlit as st

from auth import session
from database.client import DatabaseError
from utils.validators import ValidationError


def render() -> None:
    with st.form("login_form"):
        email = st.text_input("Email", key="login_email")
        password = st.text_input("Password", type="password", key="login_password")
        submitted = st.form_submit_button("Log in", type="primary", use_container_width=True)
    if submitted:
        try:
            with st.spinner("Signing you in..."):
                session.sign_in(email, password)
            st.rerun()
        except (ValidationError, session.AuthError, DatabaseError) as exc:
            st.error(getattr(exc, "user_message", None) or str(exc))
