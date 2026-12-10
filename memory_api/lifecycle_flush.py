"""Bounded session handoff composition for lifecycle-v1."""

from __future__ import annotations

import json
import math
import sqlite3
import time
from dataclasses import asdict, dataclass, replace
from typing import TYPE_CHECKING, Any

from .lifecycle import (
    CONTRACT_VERSION,
    elapsed_ms,
    normalize_scope,
    normalize_session,
    normalize_text,
    require_contract,
    require_text,
)
from .ownership import store_owner_error
from .lifecycle_replay import (
    LifecycleReplayConflict,
    content_digest,
    finalize_request,
    lookup_candidate,
    reserve_request,
    store_candidate,
    wait_for_terminal_request,
)
from .schemas import (
    ContextHandoff,
    FlushSessionBudget,
    FlushSessionHandoff,
    FlushSessionReceipt,
    FlushSessionResponse,
    FlushThreadContextReceipt,
    LifecycleIdempotency,
    LifecycleSession,
    MemoryBoundary,
    WriteResult,
)

if TYPE_CHECKING:
    from .operations import MemoryOperations

FLUSH_SESSION_OPERATION = "memory.flush_session"
TERMINAL_REQUEST_STATUSES = {"ok", "no_op", "partial"}
HANDOFF_CANDIDATE_KEY = "handoff"
LIST_FIELDS = (
    "decisions", "open_questions", "artifacts", "risks", "next_actions",
)
DEFAULT_MAX_CHARS = 2000
DEFAULT_MAX_TOKENS = 500
MAX_CHARS = 8000
MAX_TOKENS = 2000
MAX_ITEMS = 50
MAX_ITEM_TEXT = 2000
MAX_TEXT = 8000
MAX_SOURCE_REFS = 100
MAX_SOURCE_REF_TEXT = 1000


@dataclass(frozen=True)
class FlushRequest:
    contract_version: str
    request_id: str
    idempotency_key: str
    scope: MemoryBoundary
    user_id: str
    session: LifecycleSession
    reason: str
    active_task: str
    transcript_summary: str
    decisions: list[str]
    open_questions: list[str]
    artifacts: list[str]
    risks: list[str]
    next_actions: list[str]
    source_record_refs: list[str]
    budget: FlushSessionBudget
    strict: bool
    warnings: list[str]


def flush_session(
    ops: "MemoryOperations",
    request_id: str,
    idempotency_key: str,
    scope: dict[str, Any],
    reason: str = "manual",
    active_task: str = "",
    transcript_summary: str = "",
    decisions: list[str] | None = None,
    open_questions: list[str] | None = None,
    artifacts: list[str] | None = None,
    risks: list[str] | None = None,
    next_actions: list[str] | None = None,
    source_record_refs: list[str] | None = None,
    budget: dict[str, Any] | None = None,
    contract_version: str = CONTRACT_VERSION,
    session: dict[str, Any] | None = None,
    strict: bool = False,
) -> FlushSessionResponse:
    started = time.perf_counter()
    request = normalize_flush_request(
        request_id, idempotency_key, scope, reason, active_task,
        transcript_summary, decisions, open_questions, artifacts, risks,
        next_actions, source_record_refs, budget, contract_version, session, strict,
    )
    payload = replay_payload(request)
    owner_error = store_owner_error(ops.db_path, ops.owner_agent_id)
    if owner_error is not None:
        if request.strict:
            raise owner_error
        return unavailable_response(request, payload, owner_error, started)
    lookup = reserve_flush_request(ops, request, payload, started)
    if isinstance(lookup, FlushSessionResponse):
        return lookup
    replay = resolve_flush_replay(ops, request, payload, lookup, started)
    if replay is not None:
        return replay
    if handoff_is_empty(request):
        return finalize_no_op(ops, request, payload, started)
    return execute_flush(ops, request, payload, started)


def resolve_flush_replay(
    ops: "MemoryOperations",
    request: FlushRequest,
    payload: dict[str, Any],
    lookup: Any,
    started: float,
) -> FlushSessionResponse | None:
    if lookup.state != "replayed":
        return None
    if lookup.status in TERMINAL_REQUEST_STATUSES:
        return replayed_response(request, lookup.response or {}, started)
    if lookup.status != "processing":
        return None
    lookup = wait_for_terminal_request(
        ops.db_path, FLUSH_SESSION_OPERATION,
        request.idempotency_key, payload,
        TERMINAL_REQUEST_STATUSES, request.scope.project_id,
    )
    if lookup.status in TERMINAL_REQUEST_STATUSES:
        return replayed_response(request, lookup.response or {}, started)
    return in_progress_response(request, payload, started)


