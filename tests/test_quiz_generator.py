import pytest

from tools import quiz_generator as qg
from utils import gemini_client as ai
from utils.validators import ValidationError


def mc(n, correct=1):
    return {"type": "multiple_choice", "question": f"MC {n}", "choices": ["w", "x", "y", "z"], "answer_index": correct,
            "explanation": f"because {n}", "misconception": "mix-up", "example": "e.g.", "related_topic": f"Topic {n}"}


QUIZ_JSON = {"questions": [
    mc(1), {"type": "true_false", "question": "TF", "answer": False, "explanation": "no", "related_topic": "Logic"},
    {"type": "identification", "question": "ID", "answer": "Multiplexer", "accepted": ["mux"], "explanation": "selects", "related_topic": "Combinational"},
    {"type": "conceptual", "question": "Explain latch vs flip-flop", "answer": "edge triggered vs level sensitive", "explanation": "clocking", "related_topic": "Sequential"},
    {"type": "multiple_choice", "question": "broken", "choices": ["only one"], "answer_index": 0, "explanation": "x"}]}


def test_generate_quiz_returns_requested_count_and_shuffles_correctly(monkeypatch):
    monkeypatch.setattr(ai, "generate_json", lambda *a, **k: QUIZ_JSON)
    out = qg.generate_quiz("Digital logic", n=3, qtypes=["multiple_choice", "true_false", "identification"])
    qs = out.data["quiz"]["questions"]
    assert len(qs) == 3 and out.output_type == "Quiz" and not out.warnings
    first = qs[0]
    assert first["choices"][first["answer_index"]] == "x"             # shuffling kept the right answer right
    assert "because" not in out.content and "Multiplexer" not in out.content   # answers hidden in the preview


def test_generate_quiz_retries_then_warns_when_short(monkeypatch):
    calls = []

    def fake(*a, **k):
        calls.append(1)
        return {"questions": [mc(1)]}

    monkeypatch.setattr(ai, "generate_json", fake)
    out = qg.generate_quiz("Topic", n=4)
    assert len(calls) == 2 and len(out.data["quiz"]["questions"]) == 1 and out.warnings


def test_generate_quiz_fails_cleanly_on_invalid_structure(monkeypatch):
    monkeypatch.setattr(ai, "generate_json", lambda *a, **k: {"questions": [{"question": "", "explanation": ""}]})
    with pytest.raises(ValidationError):
        qg.generate_quiz("Topic", n=3)


@pytest.fixture
def questions():
    from utils.validators import validate_quiz
    return validate_quiz(QUIZ_JSON)


def test_choice_questions_are_graded_in_python_and_score_is_accurate(questions, monkeypatch):
    monkeypatch.setattr(ai, "generate_json", lambda *a, **k: {"grades": [{"id": "q4", "correct": True, "feedback": "good"}]})
    answers = {"q1": 1, "q2": 1, "q3": " mux ", "q4": "latches are level sensitive and flip-flops are edge triggered"}
    res = qg.evaluate_quiz(questions, answers)
    assert [r["correct"] for r in res["results"]] == [True, True, True, True]
    assert res["score"] == 4 and res["total"] == 4 and res["review_topics"] == []
    assert res["results"][3]["graded_by"] == "AI" and res["results"][0]["graded_by"] == "automatic"


def test_wrong_and_blank_answers_get_explanations_and_review_topics(questions, monkeypatch):
    monkeypatch.setattr(ai, "generate_json", lambda *a, **k: (_ for _ in ()).throw(AssertionError("nothing to grade by AI")))
    res = qg.evaluate_quiz(questions, {"q1": 0, "q2": 0, "q3": "", "q4": ""})
    assert res["score"] == 0
    wrong = res["results"][0]
    assert wrong["correct_answer"] == "x" and wrong["your_answer"] == "w" and wrong["explanation"] and wrong["misconception"] == "mix-up"
    assert res["results"][2]["your_answer"] is None
    assert res["review_topics"][:2] == ["Topic 1", "Logic"]


def test_unanswered_choice_question_is_incorrect(questions):
    res = qg.evaluate_quiz(questions[:2], {})
    assert res["score"] == 0 and res["results"][0]["your_answer"] is None


def test_incomplete_ai_grading_raises_instead_of_guessing(questions, monkeypatch):
    monkeypatch.setattr(ai, "generate_json", lambda *a, **k: {"grades": []})
    with pytest.raises(ai.AIServiceError):
        qg.evaluate_quiz(questions, {"q4": "some written answer"})
