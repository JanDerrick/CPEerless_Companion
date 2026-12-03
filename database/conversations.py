"""Chat conversations."""
from __future__ import annotations

from database.client import DatabaseError, first_row, run
from utils.helpers import truncate


def create_conversation(client, user_id: str, title: str) -> dict:
    rows = run(client.table("conversations").insert({"user_id": user_id, "title": truncate(title, 80) or "New conversation"}),
               "start a conversation")
    return first_row(rows, "start a conversation")


def list_conversations(client, limit: int = 50) -> list[dict]:
    return run(client.table("conversations").select("id,title,created_at,updated_at").order("updated_at", desc=True).limit(limit),
               "load your conversations")


def rename_conversation(client, conversation_id: str, title: str) -> dict:
    rows = run(client.table("conversations").update({"title": truncate(title, 80)}).eq("id", conversation_id), "rename the conversation")
    if not rows:
        raise DatabaseError("That conversation could not be found.")
    return rows[0]


def delete_conversation(client, conversation_id: str) -> None:
    rows = run(client.table("conversations").delete().eq("id", conversation_id), "delete the conversation")
    if not rows:
        raise DatabaseError("That conversation could not be found (it may already be deleted).")