def normalize_flush_request(
    request_id: str,
    idempotency_key: str,
    scope: dict[str, Any],
    reason: str,
    active_task: str,
    transcript_summary: str,
    decisions: list[str] | None,
    open_questions: list[str] | None,
    artifacts: list[str] | None,
    risks: list[str] | None,
    next_actions: list[str] | None,
    source_record_refs: list[str] | None,
    budget: dict[str, Any] | None,
    contract_version: str,
    session: dict[str, Any] | None,
    strict: bool,
) -> FlushRequest:
    require_contract(contract_version)
    clean_request = require_text(request_id, "request_id")
    clean_key = require_text(idempotency_key, "idempotency_key")
    if not isinstance(strict, bool):
        raise ValueError("strict must be boolean")
    boundary = normalize_scope(scope)
    flush_budget, warnings = normalize_flush_budget(budget)
    return FlushRequest(
        contract_version, clean_request, clean_key, boundary,
        str(scope.get("user_id") or ""), normalize_session(session),
        normalize_text(reason) or "manual",
        bounded_text(active_task, "active_task"),
        bounded_text(transcript_summary, "transcript_summary"),
        bounded_list(decisions, "decisions"),
        bounded_list(open_questions, "open_questions"),
        bounded_list(artifacts, "artifacts"),
        bounded_list(risks, "risks"),
        bounded_list(next_actions, "next_actions"),
        bounded_source_refs(source_record_refs), flush_budget, strict, warnings,
    )


def normalize_flush_budget(
    value: dict[str, Any] | None,
) -> tuple[FlushSessionBudget, list[str]]:
    raw = value or {}
    if not isinstance(raw, dict):
        raise ValueError("budget must be an object")
    warnings: list[str] = []
    max_chars = bounded_integer(
        raw.get("max_chars", DEFAULT_MAX_CHARS), "budget.max_chars",
        MAX_CHARS, warnings,
    )
    max_tokens = bounded_integer(
        raw.get("max_tokens", DEFAULT_MAX_TOKENS), "budget.max_tokens",
        MAX_TOKENS, warnings,
    )
    effective_chars = min(max_chars, max_tokens * 4)
    if effective_chars != max_chars:
        warnings.append("max_chars reduced by max_tokens hint")
    return FlushSessionBudget(effective_chars, max_tokens), warnings


def bounded_integer(
    value: Any,
    name: str,
    maximum: int,
    warnings: list[str],
) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"{name} must be integer")
    if value < 1:
        warnings.append(f"{name} raised to 1")
        return 1
    if value > maximum:
        warnings.append(f"{name} capped at {maximum}")
        return maximum
    return value


def bounded_text(value: Any, name: str) -> str:
    clean = normalize_text(value)
    if len(clean) > MAX_TEXT:
        raise ValueError(f"{name} exceeds {MAX_TEXT} characters")
    return clean


def bounded_list(value: list[str] | None, name: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"{name} must be an array")
    if len(value) > MAX_ITEMS:
        raise ValueError(f"{name} exceeds {MAX_ITEMS} items")
    result: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise ValueError(f"every {name} item must be string")
        clean = normalize_text(item)
        if len(clean) > MAX_ITEM_TEXT:
            raise ValueError(
                f"{name} item exceeds {MAX_ITEM_TEXT} characters"
            )
        if clean:
            result.append(clean)
    return result


def bounded_source_refs(value: list[str] | None) -> list[str]:
    refs = bounded_list(value, "source_record_refs")
    if len(refs) > MAX_SOURCE_REFS:
        raise ValueError(
            f"source_record_refs exceeds {MAX_SOURCE_REFS} items"
        )
    if any(len(item) > MAX_SOURCE_REF_TEXT for item in refs):
        raise ValueError(
            f"source_record_refs item exceeds {MAX_SOURCE_REF_TEXT} characters"
        )
    return refs


