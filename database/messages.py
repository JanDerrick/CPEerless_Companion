"""Chat messages. Rows are only visible to the owner of the parent conversation (enforced by RLS)."""
from __future__ import annotations

from database.client import first_row, run

ROLES = ("user", "assistant", "system")


def add_message(client, conversation_id: str, user_id: str, role: str, content: str, metadata: dict | None = None) -> dict:
    if role not in ROLES:
        raise ValueError("unsupported message role")
    rows = run(client.table("messages").insert({"conversation_id": conversation_id, "user_id": user_id, "role": role,
                                                "content": content, "metadata": metadata or {}}), "save the message")
    return first_row(rows, "save the message")


def get_messages(client, conversation_id: str, limit: int = 500) -> list[dict]:
    return run(client.table("messages").select("id,role,content,metadata,created_at").eq("conversation_id", conversation_id)
               .order("created_at").limit(limit), "load the conversation")
