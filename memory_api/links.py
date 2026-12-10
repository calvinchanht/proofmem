"""Read helpers for memory relationship links."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .db import session

LINK_SQL = """
SELECT id, source_record_type, source_record_id, link_type, target_record_type, target_record_id, reason, actor, created_at
FROM memory_links
"""

RECORD_QUERIES = {
    "observation": "SELECT id, 'Observation' AS title, content AS body, review_status FROM observations WHERE id = ?",
    "event": "SELECT id, event_type AS title, summary AS body, review_status FROM events WHERE id = ?",
    "project": "SELECT id, name AS title, summary AS body, review_status FROM projects WHERE id = ?",
    "task": "SELECT id, title, summary AS body, review_status FROM tasks WHERE id = ?",
    "preference": "SELECT id, key AS title, value AS body, review_status FROM preferences WHERE id = ?",
    "procedure": "SELECT id, name AS title, body, lifecycle_status AS review_status FROM approved_procedures WHERE id = ?",
    "memory_link": LINK_SQL + " WHERE id = ?",
}
LINK_INTEGRITY_SAMPLE_LIMIT = 20


def validate_link_endpoints(
    conn: Any,
    source_type: str,
    source_id: str,
    target_type: str,
    target_id: str,
) -> None:
    validate_link_endpoint(conn, "source", source_type, source_id)
    validate_link_endpoint(conn, "target", target_type, target_id)


def validate_link_endpoint(conn: Any, role: str, record_type: str, record_id: str) -> None:
    if record_type not in RECORD_QUERIES:
        raise ValueError(f"unsupported {role} record type: {record_type}")
    if not record_exists(conn, record_type, record_id):
        raise ValueError(f"{role} record not found: {record_type}:{record_id}")


def record_exists(conn: Any, record_type: str, record_id: str) -> bool:
    query = RECORD_QUERIES.get(record_type)
    return bool(query and conn.execute(query, (record_id,)).fetchone())


def link_integrity_health(conn: Any) -> dict[str, Any]:
    rows = [dict(row) for row in conn.execute(LINK_SQL + " ORDER BY id")]
    problems = classify_link_problems(conn, rows)
    return {
        "ok": not any(problems.values()),
        "total_links": len(rows),
        "unsupported_sources_count": len(problems["unsupported_sources"]),
        "unsupported_targets_count": len(problems["unsupported_targets"]),
        "missing_sources_count": len(problems["missing_sources"]),
        "missing_targets_count": len(problems["missing_targets"]),
        "unsupported_sources": problem_examples(problems["unsupported_sources"]),
        "unsupported_targets": problem_examples(problems["unsupported_targets"]),
        "missing_sources": problem_examples(problems["missing_sources"]),
        "missing_targets": problem_examples(problems["missing_targets"]),
    }


def problem_examples(items: list[str]) -> list[str]:
    return items[:LINK_INTEGRITY_SAMPLE_LIMIT]


def classify_link_problems(
    conn: Any,
    rows: list[dict[str, Any]],
) -> dict[str, list[str]]:
    result = {
        "unsupported_sources": [], "unsupported_targets": [],
        "missing_sources": [], "missing_targets": [],
    }
    existence_cache: dict[tuple[str, str], bool] = {}
    for row in rows:
        classify_link_endpoint(conn, row, "source", result, existence_cache)
        classify_link_endpoint(conn, row, "target", result, existence_cache)
    return result


def classify_link_endpoint(
    conn: Any,
    row: dict[str, Any],
    role: str,
    result: dict[str, list[str]],
    existence_cache: dict[tuple[str, str], bool],
) -> None:
    record_type = str(row[f"{role}_record_type"])
    record_id = str(row[f"{role}_record_id"])
    example = f"{row['id']}:{record_type}:{record_id}"
    if record_type not in RECORD_QUERIES:
        result[f"unsupported_{role}s"].append(example)
        return
    key = (record_type, record_id)
    if key not in existence_cache:
        existence_cache[key] = record_exists(conn, *key)
    if not existence_cache[key]:
        result[f"missing_{role}s"].append(example)


def list_memory_links(db_path: str | Path, record_type: str = "", record_id: str = "", limit: int = 50) -> list[dict[str, Any]]:
    sql = LINK_SQL + """
    WHERE (? = '' OR source_record_type = ? OR target_record_type = ?)
      AND (? = '' OR source_record_id = ? OR target_record_id = ?)
    ORDER BY created_at DESC LIMIT ?
    """
    params = (record_type, record_type, record_type, record_id, record_id, record_id, max(limit, 1))
    with session(db_path) as conn:
        return [dict(row) for row in conn.execute(sql, params).fetchall()]


def get_memory_link(db_path: str | Path, link_id: str) -> dict[str, Any] | None:
    with session(db_path) as conn:
        row = conn.execute(LINK_SQL + " WHERE id = ?", (link_id,)).fetchone()
    return dict(row) if row else None


def latest_conflict_link(db_path: str | Path, record_type: str, record_id: str) -> dict[str, Any] | None:
    links = list_memory_links(db_path, record_type, record_id, 50)
    return next((link for link in links if link["link_type"] == "conflicts_with"), None)


def trace_record(db_path: str | Path, record_type: str, record_id: str, limit: int = 25, depth: int = 1) -> dict[str, Any]:
    seen = {(record_type, record_id)}
    return trace_record_inner(db_path, record_type, record_id, limit, max(depth, 1), seen)


def trace_markdown(trace: dict[str, Any]) -> str:
    lines = ["# OTA-Memory trace", "", record_line(trace["record"]), "", "## Links"]
    lines.extend(link_line(link) for link in trace["links"])
    lines.extend(expanded_lines(trace.get("expanded", [])))
    return "\n".join(lines).strip() + "\n"


def trace_record_inner(db_path: str | Path, record_type: str, record_id: str, limit: int, depth: int, seen: set[tuple[str, str]]) -> dict[str, Any]:
    links = list_memory_links(db_path, record_type, record_id, limit)
    refs = linked_record_refs(links, record_type, record_id)
    trace = {"record": read_record(db_path, record_type, record_id), "links": links, "linked_records": [read_record(db_path, kind, ident) for kind, ident in refs]}
    if depth > 1:
        trace["expanded"] = expand_refs(db_path, refs, limit, depth - 1, seen)
    return trace


def expand_refs(db_path: str | Path, refs: list[tuple[str, str]], limit: int, depth: int, seen: set[tuple[str, str]]) -> list[dict[str, Any]]:
    traces: list[dict[str, Any]] = []
    for ref in refs:
        if ref in seen:
            continue
        seen.add(ref)
        traces.append(trace_record_inner(db_path, ref[0], ref[1], limit, depth, seen))
    return traces


def linked_record_refs(links: list[dict[str, Any]], record_type: str, record_id: str) -> list[tuple[str, str]]:
    refs: list[tuple[str, str]] = []
    for link in links:
        source = (link["source_record_type"], link["source_record_id"])
        target = (link["target_record_type"], link["target_record_id"])
        refs.append(target if source == (record_type, record_id) else source)
    return refs


def read_record(db_path: str | Path, record_type: str, record_id: str) -> dict[str, Any]:
    query = RECORD_QUERIES.get(record_type)
    if not query:
        return {"record_type": record_type, "record_id": record_id, "missing": True}
    with session(db_path) as conn:
        row = conn.execute(query, (record_id,)).fetchone()
    return decorate_record(record_type, row) if row else {"record_type": record_type, "record_id": record_id, "missing": True}


def decorate_record(record_type: str, row: Any) -> dict[str, Any]:
    data = dict(row)
    data["record_type"] = record_type
    data["record_id"] = data.get("id")
    return data


def record_line(record: dict[str, Any]) -> str:
    if record.get("record_type") == "memory_link":
        return link_line(record)
    return f"{record.get('record_type')}:{record.get('record_id')} — {record.get('title', '')}"


def link_line(link: dict[str, Any]) -> str:
    return f"- {link['link_type']}: {link['source_record_type']}:{link['source_record_id']} -> {link['target_record_type']}:{link['target_record_id']}"


def expanded_lines(traces: list[dict[str, Any]]) -> list[str]:
    lines: list[str] = []
    for trace in traces:
        lines.extend(["", "## Expanded", record_line(trace["record"])])
        lines.extend(link_line(link) for link in trace["links"])
    return lines