def replay_payload(request: FlushRequest) -> dict[str, Any]:
    return {
        "contract_version": request.contract_version,
        "operation": FLUSH_SESSION_OPERATION,
        "scope": asdict(request.scope),
        "user_id": request.user_id,
        "session": asdict(request.session),
        "reason": request.reason,
        "active_task": request.active_task,
        "transcript_summary": request.transcript_summary,
        "decisions": request.decisions,
        "open_questions": request.open_questions,
        "artifacts": request.artifacts,
        "risks": request.risks,
        "next_actions": request.next_actions,
        "source_record_refs": request.source_record_refs,
        "budget": asdict(request.budget),
    }


def reserve_flush_request(
    ops: "MemoryOperations",
    request: FlushRequest,
    payload: dict[str, Any],
    started: float,
):
    try:
        return reserve_request(
            ops.db_path, FLUSH_SESSION_OPERATION,
            request.idempotency_key, payload, request.scope.project_id,
        )
    except LifecycleReplayConflict as exc:
        return rejected_response(request, payload, str(exc), started)
    except (sqlite3.Error, OSError) as exc:
        if request.strict:
            raise
        return unavailable_response(request, payload, exc, started)


def handoff_is_empty(request: FlushRequest) -> bool:
    return not any(
        [
            request.active_task,
            request.transcript_summary,
            *request.decisions,
            *request.open_questions,
            *request.artifacts,
            *request.risks,
            *request.next_actions,
        ]
    )


def execute_flush(
    ops: "MemoryOperations",
    request: FlushRequest,
    payload: dict[str, Any],
    started: float,
) -> FlushSessionResponse:
    candidate = handoff_candidate(request)
    try:
        lookup = lookup_candidate(
            ops.db_path, FLUSH_SESSION_OPERATION, request.idempotency_key,
            HANDOFF_CANDIDATE_KEY, candidate, request.scope.project_id,
        )
        if lookup.state == "replayed" and lookup.result:
            low_receipt = low_receipt_from_dict(lookup.result)
        else:
            low_receipt = write_handoff(ops, request)
            store_candidate(
                ops.db_path, FLUSH_SESSION_OPERATION,
                request.idempotency_key, HANDOFF_CANDIDATE_KEY,
                candidate, "written", asdict(low_receipt),
                request.scope.project_id,
            )
    except (sqlite3.Error, OSError) as exc:
        if request.strict:
            raise
        return unavailable_response(request, payload, exc, started)
    response = response_from_low_receipt(request, payload, low_receipt, started)
    return finalize_flush_response(ops, request, payload, response)


def handoff_candidate(request: FlushRequest) -> dict[str, Any]:
    return {
        "candidate_key": HANDOFF_CANDIDATE_KEY,
        "reason": request.reason,
        "active_task": request.active_task,
        "transcript_summary": request.transcript_summary,
        "decisions": request.decisions,
        "open_questions": request.open_questions,
        "artifacts": request.artifacts,
        "risks": request.risks,
        "next_actions": request.next_actions,
        "source_record_refs": request.source_record_refs,
        "budget": asdict(request.budget),
    }


def write_handoff(
    ops: "MemoryOperations",
    request: FlushRequest,
) -> FlushThreadContextReceipt:
    external_refs = {
        "session_id": request.session.session_id,
        "provider": request.session.provider,
        "thread_id": request.session.thread_id,
        "job_id": request.session.job_id,
        "user_id": request.user_id,
        "lifecycle_operation": FLUSH_SESSION_OPERATION,
        "lifecycle_request_id": request.request_id,
        "lifecycle_idempotency_key": request.idempotency_key,
        "source_record_refs": request.source_record_refs,
    }
    return ops.flush_thread_context(
        agent_id=request.scope.agent_id,
        thread_id=request.session.thread_id,
        job_id=request.session.job_id,
        reason=request.reason,
        transcript_summary=request.transcript_summary,
        active_task=request.active_task,
        decisions=request.decisions,
        open_questions=request.open_questions,
        artifacts=request.artifacts,
        risks=request.risks,
        next_actions=request.next_actions,
        max_chars=request.budget.max_chars,
        scope_type=request.scope.scope_type,
        privacy=request.scope.privacy,
        project_id=request.scope.project_id,
        workspace_id=request.scope.workspace_id,
        external_refs=external_refs,
    )


