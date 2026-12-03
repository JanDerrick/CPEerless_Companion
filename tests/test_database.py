from unittest.mock import MagicMock

import pytest

from auth import session
from database import conversations, learning_progress, messages, profiles, saved_outputs
from database import client as dbc
from database.client import DatabaseError, SessionExpiredError


def fake_db(rows=None, raises=None):
    """A MagicMock that mimics the supabase-py chain: client.table(..).insert(..).execute()."""
    db = MagicMock()
    chain = db.table.return_value
    for name in ("select", "insert", "update", "delete", "eq", "order", "limit", "or_"):
        getattr(chain, name).return_value = chain
    if raises:
        chain.execute.side_effect = raises
    else:
        chain.execute.return_value = MagicMock(data=rows if rows is not None else [], count=len(rows or []))
    return db, chain


def test_save_output_inserts_under_the_given_user_and_validates_type():
    db, chain = fake_db([{"id": "1", "title": "T"}])
    saved_outputs.save_output(db, "user-1", "Not A Type", "T", "body", {"a": 1})
    payload = chain.insert.call_args.args[0]
    assert payload["user_id"] == "user-1" and payload["output_type"] == "Other Learning Materials" and payload["metadata"] == {"a": 1}
    with pytest.raises(DatabaseError):
        saved_outputs.save_output(db, "user-1", "Quiz", "T", "   ")


def test_search_term_is_sanitised_for_postgrest_filters():
    db, chain = fake_db([])
    saved_outputs.list_outputs(db, "Quiz", "loops,(evil)%*")
    assert chain.or_.call_args.args[0] == "title.ilike.%loops  evil%,content.ilike.%loops  evil%"
    chain.eq.assert_called_with("output_type", "Quiz")
    db2, chain2 = fake_db([])
    saved_outputs.list_outputs(db2, "All", "")
    chain2.or_.assert_not_called()


def test_messages_reject_unsupported_roles_and_use_conversation_id():
    db, chain = fake_db([{"id": "m"}])
    with pytest.raises(ValueError):
        messages.add_message(db, "c", "u", "admin", "hi")
    messages.add_message(db, "u", "c", "assistant", "hi", {"k": 1})
    assert chain.insert.call_args.args[0]["conversation_id"] == "u"


def test_delete_reports_missing_rows():
    db, _ = fake_db([])
    with pytest.raises(DatabaseError):
        conversations.delete_conversation(db, "nope")
    db2, _ = fake_db([{"id": "c"}])
    conversations.delete_conversation(db2, "c")


def test_errors_are_translated_without_leaking_internals():
    class Boom(Exception):
        def __init__(self, msg, code=""):
            super().__init__(msg)
            self.code = code

    cases = [(Boom("JWT expired", "PGRST301"), SessionExpiredError), (Boom("new row violates row-level security policy", "42501"), DatabaseError),
             (Boom("connection refused"), DatabaseError), (Boom("SELECT secret FROM users WHERE password='x'"), DatabaseError)]
    for exc, kind in cases:
        db, _ = fake_db(raises=exc)
        with pytest.raises(kind) as info:
            profiles.get_profile(db, "u")
        assert "secret" not in info.value.user_message and "SELECT" not in info.value.user_message


def test_activity_logging_never_raises_into_the_ui():
    db, _ = fake_db(raises=RuntimeError("down"))
    assert learning_progress.log_activity(db, "u", "chat", "topic") is False
    db2, chain = fake_db([{"id": "a"}])
    assert learning_progress.log_activity(db2, "u", "chat", "x" * 500) is True
    assert len(chain.insert.call_args.args[0]["topic"]) <= 120


def test_compute_stats_is_honest_and_accurate():
    stats = learning_progress.compute_stats(
        [{"score": 3, "total_questions": 4}, {"score": 1, "total_questions": 2}],
        [{"topic": "Pointers"}, {"topic": "pointers "}, {"topic": "Flip-flops"}, {"topic": ""}])
    assert stats == {"quizzes_completed": 2, "average_score_pct": 62.5, "frequent_topics": ["pointers", "flip-flops"]}
    assert learning_progress.compute_stats([], [])["average_score_pct"] is None


def test_privileged_anon_key_is_refused(monkeypatch):
    import base64
    import json
    import config

    def jwt(role):
        part = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()  # noqa: E731
        return f"{part({'alg': 'HS256'})}.{part({'role': role})}.sig"

    monkeypatch.setenv("SUPABASE_ANON_KEY", jwt("service_role"))
    assert config.anon_key_is_unsafe()
    with pytest.raises(DatabaseError):
        dbc.create_base_client()
    monkeypatch.setenv("SUPABASE_ANON_KEY", jwt("anon"))
    assert not config.anon_key_is_unsafe()
    monkeypatch.setenv("SUPABASE_ANON_KEY", "sb_secret_abcdefghijk")
    assert config.anon_key_is_unsafe()


def test_token_refresh_decision():
    import base64
    import json
    import time

    def token(exp):
        part = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()  # noqa: E731
        return f"{part({'alg': 'HS256'})}.{part({'exp': exp})}.sig"

    now = time.time()
    assert not session.token_needs_refresh(token(now + 3600), now)
    assert session.token_needs_refresh(token(now + 30), now)
    assert session.token_needs_refresh(token(now - 5), now)
    assert session.token_needs_refresh("garbage", now) and session.token_needs_refresh(None, now)


def test_auth_error_messages_are_friendly():
    cases = {"Invalid login credentials": "Incorrect email or password.", "Email not confirmed": "confirm your email",
             "User already registered": "already exists", "Password should be at least 6 characters": "too weak", "weird internal failure": "couldn't complete"}
    for raw, expected in cases.items():
        assert expected in str(session._friendly(Exception(raw)))


def test_unconfirmed_writes_are_reported_as_failures_not_successes():
    db, _ = fake_db([])           # the database "succeeds" but returns no row
    with pytest.raises(DatabaseError, match="did not confirm"):
        conversations.create_conversation(db, "u", "title")
    with pytest.raises(DatabaseError, match="did not confirm"):
        messages.add_message(db, "u", "c", "user", "hi")
    with pytest.raises(DatabaseError, match="did not confirm"):
        saved_outputs.save_output(db, "u", "Quiz", "T", "body")
