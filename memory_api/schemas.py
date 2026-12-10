"""Shared request/response schemas for OTA-Memory."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class MemoryBoundary:
    """Scope/privacy boundary attached to records and recall requests."""

    scope_type: str = "project"
    privacy: str = "project_only"
    project_id: str = "default"
    workspace_id: str = ""
    agent_id: str = "local-agent"


@dataclass(frozen=True)
class PolicyDecision:
    """Small policy result used by recall/store receipts."""

    action: str
    allowed: bool
    policy_result: str
    reason: str
    boundary: MemoryBoundary = field(default_factory=MemoryBoundary)


@dataclass(frozen=True)
class SourceRef:
    """Transport-agnostic provenance for a memory write."""

    kind: str = "manual"
    channel: str = "local"
    actor: str = "local-agent"
    external_refs: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MemorySnippet:
    """Compact context returned by search/context APIs."""

    record_type: str
    record_id: str
    title: str
    body: str
    score: float = 0.0
    provenance: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class QueryExpansionEvidence:
    """Deterministic bounded query-expansion evidence."""

    original_terms: list[str] = field(default_factory=list)
    expanded_terms: list[str] = field(default_factory=list)
    added_terms: list[str] = field(default_factory=list)
    applied_rules: list[str] = field(default_factory=list)
    max_added_terms: int = 4


@dataclass(frozen=True)
class RecallExclusionSummary:
    """Privacy-safe aggregate reasons why recall material was not returned."""

    no_eligible_match: bool = False
    inactive_filtered: int = 0
    boundary_or_policy_excluded: int = 0
    query_coverage_filtered: int = 0
    record_limit_omitted: int = 0
    relationship_limit_omitted: int = 0
    output_budget_omitted: int = 0
    output_compacted: bool = False


@dataclass(frozen=True)
class ContextPack:
    """Budgeted context block assembled from snippets."""

    query: str
    body: str
    snippets: list[MemorySnippet]
    max_chars: int
    used_chars: int
    truncated: bool = False
    policy_result: str = "not_evaluated"
    omitted_records: int = 0
    body_format: str = "full-v1"
    compacted_records: int = 0
    omitted_body_fields: list[str] = field(default_factory=list)
    query_expansion: QueryExpansionEvidence = field(default_factory=QueryExpansionEvidence)


@dataclass(frozen=True)
class ProjectionRecord:
    """Small read model for project/task/preference projections."""

    record_type: str
    record_id: str
    title: str
    status: str
    summary: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class WriteResult:
    """Result returned by write operations."""

    record_type: str
    record_id: str
    status: str


@dataclass(frozen=True)
class RecallReceipt:
    """Evidence that memory was consulted for a task slice."""

    query: str
    mode: str
    budget: int
    returned: list[MemorySnippet]
    omitted_count: int = 0
    confidence: float = 0.0
    reason: str = ""
    policy_result: str = "not_evaluated"
    boundary: MemoryBoundary = field(default_factory=MemoryBoundary)
    query_expansion: QueryExpansionEvidence = field(default_factory=QueryExpansionEvidence)
    exclusion_summary: RecallExclusionSummary = field(default_factory=RecallExclusionSummary)


@dataclass(frozen=True)
class StoreReceipt:
    """Evidence that a self-use result was persisted."""

    source_refs: dict[str, Any]
    written: list[WriteResult]
    write_class: str
    policy_result: str
    reason: str = ""
    boundary: MemoryBoundary = field(default_factory=MemoryBoundary)


@dataclass(frozen=True)
class SummaryReceipt:
    """Evidence that a bounded summary was produced and stored."""

    scope: str
    summary: str
    written: WriteResult
    compression_policy: str
    provenance_retained: bool = True
    policy_result: str = "not_evaluated"
    boundary: MemoryBoundary = field(default_factory=MemoryBoundary)


@dataclass(frozen=True)
class DecisionReceipt:
    """Evidence for an advisory next-slice recommendation."""

    task_slice: str
    candidates: list[str]
    recommendation: str | None
    rejected: list[str]
    memory_inputs: list[MemorySnippet]
    confidence: float
    reason: str


@dataclass(frozen=True)
class ContextHandoff:
    """Compact state packet for recovering a flushed thread/job."""

    agent_id: str
    thread_id: str
    job_id: str
    reason: str
    active_task: str
    decisions: list[str]
    open_questions: list[str]
    artifacts: list[str]
    risks: list[str]
    next_actions: list[str]
    transcript_summary: str
    handoff_body: str
    boundary: MemoryBoundary = field(default_factory=MemoryBoundary)


@dataclass(frozen=True)
class FlushThreadContextReceipt:
    """Evidence that active thread context was flushed into memory."""

    source_refs: dict[str, Any]
    written: list[WriteResult]
    handoff: ContextHandoff
    next_thread_recall_seed: str
    omitted_fields: list[str] = field(default_factory=list)
    provenance_retained: bool = True
    reason: str = ""
    policy_result: str = "not_evaluated"
    boundary: MemoryBoundary = field(default_factory=MemoryBoundary)


@dataclass(frozen=True)
class LifecycleBudget:
    """Bounded retrieval budget for the lifecycle-v1 adapter."""

    record_limit: int = 5
    max_chars: int = 2000
    max_tokens: int = 500
    relationship_seed_limit: int = 3
    relationship_record_limit: int = 10


@dataclass(frozen=True)
class LifecycleSession:
    """Provider/session provenance that is never memory identity."""

    session_id: str = ""
    provider: str = ""
    thread_id: str = ""
    job_id: str = ""


@dataclass(frozen=True)
class BeginTurnRequest:
    """Logical lifecycle-v1 request for scoped turn-start recall."""

    intent: str
    contract_version: str = "lifecycle-v1"
    request_id: str = ""
    scope: MemoryBoundary = field(default_factory=MemoryBoundary)
    session: LifecycleSession = field(default_factory=LifecycleSession)
    resume_seed: str = ""
    relationship_mode: str = "none"
    budget: LifecycleBudget = field(default_factory=LifecycleBudget)
    strict: bool = False


@dataclass(frozen=True)
class LifecycleFreshness:
    """Timestamp-derived freshness metadata with no invented confidence."""

    source_created_at: str = ""
    latest_audit_at: str = ""
    age_seconds: int | None = None


@dataclass(frozen=True)
class RecallSelectionExplanation:
    """Compact deterministic explanation for one returned lifecycle record."""

    origin: str = "direct"
    rank: int = 0
    factors: list[str] = field(default_factory=list)
    currentness: str = "active"
    lifecycle_relation: str = ""


@dataclass(frozen=True)
class LifecycleContextRecord:
    """Memory snippet enriched with deterministic freshness metadata."""

    record_type: str
    record_id: str
    title: str
    body: str
    score: float
    provenance: dict[str, Any]
    freshness: LifecycleFreshness = field(default_factory=LifecycleFreshness)
    selection: RecallSelectionExplanation = field(default_factory=RecallSelectionExplanation)


@dataclass(frozen=True)
class LifecycleContradiction:
    """Advisory conflict/lifecycle relationship included in turn context."""

    link_id: str
    link_type: str
    source_record_type: str
    source_record_id: str
    target_record_type: str
    target_record_id: str
    reason: str = ""


@dataclass(frozen=True)
class LifecycleContext:
    """Agent-ready context plus structured records and relationships."""

    body: str
    records: list[LifecycleContextRecord]
    links: list[dict[str, Any]] = field(default_factory=list)
    contradictions: list[LifecycleContradiction] = field(default_factory=list)


@dataclass(frozen=True)
class BeginTurnReceipt:
    """Evidence for one bounded lifecycle begin-turn recall."""

    record_limit: int
    records_considered: int
    records_used: int
    links_used: int
    omitted_records: int
    omitted_links: int
    boundary_omitted: int
    inactive_filter_applied: bool
    inactive_omitted_count: int | None
    used_chars: int
    max_chars: int
    estimated_tokens: int
    truncated: bool
    relationship_mode: str
    policy_exclusions: list[str] = field(default_factory=list)
    fallback: str = ""
    body_format: str = "full-v1"
    compacted_records: int = 0
    compacted_links: int = 0
    omitted_body_fields: list[str] = field(default_factory=list)
    query_expansion: QueryExpansionEvidence = field(default_factory=QueryExpansionEvidence)
    exclusion_summary: RecallExclusionSummary = field(default_factory=RecallExclusionSummary)


@dataclass(frozen=True)
class BeginTurnResponse:
    """Stable lifecycle-v1 response for memory.begin_turn."""

    contract_version: str
    operation: str
    request_id: str
    status: str
    memory_used: bool
    query: str
    context: LifecycleContext
    receipt: BeginTurnReceipt
    policy_result: str
    boundary: MemoryBoundary
    latency_ms: float
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class LifecycleIdempotency:
    """Durable lifecycle replay identity and digest evidence."""

    key: str
    request_digest: str
    replayed: bool = False


@dataclass(frozen=True)
class CommitCandidateResult:
    """Per-candidate lifecycle write, replay, skip, or failure evidence."""

    candidate_key: str
    kind: str
    status: str
    written: list[dict[str, Any]] = field(default_factory=list)
    links: list[dict[str, Any]] = field(default_factory=list)
    policy_result: str = "allowed_scoped"
    reason: str = ""
    error_code: str = ""
    error: str = ""


@dataclass(frozen=True)
class CommitTurnReceipt:
    """Evidence for explicit, append-first lifecycle turn writes."""

    selection_policy: str
    candidates_received: int
    candidates_written: int
    candidates_replayed: int
    candidates_skipped: int
    candidates_failed: int
    results: list[CommitCandidateResult]
    provenance_retained: bool = True
    automatic_promotion: bool = False
    full_transcript_ingested: bool = False


@dataclass(frozen=True)
class CommitTurnResponse:
    """Stable lifecycle-v1 response for memory.commit_turn."""

    contract_version: str
    operation: str
    request_id: str
    status: str
    memory_used: bool
    idempotency: LifecycleIdempotency
    receipt: CommitTurnReceipt
    policy_result: str
    boundary: MemoryBoundary
    latency_ms: float
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class FlushSessionBudget:
    """Bounded character/token budget for lifecycle session handoff."""

    max_chars: int = 2000
    max_tokens: int = 500


@dataclass(frozen=True)
class FlushSessionHandoff:
    """Portable provider-independent continuation state."""

    body: str
    resume_seed: str
    active_task: str = ""
    transcript_summary: str = ""
    decisions: list[str] = field(default_factory=list)
    open_questions: list[str] = field(default_factory=list)
    artifacts: list[str] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)
    next_actions: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class FlushSessionReceipt:
    """Evidence for one bounded lifecycle session handoff."""

    written: list[dict[str, Any]]
    omitted_fields: list[str]
    used_chars: int
    max_chars: int
    estimated_tokens: int
    truncated: bool
    provenance_retained: bool = True
    automatic_promotion: bool = False


@dataclass(frozen=True)
class FlushSessionResponse:
    """Stable lifecycle-v1 response for memory.flush_session."""

    contract_version: str
    operation: str
    request_id: str
    status: str
    memory_used: bool
    idempotency: LifecycleIdempotency
    handoff: FlushSessionHandoff
    receipt: FlushSessionReceipt
    policy_result: str
    boundary: MemoryBoundary
    latency_ms: float
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
