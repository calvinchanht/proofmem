"""Reporting helpers for OTA-Memory usage/self-eval data."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .db import session


def usage_report(db_path: str | Path, limit: int = 20, version: str = "", feature: str = "", result: str = "", since: str = "", until: str = "", latest: bool = False) -> dict[str, Any]:
    """Summarize usage-result events by result/version/feature."""
    rows = filter_rows(usage_rows(db_path, scan_limit(limit, version, feature, result, since, until, latest)), version, feature, result, since, until)
    rows = filter_latest(rows) if latest else rows
    rows = rows[:limit]
    return {"filters": filters(version, feature, result, since, until, latest), "totals": count_by(rows, "result"), "by_version": nested_count(rows, "version", "result"), "by_feature": nested_count(rows, "feature", "result"), "recent": rows}


def scan_limit(limit: int, version: str, feature: str, result: str, since: str, until: str, latest: bool) -> int:
    """Use an unbounded scan when filters/latest need older matching rows."""
    return 0 if any([version, feature, result, since, until, latest]) else max(limit * 8, limit)


def usage_report_markdown(report: dict[str, Any]) -> str:
    """Render a usage report as compact Markdown."""
    lines = ["# OTA-Memory usage report", "", section("Filters", report["filters"]), section("Totals", report["totals"]), section("By version", flat_nested(report["by_version"])), section("By feature", flat_nested(report["by_feature"])), "", "## Recent"]
    lines.extend(recent_lines(report["recent"]))
    return "\n".join(line for line in lines if line is not None)


def usage_rows(db_path: str | Path, limit: int) -> list[dict[str, Any]]:
    sql = """
    SELECT e.id, e.summary, e.created_at, s.external_refs_json
    FROM events e JOIN sources s ON e.source_id = s.id
    WHERE e.event_type = 'usage_result' AND s.channel = 'self_eval'
    ORDER BY e.created_at DESC
    """
    params: tuple[int, ...] = ()
    if limit > 0:
        sql += " LIMIT ?"
        params = (max(limit, 1),)
    with session(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
    return [usage_row(row) for row in rows]


def usage_row(row: Any) -> dict[str, Any]:
    refs = json.loads(row["external_refs_json"] or "{}")
    return {"id": row["id"], "summary": row["summary"], "created_at": row["created_at"], "result": refs.get("result", "unknown"), "version": refs.get("version", "unknown"), "feature": refs.get("feature", "unknown"), "refs": refs}


def filter_rows(rows: list[dict[str, Any]], version: str, feature: str, result: str, since: str, until: str) -> list[dict[str, Any]]:
    return [row for row in rows if matches(row, "version", version) and matches(row, "feature", feature) and matches(row, "result", result) and in_window(row, since, until)]


def filter_latest(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    latest = latest_version(rows)
    return [row for row in rows if row.get("version") == latest] if latest else rows


def latest_version(rows: list[dict[str, Any]]) -> str:
    versions = {str(row.get("version")) for row in rows if row.get("version") != "unknown"}
    return sorted(versions, key=version_key)[-1] if versions else ""


def version_key(version: str) -> tuple[int, ...]:
    digits = "".join(char if char.isdigit() else "." for char in version)
    return tuple(int(part) for part in digits.split(".") if part)


def in_window(row: dict[str, Any], since: str, until: str) -> bool:
    created = str(row.get("created_at") or "")
    return (not since or created >= since) and (not until or created <= until)


def matches(row: dict[str, Any], key: str, wanted: str) -> bool:
    return not wanted or str(row.get(key)) == wanted


def filters(version: str, feature: str, result: str, since: str, until: str, latest: bool) -> dict[str, object]:
    values = {"version": version, "feature": feature, "result": result, "since": since, "until": until, "latest": latest}
    return {key: value for key, value in values.items() if value not in ("", False)}


def count_by(rows: list[dict[str, Any]], key: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        label = str(row.get(key) or "unknown")
        counts[label] = counts.get(label, 0) + 1
    return counts


def nested_count(rows: list[dict[str, Any]], outer: str, inner: str) -> dict[str, dict[str, int]]:
    counts: dict[str, dict[str, int]] = {}
    for row in rows:
        outer_key = str(row.get(outer) or "unknown")
        inner_key = str(row.get(inner) or "unknown")
        counts.setdefault(outer_key, {})[inner_key] = counts.setdefault(outer_key, {}).get(inner_key, 0) + 1
    return counts


def section(title: str, values: dict[str, Any]) -> str:
    body = ", ".join(f"{key}={value}" for key, value in sorted(values.items())) or "none"
    return f"## {title}\n{body}\n"


def flat_nested(values: dict[str, dict[str, int]]) -> dict[str, int]:
    return {f"{outer}.{inner}": count for outer, inner_counts in values.items() for inner, count in inner_counts.items()}


def recent_lines(rows: list[dict[str, Any]]) -> list[str]:
    return [recent_line(row) for row in rows]


def recent_line(row: dict[str, Any]) -> str:
    summary = ascii_safe(str(row["summary"]))
    label = f"{row['version']} {row['feature']} {row['result']}"
    return f"- {row['created_at']} | {label} | {summary}"


def ascii_safe(text: str) -> str:
    return text.replace("—", "-").replace("–", "-")
