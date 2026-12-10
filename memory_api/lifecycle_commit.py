"""Explicit append-first turn commit composition for lifecycle-v1."""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import asdict, dataclass, replace
from typing import TYPE_CHECKING, Any

from .boundary import assess_recall, boundary_from_refs, refs_with_boundary
from .db import session
from .lifecycle import (
    CONTRACT_VERSION,
    elapsed_ms,
    normalize_scope,
    normalize_session,
    normalize_text,
    require_contract,
    require_text,
)
from .lifecycle_replay import (
    LifecycleReplayConflict,
    content_digest,
    finalize_request,
    lookup_candidate,
    reserve_request,
    store_candidate,
    wait_for_terminal_request,
)
from .links import record_exists
from .ownership import store_owner_error
from .schemas import (
    CommitCandidateResult,
    CommitTurnReceipt,
    CommitTurnResponse,
    LifecycleIdempotency,
    LifecycleSession,
    MemoryBoundary,
    SourceRef,
)
from .storage import fetch_source, fetch_source_id

if TYPE_CHECKING:
    from .operations import MemoryOperations

COMMIT_TURN_OPERATION = "memory.commit_turn"
SELECTION_POLICY = "explicit_candidates"
CANDIDATE_KINDS = {
    "observation", "outcome", "tool_evidence",
    "correction", "forget", "supersession",
}
REPLACEMENT_KINDS = {"observation", "outcome", "tool_evidence"}
TERMINAL_REQUEST_STATUSES = {"ok", "no_op"}
MAX_CANDIDATES = 50
MAX_CANDIDATE_JSON = 20000
MAX_TEXT = 8000
MAX_REASON = 2000
MAX_EVENT_TYPE = 120
MAX_SOURCE_REFS_JSON = 8000


