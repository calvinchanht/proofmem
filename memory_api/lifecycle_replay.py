"""Durable idempotency and replay helpers for lifecycle write operations."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .db import init_db, session


class LifecycleReplayConflict(ValueError):
    """Raised when an idempotency key is reused with different content."""


@dataclass(frozen=True)
class ReplayLookup:
    state: str
    request_digest: str
    status: str = ""
    response: dict[str, Any] | None = None


@dataclass(frozen=True)
class CandidateReplayLookup:
    state: str
    candidate_digest: str
    status: str = ""
    result: dict[str, Any] | None = None


def canonical_json(value: Any) -> str:
    """Return deterministic JSON used to bind an idempotency key to content."""

    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def content_digest(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def lookup_request(
    db_path: str | Path,
    operation: str,
    idempotency_key: str,
    request: dict[str, Any],
    project_id: str = "default",
) -> ReplayLookup:
    key = require_key(idempotency_key)
    project = require_project(project_id)
    digest = content_digest(request)
    init_db(db_path)
    row = request_row(db_path, operation, project, key)
    if row is None:
        return ReplayLookup("new", digest)
    if str(row["request_digest"]) != digest:
        raise LifecycleReplayConflict(
            f"idempotency key conflict for {operation}: {project}/{key}"
        )
    return ReplayLookup(
        "replayed",
        digest,
        str(row["status"]),
        parse_object(str(row["response_json"])),
    )


def request_row(
    db_path: str | Path,
    operation: str,
    project_id: str,
    idempotency_key: str,
) -> sqlite3.Row | None:
    with session(db_path) as conn:
        return conn.execute(
            """
            SELECT request_digest, status, response_json
            FROM lifecycle_requests
            WHERE operation = ? AND project_id = ? AND idempotency_key = ?
            """,
            (operation, project_id, idempotency_key),
        ).fetchone()


def reserve_request(
    db_path: str | Path,
    operation: str,
    idempotency_key: str,
    request: dict[str, Any],
    project_id: str = "default",
) -> ReplayLookup:
    lookup = lookup_request(
        db_path, operation, idempotency_key, request, project_id,
    )
    if lookup.state == "replayed":
        return lookup
    stamp = now_iso()
    try:
        insert_request(
            db_path, operation, project_id, idempotency_key,
            lookup.request_digest, "processing", {}, stamp,
        )
    except sqlite3.IntegrityError:
        return lookup_request(
            db_path, operation, idempotency_key, request, project_id,
        )
    return ReplayLookup("reserved", lookup.request_digest, "processing", {})


def wait_for_terminal_request(
    db_path: str | Path,
    operation: str,
    idempotency_key: str,
    request: dict[str, Any],
    terminal_statuses: set[str],
    project_id: str = "default",
    timeout_seconds: float = 5.0,
    poll_seconds: float = 0.01,
) -> ReplayLookup:
    """Wait briefly for the active owner to publish one terminal receipt."""

    deadline = time.monotonic() + max(0.0, timeout_seconds)
    lookup = lookup_request(
        db_path, operation, idempotency_key, request, project_id,
    )
    while lookup.status == "processing" and time.monotonic() < deadline:
        time.sleep(max(0.001, poll_seconds))
        lookup = lookup_request(
            db_path, operation, idempotency_key, request, project_id,
        )
        if lookup.status in terminal_statuses:
            return lookup
    return lookup


def insert_request(
    db_path: str | Path,
    operation: str,
    project_id: str,
    idempotency_key: str,
    request_digest: str,
    status: str,
    response: dict[str, Any],
    stamp: str,
) -> None:
    with session(db_path) as conn:
        conn.execute(
            """
            INSERT INTO lifecycle_requests(
                operation, project_id, idempotency_key, request_digest,
                status, response_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                operation, require_project(project_id),
                require_key(idempotency_key), request_digest, status,
                canonical_json(response), stamp, stamp,
            ),
        )


def finalize_request(
    db_path: str | Path,
    operation: str,
    idempotency_key: str,
    request: dict[str, Any],
    status: str,
    response: dict[str, Any],
    project_id: str = "default",
) -> ReplayLookup:
    lookup = lookup_request(
        db_path, operation, idempotency_key, request, project_id,
    )
    if lookup.state == "new":
        reserve_request(
            db_path, operation, idempotency_key, request, project_id,
        )
        lookup = lookup_request(
            db_path, operation, idempotency_key, request, project_id,
        )
    update_request(
        db_path, operation, project_id, idempotency_key, status, response,
    )
    return ReplayLookup("stored", lookup.request_digest, status, response)


def update_request(
    db_path: str | Path,
    operation: str,
    project_id: str,
    idempotency_key: str,
    status: str,
    response: dict[str, Any],
) -> None:
    with session(db_path) as conn:
        cursor = conn.execute(
            """
            UPDATE lifecycle_requests
            SET status = ?, response_json = ?, updated_at = ?
            WHERE operation = ? AND project_id = ? AND idempotency_key = ?
            """,
            (
                status, canonical_json(response), now_iso(), operation,
                require_project(project_id), require_key(idempotency_key),
            ),
        )
        if cursor.rowcount != 1:
            raise ValueError("lifecycle request reservation not found")


