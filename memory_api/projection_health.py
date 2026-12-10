"""Doctor checks for scoped task/preference projection provenance."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from .boundary import boundary_from_refs, complete_boundary_refs

VALID_SCOPES = {"project", "workspace", "agent", "team", "global"}
VALID_PRIVACY = {"project_only", "linked_projects", "shared_team", "public_reference"}
VALID_ORIGINS = {"legacy", "explicit", "source_derived", "reviewed_migration"}
PROJECTION_TABLES = {"tasks", "preferences", "write_audits", "sources"}
BOUNDARY_COLUMNS = {
    "boundary_scope_type", "boundary_privacy", "boundary_project_id",
    "boundary_workspace_id", "boundary_agent_id", "boundary_origin",
}
SAMPLE_LIMIT = 20


def projection_boundary_health(conn: sqlite3.Connection) -> dict[str, Any]:
    missing = missing_columns(conn)
    if missing:
        return unavailable_health(missing)
    invalid = invalid_projection_rows(conn)
    mismatched = source_boundary_mismatches(conn)
    duplicate = duplicate_preferences(conn)
    audit = invalid_audits(conn)
    ok = not invalid and not mismatched and not duplicate and not audit
    return {
        "ok": ok,
        "available": True,
        "invalid_rows_count": len(invalid),
        "source_mismatch_count": len(mismatched),
        "duplicate_preferences_count": len(duplicate),
        "invalid_audits_count": len(audit),
        "invalid_rows": invalid[:SAMPLE_LIMIT],
        "source_mismatches": mismatched[:SAMPLE_LIMIT],
        "duplicate_preferences": duplicate[:SAMPLE_LIMIT],
        "invalid_audits": audit[:SAMPLE_LIMIT],
        "missing_columns": [],
    }


def missing_columns(conn: sqlite3.Connection) -> list[str]:
    missing: list[str] = []
    tables = {row["name"] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for table in sorted(PROJECTION_TABLES - tables):
        missing.append(table)
    for table in ("tasks", "preferences"):
        columns = table_columns(conn, table)
        missing.extend(f"{table}.{column}" for column in sorted(BOUNDARY_COLUMNS - columns))
    audit_columns = table_columns(conn, "write_audits")
    missing.extend(
        f"write_audits.{column}"
        for column in sorted({"source_id", "boundary_json"} - audit_columns)
    )
    return missing


def table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    try:
        return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
    except sqlite3.OperationalError:
        return set()


def invalid_projection_rows(conn: sqlite3.Connection) -> list[str]:
    problems: list[str] = []
    for table in ("tasks", "preferences"):
        for row in conn.execute(boundary_select(table)):
            reason = invalid_boundary_reason(row)
            if reason:
                problems.append(f"{table}:{row['id']}:{reason}")
    return problems


def boundary_select(table: str) -> str:
    return f"""
    SELECT id, source_id, boundary_scope_type, boundary_privacy,
           boundary_project_id, boundary_workspace_id, boundary_agent_id,
           boundary_origin FROM {table} ORDER BY id
    """


def invalid_boundary_reason(row: sqlite3.Row) -> str:
    if row["boundary_scope_type"] not in VALID_SCOPES:
        return "invalid_scope"
    if row["boundary_privacy"] not in VALID_PRIVACY:
        return "invalid_privacy"
    if row["boundary_origin"] not in VALID_ORIGINS:
        return "invalid_origin"
    if row["boundary_privacy"] == "project_only" and not row["boundary_project_id"]:
        return "missing_project_id"
    if row["boundary_origin"] != "legacy" and not row["source_id"]:
        return "missing_source"
    return ""


def source_boundary_mismatches(conn: sqlite3.Connection) -> list[str]:
    problems: list[str] = []
    for table in ("tasks", "preferences"):
        for row in conn.execute(boundary_select(table)):
            if row["boundary_origin"] == "legacy" or not row["source_id"]:
                continue
            refs = source_refs(conn, str(row["source_id"]))
            if not complete_boundary_refs(refs) or row_boundary(row) != source_boundary(refs):
                problems.append(f"{table}:{row['id']}")
    return problems


def source_refs(conn: sqlite3.Connection, source_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT external_refs_json FROM sources WHERE id = ?", (source_id,)).fetchone()
    if not row:
        return {}
    try:
        value = json.loads(str(row["external_refs_json"] or "{}"))
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def row_boundary(row: sqlite3.Row) -> tuple[str, str, str, str, str]:
    return (
        str(row["boundary_scope_type"]), str(row["boundary_privacy"]),
        str(row["boundary_project_id"]), str(row["boundary_workspace_id"]),
        str(row["boundary_agent_id"]),
    )


def source_boundary(refs: dict[str, Any]) -> tuple[str, str, str, str, str]:
    boundary = boundary_from_refs(refs)
    return (
        boundary.scope_type, boundary.privacy, boundary.project_id,
        boundary.workspace_id, boundary.agent_id,
    )


def duplicate_preferences(conn: sqlite3.Connection) -> list[str]:
    sql = """
    SELECT actor, key, boundary_scope_type, boundary_privacy,
           boundary_project_id, boundary_workspace_id, boundary_agent_id,
           COUNT(*) AS count
    FROM preferences
    GROUP BY actor, key, boundary_scope_type, boundary_privacy,
             boundary_project_id, boundary_workspace_id, boundary_agent_id
    HAVING COUNT(*) > 1
    """
    return [f"{row['actor']}:{row['key']}:{row['boundary_project_id']}" for row in conn.execute(sql)]


def invalid_audits(conn: sqlite3.Connection) -> list[str]:
    problems: list[str] = []
    sql = """
    SELECT id, record_type, source_id, boundary_json FROM write_audits
    WHERE record_type IN ('task', 'preference') ORDER BY id
    """
    for row in conn.execute(sql):
        try:
            boundary = json.loads(str(row["boundary_json"] or "{}"))
        except json.JSONDecodeError:
            boundary = None
        if not isinstance(boundary, dict):
            problems.append(f"{row['id']}:invalid_boundary_json")
        elif boundary and not row["source_id"]:
            problems.append(f"{row['id']}:missing_source")
    return problems


def unavailable_health(missing: list[str]) -> dict[str, Any]:
    return {
        "ok": False,
        "available": False,
        "invalid_rows_count": 0,
        "source_mismatch_count": 0,
        "duplicate_preferences_count": 0,
        "invalid_audits_count": 0,
        "invalid_rows": [],
        "source_mismatches": [],
        "duplicate_preferences": [],
        "invalid_audits": [],
        "missing_columns": missing,
    }