class CandidateError(ValueError):
    """Candidate-level validation or policy failure."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class CommitRequest:
    contract_version: str
    request_id: str
    idempotency_key: str
    scope: MemoryBoundary
    user_id: str
    session: LifecycleSession
    selection_policy: str
    candidates: list[dict[str, Any]]
    strict: bool


@dataclass(frozen=True)
class CandidateExecution:
    written: list[dict[str, Any]]
    links: list[dict[str, Any]]


def commit_turn(
    ops: "MemoryOperations",
    request_id: str,
    idempotency_key: str,
    scope: dict[str, Any],
    candidates: list[dict[str, Any]],
    contract_version: str = CONTRACT_VERSION,
    session: dict[str, Any] | None = None,
    selection_policy: str = SELECTION_POLICY,
    strict: bool = False,
) -> CommitTurnResponse:
    started = time.perf_counter()
    request = normalize_commit_request(
        request_id, idempotency_key, scope, candidates,
        contract_version, session, selection_policy, strict,
    )
    payload = replay_payload(request)
    owner_error = store_owner_error(ops.db_path, ops.owner_agent_id)
    if owner_error is not None:
        if request.strict:
            raise owner_error
        return unavailable_response(request, payload, owner_error, started)
    policy_error = request_policy_error(request)
    if policy_error:
        return rejected_response(request, payload, policy_error, started)
    lookup = reserve_commit_request(ops, request, payload, started)
    if isinstance(lookup, CommitTurnResponse):
        return lookup
    replay = resolve_commit_replay(ops, request, payload, lookup, started)
    if replay is not None:
        return replay
    return execute_commit(ops, request, payload, started)


def reserve_commit_request(
    ops: "MemoryOperations",
    request: CommitRequest,
    payload: dict[str, Any],
    started: float,
):
    try:
        return reserve_request(
            ops.db_path, COMMIT_TURN_OPERATION,
            request.idempotency_key, payload, request.scope.project_id,
        )
    except LifecycleReplayConflict as exc:
        return rejected_response(request, payload, str(exc), started, True)
    except (sqlite3.Error, OSError) as exc:
        if request.strict:
            raise
        return unavailable_response(request, payload, exc, started)


def resolve_commit_replay(
    ops: "MemoryOperations",
    request: CommitRequest,
    payload: dict[str, Any],
    lookup: Any,
    started: float,
) -> CommitTurnResponse | None:
    if lookup.state != "replayed":
        return None
    if lookup.status in TERMINAL_REQUEST_STATUSES:
        return replayed_response(request, lookup.response or {}, started)
    if lookup.status != "processing":
        return None
    lookup = wait_for_terminal_request(
        ops.db_path, COMMIT_TURN_OPERATION,
        request.idempotency_key, payload,
        TERMINAL_REQUEST_STATUSES, request.scope.project_id,
    )
    if lookup.status in TERMINAL_REQUEST_STATUSES:
        return replayed_response(request, lookup.response or {}, started)
    return in_progress_response(request, payload, started)


def normalize_commit_request(
    request_id: str,
    idempotency_key: str,
    scope: dict[str, Any],
    candidates: list[dict[str, Any]],
    contract_version: str,
    session: dict[str, Any] | None,
    selection_policy: str,
    strict: bool,
) -> CommitRequest:
    require_contract(contract_version)
    clean_request = require_text(request_id, "request_id")
    clean_key = require_text(idempotency_key, "idempotency_key")
    if not isinstance(candidates, list):
        raise ValueError("candidates must be an array")
    if len(candidates) > MAX_CANDIDATES:
        raise ValueError(f"candidates exceeds {MAX_CANDIDATES}")
    if not all(isinstance(item, dict) for item in candidates):
        raise ValueError("every candidate must be an object")
    if not isinstance(strict, bool):
        raise ValueError("strict must be boolean")
    boundary = normalize_scope(scope)
    return CommitRequest(
        contract_version, clean_request, clean_key, boundary,
        str(scope.get("user_id") or ""), normalize_session(session),
        str(selection_policy or "").strip(), candidates, strict,
    )


def replay_payload(request: CommitRequest) -> dict[str, Any]:
    return {
        "contract_version": request.contract_version,
        "operation": COMMIT_TURN_OPERATION,
        "scope": asdict(request.scope),
        "user_id": request.user_id,
        "session": asdict(request.session),
        "selection_policy": request.selection_policy,
        "candidates": request.candidates,
    }


def request_policy_error(request: CommitRequest) -> str:
    if request.selection_policy != SELECTION_POLICY:
        return "selection_policy must equal explicit_candidates"
    keys: list[str] = []
    for candidate in request.candidates:
        key = normalize_text(candidate.get("candidate_key"))
        if not key:
            return "every candidate requires candidate_key"
        if len(key) > 240:
            return "candidate_key exceeds 240 characters"
        keys.append(key)
    if len(keys) != len(set(keys)):
        return "candidate_key values must be unique within the request"
    return ""


def execute_commit(
    ops: "MemoryOperations",
    request: CommitRequest,
    payload: dict[str, Any],
    started: float,
) -> CommitTurnResponse:
    results = [process_candidate(ops, request, item) for item in request.candidates]
    response = build_response(request, payload, results, started)
    try:
        finalize_request(
            ops.db_path, COMMIT_TURN_OPERATION, request.idempotency_key,
            payload, response.status, asdict(response), request.scope.project_id,
        )
    except (sqlite3.Error, OSError) as exc:
        if request.strict and not successful_count(results):
            raise
        response = ledger_failure_response(response, exc)
    return response


def process_candidate(
    ops: "MemoryOperations",
    request: CommitRequest,
    candidate: dict[str, Any],
) -> CommitCandidateResult:
    key = normalize_text(candidate.get("candidate_key"))
    kind = normalize_text(candidate.get("kind")).lower()
    try:
        lookup = lookup_candidate(
            ops.db_path, COMMIT_TURN_OPERATION, request.idempotency_key,
            key, candidate, request.scope.project_id,
        )
        if lookup.state == "replayed":
            return replay_candidate(lookup.result or {}, key, kind)
        validate_candidate(candidate, kind)
        execution = execute_candidate(ops, request, candidate, kind)
        result = successful_candidate(candidate, kind, execution)
        store_candidate(
            ops.db_path, COMMIT_TURN_OPERATION, request.idempotency_key,
            key, candidate, "written", asdict(result), request.scope.project_id,
        )
        return result
    except LifecycleReplayConflict as exc:
        return failed_candidate(candidate, kind, "idempotency_conflict", exc)
    except CandidateError as exc:
        return failed_candidate(candidate, kind, exc.code, exc)
    except (sqlite3.Error, OSError) as exc:
        if request.strict:
            raise
        return failed_candidate(candidate, kind, "memory_unavailable", exc)
    except ValueError as exc:
        return failed_candidate(candidate, kind, "invalid_candidate", exc)
    except Exception as exc:  # preserve per-candidate evidence for unexpected failures
        return failed_candidate(candidate, kind, "execution_failed", exc)


def validate_candidate(candidate: dict[str, Any], kind: str) -> None:
    if kind not in CANDIDATE_KINDS:
        raise CandidateError("unsupported_candidate_kind", f"unsupported candidate kind: {kind}")
    if len(json.dumps(candidate, ensure_ascii=False, sort_keys=True)) > MAX_CANDIDATE_JSON:
        raise CandidateError("candidate_too_large", "candidate exceeds JSON size cap")
    required_text(candidate.get("reason"), "reason", MAX_REASON)
    if kind == "observation":
        required_text(candidate.get("content"), "content", MAX_TEXT)
    elif kind in {"outcome", "tool_evidence"}:
        required_text(candidate.get("summary"), "summary", MAX_TEXT)
        optional_text(candidate.get("event_type"), "event_type", MAX_EVENT_TYPE)
    if kind == "tool_evidence":
        require_source_refs(candidate.get("source_refs"))
    if kind in {"correction", "forget", "supersession"}:
        normalize_target(candidate.get("target"))
    if kind in {"supersession"}:
        validate_replacement(candidate.get("replacement"))
    if kind == "correction" and candidate.get("replacement") is not None:
        validate_replacement(candidate.get("replacement"))
    optional_source_refs(candidate.get("source_refs"))


def execute_candidate(
    ops: "MemoryOperations",
    request: CommitRequest,
    candidate: dict[str, Any],
    kind: str,
) -> CandidateExecution:
    if kind in REPLACEMENT_KINDS:
        result = write_append(ops, request, candidate, kind)
        return CandidateExecution([asdict(result)], [])
    target_type, target_id = normalize_target(candidate.get("target"))
    validate_target(ops, target_type, target_id, request.scope)
    if kind == "forget":
        return execute_forget(ops, candidate, target_type, target_id)
    if kind == "correction":
        return execute_correction(ops, request, candidate, target_type, target_id)
    return execute_supersession(ops, request, candidate, target_type, target_id)


def execute_forget(
    ops: "MemoryOperations",
    candidate: dict[str, Any],
    target_type: str,
    target_id: str,
) -> CandidateExecution:
    result = ops.forget(target_type, target_id, str(candidate["reason"]))
    return CandidateExecution(
        [asdict(result)], related_links(ops, result.record_type, result.record_id),
    )


def execute_correction(
    ops: "MemoryOperations",
    request: CommitRequest,
    candidate: dict[str, Any],
    target_type: str,
    target_id: str,
) -> CandidateExecution:
    written: list[dict[str, Any]] = []
    links: list[dict[str, Any]] = []
    replacement = candidate.get("replacement")
    replacement_result = None
    if replacement is not None:
        replacement_result = write_replacement(
            ops, request, candidate, replacement, target_type, target_id,
        )
        written.append(asdict(replacement_result))
    correction = ops.correct(target_type, target_id, str(candidate["reason"]))
    written.append(asdict(correction))
    links.extend(related_links(ops, correction.record_type, correction.record_id))
    if replacement_result is not None:
        link = ops.supersede_memory(
            target_type, target_id, replacement_result.record_type,
            replacement_result.record_id, str(candidate["reason"]),
        )
        links.append(link_detail(ops, link.record_id))
    return CandidateExecution(written, links)


def execute_supersession(
    ops: "MemoryOperations",
    request: CommitRequest,
    candidate: dict[str, Any],
    target_type: str,
    target_id: str,
) -> CandidateExecution:
    replacement = write_replacement(
        ops, request, candidate, candidate["replacement"],
        target_type, target_id,
    )
    link = ops.supersede_memory(
        target_type, target_id, replacement.record_type,
        replacement.record_id, str(candidate["reason"]),
    )
    status = ops.set_review_status(
        target_type, target_id, "superseded", str(candidate["reason"]),
    )
    return CandidateExecution(
        [asdict(replacement), asdict(status)], [link_detail(ops, link.record_id)],
    )


def write_replacement(
    ops: "MemoryOperations",
    request: CommitRequest,
    parent: dict[str, Any],
    replacement: dict[str, Any],
    target_type: str,
    target_id: str,
):
    enriched = dict(replacement)
    enriched.setdefault("reason", parent["reason"])
    metadata = {
        "replacement_for": f"{target_type}:{target_id}",
        "parent_candidate_key": parent["candidate_key"],
    }
    return write_append(
        ops, request, enriched, str(enriched["kind"]), metadata,
    )


def write_append(
    ops: "MemoryOperations",
    request: CommitRequest,
    candidate: dict[str, Any],
    kind: str,
    extra_refs: dict[str, Any] | None = None,
):
    source = lifecycle_source(request, candidate, kind, extra_refs)
    reason = str(candidate["reason"])
    if kind == "observation":
        return ops.record_observation_with_source(
            source, str(candidate["content"]), reason,
        )
    event_type = str(candidate.get("event_type") or default_event_type(kind))
    return ops.record_event_with_source(
        source, event_type, str(candidate["summary"]), reason,
    )


def lifecycle_source(
    request: CommitRequest,
    candidate: dict[str, Any],
    kind: str,
    extra_refs: dict[str, Any] | None = None,
) -> SourceRef:
    refs = dict(candidate.get("source_refs") or {})
    refs.update(extra_refs or {})
    refs.update({
        "contract_version": request.contract_version,
        "lifecycle_operation": COMMIT_TURN_OPERATION,
        "request_id": request.request_id,
        "idempotency_key": request.idempotency_key,
        "candidate_key": str(candidate.get("candidate_key") or "replacement"),
        "candidate_kind": kind,
        "session": asdict(request.session),
    })
    if request.user_id:
        refs["user_id"] = request.user_id
    return SourceRef(
        "lifecycle", "commit_turn", request.scope.agent_id,
        refs_with_boundary(refs, request.scope),
    )


def validate_target(
    ops: "MemoryOperations",
    record_type: str,
    record_id: str,
    boundary: MemoryBoundary,
) -> None:
    with session(ops.db_path) as conn:
        if not record_exists(conn, record_type, record_id):
            raise CandidateError(
                "target_missing", f"target record not found: {record_type}:{record_id}",
            )
        source_id = fetch_source_id(conn, record_type, record_id)
        source = fetch_source(conn, source_id)
    refs = source.get("external_refs", {}) if isinstance(source, dict) else {}
    record_boundary = boundary_from_refs(refs if isinstance(refs, dict) else {})
    decision = assess_recall(record_boundary, boundary, False)
    if not decision.allowed:
        raise CandidateError("target_scope_denied", decision.reason)


def related_links(
    ops: "MemoryOperations",
    record_type: str,
    record_id: str,
) -> list[dict[str, Any]]:
    links = ops.list_memory_links(record_type, record_id, 10)
    return [
        item for item in links
        if item["source_record_type"] == record_type
        and item["source_record_id"] == record_id
    ]


def link_detail(ops: "MemoryOperations", link_id: str) -> dict[str, Any]:
    return ops.get_memory_link(link_id) or {
        "id": link_id, "record_type": "memory_link", "status": "created",
    }


def successful_candidate(
    candidate: dict[str, Any],
    kind: str,
    execution: CandidateExecution,
) -> CommitCandidateResult:
    return CommitCandidateResult(
        str(candidate["candidate_key"]), kind, "written",
        execution.written, execution.links, "allowed_scoped",
        str(candidate["reason"]),
    )


def replay_candidate(
    payload: dict[str, Any],
    candidate_key: str,
    kind: str,
) -> CommitCandidateResult:
    result = candidate_result_from_dict(payload, candidate_key, kind)
    return replace(result, status="replayed")


def failed_candidate(
    candidate: dict[str, Any],
    kind: str,
    code: str,
    error: Exception,
) -> CommitCandidateResult:
    return CommitCandidateResult(
        normalize_text(candidate.get("candidate_key")), kind, "failed",
        [], [], "rejected_candidate", str(candidate.get("reason") or ""),
        code, f"{type(error).__name__}: {error}",
    )


def build_response(
    request: CommitRequest,
    payload: dict[str, Any],
    results: list[CommitCandidateResult],
    started: float,
) -> CommitTurnResponse:
    counts = result_counts(results)
    status = commit_status(results, counts)
    errors = [item.error for item in results if item.error]
    warnings = commit_warnings(status, counts)
    return CommitTurnResponse(
        request.contract_version, COMMIT_TURN_OPERATION, request.request_id,
        status, status != "unavailable",
        LifecycleIdempotency(
            request.idempotency_key, "sha256:" + content_digest(payload), False,
        ),
        CommitTurnReceipt(
            request.selection_policy, len(results), counts["written"],
            counts["replayed"], counts["skipped"], counts["failed"], results,
        ),
        "allowed_scoped" if status in {"ok", "no_op", "partial"} else status,
        request.scope, elapsed_ms(started), warnings, errors,
    )


def result_counts(results: list[CommitCandidateResult]) -> dict[str, int]:
    return {
        status: sum(item.status == status for item in results)
        for status in ("written", "replayed", "skipped", "failed")
    }


def commit_status(
    results: list[CommitCandidateResult],
    counts: dict[str, int],
) -> str:
    if not results:
        return "no_op"
    if counts["failed"] == 0:
        return "ok"
    success = counts["written"] + counts["replayed"]
    if success:
        return "partial"
    if all(item.error_code == "memory_unavailable" for item in results):
        return "unavailable"
    return "rejected"


def commit_warnings(status: str, counts: dict[str, int]) -> list[str]:
    if status == "partial":
        return [f"{counts['failed']} candidate(s) failed; successful effects retained"]
    if status == "rejected" and counts["failed"]:
        return ["no candidate effect was completed"]
    return []


def successful_count(results: list[CommitCandidateResult]) -> int:
    return sum(item.status in {"written", "replayed"} for item in results)


def rejected_response(
    request: CommitRequest,
    payload: dict[str, Any],
    error: str,
    started: float,
    conflict: bool = False,
) -> CommitTurnResponse:
    code = "idempotency_conflict" if conflict else "invalid_request_policy"
    result = CommitCandidateResult("", "", "failed", error_code=code, error=error)
    return CommitTurnResponse(
        request.contract_version, COMMIT_TURN_OPERATION, request.request_id,
        "rejected", True,
        LifecycleIdempotency(
            request.idempotency_key, "sha256:" + content_digest(payload), False,
        ),
        CommitTurnReceipt(request.selection_policy, len(request.candidates), 0, 0, 0, len(request.candidates), [result]),
        "rejected", request.scope, elapsed_ms(started), [], [error],
    )


def in_progress_response(
    request: CommitRequest,
    payload: dict[str, Any],
    started: float,
) -> CommitTurnResponse:
    return CommitTurnResponse(
        request.contract_version, COMMIT_TURN_OPERATION, request.request_id,
        "in_progress", False,
        LifecycleIdempotency(
            request.idempotency_key, "sha256:" + content_digest(payload), True,
        ),
        CommitTurnReceipt(
            request.selection_policy, len(request.candidates), 0, 0, 0, 0, [],
        ),
        "in_progress", request.scope, elapsed_ms(started),
        ["an identical lifecycle request is still processing; retry the same idempotency key"],
        [],
    )


def unavailable_response(
    request: CommitRequest,
    payload: dict[str, Any],
    error: Exception,
    started: float,
) -> CommitTurnResponse:
    message = f"{type(error).__name__}: {error}"
    return CommitTurnResponse(
        request.contract_version, COMMIT_TURN_OPERATION, request.request_id,
        "unavailable", False,
        LifecycleIdempotency(
            request.idempotency_key, "sha256:" + content_digest(payload), False,
        ),
        CommitTurnReceipt(request.selection_policy, len(request.candidates), 0, 0, 0, 0, []),
        "unavailable", request.scope, elapsed_ms(started),
        ["memory unavailable; explicit candidates were not persisted"], [message],
    )


def replayed_response(
    request: CommitRequest,
    payload: dict[str, Any],
    started: float,
) -> CommitTurnResponse:
    response = response_from_dict(payload)
    return replace(
        response,
        request_id=request.request_id,
        status="replayed",
        idempotency=replace(response.idempotency, replayed=True),
        latency_ms=elapsed_ms(started),
    )


def ledger_failure_response(
    response: CommitTurnResponse,
    error: Exception,
) -> CommitTurnResponse:
    message = f"{type(error).__name__}: {error}"
    status = "partial" if response.receipt.candidates_written else "failed"
    return replace(
        response, status=status,
        warnings=[*response.warnings, "lifecycle receipt finalization failed"],
        errors=[*response.errors, message],
    )


def response_from_dict(payload: dict[str, Any]) -> CommitTurnResponse:
    boundary = MemoryBoundary(**payload["boundary"])
    identity = LifecycleIdempotency(**payload["idempotency"])
    receipt_data = payload["receipt"]
    results = [candidate_result_from_dict(item) for item in receipt_data["results"]]
    receipt = CommitTurnReceipt(
        receipt_data["selection_policy"], receipt_data["candidates_received"],
        receipt_data["candidates_written"], receipt_data["candidates_replayed"],
        receipt_data["candidates_skipped"], receipt_data["candidates_failed"],
        results, receipt_data.get("provenance_retained", True),
        receipt_data.get("automatic_promotion", False),
        receipt_data.get("full_transcript_ingested", False),
    )
    return CommitTurnResponse(
        payload["contract_version"], payload["operation"], payload["request_id"],
        payload["status"], payload["memory_used"], identity, receipt,
        payload["policy_result"], boundary, payload.get("latency_ms", 0.0),
        payload.get("warnings", []), payload.get("errors", []),
    )


def candidate_result_from_dict(
    payload: dict[str, Any],
    candidate_key: str = "",
    kind: str = "",
) -> CommitCandidateResult:
    return CommitCandidateResult(
        payload.get("candidate_key", candidate_key), payload.get("kind", kind),
        payload.get("status", "written"), payload.get("written", []),
        payload.get("links", []), payload.get("policy_result", "allowed_scoped"),
        payload.get("reason", ""), payload.get("error_code", ""),
        payload.get("error", ""),
    )


def normalize_target(value: Any) -> tuple[str, str]:
    if not isinstance(value, dict):
        raise CandidateError("invalid_target", "target must be an object")
    record_type = required_text(value.get("record_type"), "target.record_type", 80)
    record_id = required_text(value.get("record_id"), "target.record_id", 240)
    return record_type, record_id


def validate_replacement(value: Any) -> None:
    if not isinstance(value, dict):
        raise CandidateError("invalid_replacement", "replacement must be an object")
    kind = normalize_text(value.get("kind")).lower()
    if kind not in REPLACEMENT_KINDS:
        raise CandidateError(
            "invalid_replacement", "replacement kind must be observation, outcome, or tool_evidence",
        )
    enriched = dict(value)
    enriched.setdefault("reason", "replacement")
    validate_candidate(enriched, kind)


def required_text(value: Any, name: str, maximum: int) -> str:
    clean = normalize_text(value)
    if not clean:
        raise CandidateError("missing_candidate_field", f"{name} is required")
    if len(clean) > maximum:
        raise CandidateError("candidate_too_large", f"{name} exceeds {maximum} characters")
    return clean


def optional_text(value: Any, name: str, maximum: int) -> str:
    clean = normalize_text(value)
    if len(clean) > maximum:
        raise CandidateError("candidate_too_large", f"{name} exceeds {maximum} characters")
    return clean


def require_source_refs(value: Any) -> dict[str, Any]:
    refs = optional_source_refs(value)
    if not refs:
        raise CandidateError("missing_candidate_field", "source_refs is required")
    return refs


def optional_source_refs(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise CandidateError("invalid_source_refs", "source_refs must be an object")
    if len(json.dumps(value, ensure_ascii=False, sort_keys=True)) > MAX_SOURCE_REFS_JSON:
        raise CandidateError("candidate_too_large", "source_refs exceeds JSON size cap")
    return value


def default_event_type(kind: str) -> str:
    return "tool_evidence" if kind == "tool_evidence" else "turn_outcome"