def response_from_low_receipt(
    request: FlushRequest,
    payload: dict[str, Any],
    low: FlushThreadContextReceipt,
    started: float,
) -> FlushSessionResponse:
    body = low.handoff.handoff_body
    omissions = omitted_fields(request, body)
    truncated = bool(omissions)
    status = "partial" if omissions else "ok"
    written = [asdict(item) for item in low.written]
    handoff = FlushSessionHandoff(
        body, low.next_thread_recall_seed, request.active_task,
        request.transcript_summary, request.decisions,
        request.open_questions, request.artifacts, request.risks,
        request.next_actions,
    )
    receipt = FlushSessionReceipt(
        written, omissions, len(body), request.budget.max_chars,
        math.ceil(len(body) / 4), truncated, low.provenance_retained, False,
    )
    warnings = list(request.warnings)
    if omissions:
        warnings.append("handoff content was omitted by the character budget")
    return FlushSessionResponse(
        request.contract_version, FLUSH_SESSION_OPERATION,
        request.request_id, status, True,
        LifecycleIdempotency(
            request.idempotency_key,
            "sha256:" + content_digest(payload), False,
        ),
        handoff, receipt, low.policy_result, request.scope,
        elapsed_ms(started), warnings, [],
    )


def omitted_fields(request: FlushRequest, body: str) -> list[str]:
    full, ranges = rendered_handoff(request)
    if body == full:
        return []
    cutoff = len(body)
    if body.endswith("...") and len(full) > len(body):
        cutoff = max(0, cutoff - 3)
    result: list[str] = []
    for field_name, (start, end, present) in ranges.items():
        if present and end > cutoff:
            result.append(field_name)
    return result


def rendered_handoff(
    request: FlushRequest,
) -> tuple[str, dict[str, tuple[int, int, bool]]]:
    parts = [
        ("active_task", active_task_text(request), bool(request.active_task)),
        (
            "transcript_summary", transcript_text(request),
            bool(request.transcript_summary),
        ),
        ("decisions", section_text("Decisions", request.decisions), bool(request.decisions)),
        (
            "open_questions", section_text(
                "Open questions", request.open_questions,
            ), bool(request.open_questions),
        ),
        ("artifacts", section_text("Artifacts", request.artifacts), bool(request.artifacts)),
        ("risks", section_text("Risks", request.risks), bool(request.risks)),
        (
            "next_actions", section_text(
                "Next actions", request.next_actions,
            ), bool(request.next_actions),
        ),
    ]
    body_parts: list[str] = []
    ranges: dict[str, tuple[int, int, bool]] = {}
    cursor = 0
    for field_name, text, present in parts:
        if body_parts:
            cursor += 1
        start = cursor
        cursor += len(text)
        ranges[field_name] = (start, cursor, present)
        body_parts.append(text)
    return "\n".join(body_parts), ranges


def active_task_text(request: FlushRequest) -> str:
    if request.active_task:
        return f"Active task: {request.active_task}"
    return "Active task: unknown"


def transcript_text(request: FlushRequest) -> str:
    if request.transcript_summary:
        return f"Transcript summary: {request.transcript_summary}"
    return "Transcript summary: none provided"


def section_text(title: str, values: list[str]) -> str:
    if not values:
        return f"{title}: none"
    return "\n".join([f"{title}:", *(f"- {item}" for item in values)])


def finalize_no_op(
    ops: "MemoryOperations",
    request: FlushRequest,
    payload: dict[str, Any],
    started: float,
) -> FlushSessionResponse:
    response = empty_response(request, payload, "no_op", started)
    return finalize_flush_response(ops, request, payload, response)


def finalize_flush_response(
    ops: "MemoryOperations",
    request: FlushRequest,
    payload: dict[str, Any],
    response: FlushSessionResponse,
) -> FlushSessionResponse:
    try:
        finalize_request(
            ops.db_path, FLUSH_SESSION_OPERATION,
            request.idempotency_key, payload, response.status,
            asdict(response), request.scope.project_id,
        )
    except (sqlite3.Error, OSError, ValueError) as exc:
        return replace(
            response,
            status="partial" if response.receipt.written else "failed",
            warnings=[
                *response.warnings,
                "lifecycle receipt finalization failed",
            ],
            errors=[*response.errors, f"{type(exc).__name__}: {exc}"],
        )
    return response


