"""Saved learning materials (only written when the student explicitly saves)."""
from __future__ import annotations

import re

from database.client import DatabaseError, first_row, run
from utils.helpers import OUTPUT_TYPES, truncate


def save_output(client, user_id: str, output_type: str, title: str, content: str, metadata: dict | None = None) -> dict:
    if output_type not in OUTPUT_TYPES:
        output_type = "Other Learning Materials"
    if not (content or "").strip():
        raise DatabaseError("There is nothing to save.")
    rows = run(client.table("saved_outputs").insert({"user_id": user_id, "output_type": output_type, "title": truncate(title, 120) or "Untitled",
                                                     "content": content, "metadata": metadata or {}}), "save this material")
    return first_row(rows, "save this material")


def list_outputs(client, output_type: str | None = None, search: str | None = None, limit: int = 100) -> list[dict]:
    query = client.table("saved_outputs").select("id,output_type,title,content,metadata,created_at").order("created_at", desc=True).limit(limit)
    if output_type and output_type != "All":
        query = query.eq("output_type", output_type)
    term = re.sub(r"[,()%*\\]", " ", (search or "")).strip()   # keep the PostgREST filter syntax safe
    if term:
        query = query.or_(f"title.ilike.%{term}%,content.ilike.%{term}%")
    return run(query, "load your saved materials")


def get_output(client, output_id: str) -> dict | None:
    rows = run(client.table("saved_outputs").select("*").eq("id", output_id).limit(1), "open that material")
    return rows[0] if rows else None


def delete_output(client, output_id: str) -> None:
    if not run(client.table("saved_outputs").delete().eq("id", output_id), "delete that material"):
        raise DatabaseError("That item could not be found (it may already be deleted).")
