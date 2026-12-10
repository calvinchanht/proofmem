"""Approval-bound persistence for first-class procedural memory."""

from __future__ import annotations

from dataclasses import dataclass, field, fields
import json
from pathlib import Path
import sqlite3
from typing import Any

from .adapter_ids import now_iso
from .db import session
from .procedures import (
    ProcedureApprovalReceipt,
    ProcedureCandidateReview,
    ProcedureCandidateSnapshot,
    approval_receipt_digest,
    candidate_snapshot,
    candidate_snapshot_query,
    canonical_json,
    procedure_candidate_digest,
    snapshot_payload,
)
from .storage import audit_write, link_records


@dataclass(frozen=True)
class ApprovedProcedure:
    procedure_id: str
    candidate_id: str
    source_id: str
    name: str
    version: str
    scope_type: str
    scope_id: str
    body: str
    snapshot: dict[str, Any]
    authority: str
    confidence: str
    candidate_digest: str
    approval_digest: str
    approval_actor: str
    approval_reason: str
    status: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class ProcedureActivationReceipt:
    ok: bool
    status: str
    candidate_id: str = ""
    procedure_id: str = ""
    approval_digest: str = ""
    candidate_digest: str = ""
    procedure: ApprovedProcedure | None = None
    link_id: str = ""
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


class ActivationRejected(Exception):
    """Internal rollback signal for a rejected activation."""


PROCEDURE_SELECT = """
SELECT id, candidate_observation_id, candidate_source_id, name, version,
       scope_type, scope_id, body, snapshot_json, authority, confidence,
       candidate_digest, approval_digest, approval_actor, approval_reason,
       lifecycle_status, created_at, updated_at
FROM approved_procedures
"""


def activate_approved_procedure(db_path: str | Path, approval_json: str) -> ProcedureActivationReceipt:
    approval, errors = parse_approval_json(approval_json)
    if errors or approval is None:
        return rejected_activation(errors)
    integrity_errors = approval_integrity_errors(approval)
    if integrity_errors:
        return rejected_activation(integrity_errors, approval)
    existing = inspect_existing_activation(Path(db_path), approval)
    if existing is not None:
        return existing
    return persist_activation(Path(db_path), approval)


def parse_approval_json(raw: str) -> tuple[ProcedureApprovalReceipt | None, list[str]]:
    try:
        payload = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return None, ["procedure approval receipt must be valid JSON"]
    if not isinstance(payload, dict):
        return None, ["procedure approval receipt must be a JSON object"]
    if not isinstance(payload.get("ok"), bool):
        return None, ["procedure approval receipt ok must be boolean"]
    try:
        snapshot = parse_snapshot(payload.get("snapshot"))
        receipt = ProcedureApprovalReceipt(
            payload["ok"], str(payload.get("candidate_id", "")),
            str(payload.get("actor", "")), str(payload.get("reason", "")),
            str(payload.get("procedure_version", "")),
            str(payload.get("reviewed_candidate_digest", "")),
            str(payload.get("candidate_digest", "")),
            str(payload.get("approval_digest", "")), snapshot,
            string_list(payload.get("warnings", [])), string_list(payload.get("errors", [])),
        )
    except (TypeError, ValueError) as exc:
        return None, [f"procedure approval receipt is malformed: {exc}"]
    return receipt, []


def parse_snapshot(value: Any) -> ProcedureCandidateSnapshot | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError("snapshot must be an object")
    names = {item.name for item in fields(ProcedureCandidateSnapshot)}
    missing = sorted(names - set(value))
    extra = sorted(set(value) - names)
    if missing or extra:
        details = (["missing " + ", ".join(missing)] if missing else [])
        details += (["extra " + ", ".join(extra)] if extra else [])
        raise ValueError("snapshot fields: " + "; ".join(details))
    validate_snapshot_types(value)
    return ProcedureCandidateSnapshot(**value)


def validate_snapshot_types(value: dict[str, Any]) -> None:
    object_fields = {"source_external_refs"}
    numeric_fields = {"observation_confidence"}
    for key, item in value.items():
        if key in object_fields and not isinstance(item, dict):
            raise ValueError(f"snapshot {key} must be an object")
        if key in numeric_fields and (not isinstance(item, (int, float)) or isinstance(item, bool)):
            raise ValueError(f"snapshot {key} must be numeric")
        if key not in object_fields | numeric_fields and not isinstance(item, str):
            raise ValueError(f"snapshot {key} must be a string")


def string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        raise ValueError("warnings and errors must be arrays")
    return [str(item) for item in value]


