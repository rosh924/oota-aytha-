"""Persistent user preference profile (SQLite ``user_profiles`` table, JSON column).

Saved preferences are *defaults*, not overrides: anything stated in the current message
wins, and the answer says which saved preferences were applied. Only explicit statements
are saved (e.g. "I'm Jain" -> diet), never guesses.
"""

from __future__ import annotations

import sqlite3

from pydantic import BaseModel, Field

from app.agent.state import AspectLit, DietLit


class UserProfile(BaseModel):
    user_id: str
    diet: DietLit | None = None
    campus: str | None = None
    priorities: list[AspectLit] = Field(default_factory=list)
    budget_per_meal: float | None = None
    recent_queries: list[str] = Field(default_factory=list)


def get_profile(conn: sqlite3.Connection, user_id: str) -> UserProfile:
    row = conn.execute("SELECT json FROM user_profiles WHERE user_id=?", (user_id,)).fetchone()
    if row is None:
        return UserProfile(user_id=user_id)
    return UserProfile.model_validate_json(row["json"])


def save_profile(conn: sqlite3.Connection, profile: UserProfile) -> None:
    profile.recent_queries = profile.recent_queries[-5:]
    conn.execute(
        "INSERT INTO user_profiles(user_id, json, updated_at) VALUES (?,?,datetime('now')) "
        "ON CONFLICT(user_id) DO UPDATE SET json=excluded.json, updated_at=excluded.updated_at",
        (profile.user_id, profile.model_dump_json()),
    )
    conn.commit()


def reset_profile(conn: sqlite3.Connection, user_id: str) -> None:
    conn.execute("DELETE FROM user_profiles WHERE user_id=?", (user_id,))
    conn.commit()
