"""Small web-chat lifecycle composition layer."""

from __future__ import annotations

import math
import sqlite3
import time
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from .boundary import boundary_from_snippet, normalize_boundary
from .context import pack_snippets
from .projection_provenance import same_boundary
from .relationship_context import record_links
from .ownership import StoreOwnershipError
from .schemas import (
    BeginTurnReceipt,
    BeginTurnRequest,
    BeginTurnResponse,
    LifecycleBudget,
    LifecycleContext,
    LifecycleContextRecord,
    LifecycleContradiction,
    LifecycleFreshness,
    LifecycleSession,
    MemorySnippet,
    QueryExpansionEvidence,
    RecallExclusionSummary,
    RecallSelectionExplanation,
)

if TYPE_CHECKING:
    from .operations import MemoryOperations

CONTRACT_VERSION = "lifecycle-v1"
BEGIN_TURN_OPERATION = "memory.begin_turn"
RELATIONSHIP_MODES = {"none", "one_hop"}
CONTRADICTION_LINK_TYPES = {
    "conflicts_with",
    "corrects",
    "forgets",
    "supersedes",
    "resolves",
    "retires",
}

DEFAULT_BUDGET = LifecycleBudget()
ORDINARY_RECORD_CAP = 20
ORDINARY_CHAR_CAP = 8000
TOKEN_CAP = 2000
RELATIONSHIP_SEED_CAP = 10
RELATIONSHIP_RECORD_CAP = 30
RELATIONSHIP_CHAR_CAP = 12000


@dataclass(frozen=True)
class RetrievalOutcome:
    body: str
    snippets: list[MemorySnippet]
    links: list[dict[str, Any]]
    contradictions: list[LifecycleContradiction]
    record_limit: int
    records_considered: int
    omitted_records: int
    omitted_links: int
    boundary_omitted: int
    used_chars: int
    max_chars: int
    truncated: bool
    policy_result: str
    warnings: list[str]
    body_format: str = "full-v1"
    compacted_records: int = 0
    compacted_links: int = 0
    omitted_body_fields: list[str] = field(default_factory=list)
    query_expansion: QueryExpansionEvidence = field(default_factory=QueryExpansionEvidence)
    origins: list[str] = field(default_factory=list)
    exclusion_summary: RecallExclusionSummary = field(default_factory=RecallExclusionSummary)


def begin_turn(
    ops: "MemoryOperations",
    intent: str,
    request_id: str,
    scope: dict[str, Any],
    contract_version: str = CONTRACT_VERSION,
    session: dict[str, Any] | None = None,
    resume_seed: str = "",
    relationship_mode: str = "none",
    budget: dict[str, Any] | None = None,
    strict: bool = False,
) -> BeginTurnResponse:
    started = time.perf_counter()
    request, warnings = normalize_request(
        intent, request_id, scope, contract_version, session,
        resume_seed, relationship_mode, budget, strict,
    )
    query = normalize_query(request.intent, request.resume_seed)
    try:
        outcome = retrieve_context(ops, request, query)
        return response_from_outcome(ops, request, query, outcome, warnings, started)
    except (sqlite3.Error, OSError, StoreOwnershipError) as exc:
        if request.strict:
            raise
        return unavailable_response(request, query, warnings, exc, started)


def normalize_request(
    intent: str,
    request_id: str,
    scope: dict[str, Any],
    contract_version: str,
    session: dict[str, Any] | None,
    resume_seed: str,
    relationship_mode: str,
    budget: dict[str, Any] | None,
    strict: bool,
) -> tuple[BeginTurnRequest, list[str]]:
    require_contract(contract_version)
    clean_intent = require_text(intent, "intent")
    clean_request_id = require_text(request_id, "request_id")
    boundary = normalize_scope(scope)
    mode = normalize_relationship_mode(relationship_mode)
    if not isinstance(strict, bool):
        raise ValueError("strict must be boolean")
    lifecycle_budget, warnings = normalize_budget(budget, mode)
    request = BeginTurnRequest(
        clean_intent,
        contract_version,
        clean_request_id,
        boundary,
        normalize_session(session),
        normalize_text(resume_seed),
        mode,
        lifecycle_budget,
        strict,
    )
    return request, warnings


def require_contract(value: str) -> None:
    if value != CONTRACT_VERSION:
        raise ValueError(f"unsupported lifecycle contract version: {value}")


def require_text(value: str, name: str) -> str:
    clean = normalize_text(value)
    if not clean:
        raise ValueError(f"{name} is required")
    return clean