def approval_integrity_errors(approval: ProcedureApprovalReceipt) -> list[str]:
    errors: list[str] = []
    if not approval.ok or approval.errors:
        errors.append("procedure approval receipt is not valid")
    for label, value in approval_required_values(approval).items():
        if not value:
            errors.append(f"{label} is required")
    if approval.snapshot is None:
        errors.append("procedure approval snapshot is required")
        return errors
    if approval.snapshot.candidate_id != approval.candidate_id:
        errors.append("approval candidate ID does not match its snapshot")
    digest = procedure_candidate_digest(approval.snapshot)
    if digest != approval.candidate_digest or digest != approval.reviewed_candidate_digest:
        errors.append("approval candidate digest is invalid")
    if approval_receipt_digest(approval) != approval.approval_digest:
        errors.append("procedure approval digest is invalid")
    return errors


def approval_required_values(approval: ProcedureApprovalReceipt) -> dict[str, str]:
    return {
        "candidate ID": approval.candidate_id.strip(),
        "approval actor": approval.actor.strip(),
        "approval reason": approval.reason.strip(),
        "procedure version": approval.procedure_version.strip(),
        "reviewed candidate digest": approval.reviewed_candidate_digest.strip(),
        "candidate digest": approval.candidate_digest.strip(),
        "approval digest": approval.approval_digest.strip(),
    }


def inspect_existing_activation(db_path: Path, approval: ProcedureApprovalReceipt) -> ProcedureActivationReceipt | None:
    if not db_path.is_file():
        return rejected_activation([f"runtime database does not exist: {db_path}"], approval)
    conn: sqlite3.Connection | None = None
    try:
        conn = open_read_only_database(db_path)
        rows = existing_activation_rows(conn, approval)
        return classify_existing_activation(conn, rows, approval) if rows else None
    except sqlite3.Error as exc:
        return rejected_activation([f"procedure activation preflight failed: {exc}"], approval)
    finally:
        if conn is not None:
            conn.close()


def persist_activation(db_path: Path, approval: ProcedureApprovalReceipt) -> ProcedureActivationReceipt:
    try:
        with session(db_path) as conn:
            conn.execute("BEGIN IMMEDIATE")
            rows = existing_activation_rows(conn, approval)
            if rows:
                result = classify_existing_activation(conn, rows, approval)
                if result is not None and result.status == "replayed":
                    return result
                raise ActivationRejected("conflicting procedure activation already exists")
            snapshot = validate_current_candidate(conn, approval)
            procedure, link_id = insert_activation(conn, approval, snapshot)
        return successful_activation("activated", approval, procedure, link_id)
    except ActivationRejected as exc:
        return rejected_activation([str(exc)], approval)
    except Exception as exc:
        return rejected_activation([f"procedure activation failed: {exc}"], approval)


def validate_current_candidate(conn: sqlite3.Connection, approval: ProcedureApprovalReceipt) -> ProcedureCandidateSnapshot:
    row = conn.execute(candidate_snapshot_query(), (approval.candidate_id,)).fetchone()
    if row is None:
        raise ActivationRejected(f"procedure candidate not found: {approval.candidate_id}")
    snapshot, _, errors = candidate_snapshot(row)
    if errors or snapshot is None:
        raise ActivationRejected("; ".join(errors or ["procedure candidate snapshot is invalid"]))
    digest = procedure_candidate_digest(snapshot)
    if digest != approval.candidate_digest or snapshot != approval.snapshot:
        raise ActivationRejected("approved procedure candidate no longer matches current state")
    review = ProcedureCandidateReview(True, approval.candidate_id, digest, snapshot)
    if approval_receipt_digest(approval) != approval.approval_digest or review.candidate_digest != digest:
        raise ActivationRejected("procedure approval receipt no longer validates")
    return snapshot


def insert_activation(
    conn: sqlite3.Connection,
    approval: ProcedureApprovalReceipt,
    snapshot: ProcedureCandidateSnapshot,
) -> tuple[ApprovedProcedure, str]:
    procedure = procedure_from_approval(approval, snapshot)
    conn.execute(procedure_insert_sql(), procedure_insert_values(procedure))
    cursor = conn.execute(
        "UPDATE observations SET review_status = 'promoted' WHERE id = ? AND review_status = 'unreviewed'",
        (approval.candidate_id,),
    )
    if cursor.rowcount != 1:
        raise ActivationRejected("procedure candidate status changed before activation")
    reason = activation_reason(approval)
    link_id = link_records(conn, "observation", approval.candidate_id, "promotes_to", "procedure", procedure.procedure_id, reason, approval.actor)
    audit_activation(conn, procedure, link_id, approval, reason)
    return procedure, link_id


