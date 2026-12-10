"""Read-only preflight and explicit link planning for GitHub EARO intake."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .earo import (
    DesignPattern,
    ExternalReference,
    MemoryComponent,
    SourceClaim,
    design_pattern_content,
    design_pattern_refs,
    external_reference_content,
    external_reference_refs,
    memory_component_content,
    memory_component_refs,
    source_claim_content,
    source_claim_refs,
)
from .github_intake import RepositoryIntakeProposal, RepositoryIntakeResult
from .operation_registry import load_operation_registry, matches_argument_type

TARGET_TABLES = {
    "observation": "observations",
    "event": "events",
    "project": "projects",
    "task": "tasks",
    "preference": "preferences",
}
CONCEPT_OPERATIONS = {
    "ExternalReference": "memory.earo.record_external_reference",
    "SourceClaim": "memory.earo.record_source_claim",
    "DesignPattern": "memory.earo.record_design_pattern",
    "MemoryComponent": "memory.earo.record_memory_component",
}


@dataclass(frozen=True)
class RepositoryLinkRequest:
    proposal_id: str
    link_type: str
    target_record_type: str
    target_record_id: str
    reason: str = ""


@dataclass(frozen=True)
class RepositoryPreflightEntry:
    proposal_id: str
    concept_type: str
    operation: str
    classification: str
    reason: str
    current_records: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class RepositoryLinkIntent:
    intent_id: str
    plan_digest: str
    source_proposal_id: str
    link_type: str
    target_record_type: str
    target_record_id: str
    target_snapshot: dict[str, Any]
    reason: str = ""


@dataclass(frozen=True)
class RepositoryPreflightPlan:
    ok: bool
    repository: str
    commit_sha: str
    plan_digest: str
    entries: list[RepositoryPreflightEntry] = field(default_factory=list)
    link_intents: list[RepositoryLinkIntent] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def preflight_github_repository(
    operations: Any,
    intake: RepositoryIntakeResult,
    link_requests: list[RepositoryLinkRequest] | None = None,
) -> RepositoryPreflightPlan:
    """Compare staged proposals with runtime state without writing anything."""
    errors = list(intake.errors)
    if not intake.ok:
        return RepositoryPreflightPlan(False, intake.repository, intake.resolved_commit_sha, "", warnings=list(intake.warnings), errors=errors)
    db_path = Path(getattr(operations, "db_path"))
    if not db_path.exists():
        errors.append("runtime database does not exist")
        return RepositoryPreflightPlan(False, intake.repository, intake.resolved_commit_sha, "", warnings=list(intake.warnings), errors=errors)
    with closing(open_read_only_database(db_path)) as conn:
        entries = [preflight_proposal(conn, proposal) for proposal in intake.proposals]
        link_specs, link_errors = validate_link_requests(conn, intake.proposals, entries, link_requests or [])
    errors.extend(link_errors)
    digest = preflight_digest(intake, entries, link_specs)
    intents = [link_intent(digest, spec) for spec in link_specs]
    warnings = sorted(set(intake.warnings + [warning for entry in entries for warning in entry.warnings]))
    ok = not errors and all(entry.classification != "unsupported" for entry in entries)
    return RepositoryPreflightPlan(ok, intake.repository, intake.resolved_commit_sha, digest, entries, intents, warnings, errors)


def open_read_only_database(db_path: Path) -> sqlite3.Connection:
    uri = f"file:{db_path.resolve().as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    return conn


def preflight_proposal(conn: sqlite3.Connection, proposal: RepositoryIntakeProposal) -> RepositoryPreflightEntry:
    contract_errors = operation_contract_errors(proposal)
    if contract_errors:
        return preflight_entry(proposal, "unsupported", "; ".join(contract_errors))
    try:
        expected_refs, expected_content = expected_earo_record(proposal)
    except (TypeError, ValueError) as exc:
        return preflight_entry(proposal, "unsupported", str(exc))
    candidates = current_earo_records(conn, proposal)
    exact = [row for row in candidates if row["content"] == expected_content and refs_match(row["external_refs"], expected_refs)]
    mismatched = [row for row in exact if provenance_state(proposal, row) == "different"]
    duplicates = [row for row in exact if provenance_state(proposal, row) != "different"]
    if mismatched:
        return preflight_entry(proposal, "conflict", "matching content has different commit/blob/path provenance", mismatched)
    if duplicates:
        warnings = provenance_warnings(proposal, duplicates)
        return preflight_entry(proposal, "duplicate", "matching EARO record already exists", duplicates, warnings)
    if candidates:
        return preflight_entry(proposal, "conflict", "EARO identity exists with different content or provenance", candidates)
    return preflight_entry(proposal, "create", "no matching EARO identity exists")


def operation_contract_errors(proposal: RepositoryIntakeProposal) -> list[str]:
    expected_operation = CONCEPT_OPERATIONS.get(proposal.concept_type)
    if expected_operation is None:
        return [f"unsupported EARO concept type: {proposal.concept_type}"]
    if proposal.operation != expected_operation:
        return [f"concept {proposal.concept_type} must use {expected_operation}"]
    try:
        spec = load_operation_registry().require(proposal.operation)
    except ValueError as exc:
        return [str(exc)]
    required = set(spec.args.get("required", []))
    optional_types = dict(spec.args.get("optional", {}))
    allowed = required | set(optional_types)
    errors: list[str] = []
    missing = sorted(required - set(proposal.arguments))
    extra = sorted(set(proposal.arguments) - allowed)
    if missing:
        errors.append("missing arguments: " + ", ".join(missing))
    if extra:
        errors.append("unsupported arguments: " + ", ".join(extra))
    expected_types = {name: "string" for name in required} | optional_types
    for name, value in proposal.arguments.items():
        expected = expected_types.get(name)
        if expected and not matches_argument_type(value, expected):
            errors.append(f"{name} must be {expected}")
    return errors


def current_earo_records(conn: sqlite3.Connection, proposal: RepositoryIntakeProposal) -> list[dict[str, Any]]:
    sql = """
    SELECT observations.id, observations.content, sources.external_refs_json
    FROM observations JOIN sources ON observations.source_id = sources.id
    WHERE sources.channel = 'earo' ORDER BY observations.created_at
    """
    rows = [earo_row(row) for row in conn.execute(sql).fetchall()]
    return [row for row in rows if semantic_identity_matches(row["external_refs"], proposal)]


def semantic_identity_matches(refs: dict[str, Any], proposal: RepositoryIntakeProposal) -> bool:
    args = proposal.arguments
    if refs.get("earo_type") != proposal.concept_type:
        return False
    if proposal.concept_type == "ExternalReference":
        return refs.get("title") == args.get("title")
    if proposal.concept_type == "DesignPattern":
        return refs.get("name") == args.get("name")
    if proposal.concept_type == "MemoryComponent":
        return refs.get("reference_title") == args.get("reference_title") and refs.get("name") == args.get("name")
    return refs.get("reference_title") == args.get("reference_title")


def expected_earo_record(proposal: RepositoryIntakeProposal) -> tuple[dict[str, str], str]:
    args = proposal.arguments
    if proposal.concept_type == "ExternalReference":
        item = ExternalReference(**args)
        return external_reference_refs(item), external_reference_content(item)
    if proposal.concept_type == "SourceClaim":
        item = SourceClaim(**args)
        return source_claim_refs(item), source_claim_content(item)
    if proposal.concept_type == "DesignPattern":
        item = DesignPattern(**args)
        return design_pattern_refs(item), design_pattern_content(item)
    if proposal.concept_type == "MemoryComponent":
        item = MemoryComponent(**args)
        return memory_component_refs(item), memory_component_content(item)
    raise ValueError(f"unsupported EARO concept type: {proposal.concept_type}")


def refs_match(current: dict[str, Any], expected: dict[str, str]) -> bool:
    return all(current.get(key) == value for key, value in expected.items())


def provenance_state(proposal: RepositoryIntakeProposal, row: dict[str, Any]) -> str:
    required = ("commit_sha", "blob_sha", "path")
    refs = row["external_refs"]
    present = [key for key in required if refs.get(key)]
    if not present:
        return "missing"
    return "match" if all(refs.get(key) == proposal.provenance.get(key) for key in required) else "different"


def provenance_warnings(proposal: RepositoryIntakeProposal, rows: list[dict[str, Any]]) -> list[str]:
    if any(provenance_state(proposal, row) == "missing" for row in rows):
        return [f"matching record for {proposal.proposal_id} lacks exact commit/blob/path source metadata"]
    return []


def validate_link_requests(
    conn: sqlite3.Connection,
    proposals: list[RepositoryIntakeProposal],
    entries: list[RepositoryPreflightEntry],
    requests: list[RepositoryLinkRequest],
) -> tuple[list[dict[str, Any]], list[str]]:
    proposal_ids = {proposal.proposal_id for proposal in proposals}
    classifications = {entry.proposal_id: entry.classification for entry in entries}
    specs: list[dict[str, Any]] = []
    errors: list[str] = []
    seen: set[tuple[str, str, str, str]] = set()
    for request in sorted(requests, key=link_request_key):
        key = link_request_key(request)
        if key in seen:
            errors.append(f"duplicate link request for {request.proposal_id}")
            continue
        seen.add(key)
        error = link_request_error(conn, proposal_ids, classifications, request)
        if error:
            errors.append(error)
            continue
        specs.append({"request": asdict(request), "target_snapshot": target_snapshot(conn, request)})
    return specs, errors


def link_request_error(
    conn: sqlite3.Connection,
    proposal_ids: set[str],
    classifications: dict[str, str],
    request: RepositoryLinkRequest,
) -> str:
    if request.proposal_id not in proposal_ids:
        return f"unknown proposal ID {request.proposal_id}"
    if classifications.get(request.proposal_id) in {"conflict", "unsupported"}:
        return f"proposal {request.proposal_id} is not linkable while classified {classifications[request.proposal_id]}"
    if not request.link_type.strip():
        return f"link type is required for {request.proposal_id}"
    table = TARGET_TABLES.get(request.target_record_type)
    if not table:
        return f"unsupported link target type {request.target_record_type}"
    row = conn.execute(f"SELECT id FROM {table} WHERE id = ?", (request.target_record_id,)).fetchone()
    if row is None:
        return f"link target does not exist: {request.target_record_type}:{request.target_record_id}"
    return ""


def target_snapshot(conn: sqlite3.Connection, request: RepositoryLinkRequest) -> dict[str, Any]:
    table = TARGET_TABLES[request.target_record_type]
    row = conn.execute(f"SELECT * FROM {table} WHERE id = ?", (request.target_record_id,)).fetchone()
    return dict(row) if row else {}


def preflight_digest(
    intake: RepositoryIntakeResult,
    entries: list[RepositoryPreflightEntry],
    link_specs: list[dict[str, Any]],
) -> str:
    payload = {
        "version": 1,
        "repository": intake.repository,
        "requested_revision": intake.requested_revision,
        "commit_sha": intake.resolved_commit_sha,
        "proposals": [proposal_payload(item) for item in sorted(intake.proposals, key=lambda item: item.proposal_id)],
        "entries": [asdict(item) for item in sorted(entries, key=lambda item: item.proposal_id)],
        "links": link_specs,
    }
    digest = hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()
    return f"earoplan_{digest}"


def link_intent(plan_digest: str, spec: dict[str, Any]) -> RepositoryLinkIntent:
    request = RepositoryLinkRequest(**spec["request"])
    payload = {"plan_digest": plan_digest, **spec}
    digest = hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()
    return RepositoryLinkIntent(
        f"earolink_{digest[:24]}",
        plan_digest,
        request.proposal_id,
        request.link_type,
        request.target_record_type,
        request.target_record_id,
        dict(spec["target_snapshot"]),
        request.reason,
    )


def proposal_payload(proposal: RepositoryIntakeProposal) -> dict[str, Any]:
    return {
        "proposal_id": proposal.proposal_id,
        "concept_type": proposal.concept_type,
        "operation": proposal.operation,
        "source_path": proposal.source_path,
        "arguments": proposal.arguments,
        "provenance": proposal.provenance,
    }


def preflight_entry(
    proposal: RepositoryIntakeProposal,
    classification: str,
    reason: str,
    current_records: list[dict[str, Any]] | None = None,
    warnings: list[str] | None = None,
) -> RepositoryPreflightEntry:
    return RepositoryPreflightEntry(
        proposal.proposal_id,
        proposal.concept_type,
        proposal.operation,
        classification,
        reason,
        current_records or [],
        warnings or [],
    )


def earo_row(row: sqlite3.Row) -> dict[str, Any]:
    try:
        refs = json.loads(row["external_refs_json"] or "{}")
    except json.JSONDecodeError:
        refs = {}
    return {"id": row["id"], "content": row["content"], "external_refs": refs}


def link_request_key(request: RepositoryLinkRequest) -> tuple[str, str, str, str]:
    return request.proposal_id, request.link_type, request.target_record_type, request.target_record_id


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)
