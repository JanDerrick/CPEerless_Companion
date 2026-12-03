"""Smoke tests: every page renders without an exception (database is mocked, no network, no AI calls)."""
import pathlib
from unittest.mock import MagicMock

import pytest
from streamlit.testing.v1 import AppTest

APP = str(pathlib.Path(__file__).resolve().parents[1] / "app.py")
PAGES = ["Dashboard", "AI Learning Buddy", "Code Analyzer", "Electronics and Hardware", "Digital Logic and Architecture",
         "PDF Learning Assistant", "Quiz and Practice", "Study Reviewer", "My Saved Materials", "Chat History",
         "Learning Progress", "Account Settings"]


def logged_in_app(page: str) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=30)
    at.session_state["auth_user"] = {"id": "user-1", "email": "s@example.com", "display_name": "Sam"}
    db = MagicMock()
    db.table.return_value.insert.return_value.execute.return_value = MagicMock(data=[{"id": "row-1", "title": "T"}])   # inserts are confirmed
    at.session_state["db"] = db
    at.session_state["access_token"] = "t"
    at.session_state["nav"] = page
    return at


def test_missing_configuration_shows_setup_help(monkeypatch):
    for name in ("GEMINI_API_KEY", "SUPABASE_URL", "SUPABASE_ANON_KEY"):
        monkeypatch.delenv(name, raising=False)
    import config
    monkeypatch.setattr(config, "get_setting", lambda name, default=None: default)
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    assert any("not configured" in e.value for e in at.error)


def test_login_screen_when_signed_out():
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    assert [t.label for t in at.tabs] == ["Log in", "Create account"]
    assert not at.sidebar.radio                                  # no navigation before login


def test_empty_login_submission_is_handled():
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.button[0].click().run()                                   # first form's submit button
    assert not at.exception and any("valid email" in e.value for e in at.error)


@pytest.mark.parametrize("page", PAGES)
def test_every_page_renders_for_a_signed_in_student(page):
    at = logged_in_app(page).run()
    assert not at.exception, [e.message for e in at.exception]
    assert at.sidebar.radio[0].value == page
    assert at.title and at.title[0].value


def test_dashboard_empty_state_and_navigation():
    at = logged_in_app("Dashboard").run()
    assert any("Welcome, Sam" in t.value for t in at.title)
    at.button(key="dash_code").click().run()
    assert at.sidebar.radio[0].value == "Code Analyzer" and not at.exception


def test_code_analyzer_empty_submission_shows_friendly_warning():
    at = logged_in_app("Code Analyzer").run()
    at.button(key="ca_go").click().run()
    assert not at.exception and any("paste some source code" in w.value.lower() for w in at.warning)


def test_code_analyzer_flow_with_mocked_ai(monkeypatch):
    from tools import code_analyzer
    from utils import gemini_client as ai
    monkeypatch.setattr(ai, "generate_text", lambda *a, **k: "\n".join(f"## {i}. {t}\nx" for i, t in enumerate(code_analyzer.EXPLAIN_SECTIONS, 1)))
    at = logged_in_app("Code Analyzer").run()
    at.text_area(key="ca_code").set_value("print('hi')").run()
    at.button(key="ca_go").click().run()
    assert not at.exception, [e.message for e in at.exception]
    assert [t.label for t in at.tabs][0] == "Analysis" and at.button(key="save_ca")


def test_boolean_lab_and_number_converter_render():
    at = logged_in_app("Digital Logic and Architecture").run()
    assert not at.exception
    assert any("A'B + AB'" in m.value for m in at.markdown)
    at.text_input(key="dl_expr").set_value("A +").run()
    assert not at.exception and at.warning


def test_chat_flow_end_to_end_with_mocked_ai(monkeypatch):
    from utils import gemini_client as ai
    monkeypatch.setattr(ai, "generate_text", lambda *a, **k: "A flip-flop stores one bit.\nFOLLOW_UPS: What is a latch? | Show a D flip-flop | Why edge triggered?")
    at = logged_in_app("AI Learning Buddy").run()
    at.chat_input[0].set_value("What is a flip-flop?").run()
    assert not at.exception, [e.message for e in at.exception]
    texts = [m.markdown[0].value for m in at.chat_message]
    assert texts[0] == "What is a flip-flop?" and "stores one bit" in texts[1] and "FOLLOW_UPS" not in texts[1]
    assert [b.label for b in at.button if b.label.startswith("↪")] == ["↪ What is a latch?", "↪ Show a D flip-flop", "↪ Why edge triggered?"]
    db = at.session_state["db"]
    inserted = [c.args[0]["role"] for c in db.table.return_value.insert.call_args_list if "role" in c.args[0]]
    assert inserted == ["user", "assistant"]                     # both messages were sent to the database layer
    assert not at.warning                                         # no "could not be saved" notice when the database confirmed


def test_chat_blocks_profanity_without_calling_the_ai(monkeypatch):
    from utils import gemini_client as ai
    monkeypatch.setattr(ai, "generate_text", lambda *a, **k: (_ for _ in ()).throw(AssertionError("AI must not be called")))
    at = logged_in_app("AI Learning Buddy").run()
    at.chat_input[0].set_value("this is bullshit, answer me").run()
    assert not at.exception and "respectful" in at.chat_message[1].markdown[0].value


def test_quiz_flow_generate_take_and_score(monkeypatch):
    from utils import gemini_client as ai
    q = lambda n: {"type": "multiple_choice", "question": f"Q{n}?", "choices": ["a", "b", "c", "d"], "answer_index": 0, "explanation": f"why {n}",  # noqa: E731
                   "misconception": "m", "example": "e", "related_topic": f"T{n}"}
    monkeypatch.setattr(ai, "generate_json", lambda *a, **k: {"questions": [q(1), q(2), q(3)]})
    at = logged_in_app("Quiz and Practice").run()
    at.text_input(key="qz_topic").set_value("Logic gates").run()
    at.button(key="qz_go").click().run()
    assert not at.exception, [e.message for e in at.exception]
    assert not any("why 1" in m.value for m in at.markdown)       # explanations hidden before submit
    quiz = at.session_state["quiz_active"]
    for i, (radio, q) in enumerate(zip(at.radio, quiz["questions"])):          # answer Q1 and Q2 correctly, Q3 wrongly
        radio.set_value(q["choices"][q["answer_index"] if i < 2 else (q["answer_index"] + 1) % 4])
    at.get("form_submit_button")[0].click().run()
    assert not at.exception, [e.message for e in at.exception]
    assert at.metric[0].label == "Score" and at.metric[0].value == "2/3"
    assert at.session_state["quiz_result"]["review_topics"] == ["T3"]
    inserts = [c.args[0] for c in at.session_state["db"].table.return_value.insert.call_args_list]
    attempt = next(i for i in inserts if "total_questions" in i)                 # the quiz_attempts row
    assert attempt["total_questions"] == 3 and attempt["score"] == 2 and attempt["user_id"] == "user-1"
    assert attempt["quiz_snapshot"]["topic"] == "Logic gates"
