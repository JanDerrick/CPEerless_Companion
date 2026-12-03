"""Completed quiz attempts."""
from __future__ import annotations

from database.client import first_row, run


def record_attempt(client, user_id: str, quiz_snapshot: dict, answers: dict, score: int, total: int,
                   saved_output_id: str | None = None) -> dict:
    rows = run(client.table("quiz_attempts").insert({"user_id": user_id, "saved_output_id": saved_output_id, "quiz_snapshot": quiz_snapshot,
                                                     "answers": answers, "score": score, "total_questions": total}), "record your quiz result")
    return first_row(rows, "record your quiz result")


def list_attempts(client, limit: int = 50) -> list[dict]:
    return run(client.table("quiz_attempts").select("id,score,total_questions,completed_at,quiz_snapshot").order("completed_at", desc=True)
               .limit(limit), "load your quiz history")
