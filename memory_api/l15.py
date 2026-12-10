"""L1.5 context snapshot helpers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .boundary import boundary_from_refs, refs_with_boundary
from .schemas import MemoryBoundary, SourceRef, WriteResult


@dataclass(frozen=True)
class L15Snapshot:
    """Explicit transition packet between active context and durable memory."""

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
    source_record_refs: list[str]
    transcript_summary: str
    body: str
    source_refs: dict[str, Any]
    boundary: MemoryBoundary = field(default_factory=MemoryBoundary)


@dataclass(frozen=True)
class L15SnapshotReceipt:
    """Evidence that an L1.5 context snapshot was persisted."""

    source_refs: dict[str, Any]
    written: list[WriteResult]
    snapshot: L15Snapshot
    next_thread_recall_seed: str
    linked: list[WriteResult] = field(default_factory=list)
    provenance_retained: bool = True
    reason: str = ""
    policy_result: str = "not_evaluated"
    boundary: MemoryBoundary = field(default_factory=MemoryBoundary)


def create_l15_snapshot(operations: Any, agent_id: str = "", thread_id: str = "", job_id: str = "", reason: str = "manual", transcript_summary: str = "", active_task: str = "", decisions: list[str] | None = None, open_questions: list[str] | None = None, artifacts: list[str] | None = None, risks: list[str] | None = None, next_actions: list[str] | None = None, source_record_refs: list[str] | None = None, max_chars: int = 2000, boundary: MemoryBoundary | None = None) -> L15SnapshotReceipt:
    """Persist a compact, explicit transition snapshot before context loss."""
    if not agent_id:
        raise ValueError("agent_id is required")
    snapshot = build_snapshot(agent_id, thread_id, job_id, reason, transcript_summary, active_task, decisions, open_questions, artifacts, risks, next_actions, source_record_refs, max_chars, boundary)
    source = SourceRef("l15_snapshot", "handoff", agent_id, snapshot.source_refs)
    result = operations.record_event_with_source(source, "l15_context_snapshot", snapshot.body, reason)
    links = link_source_records(operations, result, snapshot.source_record_refs, reason)
    return L15SnapshotReceipt(snapshot.source_refs, [result], snapshot, recall_seed(snapshot), links, True, "l15 snapshot created", "allowed_scoped", snapshot.boundary)


def build_snapshot(agent_id: str, thread_id: str, job_id: str, reason: str, transcript_summary: str, active_task: str, decisions: list[str] | None, open_questions: list[str] | None, artifacts: list[str] | None, risks: list[str] | None, next_actions: list[str] | None, source_record_refs: list[str] | None, max_chars: int, boundary: MemoryBoundary | None) -> L15Snapshot:
    decisions, open_questions, artifacts = decisions or [], open_questions or [], artifacts or []
    risks, next_actions, source_record_refs = risks or [], next_actions or [], source_record_refs or []
    boundary = boundary or boundary_from_refs({"agent_id": agent_id})
    body = snapshot_body(active_task, transcript_summary, decisions, open_questions, artifacts, risks, next_actions, source_record_refs, max_chars)
    refs = refs_with_boundary({"agent_id": agent_id, "thread_id": thread_id, "job_id": job_id, "reason": reason, "tier": "L1.5", "source_record_refs": source_record_refs}, boundary)
    return L15Snapshot(agent_id, thread_id, job_id, reason, active_task, decisions, open_questions, artifacts, risks, next_actions, source_record_refs, transcript_summary, body, refs, boundary)


def snapshot_body(active_task: str, transcript_summary: str, decisions: list[str], open_questions: list[str], artifacts: list[str], risks: list[str], next_actions: list[str], source_record_refs: list[str], max_chars: int) -> str:
    parts = ["Tier: L1.5 context snapshot", f"Active task: {active_task}" if active_task else "Active task: unknown", f"Transcript summary: {transcript_summary}" if transcript_summary else "Transcript summary: none provided", section("Decisions", decisions), section("Open questions", open_questions), section("Artifacts", artifacts), section("Risks", risks), section("Next actions", next_actions), section("Source records", source_record_refs)]
    body = "\n".join(part for part in parts if part)
    if len(body) <= max_chars:
        return body
    return body[: max(0, max_chars - 3)].rstrip() + "..."


def section(title: str, values: list[str]) -> str:
    if not values:
        return f"{title}: none"
    return "\n".join([f"{title}:", *[f"- {value}" for value in values]])


def recall_seed(snapshot: L15Snapshot) -> str:
    text = " ".join([snapshot.active_task, snapshot.transcript_summary, *snapshot.decisions, *snapshot.next_actions]).strip()
    return text[:500]


def link_source_records(operations: Any, result: WriteResult, refs: list[str], reason: str) -> list[WriteResult]:
    links: list[WriteResult] = []
    for ref in refs:
        parsed = parse_record_ref(ref)
        if parsed:
            links.append(operations.link_memory(result.record_type, result.record_id, "summarizes", parsed[0], parsed[1], reason))
    return links


def parse_record_ref(ref: str) -> tuple[str, str] | None:
    record_type, sep, record_id = ref.partition(":")
    if not sep or not record_type or not record_id:
        return None
    return record_type, record_id

