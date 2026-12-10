"""Source-backed L4 procedural-memory candidates and approval receipts.

Candidates are append-first observations. They remain advisory and cannot be
approved through the generic review-status operation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
import sqlite3
from typing import Any

from .schemas import SourceRef


@dataclass(frozen=True)
class ProcedureCandidate:
    name: str
    summary: str
    steps: str
    applicability: str = ""
    constraints: str = ""
    scope_type: str = "project"
    scope_id: str = "default"
    authority: str = ""
    confidence: str = ""
    source_ref: str = ""
    tags: str = ""
    actor: str = ""


@dataclass(frozen=True)
class ProcedureCandidateSnapshot:
    candidate_id: str
    source_id: str
    content: str
    normalized_json: str
    observation_confidence: float
    source_trust: str
    review_status: str
    observation_created_at: str
    source_kind: str
    source_channel: str
    source_actor: str
    source_external_refs_json: str
    source_external_refs: dict[str, Any]
    source_created_at: str
    scope_type: str
    scope_id: str
    authority: str
    confidence: str


@dataclass(frozen=True)
class ProcedureCandidateReview:
    ok: bool
    candidate_id: str
    candidate_digest: str = ""
    snapshot: ProcedureCandidateSnapshot | None = None
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ProcedureApprovalReceipt:
    ok: bool
    candidate_id: str
    actor: str
    reason: str
    procedure_version: str
    reviewed_candidate_digest: str
    candidate_digest: str = ""
    approval_digest: str = ""
    snapshot: ProcedureCandidateSnapshot | None = None
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def validate_procedure_candidate(candidate: ProcedureCandidate) -> None:
    required = {"name": candidate.name, "summary": candidate.summary, "steps": candidate.steps, "actor": candidate.actor}
    missing = [name for name, value in required.items() if not value.strip()]
    if missing:
        raise ValueError("procedure candidate requires non-empty " + ", ".join(missing))
    if not candidate.scope_type.strip() or not candidate.scope_id.strip():
        raise ValueError("procedure candidate scope_type and scope_id are required")


def procedure_candidate_source(candidate: ProcedureCandidate) -> SourceRef:
    validate_procedure_candidate(candidate)
    refs = {
        "memory_tier": "L4",
        "procedure_kind": "candidate",
        "advisory": True,
        "approval_required": "dedicated_receipt",
        "name": candidate.name.strip(),
        "scope_type": candidate.scope_type.strip(),
        "scope_id": candidate.scope_id.strip(),
        "authority": candidate.authority.strip(),
        "confidence": candidate.confidence.strip(),
        "source_ref": candidate.source_ref.strip(),
        "tags": candidate.tags.strip(),
    }
    return SourceRef("procedure", "procedure_candidate", candidate.actor.strip(), refs)


def procedure_candidate_content(candidate: ProcedureCandidate) -> str:
    validate_procedure_candidate(candidate)
    lines = [
        f"# Procedure candidate: {candidate.name.strip()}",
        "Status: advisory-unapproved",
        f"Summary: {candidate.summary.strip()}",
        "Steps:",
        candidate.steps.strip(),
        f"Applicability: {candidate.applicability.strip()}",
        f"Constraints: {candidate.constraints.strip()}",
        f"Scope: {candidate.scope_type.strip()}:{candidate.scope_id.strip()}",
        f"Authority: {candidate.authority.strip()}",
        f"Confidence: {candidate.confidence.strip()}",
        f"Source: {candidate.source_ref.strip()}",
        f"Tags: {candidate.tags.strip()}",
    ]
    return "\n".join(lines).rstrip() + "\n"


def review_procedure_candidate(db_path: str | Path, candidate_id: str) -> ProcedureCandidateReview:
    candidate_value = candidate_id.strip()
    if not candidate_value:
        return ProcedureCandidateReview(False, candidate_value, errors=["candidate ID is required"])
    row, read_errors = read_candidate_row(Path(db_path), candidate_value)
    if read_errors:
        return ProcedureCandidateReview(False, candidate_value, errors=read_errors)
    snapshot, warnings, errors = candidate_snapshot(row)
    digest = procedure_candidate_digest(snapshot) if snapshot and not errors else ""
    return ProcedureCandidateReview(not errors, candidate_value, digest, snapshot if not errors else None, warnings, errors)


def approve_procedure_candidate(
    db_path: str | Path,
    candidate_id: str,
    reviewed_candidate_digest: str,
    actor: str,
    reason: str,
    procedure_version: str,
) -> ProcedureApprovalReceipt:
    values = approval_values(candidate_id, reviewed_candidate_digest, actor, reason, procedure_version)
    errors = approval_input_errors(values)
    review = review_procedure_candidate(db_path, values["candidate_id"])
    errors.extend(review.errors)
    if review.candidate_digest and values["reviewed_candidate_digest"] != review.candidate_digest:
        errors.append("reviewed candidate digest does not match current candidate snapshot")
    digest = procedure_approval_digest(values, review) if not errors else ""
    return ProcedureApprovalReceipt(
        not errors,
        values["candidate_id"],
        values["actor"],
        values["reason"],
        values["procedure_version"],
        values["reviewed_candidate_digest"],
        review.candidate_digest,
        digest,
        review.snapshot if not errors else None,
        list(review.warnings),
        errors,
    )


def read_candidate_row(db_path: Path, candidate_id: str) -> tuple[sqlite3.Row | None, list[str]]:
    if not db_path.is_file():
        return None, [f"runtime database does not exist: {db_path}"]
    conn: sqlite3.Connection | None = None
    try:
        conn = open_read_only_database(db_path)
        row = conn.execute(candidate_snapshot_query(), (candidate_id,)).fetchone()
    except sqlite3.Error as exc:
        return None, [f"procedure candidate read failed: {exc}"]
    finally:
        if conn is not None:
            conn.close()
    return (row, []) if row else (None, [f"procedure candidate not found: {candidate_id}"])


def candidate_snapshot(row: sqlite3.Row) -> tuple[ProcedureCandidateSnapshot | None, list[str], list[str]]:
    refs, ref_error = parse_external_refs(str(row["source_external_refs_json"] or "{}"))
    errors = candidate_row_errors(row, refs, ref_error)
    warnings = candidate_row_warnings(refs)
    if errors:
        return None, warnings, errors
    snapshot = ProcedureCandidateSnapshot(
        str(row["candidate_id"]), str(row["source_id"]), str(row["content"]),
        str(row["normalized_json"]), float(row["observation_confidence"]),
        str(row["source_trust"]), str(row["review_status"]),
        str(row["observation_created_at"]), str(row["source_kind"]),
        str(row["source_channel"]), str(row["source_actor"]),
        str(row["source_external_refs_json"]), refs, str(row["source_created_at"]),
        str(refs.get("scope_type", "")), str(refs.get("scope_id", "")),
        str(refs.get("authority", "")), str(refs.get("confidence", "")),
    )
    return snapshot, warnings, []


def candidate_row_errors(row: sqlite3.Row, refs: dict[str, Any], ref_error: str) -> list[str]:
    errors = [ref_error] if ref_error else []
    if not row["source_id"] or not row["source_kind"]:
        errors.append("procedure candidate must retain a source record")
    if row["source_kind"] != "procedure" or row["source_channel"] != "procedure_candidate":
        errors.append("record is not a procedure candidate")
    if row["review_status"] != "unreviewed":
        errors.append("procedure candidate must remain unreviewed")
    expected = {"memory_tier": "L4", "procedure_kind": "candidate", "advisory": True, "approval_required": "dedicated_receipt"}
    if any(refs.get(key) != value for key, value in expected.items()):
        errors.append("procedure candidate source markers are invalid")
    if not str(refs.get("scope_type", "")).strip() or not str(refs.get("scope_id", "")).strip():
        errors.append("procedure candidate scope metadata is required")
    return errors


def candidate_row_warnings(refs: dict[str, Any]) -> list[str]:
    warnings: list[str] = []
    for key in ("authority", "confidence", "source_ref"):
        if not str(refs.get(key, "")).strip():
            warnings.append(f"procedure candidate {key} is empty")
    return warnings


def parse_external_refs(raw: str) -> tuple[dict[str, Any], str]:
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return {}, "procedure candidate source metadata is invalid JSON"
    if not isinstance(value, dict):
        return {}, "procedure candidate source metadata must be an object"
    return value, ""


def procedure_candidate_digest(snapshot: ProcedureCandidateSnapshot) -> str:
    return hashlib.sha256(canonical_json(snapshot_payload(snapshot)).encode("utf-8")).hexdigest()


def procedure_approval_digest(values: dict[str, str], review: ProcedureCandidateReview) -> str:
    payload = {
        "actor": values["actor"],
        "reason": values["reason"],
        "procedure_version": values["procedure_version"],
        "reviewed_candidate_digest": values["reviewed_candidate_digest"],
        "candidate_digest": review.candidate_digest,
        "snapshot": snapshot_payload(review.snapshot),
    }
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def approval_receipt_digest(receipt: ProcedureApprovalReceipt) -> str:
    payload = {
        "actor": receipt.actor,
        "reason": receipt.reason,
        "procedure_version": receipt.procedure_version,
        "reviewed_candidate_digest": receipt.reviewed_candidate_digest,
        "candidate_digest": receipt.candidate_digest,
        "snapshot": snapshot_payload(receipt.snapshot),
    }
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def snapshot_payload(snapshot: ProcedureCandidateSnapshot | None) -> dict[str, Any]:
    return dict(snapshot.__dict__) if snapshot else {}


def approval_values(candidate_id: str, reviewed_digest: str, actor: str, reason: str, version: str) -> dict[str, str]:
    return {
        "candidate_id": candidate_id.strip(),
        "reviewed_candidate_digest": reviewed_digest.strip(),
        "actor": actor.strip(),
        "reason": reason.strip(),
        "procedure_version": version.strip(),
    }


def approval_input_errors(values: dict[str, str]) -> list[str]:
    labels = {
        "candidate_id": "candidate ID",
        "reviewed_candidate_digest": "reviewed candidate digest",
        "actor": "approval actor",
        "reason": "approval reason",
        "procedure_version": "procedure version",
    }
    return [f"{label} is required" for key, label in labels.items() if not values[key]]


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def candidate_snapshot_query() -> str:
    return """
    SELECT observations.id AS candidate_id, observations.source_id,
           observations.content, observations.normalized_json,
           observations.confidence AS observation_confidence,
           observations.source_trust, observations.review_status,
           observations.created_at AS observation_created_at,
           sources.kind AS source_kind, sources.channel AS source_channel,
           sources.actor AS source_actor,
           sources.external_refs_json AS source_external_refs_json,
           sources.created_at AS source_created_at
    FROM observations LEFT JOIN sources ON observations.source_id = sources.id
    WHERE observations.id = ?
    """


def open_read_only_database(db_path: Path) -> sqlite3.Connection:
    uri = f"file:{db_path.resolve().as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    return conn