def procedure_from_approval(
    approval: ProcedureApprovalReceipt,
    snapshot: ProcedureCandidateSnapshot,
) -> ApprovedProcedure:
    refs = snapshot.source_external_refs
    stamp = now_iso()
    return ApprovedProcedure(
        procedure_identifier(approval.approval_digest), approval.candidate_id,
        snapshot.source_id, str(refs.get("name", "")).strip(),
        approval.procedure_version.strip(), snapshot.scope_type, snapshot.scope_id,
        snapshot.content, snapshot_payload(snapshot), snapshot.authority,
        snapshot.confidence, approval.candidate_digest, approval.approval_digest,
        approval.actor.strip(), approval.reason.strip(), "approved", stamp, stamp,
    )


def procedure_insert_values(procedure: ApprovedProcedure) -> tuple[Any, ...]:
    return (
        procedure.procedure_id, procedure.candidate_id, procedure.source_id,
        procedure.name, procedure.version, procedure.scope_type, procedure.scope_id,
        procedure.body, canonical_json(procedure.snapshot), procedure.authority,
        procedure.confidence, procedure.candidate_digest, procedure.approval_digest,
        procedure.approval_actor, procedure.approval_reason, procedure.status,
        procedure.created_at, procedure.updated_at,
    )


def audit_activation(
    conn: sqlite3.Connection,
    procedure: ApprovedProcedure,
    link_id: str,
    approval: ProcedureApprovalReceipt,
    reason: str,
) -> None:
    audit_write(conn, "procedure", procedure.procedure_id, "activate_approved_procedure", approval.actor, reason)
    audit_write(conn, "observation", approval.candidate_id, "promote_procedure_candidate", approval.actor, reason)
    audit_write(conn, "memory_link", link_id, "link_procedure_candidate", approval.actor, reason)


def existing_activation_rows(conn: sqlite3.Connection, approval: ProcedureApprovalReceipt) -> list[sqlite3.Row]:
    snapshot = approval.snapshot
    if snapshot is None:
        return []
    sql = PROCEDURE_SELECT + """
    WHERE approval_digest = ? OR candidate_observation_id = ?
       OR (scope_type = ? AND scope_id = ? AND name = ? AND version = ?)
    ORDER BY created_at
    """
    refs = snapshot.source_external_refs
    params = (
        approval.approval_digest, approval.candidate_id, snapshot.scope_type,
        snapshot.scope_id, str(refs.get("name", "")).strip(), approval.procedure_version,
    )
    return conn.execute(sql, params).fetchall()


def classify_existing_activation(
    conn: sqlite3.Connection,
    rows: list[sqlite3.Row],
    approval: ProcedureApprovalReceipt,
) -> ProcedureActivationReceipt:
    exact = [row for row in rows if procedure_row_matches(row, approval)]
    if len(rows) != 1 or len(exact) != 1:
        return rejected_activation(["conflicting procedure activation already exists"], approval)
    procedure = row_to_procedure(exact[0])
    link = exact_activation_link(conn, procedure)
    if not activation_state_consistent(conn, procedure, link):
        return rejected_activation(["existing procedure activation state is inconsistent"], approval)
    return successful_activation("replayed", approval, procedure, str(link["id"]))


def procedure_row_matches(row: sqlite3.Row, approval: ProcedureApprovalReceipt) -> bool:
    snapshot = approval.snapshot
    if snapshot is None:
        return False
    refs = snapshot.source_external_refs
    expected = {
        "candidate_observation_id": approval.candidate_id,
        "candidate_source_id": snapshot.source_id,
        "name": str(refs.get("name", "")).strip(),
        "version": approval.procedure_version,
        "scope_type": snapshot.scope_type,
        "scope_id": snapshot.scope_id,
        "body": snapshot.content,
        "snapshot_json": canonical_json(snapshot_payload(snapshot)),
        "authority": snapshot.authority,
        "confidence": snapshot.confidence,
        "candidate_digest": approval.candidate_digest,
        "approval_digest": approval.approval_digest,
        "approval_actor": approval.actor,
        "approval_reason": approval.reason,
        "lifecycle_status": "approved",
    }
    return all(str(row[key]) == str(value) for key, value in expected.items())


def exact_activation_link(conn: sqlite3.Connection, procedure: ApprovedProcedure) -> sqlite3.Row | None:
    sql = """
    SELECT id, reason FROM memory_links
    WHERE source_record_type = 'observation' AND source_record_id = ?
      AND link_type = 'promotes_to' AND target_record_type = 'procedure'
      AND target_record_id = ?
    """
    return conn.execute(sql, (procedure.candidate_id, procedure.procedure_id)).fetchone()


def activation_state_consistent(
    conn: sqlite3.Connection,
    procedure: ApprovedProcedure,
    link: sqlite3.Row | None,
) -> bool:
    row = conn.execute("SELECT review_status FROM observations WHERE id = ?", (procedure.candidate_id,)).fetchone()
    if row is None or row["review_status"] != "promoted" or link is None:
        return False
    tokens = (procedure.candidate_digest, procedure.approval_digest)
    if not all(token in str(link["reason"]) for token in tokens):
        return False
    return activation_audits_exist(conn, procedure, str(link["id"]))


