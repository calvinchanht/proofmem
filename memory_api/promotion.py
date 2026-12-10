"""Promotion helpers for turning observations into canonical projections."""

from __future__ import annotations

from pathlib import Path

from .db import session


def ensure_observation_promotable(db_path: str | Path, observation_id: str) -> None:
    """Reject procedure candidates before any generic projection write occurs."""
    sql = """
    SELECT sources.channel FROM observations
    LEFT JOIN sources ON observations.source_id = sources.id
    WHERE observations.id = ?
    """
    with session(db_path) as conn:
        row = conn.execute(sql, (observation_id,)).fetchone()
    if row and row["channel"] == "procedure_candidate":
        raise ValueError("procedure candidates require dedicated procedure approval")


def observation_content(db_path: str | Path, observation_id: str) -> str:
    """Return observation content or raise a clear error."""
    with session(db_path) as conn:
        row = conn.execute("SELECT content FROM observations WHERE id = ?", (observation_id,)).fetchone()
    if not row:
        raise ValueError(f"observation not found: {observation_id}")
    return str(row["content"])


def current_project_summary(db_path: str | Path, name: str) -> tuple[str, str] | None:
    """Return current project id/summary if it exists."""
    with session(db_path) as conn:
        row = conn.execute("SELECT id, summary FROM projects WHERE name = ?", (name,)).fetchone()
    return (row["id"], row["summary"]) if row else None


def current_preference_value(db_path: str | Path, actor: str, key: str) -> tuple[str, str] | None:
    """Return current preference id/value if it exists."""
    sql = "SELECT id, value FROM preferences WHERE actor = ? AND key = ?"
    with session(db_path) as conn:
        row = conn.execute(sql, (actor, key)).fetchone()
    return (row["id"], row["value"]) if row else None


def promotion_reason(observation_id: str, reason: str) -> str:
    base = f"promoted from observation:{observation_id}"
    return f"{base}; {reason}" if reason else base
