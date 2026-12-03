"""Authentication + session handling on top of Supabase Auth (email/password).

The signed-in student's tokens live only in st.session_state (server-side). Each session owns its own Supabase
client, which carries the student's access token so Row Level Security applies to every query.
"""
from __future__ import annotations

import logging
import time

import streamlit as st

from database import profiles
from database.client import DatabaseError, apply_token, create_base_client
from utils.helpers import decode_jwt_claims
from utils.validators import ValidationError, validate_display_name, validate_email, validate_password

log = logging.getLogger(__name__)
REFRESH_MARGIN_SECONDS = 90


class AuthError(Exception):
    """Authentication failure with a student-safe message."""


def init_state() -> None:
    for key, default in (("auth_user", None), ("access_token", None), ("refresh_token", None), ("db", None), ("flash", None)):
        st.session_state.setdefault(key, default)


def is_authenticated() -> bool:
    return bool(st.session_state.get("auth_user") and st.session_state.get("db"))


def current_user() -> dict:
    return st.session_state.get("auth_user") or {}


def get_db():
    return st.session_state.get("db")


def _friendly(exc: Exception) -> AuthError:
    text = str(exc).lower()
    if "invalid login credentials" in text or "invalid_credentials" in text:
        return AuthError("Incorrect email or password.")
    if "email not confirmed" in text or "email_not_confirmed" in text:
        return AuthError("Please confirm your email first. Check your inbox for the confirmation link.")
    if "already registered" in text or "already been registered" in text or "user_already_exists" in text:
        return AuthError("An account with that email already exists. Try logging in instead.")
    if "password" in text and ("weak" in text or "least" in text or "short" in text):
        return AuthError("That password is too weak. Use at least 8 characters with a mix of letters and numbers.")
    if "rate limit" in text or "too many" in text or "over_email_send_rate_limit" in text:
        return AuthError("Too many attempts. Please wait a few minutes and try again.")
    if any(k in text for k in ("connect", "timeout", "network", "name or service")):
        return AuthError("Can't reach the login service. Please check your connection and try again.")
    log.warning("Auth error (%s)", type(exc).__name__)
    return AuthError("We couldn't complete that request. Please try again.")


def _store(client, session, user) -> None:
    apply_token(client, session.access_token)
    st.session_state.update(
        db=client, access_token=session.access_token, refresh_token=session.refresh_token,
        auth_user={"id": user.id, "email": user.email,
                   "display_name": ((user.user_metadata or {}).get("display_name") or (user.email or "").split("@")[0] or "Student")})
    try:  # prefer the profile's display name (the student may have changed it)
        profile = profiles.ensure_profile(client, user.id, st.session_state["auth_user"]["display_name"])
        st.session_state["auth_user"]["display_name"] = profile["display_name"]
    except DatabaseError:
        log.warning("Profile lookup failed after login")


def sign_in(email: str, password: str) -> None:
    email, password = validate_email(email), password or ""
    if not password:
        raise ValidationError("Please enter your password.")
    client = create_base_client()
    try:
        response = client.auth.sign_in_with_password({"email": email, "password": password})
    except Exception as exc:
        raise _friendly(exc) from None
    if not response.session or not response.user:
        raise AuthError("Login did not complete. Please try again.")
    _store(client, response.session, response.user)


def sign_up(email: str, password: str, display_name: str) -> str:
    """Create an account. Returns 'signed_in' or 'confirm_email' (when the project requires email confirmation)."""
    email, password, display_name = validate_email(email), validate_password(password), validate_display_name(display_name)
    client = create_base_client()
    try:
        response = client.auth.sign_up({"email": email, "password": password, "options": {"data": {"display_name": display_name}}})
    except Exception as exc:
        raise _friendly(exc) from None
    if response.session and response.user:
        _store(client, response.session, response.user)
        return "signed_in"
    return "confirm_email"


def sign_out(message: str | None = None) -> None:
    client = st.session_state.get("db")
    try:
        if client:
            client.auth.sign_out()
    except Exception:
        log.info("Sign-out call failed; clearing local session anyway")
    keep = {"flash": message}
    st.session_state.clear()
    st.session_state.update(keep)


def token_needs_refresh(access_token: str | None, now: float | None = None) -> bool:
    exp = decode_jwt_claims(access_token or "").get("exp")
    return not isinstance(exp, (int, float)) or exp - (now or time.time()) < REFRESH_MARGIN_SECONDS


def ensure_fresh_session() -> None:
    """Refresh the access token shortly before it expires; sign out gracefully if that fails."""
    if not is_authenticated() or not token_needs_refresh(st.session_state.get("access_token")):
        return
    client = st.session_state["db"]
    try:
        response = client.auth.refresh_session(st.session_state.get("refresh_token"))
        if not response.session:
            raise RuntimeError("no session")
        apply_token(client, response.session.access_token)
        st.session_state.update(access_token=response.session.access_token, refresh_token=response.session.refresh_token)
    except Exception:
        log.info("Token refresh failed; signing out")
        sign_out("Your session expired. Please log in again.")
        st.rerun()


def change_password(new_password: str) -> None:
    password = validate_password(new_password)
    try:
        st.session_state["db"].auth.update_user({"password": password})
    except Exception as exc:
        raise _friendly(exc) from None