def activation_audits_exist(conn: sqlite3.Connection, procedure: ApprovedProcedure, link_id: str) -> bool:
    refs = [
        ("procedure", procedure.procedure_id, "activate_approved_procedure"),
        ("observation", procedure.candidate_id, "promote_procedure_candidate"),
        ("memory_link", link_id, "link_procedure_candidate"),
    ]
    for record_type, record_id, action in refs:
        row = conn.execute(
            "SELECT reason FROM write_audits WHERE record_type = ? AND record_id = ? AND action = ? LIMIT 1",
            (record_type, record_id, action),
        ).fetchone()
        if row is None or procedure.candidate_digest not in row["reason"] or procedure.approval_digest not in row["reason"]:
            return False
    return True


def list_approved_procedures(
    db_path: str | Path,
    scope_type: str = "",
    scope_id: str = "",
    limit: int = 50,
    status: str = "approved",
) -> list[ApprovedProcedure]:
    status_value = status.strip().lower() or "approved"
    if status_value not in {"approved", "retired", "superseded", "all"}:
        raise ValueError(f"unsupported procedure lifecycle status: {status_value}")
    status_sql = "" if status_value == "all" else " AND lifecycle_status = ?"
    sql = PROCEDURE_SELECT + f"""
    WHERE (? = '' OR scope_type = ?) AND (? = '' OR scope_id = ?){status_sql}
    ORDER BY updated_at DESC LIMIT ?
    """
    params: tuple[Any, ...] = (scope_type, scope_type, scope_id, scope_id)
    params += (() if status_value == "all" else (status_value,))
    conn = open_read_only_database(Path(db_path))
    try:
        rows = conn.execute(sql, (*params, max(limit, 1))).fetchall()
    finally:
        conn.close()
    return [row_to_procedure(row) for row in rows]


def get_approved_procedure(db_path: str | Path, procedure_id: str) -> ApprovedProcedure | None:
    conn = open_read_only_database(Path(db_path))
    try:
        row = conn.execute(PROCEDURE_SELECT + " WHERE id = ?", (procedure_id,)).fetchone()
    finally:
        conn.close()
    return row_to_procedure(row) if row else None


def row_to_procedure(row: sqlite3.Row) -> ApprovedProcedure:
    return ApprovedProcedure(
        str(row["id"]), str(row["candidate_observation_id"]),
        str(row["candidate_source_id"]), str(row["name"]), str(row["version"]),
        str(row["scope_type"]), str(row["scope_id"]), str(row["body"]),
        json.loads(str(row["snapshot_json"])), str(row["authority"]),
        str(row["confidence"]), str(row["candidate_digest"]),
        str(row["approval_digest"]), str(row["approval_actor"]),
        str(row["approval_reason"]), str(row["lifecycle_status"]),
        str(row["created_at"]), str(row["updated_at"]),
    )


def successful_activation(
    status: str,
    approval: ProcedureApprovalReceipt,
    procedure: ApprovedProcedure,
    link_id: str,
) -> ProcedureActivationReceipt:
    return ProcedureActivationReceipt(
        True, status, approval.candidate_id, procedure.procedure_id,
        approval.approval_digest, approval.candidate_digest, procedure,
        link_id, list(approval.warnings), [],
    )


def rejected_activation(
    errors: list[str],
    approval: ProcedureApprovalReceipt | None = None,
) -> ProcedureActivationReceipt:
    return ProcedureActivationReceipt(
        False, "rejected", approval.candidate_id if approval else "", "",
        approval.approval_digest if approval else "",
        approval.candidate_digest if approval else "", None, "",
        list(approval.warnings) if approval else [], errors,
    )


def activation_reason(approval: ProcedureApprovalReceipt) -> str:
    return (
        f"candidate_digest={approval.candidate_digest}; "
        f"approval_digest={approval.approval_digest}; {approval.reason}"
    )


def procedure_identifier(approval_digest: str) -> str:
    return f"proc_{approval_digest[:16]}"


def procedure_insert_sql() -> str:
    return """
    INSERT INTO approved_procedures(
        id, candidate_observation_id, candidate_source_id, name, version,
        scope_type, scope_id, body, snapshot_json, authority, confidence,
        candidate_digest, approval_digest, approval_actor, approval_reason,
        lifecycle_status, created_at, updated_at
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """


def open_read_only_database(db_path: Path) -> sqlite3.Connection:
    uri = f"file:{db_path.resolve().as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA query_only = ON")
    return conn