def rejected_response(
    request: FlushRequest,
    payload: dict[str, Any],
    error: str,
    started: float,
) -> FlushSessionResponse:
    response = empty_response(request, payload, "rejected", started)
    return replace(
        response, policy_result="rejected",
        errors=[error],
    )


def in_progress_response(
    request: FlushRequest,
    payload: dict[str, Any],
    started: float,
) -> FlushSessionResponse:
    response = empty_response(request, payload, "in_progress", started)
    return replace(
        response,
        memory_used=False,
        idempotency=replace(response.idempotency, replayed=True),
        policy_result="in_progress",
        warnings=[
            *request.warnings,
            "an identical lifecycle request is still processing; retry the same idempotency key",
        ],
    )


def unavailable_response(
    request: FlushRequest,
    payload: dict[str, Any],
    error: Exception,
    started: float,
) -> FlushSessionResponse:
    response = empty_response(request, payload, "unavailable", started)
    return replace(
        response, memory_used=False, policy_result="unavailable",
        warnings=[
            *request.warnings,
            "memory unavailable; session handoff was not persisted",
        ],
        errors=[f"{type(error).__name__}: {error}"],
    )


def empty_response(
    request: FlushRequest,
    payload: dict[str, Any],
    status: str,
    started: float,
) -> FlushSessionResponse:
    return FlushSessionResponse(
        request.contract_version, FLUSH_SESSION_OPERATION,
        request.request_id, status, True,
        LifecycleIdempotency(
            request.idempotency_key,
            "sha256:" + content_digest(payload), False,
        ),
        FlushSessionHandoff(
            "", "", request.active_task, request.transcript_summary,
            request.decisions, request.open_questions, request.artifacts,
            request.risks, request.next_actions,
        ),
        FlushSessionReceipt([], [], 0, request.budget.max_chars, 0, False),
        "allowed_scoped" if status == "no_op" else status,
        request.scope, elapsed_ms(started), list(request.warnings), [],
    )


def replayed_response(
    request: FlushRequest,
    payload: dict[str, Any],
    started: float,
) -> FlushSessionResponse:
    response = response_from_dict(payload)
    return replace(
        response,
        request_id=request.request_id,
        status="replayed",
        idempotency=replace(response.idempotency, replayed=True),
        latency_ms=elapsed_ms(started),
    )


def response_from_dict(payload: dict[str, Any]) -> FlushSessionResponse:
    boundary = MemoryBoundary(**payload["boundary"])
    identity = LifecycleIdempotency(**payload["idempotency"])
    handoff = FlushSessionHandoff(**payload["handoff"])
    receipt = FlushSessionReceipt(**payload["receipt"])
    return FlushSessionResponse(
        payload["contract_version"], payload["operation"],
        payload["request_id"], payload["status"], payload["memory_used"],
        identity, handoff, receipt, payload["policy_result"], boundary,
        payload.get("latency_ms", 0.0), payload.get("warnings", []),
        payload.get("errors", []),
    )


def low_receipt_from_dict(payload: dict[str, Any]) -> FlushThreadContextReceipt:
    handoff_payload = payload["handoff"]
    handoff_boundary = MemoryBoundary(**handoff_payload["boundary"])
    handoff = ContextHandoff(
        handoff_payload["agent_id"], handoff_payload["thread_id"],
        handoff_payload["job_id"], handoff_payload["reason"],
        handoff_payload["active_task"], handoff_payload["decisions"],
        handoff_payload["open_questions"], handoff_payload["artifacts"],
        handoff_payload["risks"], handoff_payload["next_actions"],
        handoff_payload["transcript_summary"],
        handoff_payload["handoff_body"], handoff_boundary,
    )
    return FlushThreadContextReceipt(
        payload["source_refs"],
        [WriteResult(**item) for item in payload["written"]],
        handoff, payload["next_thread_recall_seed"],
        payload.get("omitted_fields", []),
        payload.get("provenance_retained", True),
        payload.get("reason", ""),
        payload.get("policy_result", "not_evaluated"),
        MemoryBoundary(**payload["boundary"]),
    )
