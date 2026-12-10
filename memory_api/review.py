"""Review-status transition and queue helpers."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .db import session
from .storage import audit_write

TABLES = {
    "observation": ("observations", "id", "content"),
    "event": ("events", "id", "summary"),
    "fact": ("facts", "id", "value"),
    "project": ("projects", "id", "summary"),
    "task": ("tasks", "id", "summary"),
    "preference": ("preferences", "id", "value"),
}

ALLOWED = {"unreviewed", "reviewed", "promoted", "rejected", "superseded", "forgotten"}


def set_review_status(db_path: str | Path, record_type: str, record_id: str, status: str, reason: str = "") -> None:
    if status not in ALLOWED:
        raise ValueError(f"unsupported review status: {status}")
    table, key, _ = table_for(record_type)
    with session(db_path) as conn:
        ensure_transition_allowed(conn, record_type, record_id, status)
        cursor = conn.execute(f"UPDATE {table} SET review_status = ? WHERE {key} = ?", (status, record_id))
        if cursor.rowcount == 0:
            raise ValueError(f"record not found: {record_type}:{record_id}")
        audit_write(conn, record_type, record_id, "set_review_status", reason=reason or status)


def ensure_transition_allowed(conn: Any, record_type: str, record_id: str, status: str) -> None:
    if record_type != "observation" or status not in {"reviewed", "promoted"}:
        return
    sql = """
    SELECT sources.channel FROM observations
    LEFT JOIN sources ON observations.source_id = sources.id
    WHERE observations.id = ?
    """
    row = conn.execute(sql, (record_id,)).fetchone()
    if row and row["channel"] == "procedure_candidate":
        raise ValueError("procedure candidates require dedicated procedure approval")


def review_queue(db_path: str | Path, status: str = "unreviewed", limit: int = 50, record_type: str = "") -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    types = [record_type] if record_type else list(TABLES)
    with session(db_path) as conn:
        for kind in types:
            rows.extend(review_rows(conn, kind, status, limit))
    return sorted(rows, key=lambda row: row["created_at"], reverse=True)[:limit]


def review_queue_markdown(rows: list[dict[str, Any]]) -> str:
    lines = ["# OTA-Memory review queue", ""]
    for kind, group in grouped(rows).items():
        lines.extend([f"## {kind}", ""])
        lines.extend(row_line(row) for row in group)
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def grouped(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        groups.setdefault(str(row["record_type"]), []).append(row)
    return groups


def row_line(row: dict[str, Any]) -> str:
    return f"- {row['id']} {row['review_status']}: {row['title']} — {row['body']}"


def review_rows(conn: Any, record_type: str, status: str, limit: int) -> list[dict[str, Any]]:
    table, key, body = table_for(record_type)
    title = title_expr(record_type)
    sql = f"SELECT {key} AS id, {title} AS title, {body} AS body, review_status, created_at FROM {table} WHERE review_status = ? LIMIT ?"
    return [decorate(record_type, row) for row in conn.execute(sql, (status, max(limit, 1))).fetchall()]


def decorate(record_type: str, row: Any) -> dict[str, Any]:
    data = dict(row)
    data["record_type"] = record_type
    return data


def title_expr(record_type: str) -> str:
    return {"observation": "'Observation'", "event": "event_type", "preference": "key", "fact": "predicate", "project": "name"}.get(record_type, "title")


def table_for(record_type: str) -> tuple[str, str, str]:
    if record_type not in TABLES:
        raise ValueError(f"unsupported review record type: {record_type}")
    return TABLES[record_type]