def normalize_scope(value: dict[str, Any]):
    if not isinstance(value, dict):
        raise ValueError("scope must be an object")
    project_id = str(value.get("project_id") or "").strip()
    if not project_id:
        raise ValueError("scope.project_id is required")
    return normalize_boundary(
        scope_type=str(value.get("scope_type") or "project"),
        privacy=str(value.get("privacy") or "project_only"),
        project_id=project_id,
        workspace_id=str(value.get("workspace_id") or ""),
        agent_id=str(value.get("agent_id") or "local-agent"),
    )


def normalize_relationship_mode(value: str) -> str:
    mode = str(value or "none").strip().lower()
    if mode not in RELATIONSHIP_MODES:
        raise ValueError("relationship_mode must be none or one_hop")
    return mode


def normalize_session(value: dict[str, Any] | None) -> LifecycleSession:
    if value is None:
        return LifecycleSession()
    if not isinstance(value, dict):
        raise ValueError("session must be an object")
    return LifecycleSession(
        session_id=str(value.get("session_id") or ""),
        provider=str(value.get("provider") or ""),
        thread_id=str(value.get("thread_id") or ""),
        job_id=str(value.get("job_id") or ""),
    )


def normalize_budget(
    value: dict[str, Any] | None,
    relationship_mode: str,
) -> tuple[LifecycleBudget, list[str]]:
    raw = value or {}
    if not isinstance(raw, dict):
        raise ValueError("budget must be an object")
    warnings: list[str] = []
    record_limit = budget_integer(
        raw, "record_limit", 5, ORDINARY_RECORD_CAP, warnings,
    )
    max_tokens = budget_integer(raw, "max_tokens", 500, TOKEN_CAP, warnings)
    requested_chars = budget_integer(
        raw, "max_chars", char_default(relationship_mode),
        char_cap(relationship_mode), warnings,
    )
    max_chars = min(requested_chars, max_tokens * 4)
    if max_chars != requested_chars:
        warnings.append("max_chars reduced by max_tokens hint")
    seed_limit = budget_integer(
        raw, "relationship_seed_limit", 3, RELATIONSHIP_SEED_CAP, warnings,
    )
    relationship_limit = budget_integer(
        raw, "relationship_record_limit", 10,
        RELATIONSHIP_RECORD_CAP, warnings,
    )
    relationship_limit = align_relationship_limit(
        relationship_limit, seed_limit, warnings,
    )
    return LifecycleBudget(
        record_limit, max_chars, max_tokens, seed_limit, relationship_limit,
    ), warnings


def char_default(mode: str) -> int:
    return 3000 if mode == "one_hop" else DEFAULT_BUDGET.max_chars


def char_cap(mode: str) -> int:
    return RELATIONSHIP_CHAR_CAP if mode == "one_hop" else ORDINARY_CHAR_CAP


def budget_integer(
    values: dict[str, Any],
    name: str,
    default: int,
    maximum: int,
    warnings: list[str],
) -> int:
    value = values.get(name, default)
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"budget.{name} must be integer")
    if value < 1:
        warnings.append(f"budget.{name} raised to 1")
        return 1
    if value > maximum:
        warnings.append(f"budget.{name} capped at {maximum}")
        return maximum
    return value


def align_relationship_limit(
    relationship_limit: int,
    seed_limit: int,
    warnings: list[str],
) -> int:
    if relationship_limit >= seed_limit:
        return relationship_limit
    warnings.append("relationship_record_limit raised to relationship_seed_limit")
    return seed_limit


def retrieve_context(
    ops: "MemoryOperations",
    request: BeginTurnRequest,
    query: str,
) -> RetrievalOutcome:
    if request.relationship_mode == "one_hop":
        return relationship_outcome(ops, request, query)
    return ordinary_outcome(ops, request, query)


def ordinary_outcome(
    ops: "MemoryOperations", request: BeginTurnRequest, query: str,
) -> RetrievalOutcome:
    recall = ops.self_use_recall(
        query,
        request.budget.record_limit,
        "context",
        allow_cross_scope=False,
        **asdict(request.scope),
    )
    packed = pack_snippets(query, recall.returned, request.budget.max_chars)
    budget_omitted = max(0, len(recall.returned) - len(packed.snippets))
    omitted = recall.omitted_count + budget_omitted
    exclusions = replace(
        recall.exclusion_summary,
        output_budget_omitted=budget_omitted,
        output_compacted=bool(packed.compacted_records or packed.omitted_body_fields),
    )
    return RetrievalOutcome(
        body=packed.body,
        snippets=packed.snippets,
        links=[],
        contradictions=[],
        record_limit=request.budget.record_limit,
        records_considered=len(recall.returned) + recall.omitted_count,
        omitted_records=omitted,
        omitted_links=0,
        boundary_omitted=recall.omitted_count,
        used_chars=packed.used_chars,
        max_chars=request.budget.max_chars,
        truncated=bool(packed.truncated),
        policy_result=recall.policy_result,
        warnings=[],
        body_format=packed.body_format,
        compacted_records=packed.compacted_records,
        omitted_body_fields=packed.omitted_body_fields,
        query_expansion=recall.query_expansion,
        origins=["direct"] * len(packed.snippets),
        exclusion_summary=exclusions,
    )


