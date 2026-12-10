"""Usage-result helpers for self-evaluation."""

from __future__ import annotations

import json
from typing import Any

from .schemas import SourceRef


def usage_source(result: str, actor: str, version: str = "", job_id: str = "", feature: str = "", details_json: str = "{}") -> SourceRef:
    """Build a structured self-eval source reference."""
    refs = clean_refs({"result": result, "version": version, "job_id": job_id, "feature": feature})
    refs.update(json.loads(details_json or "{}"))
    return SourceRef(kind="manual", channel="self_eval", actor=actor, external_refs=refs)


def usage_summary(result: str, summary: str, feature: str = "") -> str:
    """Return a consistent usage event summary."""
    prefix = f"{result}: {feature}" if feature else result
    return f"{prefix} — {summary}"


def clean_refs(refs: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in refs.items() if value not in ("", None)}
