"""Receipt-bearing self-use interface for OTA-Memory."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .boundary import boundary_from_refs, refs_with_boundary
from .operations import MemoryOperations
from .ownership import require_store_owner
from .schemas import DecisionReceipt, MemoryBoundary, RecallReceipt, SourceRef, StoreReceipt, SummaryReceipt


@dataclass(frozen=True)
class SelfUseCycle:
    """Convenience bundle for one bounded self-use cycle."""

    recall: RecallReceipt
    decision: DecisionReceipt
    store: StoreReceipt | None = None
    summary: SummaryReceipt | None = None


class SelfUseMemoryInterface:
    """Advisory memory loop over MemoryOperations."""

    def __init__(self, ops: MemoryOperations):
        self.ops = ops

    def recall(self, query: str, limit: int = 5, mode: str = "summary", allow_cross_scope: bool = False, **boundary_refs: Any) -> RecallReceipt:
        boundary = boundary_from_refs(boundary_refs)
        snippets, omitted, policy_result, expansion, exclusions = (
            self.ops.search_context_with_policy_and_expansion_diagnostics(
                query, limit, boundary, allow_cross_scope,
            )
        )
        confidence = min(1.0, len(snippets) / max(limit, 1))
        reason = "memory recall completed"
        if omitted:
            reason = f"memory recall completed with {omitted} item(s) omitted by boundary policy"
        return RecallReceipt(
            query, mode, limit, snippets, omitted, confidence, reason,
            policy_result, boundary, expansion, exclusions,
        )

    def store(self, content: str, context: str = "", **refs: Any) -> StoreReceipt:
        boundary = _write_boundary(self.ops, refs)
        source_refs = refs_with_boundary({"context": context, **refs}, boundary)
        source = SourceRef("self_use", "self", boundary.agent_id, source_refs)
        result = self.ops.record_event_with_source(source, "self_use_result", content, context)
        return StoreReceipt(source.external_refs, [result], "event", "allowed_scoped", "self-use result stored", boundary)

    def summarize(self, scope: str, text: str, max_chars: int = 500, **boundary_refs: Any) -> SummaryReceipt:
        summary = compact(text, max_chars)
        refs = {"scope_type": scope if scope in {"project", "workspace", "agent", "team", "global"} else "project", **boundary_refs}
        boundary = _write_boundary(self.ops, refs)
        source_refs = refs_with_boundary({"scope": scope}, boundary)
        source = SourceRef("self_use", "summary", boundary.agent_id, source_refs)
        result = self.ops.record_event_with_source(source, "self_use_summary", summary, scope)
        return SummaryReceipt(scope, summary, result, f"truncate:{max_chars}", True, "allowed_scoped", boundary)

    def decide(self, task_slice: str, candidates: list[str], recall: RecallReceipt | None = None) -> DecisionReceipt:
        receipt = recall or self.recall(task_slice)
        recommendation, confidence, reason = choose_candidate(task_slice, candidates, receipt.returned)
        rejected = [candidate for candidate in candidates if candidate != recommendation]
        return DecisionReceipt(task_slice, candidates, recommendation, rejected, receipt.returned, confidence, reason)

    def run_cycle(self, task_slice: str, candidates: list[str], result: str = "") -> SelfUseCycle:
        recalled = self.recall(task_slice)
        decision = self.decide(task_slice, candidates, recalled)
        stored = self.store(result, task_slice) if result else None
        return SelfUseCycle(recalled, decision, stored)

    def observe(self, text: str):
        return self.store(text, "legacy-observe")

    def reflect(self, query: str):
        return self.recall(query)


def _write_boundary(ops: MemoryOperations, refs: dict[str, Any]) -> MemoryBoundary:
    """Derive omitted self-use write identity from the durable store owner."""

    nested = refs.get("boundary") if isinstance(refs.get("boundary"), dict) else {}
    if refs.get("agent_id") or nested.get("agent_id"):
        return boundary_from_refs(refs)
    owner = require_store_owner(ops.db_path, ops.owner_agent_id)
    return boundary_from_refs({**refs, "agent_id": owner})


def choose_candidate(task_slice: str, candidates: list[str], snippets) -> tuple[str | None, float, str]:
    if not candidates:
        return None, 0.0, "no candidates supplied"
    scores = [(candidate_score(task_slice, candidate, snippets), candidate) for candidate in candidates]
    scores.sort(key=lambda item: (-item[0], candidates.index(item[1])))
    best_score, recommendation = scores[0]
    confidence = min(1.0, best_score / 6.0) if best_score else 0.1
    return recommendation, confidence, f"selected by memory overlap score {best_score}"


def candidate_score(task_slice: str, candidate: str, snippets) -> int:
    candidate_terms = terms(candidate)
    task_terms = terms(task_slice)
    memory_terms = set()
    for snippet in snippets:
        memory_terms.update(terms(snippet.title))
        memory_terms.update(terms(snippet.body))
    return len(candidate_terms & memory_terms) * 2 + len(candidate_terms & task_terms)


def terms(text: str) -> set[str]:
    return {term for term in re.findall(r"[a-z0-9]+", text.lower()) if len(term) > 2}


def compact(text: str, max_chars: int) -> str:
    clean = " ".join(text.split())
    if len(clean) <= max_chars:
        return clean
    return clean[: max(0, max_chars - 3)].rstrip() + "..."