def store_request(
    db_path: str | Path,
    operation: str,
    idempotency_key: str,
    request: dict[str, Any],
    status: str,
    response: dict[str, Any],
    project_id: str = "default",
) -> ReplayLookup:
    lookup = reserve_request(
        db_path, operation, idempotency_key, request, project_id,
    )
    if lookup.state == "replayed" and lookup.status not in {
        "processing", "partial", "failed", "unavailable", "rejected",
    }:
        return lookup
    return finalize_request(
        db_path, operation, idempotency_key, request,
        status, response, project_id,
    )


def lookup_candidate(
    db_path: str | Path,
    operation: str,
    idempotency_key: str,
    candidate_key: str,
    candidate: dict[str, Any],
    project_id: str = "default",
) -> CandidateReplayLookup:
    project = require_project(project_id)
    request_key = require_key(idempotency_key)
    item_key = require_candidate_key(candidate_key)
    digest = content_digest(candidate)
    init_db(db_path)
    row = candidate_row(db_path, operation, project, request_key, item_key)
    if row is None:
        return CandidateReplayLookup("new", digest)
    if str(row["candidate_digest"]) != digest:
        raise LifecycleReplayConflict(
            f"candidate key conflict for {operation}: {project}/{request_key}/{item_key}"
        )
    return CandidateReplayLookup(
        "replayed", digest, str(row["status"]),
        parse_object(str(row["result_json"])),
    )


def candidate_row(
    db_path: str | Path,
    operation: str,
    project_id: str,
    idempotency_key: str,
    candidate_key: str,
) -> sqlite3.Row | None:
    with session(db_path) as conn:
        return conn.execute(
            """
            SELECT candidate_digest, status, result_json
            FROM lifecycle_candidate_results
            WHERE operation = ? AND project_id = ?
              AND idempotency_key = ? AND candidate_key = ?
            """,
            (operation, project_id, idempotency_key, candidate_key),
        ).fetchone()


def store_candidate(
    db_path: str | Path,
    operation: str,
    idempotency_key: str,
    candidate_key: str,
    candidate: dict[str, Any],
    status: str,
    result: dict[str, Any],
    project_id: str = "default",
) -> CandidateReplayLookup:
    lookup = lookup_candidate(
        db_path, operation, idempotency_key, candidate_key,
        candidate, project_id,
    )
    if lookup.state == "replayed":
        return lookup
    try:
        insert_candidate(
            db_path, operation, project_id, idempotency_key,
            candidate_key, lookup.candidate_digest, status, result,
        )
    except sqlite3.IntegrityError:
        return lookup_candidate(
            db_path, operation, idempotency_key, candidate_key,
            candidate, project_id,
        )
    return CandidateReplayLookup(
        "stored", lookup.candidate_digest, status, result,
    )


def insert_candidate(
    db_path: str | Path,
    operation: str,
    project_id: str,
    idempotency_key: str,
    candidate_key: str,
    candidate_digest: str,
    status: str,
    result: dict[str, Any],
) -> None:
    stamp = now_iso()
    with session(db_path) as conn:
        require_parent_request(
            conn, operation, project_id, idempotency_key,
        )
        conn.execute(
            """
            INSERT INTO lifecycle_candidate_results(
                operation, project_id, idempotency_key, candidate_key,
                candidate_digest, status, result_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                operation, require_project(project_id),
                require_key(idempotency_key),
                require_candidate_key(candidate_key), candidate_digest,
                status, canonical_json(result), stamp, stamp,
            ),
        )


def require_parent_request(
    conn: sqlite3.Connection,
    operation: str,
    project_id: str,
    idempotency_key: str,
) -> None:
    parent = conn.execute(
        """
        SELECT 1 FROM lifecycle_requests
        WHERE operation = ? AND project_id = ? AND idempotency_key = ?
        """,
        (
            operation, require_project(project_id),
            require_key(idempotency_key),
        ),
    ).fetchone()
    if parent is None:
        raise ValueError("candidate replay requires a stored lifecycle request")


def require_key(value: str) -> str:
    key = str(value or "").strip()
    if not key:
        raise ValueError("idempotency_key is required")
    if len(key) > 240:
        raise ValueError("idempotency_key exceeds 240 characters")
    return key


def require_project(value: str) -> str:
    project = str(value or "").strip()
    if not project:
        raise ValueError("project_id is required for lifecycle replay")
    if len(project) > 240:
        raise ValueError("project_id exceeds 240 characters")
    return project


def require_candidate_key(value: str) -> str:
    key = str(value or "").strip()
    if not key:
        raise ValueError("candidate_key is required")
    if len(key) > 240:
        raise ValueError("candidate_key exceeds 240 characters")
    return key


def parse_object(value: str) -> dict[str, Any]:
    parsed = json.loads(value)
    if not isinstance(parsed, dict):
        raise ValueError("stored lifecycle replay payload must be a JSON object")
    return parsed


def now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()
