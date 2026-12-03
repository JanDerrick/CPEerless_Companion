"""Quiz generation and evaluation. Choice questions are graded in Python; free-response answers by the AI."""
from __future__ import annotations

import random
import re

from tools.base import ToolOutput
from utils import gemini_client as ai
from utils.helpers import QUESTION_TYPES
from utils.prompts import JSON_ONLY, system_prompt
from utils.validators import ValidationError, validate_message, validate_quiz

DIFFICULTIES = ["Easy", "Medium", "Hard"]


def generate_quiz(topic: str, *, n: int = 5, difficulty: str = "Medium", qtypes: list[str] | None = None,
                  source_text: str = "", level: str = "Intermediate") -> ToolOutput:
    topic = validate_message(topic, 300)
    n = max(1, min(int(n), 15))
    qtypes = [t for t in (qtypes or ["multiple_choice", "true_false", "identification"]) if t in QUESTION_TYPES] or ["multiple_choice"]
    source = (f"\nBase every question ONLY on this material:\n{source_text}\n" if source_text else "")
    prompt = f"""Create a {difficulty} quiz of exactly {n} questions on: <student_question>{topic}</student_question>{source}
Allowed question types (spread them): {', '.join(qtypes)}.
{JSON_ONLY}
Schema: {{"questions":[{{"type":"multiple_choice|identification|true_false|programming|debugging|logic|electronics|conceptual",
"topic":str,"question":str,"choices":[str,str,str,str],"answer_index":int,"answer":str|bool,"accepted":[str],
"explanation":str,"misconception":str,"example":str,"related_topic":str}}]}}
Rules: multiple_choice has 4 distinct choices and "answer_index" (0-3); true_false has boolean "answer"; every other type has a model
"answer" (and "accepted" alternatives for identification); code in questions goes in fenced blocks with \\n newlines; "explanation" says WHY the
answer is right; "misconception" says the typical wrong idea; "example" is a short illustration; "related_topic" is what to review.
Be factually and mathematically correct (double-check numbers, truth tables and code behaviour)."""
    questions, warnings = [], []
    for attempt in range(2):
        data = ai.generate_json(prompt if attempt == 0 else prompt + f"\nYour previous attempt had too few valid questions. Return exactly {n}.",
                                system=system_prompt(level))
        try:
            questions = validate_quiz(data, expected=n)
        except ValidationError:
            if attempt == 1:
                raise
            continue
        if len(questions) >= n:
            break
    if len(questions) < n:
        warnings.append(f"Only {len(questions)} of {n} requested questions were valid.")
    rng = random.Random(f"{topic}-{n}-{difficulty}")
    for q in questions:  # shuffle multiple-choice options so the answer is not always in the same slot
        if q["type"] == "multiple_choice":
            correct = q["choices"][q["answer_index"]]
            rng.shuffle(q["choices"])
            q["answer_index"] = q["choices"].index(correct)
    quiz = {"topic": topic, "difficulty": difficulty, "questions": questions}
    preview = [f"### {topic} · {difficulty} · {len(questions)} questions", ""]
    for i, q in enumerate(questions, 1):
        preview.append(f"**{i}. ({QUESTION_TYPES[q['type']]})** {q['question']}")
        preview += [f"   - {chr(65 + j)}. {c}" for j, c in enumerate(q.get("choices", []))]
    preview.append("\n_Answers are hidden. Open **Quiz and Practice** to take this quiz with scoring and explanations._")
    return ToolOutput("generate_quiz", f"Quiz: {topic[:50]}", "\n".join(preview), "Quiz", {"quiz": quiz}, warnings)


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9+#]+", " ", str(text).lower()).strip()


def grade_free_text(items: list[tuple[dict, str]], level: str) -> dict[str, dict]:
    """AI-grade free-response answers in ONE call. Returns {question_id: {correct, feedback}}."""
    payload = [{"id": q["id"], "type": q["type"], "question": q["question"], "model_answer": q.get("answer", ""),
                "student_answer": a} for q, a in items]
    prompt = f"""Grade these student answers against the model answers. Accept answers that are correct in substance even if worded differently.
<tool_data>{payload}</tool_data>
{JSON_ONLY}
Schema: {{"grades":[{{"id":str,"correct":bool,"feedback":str}}]}} (feedback: 1-2 kind sentences; if wrong, name the misconception)."""
    data = ai.generate_json(prompt, system=system_prompt(level))
    grades = {g["id"]: g for g in (data.get("grades") if isinstance(data, dict) else []) or []
              if isinstance(g, dict) and isinstance(g.get("correct"), bool) and "id" in g}
    if any(q["id"] not in grades for q, _ in items):
        raise ai.AIServiceError("I couldn't grade some of your written answers. Please press Submit again.", retryable=True)
    return grades


def evaluate_quiz(questions: list[dict], answers: dict, *, level: str = "Intermediate") -> dict:
    """Score a quiz. `answers` maps question id -> chosen index (choice questions) or text (free response)."""
    results, pending = {}, []
    for q in questions:
        given = answers.get(q["id"])
        base = {"id": q["id"], "question": q["question"], "type": q["type"], "explanation": q["explanation"],
                "misconception": q["misconception"], "example": q["example"], "related_topic": q["related_topic"] or q["topic"]}
        if "choices" in q:
            chosen = given if isinstance(given, int) and not isinstance(given, bool) and 0 <= given < len(q["choices"]) else None
            results[q["id"]] = {**base, "correct": chosen == q["answer_index"],
                                "your_answer": q["choices"][chosen] if chosen is not None else None,
                                "correct_answer": q["choices"][q["answer_index"]], "graded_by": "automatic"}
            continue
        text = str(given or "").strip()
        res = {**base, "your_answer": text or None, "correct_answer": q["answer"], "correct": False, "graded_by": "automatic"}
        if text and q["type"] == "identification" and _norm(text) in {_norm(a) for a in [q["answer"], *q.get("accepted", [])]}:
            res["correct"] = True
        elif text:
            pending.append((q, text))
        results[q["id"]] = res
    if pending:
        grades = grade_free_text(pending, level)
        for q, _ in pending:
            results[q["id"]].update(correct=grades[q["id"]]["correct"], graded_by="AI", feedback=str(grades[q["id"]].get("feedback", "")))
    ordered = [results[q["id"]] for q in questions]
    return {"results": ordered, "score": sum(r["correct"] for r in ordered), "total": len(ordered),
            "review_topics": topics_to_review(ordered)}


def topics_to_review(results: list[dict]) -> list[str]:
    seen, out = set(), []
    for r in results:
        topic = (r.get("related_topic") or "").strip()
        if not r["correct"] and topic and topic.lower() not in seen:
            seen.add(topic.lower())
            out.append(topic)
    return out