def relationship_outcome(
    ops: "MemoryOperations", request: BeginTurnRequest, query: str,
) -> RetrievalOutcome:
    packed = ops.get_relationship_context_pack(
        query,
        request.budget.relationship_seed_limit,
        request.budget.relationship_record_limit,
        request.budget.max_chars,
        request.scope,
        False,
    )
    snippets = [*packed.seed_snippets, *packed.linked_snippets]
    origins = (
        ["direct"] * len(packed.seed_snippets)
        + ["relationship"] * len(packed.linked_snippets)
    )
    links = [asdict(item) for item in packed.links]
    return RetrievalOutcome(
        body=packed.body,
        snippets=snippets,
        links=links,
        contradictions=contradiction_entries(links),
        record_limit=request.budget.relationship_record_limit,
        records_considered=len(snippets) + packed.omitted_records,
        omitted_records=packed.omitted_records,
        omitted_links=packed.omitted_links,
        boundary_omitted=packed.boundary_omitted,
        used_chars=packed.used_chars,
        max_chars=request.budget.max_chars,
        truncated=bool(packed.truncated),
        policy_result=packed.policy_result,
        warnings=list(packed.warnings),
        body_format=packed.body_format,
        compacted_records=packed.compacted_records,
        compacted_links=packed.compacted_links,
        omitted_body_fields=packed.omitted_body_fields,
        query_expansion=packed.query_expansion,
        origins=origins,
        exclusion_summary=packed.exclusion_summary,
    )


def response_from_outcome(
    ops: "MemoryOperations",
    request: BeginTurnRequest,
    query: str,
    outcome: RetrievalOutcome,
    warnings: list[str],
    started: float,
) -> BeginTurnResponse:
    records = [
        context_record(
            ops, request, item,
            outcome.origins[index] if index < len(outcome.origins) else "direct",
            index + 1,
        )
        for index, item in enumerate(outcome.snippets)
    ]
    response_warnings = [*warnings, *outcome.warnings]
    response_warnings.extend(outcome_warnings(records, outcome.truncated))
    if outcome.compacted_records or outcome.compacted_links:
        response_warnings.append(
            "context body compacted; complete structured records and links retained"
        )
    context = LifecycleContext(
        outcome.body, records, outcome.links, outcome.contradictions,
    )
    return BeginTurnResponse(
        request.contract_version,
        BEGIN_TURN_OPERATION,
        request.request_id,
        response_status(bool(records), outcome.truncated),
        bool(records),
        query,
        context,
        receipt_from_outcome(request, outcome),
        outcome.policy_result,
        request.scope,
        elapsed_ms(started),
        response_warnings,
        [],
    )


def receipt_from_outcome(
    request: BeginTurnRequest,
    outcome: RetrievalOutcome,
) -> BeginTurnReceipt:
    return BeginTurnReceipt(
        record_limit=outcome.record_limit,
        records_considered=outcome.records_considered,
        records_used=len(outcome.snippets),
        links_used=len(outcome.links),
        omitted_records=outcome.omitted_records,
        omitted_links=outcome.omitted_links,
        boundary_omitted=outcome.boundary_omitted,
        inactive_filter_applied=True,
        inactive_omitted_count=outcome.exclusion_summary.inactive_filtered,
        used_chars=outcome.used_chars,
        max_chars=outcome.max_chars,
        estimated_tokens=estimated_tokens(outcome.used_chars),
        truncated=outcome.truncated,
        relationship_mode=request.relationship_mode,
        policy_exclusions=policy_exclusions(
            outcome.policy_result, outcome.boundary_omitted,
        ),
        body_format=outcome.body_format,
        compacted_records=outcome.compacted_records,
        compacted_links=outcome.compacted_links,
        omitted_body_fields=outcome.omitted_body_fields,
        query_expansion=outcome.query_expansion,
        exclusion_summary=outcome.exclusion_summary,
    )


def outcome_warnings(
    records: list[LifecycleContextRecord],
    truncated: bool,
) -> list[str]:
    if not records:
        return ["no recall context returned; inspect receipt.exclusion_summary before inferring absence"]
    if truncated:
        return ["context was omitted by scope/policy or budget"]
    return []


