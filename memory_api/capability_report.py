"""Capability-call reporting helpers for local OTA shim observability."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .operation_registry import load_operation_registry
from .reports import recent_lines, usage_report


def capability_report(db_path: str | Path, limit: int = 20, version: str = "", latest: bool = False) -> dict[str, Any]:
    """Return capability-call usage summary plus operation/mode rollups."""
    usage = usage_report(db_path, limit, version, "capability_call", "", "", "", latest)
    registry = load_operation_registry()
    return {"usage": usage, "by_operation": by_ref(usage["recent"], "operation"), "by_mode": by_mode(usage["recent"]), "registry": registry.summary()}


def capability_report_markdown(report: dict[str, Any]) -> str:
    """Render a capability-call report as compact Markdown."""
    usage = report["usage"]
    lines = [
        "# OTA-Memory capability-call report",
        "",
        section("Filters", usage["filters"]),
        section("Totals", usage["totals"]),
        section("By operation", report["by_operation"]),
        section("By mode", report["by_mode"]),
        section("Registry", report.get("registry", {})),
        "",
        "## Recent",
    ]
    lines.extend(recent_lines(usage["recent"]))
    return "\n".join(line for line in lines if line is not None)


def by_ref(rows: list[dict[str, Any]], key: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        label = str(row.get("refs", {}).get(key, "unknown"))
        counts[f"{label}.{row['result']}"] = counts.get(f"{label}.{row['result']}", 0) + 1
    return counts


def by_mode(rows: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        mode = "dry_run" if row.get("refs", {}).get("dry_run") else "invoke"
        counts[f"{mode}.{row['result']}"] = counts.get(f"{mode}.{row['result']}", 0) + 1
    return counts


def section(title: str, values: dict[str, Any]) -> str:
    body = ", ".join(f"{key}={value}" for key, value in sorted(values.items())) or "none"
    return f"## {title}\n{body}\n"
