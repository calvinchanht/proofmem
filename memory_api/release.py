"""Release-record helpers for deployed OTA-Memory versions."""

from __future__ import annotations

import json

from .schemas import SourceRef


def release_source(version: str, commit: str, actor: str, job_id: str = "", details_json: str = "{}") -> SourceRef:
    refs = {"version": version, "commit": commit}
    if job_id:
        refs["job_id"] = job_id
    refs.update(json.loads(details_json or "{}"))
    return SourceRef(kind="manual", channel="release", actor=actor, external_refs=refs)


def release_summary(version: str, status: str, summary: str) -> str:
    return f"{version} {status}: {summary}"