def unavailable_response(
    request: BeginTurnRequest,
    query: str,
    warnings: list[str],
    error: Exception,
    started: float,
) -> BeginTurnResponse:
    receipt = unavailable_receipt(request)
    return BeginTurnResponse(
        request.contract_version,
        BEGIN_TURN_OPERATION,
        request.request_id,
        "unavailable",
        False,
        query,
        LifecycleContext("", []),
        receipt,
        "unavailable",
        request.scope,
        elapsed_ms(started),
        [*warnings, "memory unavailable; no context was injected"],
        [f"{type(error).__name__}: {error}"],
    )


def unavailable_receipt(request: BeginTurnRequest) -> BeginTurnReceipt:
    return BeginTurnReceipt(
        request.budget.record_limit,
        0,
        0,
        0,
        0,
        0,
        0,
        True,
        None,
        0,
        request.budget.max_chars,
        0,
        False,
        request.relationship_mode,
        [],
        "host_may_continue_without_memory",
    )


def context_record(
    ops: "MemoryOperations",
    request: BeginTurnRequest,
    snippet: MemorySnippet,
    origin: str,
    rank: int,
) -> LifecycleContextRecord:
    relation = explicit_lifecycle_relation(ops, snippet)
    factors = (
        ["query_match", "record_limit", "output_budget"]
        if origin == "direct"
        else ["one_hop_link", "relationship_limit", "output_budget"]
    )
    selection = RecallSelectionExplanation(
        origin=origin,
        rank=rank,
        factors=factors,
        currentness="active",
        lifecycle_relation=relation,
    )
    return LifecycleContextRecord(
        snippet.record_type,
        snippet.record_id,
        snippet.title,
        snippet.body,
        snippet.score,
        snippet.provenance,
        freshness(snippet.provenance),
        selection,
    )


def explicit_lifecycle_relation(
    ops: "MemoryOperations",
    snippet: MemorySnippet,
) -> str:
    source_boundary = boundary_from_snippet(snippet)
    for link in record_links(
        ops.db_path, snippet.record_type, snippet.record_id, 20,
    ):
        link_type = str(link.get("link_type") or "")
        if link_type not in {"supersedes", "corrects", "forgets"}:
            continue
        if (
            str(link.get("source_record_type") or "") != snippet.record_type
            or str(link.get("source_record_id") or "") != snippet.record_id
        ):
            continue
        target_type = str(link.get("target_record_type") or "")
        target_id = str(link.get("target_record_id") or "")
        provenance = ops.adapter.record_provenance(target_type, target_id)
        target = MemorySnippet(
            target_type, target_id, "", "", provenance=provenance,
        )
        if same_boundary(source_boundary, boundary_from_snippet(target)):
            return link_type
    return ""


def freshness(provenance: dict[str, Any]) -> LifecycleFreshness:
    source = provenance.get("source", {}) if provenance else {}
    audit = provenance.get("latest_audit", {}) if provenance else {}
    source_created = timestamp_field(source, "created_at")
    audit_created = timestamp_field(audit, "created_at")
    newest = parse_timestamp(audit_created) or parse_timestamp(source_created)
    age = None
    if newest is not None:
        age = max(0, int((datetime.now(UTC) - newest).total_seconds()))
    return LifecycleFreshness(source_created, audit_created, age)


def timestamp_field(value: object, name: str) -> str:
    return str(value.get(name) or "") if isinstance(value, dict) else ""


def parse_timestamp(value: str) -> datetime | None:
    clean = str(value or "").strip().replace("Z", "+00:00")
    if not clean:
        return None
    try:
        parsed = datetime.fromisoformat(clean)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def contradiction_entries(
    links: list[dict[str, Any]],
) -> list[LifecycleContradiction]:
    return [contradiction_entry(link) for link in links if is_contradiction(link)]


def is_contradiction(link: dict[str, Any]) -> bool:
    return str(link.get("link_type") or "") in CONTRADICTION_LINK_TYPES


def contradiction_entry(link: dict[str, Any]) -> LifecycleContradiction:
    return LifecycleContradiction(
        str(link.get("link_id") or ""),
        str(link.get("link_type") or ""),
        str(link.get("source_record_type") or ""),
        str(link.get("source_record_id") or ""),
        str(link.get("target_record_type") or ""),
        str(link.get("target_record_id") or ""),
        str(link.get("reason") or ""),
    )


def policy_exclusions(policy_result: str, omitted: int) -> list[str]:
    return [policy_result] if omitted else []


def response_status(has_records: bool, truncated: bool) -> str:
    if not has_records:
        return "no_context"
    return "partial" if truncated else "ok"


def normalize_query(intent: str, resume_seed: str) -> str:
    return normalize_text(f"{intent} {resume_seed}")


def normalize_text(value: str) -> str:
    return " ".join(str(value or "").split())


def estimated_tokens(used_chars: int) -> int:
    return math.ceil(max(0, used_chars) / 4)


def elapsed_ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 3)
