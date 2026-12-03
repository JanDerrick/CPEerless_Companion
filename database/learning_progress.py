"""Learning activity log and simple statistics (counts, not mastery measures)."""
from __future__ import annotations

import logging
from collections import Counter

from database.client import DatabaseError, count_rows, run
from database.quiz_attempts import list_attempts
from utils.helpers import truncate

log = logging.getLogger(__name__)


def log_activity(client, user_id: str, activity_type: str, topic: str = "", details: dict | None = None) -> bool:
    """Best-effort activity logging. Returns False (and logs) on failure; never raises into the UI."""
    try:
        run(client.table("learning_activity").insert({"user_id": user_id, "activity_type": activity_type,
                                                       "topic": truncate(topic, 120), "details": details or {}}), "log your activity")
        return True
    except DatabaseError:
        log.warning("Could not log activity '%s'", activity_type)
        return False


def recent_activity(client, limit: int = 20) -> list[dict]:
    return run(client.table("learning_activity").select("activity_type,topic,created_at").order("created_at", desc=True).limit(limit),
               "load your activity")


def compute_stats(attempts: list[dict], activities: list[dict]) -> dict:
    """Pure function (easy to test): average quiz score and the most frequent study topics."""
    pct = [100 * a["score"] / a["total_questions"] for a in attempts if a.get("total_questions")]
    topics = Counter(a["topic"].strip().lower() for a in activities if (a.get("topic") or "").strip())
    return {"quizzes_completed": len(attempts), "average_score_pct": round(sum(pct) / len(pct), 1) if pct else None,
            "frequent_topics": [t for t, _ in topics.most_common(5)]}


def get_overview(client) -> dict:
    attempts = list_attempts(client, limit=200)
    activities = run(client.table("learning_activity").select("activity_type,topic,created_at").order("created_at", desc=True).limit(200),
                     "load your activity")
    stats = compute_stats(attempts, activities)
    stats.update(conversations=count_rows(client, "conversations"), saved_materials=count_rows(client, "saved_outputs"),
                 recent_activity=activities[:10], recent_attempts=attempts[:5])
    return stats
