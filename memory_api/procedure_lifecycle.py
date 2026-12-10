"""Explicit retirement and supersession for approved procedural memory."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
from pathlib import Path
import sqlite3
from typing import Any

from .adapter_ids import now_iso
from .db import session
from .procedure_activation import (
    ApprovedProcedure,
    PROCEDURE_SELECT,
    open_read_only_database,
    row_to_procedure,
)
from .procedures import canonical_json
from .storage import audit_write, link_records


LIFECYCLE_TARGETS = {"retired", "superseded"}


@dataclass(frozen=True)
class ProcedureLifecycleReceipt:
    ok: bool
    status: str
    procedure_id: str
    target_status: str
    expected_approval_digest: str
    replacement_procedure_id: str = ""
    transition_digest: str = ""
    procedure: ApprovedProcedure | None = None
    replacement: ApprovedProcedure | None = None
    link_id: str = ""
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


class LifecycleRejected(Exception):
    """Internal rollback signal for a rejected lifecycle transition."""


def transition_approved_procedure(
    db_path: str | Path,
    procedure_id: str,
    expected_approval_digest: str,
    target_status: str,
    actor: str,
    reason: str,
    replacement_procedure_id: str = "",
) -> ProcedureLifecycleReceipt:
    values = lifecycle_values(
        procedure_id, expected_approval_digest, target_status,
        actor, reason, replacement_procedure_id,
    )
    errors = lifecycle_input_errors(values)
    if errors:
        return rejected_lifecycle(values, errors)
    current, replacement, errors = read_lifecycle_state(Path(db_path), values)
    if errors or current is None:
        return rejected_lifecycle(values, errors)
    digest = lifecycle_digest(values, current, replacement)
    if current.status == values["target_status"]:
        return classify_replay(Path(db_path), values, current, replacement, digest)
    errors = initial_transition_errors(values, current, replacement)
    if errors:
        return rejected_lifecycle(values, errors, current, replacement, digest)
    return persist_lifecycle(Path(db_path), values, digest)


def lifecycle_values(
    procedure_id: str,
    expected_digest: str,
    target_status: str,
    actor: str,
    reason: str,
    replacement_id: str,
) -> dict[str, str]:
    return {
        "procedure_id": procedure_id.strip(),
        "expected_approval_digest": expected_digest.strip(),
        "target_status": target_status.strip().lower(),
        "actor": actor.strip(),
        "reason": reason.strip(),
        "replacement_procedure_id": replacement_id.strip(),
    }


def lifecycle_input_errors(values: dict[str, str]) -> list[str]:
    labels = {
        "procedure_id": "procedure ID",
        "expected_approval_digest": "expected approval digest",
        "target_status": "target status",
        "actor": "lifecycle actor",
        "reason": "lifecycle reason",
    }
    errors = [f"{label} is required" for key, label in labels.items() if not values[key]]
    target = values["target_status"]
    replacement = values["replacement_procedure_id"]
    if target and target not in LIFECYCLE_TARGETS:
        errors.append(f"unsupported procedure lifecycle target: {target}")
    if target == "superseded" and not replacement:
        errors.append("replacement procedure ID is required for supersession")
    if target == "retired" and replacement:
        errors.append("replacement procedure ID is not allowed for retirement")
    if replacement and replacement == values["procedure_id"]:
        errors.append("procedure cannot supersede itself")
    return errors


def read_lifecycle_state(
    db_path: Path,
    values: dict[str, str],
) -> tuple[ApprovedProcedure | None, ApprovedProcedure | None, list[str]]:
    if not db_path.is_file():
        return None, None, [f"runtime database does not exist: {db_path}"]
    conn: sqlite3.Connection | None = None
    try:
        conn = open_read_only_database(db_path)
        current = load_procedure(conn, values["procedure_id"])
        replacement = load_replacement(conn, values)
        errors = lifecycle_state_errors(values, current, replacement, allow_replay=True)
        return current, replacement, errors
    except sqlite3.Error as exc:
        return None, None, [f"procedure lifecycle preflight failed: {exc}"]
    finally:
        if conn is not None:
            conn.close()


def load_replacement(
    conn: sqlite3.Connection,
    values: dict[str, str],
) -> ApprovedProcedure | None:
    replacement_id = values["replacement_procedure_id"]
    return load_procedure(conn, replacement_id) if replacement_id else None


def lifecycle_state_errors(
    values: dict[str, str],
    current: ApprovedProcedure | None,
    replacement: ApprovedProcedure | None,
    allow_replay: bool,
) -> list[str]:
    errors: list[str] = []
    if current is None:
        return [f"approved procedure not found: {values['procedure_id']}"]
    if current.approval_digest != values["expected_approval_digest"]:
        errors.append("expected approval digest does not match current procedure")
    allowed = {"approved", values["target_status"]} if allow_replay else {"approved"}
    if current.status not in allowed:
        errors.append(f"procedure lifecycle transition requires approved state, found {current.status}")
    if values["target_status"] == "superseded":
        errors.extend(replacement_errors(current, replacement))
    return errors


def replacement_errors(
    current: ApprovedProcedure,
    replacement: ApprovedProcedure | None,
) -> list[str]:
    if replacement is None:
        return ["replacement approved procedure not found"]
    errors: list[str] = []
    if replacement.scope_type != current.scope_type or replacement.scope_id != current.scope_id:
        errors.append("replacement procedure scope does not match current procedure")
    if replacement.name != current.name:
        errors.append("replacement procedure name does not match current procedure")
    if replacement.version == current.version:
        errors.append("replacement procedure version must differ from current procedure")
    if replacement.approval_digest == current.approval_digest:
        errors.append("replacement procedure approval digest must differ from current procedure")
    return errors


def initial_transition_errors(
    values: dict[str, str],
    current: ApprovedProcedure,
    replacement: ApprovedProcedure | None,
) -> list[str]:
    errors = lifecycle_state_errors(values, current, replacement, allow_replay=False)
    if replacement is not None and replacement.status != "approved":
        errors.append("replacement procedure must be approved")
    return errors


def lifecycle_digest(
    values: dict[str, str],
    current: ApprovedProcedure,
    replacement: ApprovedProcedure | None,
) -> str:
    payload = {
        "procedure_id": current.procedure_id,
        "expected_approval_digest": values["expected_approval_digest"],
        "target_status": values["target_status"],
        "actor": values["actor"],
        "reason": values["reason"],
        "replacement_procedure_id": replacement.procedure_id if replacement else "",
        "replacement_approval_digest": replacement.approval_digest if replacement else "",
    }
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def classify_replay(
    db_path: Path,
    values: dict[str, str],
    current: ApprovedProcedure,
    replacement: ApprovedProcedure | None,
    digest: str,
) -> ProcedureLifecycleReceipt:
    conn = open_read_only_database(db_path)
    try:
        link = exact_lifecycle_link(conn, values, current, replacement, digest)
        consistent = link is not None and lifecycle_audits_exist(
            conn, values, current, str(link["id"]), digest,
        )
    finally:
        conn.close()
    if not consistent or link is None:
        return rejected_lifecycle(
            values, ["existing procedure lifecycle state conflicts with requested transition"],
            current, replacement, digest,
        )
    return successful_lifecycle("replayed", values, current, replacement, digest, str(link["id"]))


def persist_lifecycle(
    db_path: Path,
    values: dict[str, str],
    expected_transition_digest: str,
) -> ProcedureLifecycleReceipt:
    try:
        with session(db_path) as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = load_procedure(conn, values["procedure_id"])
            replacement = load_replacement(conn, values)
            errors = lifecycle_state_errors(values, current, replacement, allow_replay=True)
            if errors or current is None:
                raise LifecycleRejected("; ".join(errors))
            digest = lifecycle_digest(values, current, replacement)
            if digest != expected_transition_digest:
                raise LifecycleRejected("procedure lifecycle state changed before transition")
            if current.status == values["target_status"]:
                return replay_in_transaction(conn, values, current, replacement, digest)
            errors = initial_transition_errors(values, current, replacement)
            if errors:
                raise LifecycleRejected("; ".join(errors))
            updated, link_id = write_lifecycle_transition(conn, values, current, replacement, digest)
        return successful_lifecycle("transitioned", values, updated, replacement, digest, link_id)
    except LifecycleRejected as exc:
        return rejected_lifecycle(values, [str(exc)], transition_digest=expected_transition_digest)
    except Exception as exc:
        return rejected_lifecycle(
            values, [f"procedure lifecycle transition failed: {exc}"],
            transition_digest=expected_transition_digest,
        )


def replay_in_transaction(
    conn: sqlite3.Connection,
    values: dict[str, str],
    current: ApprovedProcedure,
    replacement: ApprovedProcedure | None,
    digest: str,
) -> ProcedureLifecycleReceipt:
    link = exact_lifecycle_link(conn, values, current, replacement, digest)
    if link is None or not lifecycle_audits_exist(conn, values, current, str(link["id"]), digest):
        raise LifecycleRejected("existing procedure lifecycle state conflicts with requested transition")
    return successful_lifecycle("replayed", values, current, replacement, digest, str(link["id"]))


def write_lifecycle_transition(
    conn: sqlite3.Connection,
    values: dict[str, str],
    current: ApprovedProcedure,
    replacement: ApprovedProcedure | None,
    digest: str,
) -> tuple[ApprovedProcedure, str]:
    stamp = now_iso()
    cursor = conn.execute(
        "UPDATE approved_procedures SET lifecycle_status = ?, updated_at = ? "
        "WHERE id = ? AND lifecycle_status = 'approved' AND approval_digest = ?",
        (values["target_status"], stamp, current.procedure_id, values["expected_approval_digest"]),
    )
    if cursor.rowcount != 1:
        raise LifecycleRejected("procedure lifecycle state changed before transition")
    source_id, target_id, link_type = lifecycle_link_identity(values, current, replacement)
    reason = lifecycle_reason(values, current, replacement, digest)
    link_id = link_records(
        conn, "procedure", source_id, link_type, "procedure", target_id,
        reason, values["actor"],
    )
    audit_lifecycle(conn, values, current, link_id, reason)
    updated = load_procedure(conn, current.procedure_id)
    if updated is None:
        raise LifecycleRejected("updated procedure could not be read")
    return updated, link_id


def lifecycle_link_identity(
    values: dict[str, str],
    current: ApprovedProcedure,
    replacement: ApprovedProcedure | None,
) -> tuple[str, str, str]:
    if values["target_status"] == "retired":
        return current.procedure_id, current.procedure_id, "retires"
    if replacement is None:
        raise LifecycleRejected("replacement approved procedure not found")
    return replacement.procedure_id, current.procedure_id, "supersedes"


def lifecycle_reason(
    values: dict[str, str],
    current: ApprovedProcedure,
    replacement: ApprovedProcedure | None,
    digest: str,
) -> str:
    replacement_digest = replacement.approval_digest if replacement else ""
    return (
        f"transition_digest={digest}; current_approval_digest={current.approval_digest}; "
        f"replacement_approval_digest={replacement_digest}; {values['reason']}"
    )


def audit_lifecycle(
    conn: sqlite3.Connection,
    values: dict[str, str],
    current: ApprovedProcedure,
    link_id: str,
    reason: str,
) -> None:
    action = lifecycle_action(values["target_status"])
    audit_write(conn, "procedure", current.procedure_id, action, values["actor"], reason)
    audit_write(conn, "memory_link", link_id, "link_procedure_lifecycle", values["actor"], reason)


def exact_lifecycle_link(
    conn: sqlite3.Connection,
    values: dict[str, str],
    current: ApprovedProcedure,
    replacement: ApprovedProcedure | None,
    digest: str,
) -> sqlite3.Row | None:
    source_id, target_id, link_type = lifecycle_link_identity(values, current, replacement)
    rows = conn.execute(
        "SELECT id, reason FROM memory_links WHERE source_record_type = 'procedure' "
        "AND source_record_id = ? AND link_type = ? AND target_record_type = 'procedure' "
        "AND target_record_id = ?",
        (source_id, link_type, target_id),
    ).fetchall()
    exact = [row for row in rows if digest in str(row["reason"])]
    return exact[0] if len(rows) == 1 and len(exact) == 1 else None


def lifecycle_audits_exist(
    conn: sqlite3.Connection,
    values: dict[str, str],
    current: ApprovedProcedure,
    link_id: str,
    digest: str,
) -> bool:
    refs = [
        ("procedure", current.procedure_id, lifecycle_action(values["target_status"])),
        ("memory_link", link_id, "link_procedure_lifecycle"),
    ]
    for record_type, record_id, action in refs:
        row = conn.execute(
            "SELECT reason FROM write_audits WHERE record_type = ? AND record_id = ? AND action = ? LIMIT 1",
            (record_type, record_id, action),
        ).fetchone()
        if row is None or digest not in str(row["reason"]):
            return False
    return True


def load_procedure(conn: sqlite3.Connection, procedure_id: str) -> ApprovedProcedure | None:
    row = conn.execute(PROCEDURE_SELECT + " WHERE id = ?", (procedure_id,)).fetchone()
    return row_to_procedure(row) if row else None


def lifecycle_action(target_status: str) -> str:
    return "retire_approved_procedure" if target_status == "retired" else "supersede_approved_procedure"


def successful_lifecycle(
    status: str,
    values: dict[str, str],
    procedure: ApprovedProcedure,
    replacement: ApprovedProcedure | None,
    digest: str,
    link_id: str,
) -> ProcedureLifecycleReceipt:
    return ProcedureLifecycleReceipt(
        True, status, procedure.procedure_id, values["target_status"],
        values["expected_approval_digest"], values["replacement_procedure_id"],
        digest, procedure, replacement, link_id, [], [],
    )


def rejected_lifecycle(
    values: dict[str, str],
    errors: list[str],
    procedure: ApprovedProcedure | None = None,
    replacement: ApprovedProcedure | None = None,
    transition_digest: str = "",
) -> ProcedureLifecycleReceipt:
    return ProcedureLifecycleReceipt(
        False, "rejected", values.get("procedure_id", ""),
        values.get("target_status", ""), values.get("expected_approval_digest", ""),
        values.get("replacement_procedure_id", ""), transition_digest,
        procedure, replacement, "", [], errors,
    )
