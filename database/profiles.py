"""Student profiles (one row per auth user, created by a database trigger)."""
from __future__ import annotations

from database.client import first_row, run


def get_profile(client, user_id: str) -> dict | None:
    rows = run(client.table("profiles").select("*").eq("id", user_id).limit(1), "load your profile")
    return rows[0] if rows else None


def ensure_profile(client, user_id: str, display_name: str) -> dict:
    """Return the profile, creating it if the signup trigger has not (e.g. an account that pre-dates the schema)."""
    profile = get_profile(client, user_id)
    if profile:
        return profile
    return first_row(run(client.table("profiles").insert({"id": user_id, "display_name": display_name}), "create your profile"),
                     "create your profile")


def update_display_name(client, user_id: str, display_name: str) -> dict:
    rows = run(client.table("profiles").update({"display_name": display_name}).eq("id", user_id), "update your profile")
    return first_row(rows, "update your profile")
