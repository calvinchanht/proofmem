"""Stable intention-level operations for callers."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .adapter_local import LocalMemoryAdapter, SearchContextDiagnostics
from .admin import backup_database, doctor, export_json, import_json, repair_search_index
from .context import pack_snippets
from .earo import DesignPattern, ExternalReference, MemoryComponent, SourceClaim, design_pattern_content, design_pattern_source, external_reference_content, external_reference_source, memory_component_content, memory_component_source, source_claim_content, source_claim_source
from .links import get_memory_link, latest_conflict_link, list_memory_links, trace_markdown, trace_record
from .promotion import current_project_summary, ensure_observation_promotable, observation_content, promotion_reason
from .ownership import require_store_owner
from .projection_provenance import boundary_from_metadata, same_boundary, source_from_provenance
from .relationship_context import RelationshipContextPack, build_relationship_context_pack
from .release import release_source, release_summary
from .reports import usage_report, usage_report_markdown
from .l15 import L15SnapshotReceipt, create_l15_snapshot
from .lifecycle import begin_turn as lifecycle_begin_turn
from .lifecycle_commit import commit_turn as lifecycle_commit_turn
from .lifecycle_flush import flush_session as lifecycle_flush_session
from .resolution import conflict_link, resolution_summary
from .review import review_queue, review_queue_markdown, set_review_status
from .boundary import assess_recall, boundary_from_refs, boundary_from_snippet, filter_recall, refs_with_boundary
from .schemas import BeginTurnResponse, CommitTurnResponse, ContextHandoff, FlushSessionResponse, ContextPack, DecisionReceipt, FlushThreadContextReceipt, MemoryBoundary, MemorySnippet, ProjectionRecord, QueryExpansionEvidence, RecallExclusionSummary, RecallReceipt, SourceRef, StoreReceipt, SummaryReceipt, WriteResult
from .storage import continuation_current_state_intent, coverage_tokens, generation_terms
from .usage import usage_source, usage_summary

if TYPE_CHECKING:
    from .procedure_activation import ApprovedProcedure, ProcedureActivationReceipt
    from .procedure_lifecycle import ProcedureLifecycleReceipt
    from .procedures import ProcedureApprovalReceipt, ProcedureCandidateReview


def _snippet_provenance_timestamp(snippet: MemorySnippet) -> str:
    stamps: list[str] = []
    for key in ("source", "latest_audit"):
        value = snippet.provenance.get(key, {})
        if isinstance(value, dict):
            stamp = value.get("created_at")
            if isinstance(stamp, str) and stamp:
                stamps.append(stamp)
    return max(stamps, default="")


def _prefer_fresh_explicit_generation(
    snippets: list[MemorySnippet], query: str,
) -> list[MemorySnippet]:
    """For explicit latest-generation continuation, prefer the freshest authorized match."""
    if not snippets or not continuation_current_state_intent(query):
        return snippets
    if not (coverage_tokens(query) & {"latest", "freshest"}):
        return snippets
    requested = set(generation_terms(query))
    if not requested:
        return snippets
    matching = [
        snippet for snippet in snippets
        if requested & set(generation_terms(f"{snippet.title} {snippet.body}"))
    ]
    dated = [
        (stamp, snippet)
        for snippet in matching
        if (stamp := _snippet_provenance_timestamp(snippet))
    ]
    if not dated:
        return snippets
    freshest = max(dated, key=lambda item: item[0])[1]
    key = (freshest.record_type, freshest.record_id)
    if (snippets[0].record_type, snippets[0].record_id) == key:
        return snippets
    return [freshest] + [
        snippet for snippet in snippets
        if (snippet.record_type, snippet.record_id) != key
    ]


def _inactive_exclusion_counts(
    adapter: LocalMemoryAdapter,
    diagnostics: SearchContextDiagnostics,
    boundary: MemoryBoundary | None,
    allow_cross_scope: bool,
) -> tuple[int, int]:
    in_scope = 0
    boundary_omitted = 0
    for record_type, record_id in diagnostics.inactive_keys:
        provenance = adapter.record_provenance(record_type, record_id)
        snippet = MemorySnippet(record_type, record_id, "", "", provenance=provenance)
        decision = assess_recall(
            boundary_from_snippet(snippet), boundary, allow_cross_scope,
        )
        if decision.allowed:
            in_scope += 1
        else:
            boundary_omitted += 1
    return in_scope, boundary_omitted


class MemoryOperations:
    """Local reference facade for portable OTA-style operation names."""

    def __init__(self, db_path: str | Path, owner_agent_id: str | None = None):
        self.db_path = Path(db_path)
        self.adapter = LocalMemoryAdapter(db_path, owner_agent_id)
        self.owner_agent_id = self.adapter.owner_agent_id

    def init(self) -> None:
        self.adapter.init()

    def record_source(self, source: SourceRef, reason: str = "") -> WriteResult:
        return self.adapter.record_source(source, reason)

    def record_observation(self, content: str, source_id: str | None = None, reason: str = "") -> WriteResult:
        return self.adapter.record_observation(content, source_id, reason)

    def record_event(self, event_type: str, summary: str, source_id: str | None = None, reason: str = ""):
        return self.adapter.record_event(event_type, summary, source_id, reason)

    def record_event_with_source(self, source: SourceRef, event_type: str, summary: str, reason: str = "") -> WriteResult:
        return self.adapter.record_event_with_source(source, event_type, summary, reason)

    def record_observation_with_source(self, source: SourceRef, content: str, reason: str = "") -> WriteResult:
        return self.adapter.record_observation_with_source(source, content, reason)

    def record_external_reference(self, title: str, url: str = "", summary: str = "", source_type: str = "external_reference", authority: str = "", tags: str = "", reason: str = "") -> WriteResult:
        reference = ExternalReference(title, url, summary, source_type, authority, tags)
        return self.record_observation_with_source(external_reference_source(reference), external_reference_content(reference), reason)

    def record_source_claim(self, reference_title: str, claim: str, url: str = "", stance: str = "supports", authority: str = "", quote: str = "", tags: str = "", reason: str = "") -> WriteResult:
        source_claim = SourceClaim(reference_title, claim, url, stance, authority, quote, tags)
        return self.record_observation_with_source(source_claim_source(source_claim), source_claim_content(source_claim), reason)

    def record_design_pattern(self, name: str, summary: str, problem: str = "", solution: str = "", tradeoffs: str = "", reference_title: str = "", url: str = "", authority: str = "", tags: str = "", reason: str = "") -> WriteResult:
        pattern = DesignPattern(name, summary, problem, solution, tradeoffs, reference_title, url, authority, tags)
        return self.record_observation_with_source(design_pattern_source(pattern), design_pattern_content(pattern), reason)

    def record_memory_component(self, reference_title: str, name: str, component_type: str, runtime_role: str = "", storage_role: str = "", retrieval_role: str = "", write_role: str = "", safety_role: str = "", ota_tier_mapping: str = "", confidence: str = "", source_path: str = "", url: str = "", authority: str = "", tags: str = "", reason: str = "") -> WriteResult:
        component = MemoryComponent(reference_title, name, component_type, runtime_role, storage_role, retrieval_role, write_role, safety_role, ota_tier_mapping, confidence, source_path, url, authority, tags)
        return self.record_observation_with_source(memory_component_source(component), memory_component_content(component), reason)

    def record_procedure_candidate(
        self,
        name: str,
        summary: str,
        steps: str,
        applicability: str = "",
        constraints: str = "",
        scope_type: str = "project",
        scope_id: str = "default",
        authority: str = "",
        confidence: str = "",
        source_ref: str = "",
        tags: str = "",
        actor: str = "",
        reason: str = "",
    ) -> WriteResult:
        from .procedures import ProcedureCandidate, procedure_candidate_content, procedure_candidate_source

        resolved_actor = actor.strip() or require_store_owner(self.db_path, self.owner_agent_id)
        candidate = ProcedureCandidate(
            name, summary, steps, applicability, constraints, scope_type, scope_id,
            authority, confidence, source_ref, tags, resolved_actor,
        )
        source = procedure_candidate_source(candidate)
        return self.record_observation_with_source(source, procedure_candidate_content(candidate), reason)

    def review_procedure_candidate(self, candidate_id: str) -> ProcedureCandidateReview:
        from .procedures import review_procedure_candidate

        return review_procedure_candidate(self.db_path, candidate_id)

    def approve_procedure_candidate(
        self,
        candidate_id: str,
        reviewed_candidate_digest: str,
        actor: str,
        reason: str,
        procedure_version: str,
    ) -> ProcedureApprovalReceipt:
        from .procedures import approve_procedure_candidate

        return approve_procedure_candidate(
            self.db_path, candidate_id, reviewed_candidate_digest, actor, reason, procedure_version,
        )

    def activate_approved_procedure(self, approval_json: str) -> ProcedureActivationReceipt:
        from .procedure_activation import activate_approved_procedure

        return activate_approved_procedure(self.db_path, approval_json)

    def transition_approved_procedure(
        self,
        procedure_id: str,
        expected_approval_digest: str,
        target_status: str,
        actor: str,
        reason: str,
        replacement_procedure_id: str = "",
    ) -> ProcedureLifecycleReceipt:
        from .procedure_lifecycle import transition_approved_procedure

        return transition_approved_procedure(
            self.db_path, procedure_id, expected_approval_digest, target_status,
            actor, reason, replacement_procedure_id,
        )

    def list_approved_procedures(
        self,
        scope_type: str = "",
        scope_id: str = "",
        limit: int = 50,
        status: str = "approved",
    ) -> list[ApprovedProcedure]:
        from .procedure_activation import list_approved_procedures

        return list_approved_procedures(self.db_path, scope_type, scope_id, limit, status)

    def get_approved_procedure(self, procedure_id: str) -> ApprovedProcedure | None:
        from .procedure_activation import get_approved_procedure

        return get_approved_procedure(self.db_path, procedure_id)

    def log_usage_result(self, result: str, summary: str, version: str = "", job_id: str = "", feature: str = "", details_json: str = "{}") -> WriteResult:
        actor = require_store_owner(self.db_path, self.owner_agent_id)
        source = usage_source(result, actor, version, job_id, feature, details_json)
        return self.record_event_with_source(source, "usage_result", usage_summary(result, summary, feature))

    def log_release(self, version: str, commit: str, status: str, summary: str, job_id: str = "", details_json: str = "{}") -> WriteResult:
        actor = require_store_owner(self.db_path, self.owner_agent_id)
        source = release_source(version, commit, actor, job_id, details_json)
        return self.record_event_with_source(source, "release", release_summary(version, status, summary))

    def usage_report(self, limit: int = 20, version: str = "", feature: str = "", result: str = "", since: str = "", until: str = "", latest: bool = False) -> dict[str, Any]:
        return usage_report(self.db_path, limit, version, feature, result, since, until, latest)

    def usage_report_markdown(self, limit: int = 20, version: str = "", feature: str = "", result: str = "", since: str = "", until: str = "", latest: bool = False) -> str:
        return usage_report_markdown(self.usage_report(limit, version, feature, result, since, until, latest))

    def promote_observation_to_project(self, observation_id: str, name: str, status: str = "active", reason: str = "") -> WriteResult:
        ensure_observation_promotable(self.db_path, observation_id)
        summary = observation_content(self.db_path, observation_id)
        self._link_project_conflict(observation_id, name, summary, reason)
        result = self.upsert_project(name, summary, status, promotion_reason(observation_id, reason))
        self.link_memory("observation", observation_id, "promotes_to", result.record_type, result.record_id, reason)
        self.set_review_status("observation", observation_id, "promoted", reason)
        self.set_review_status(result.record_type, result.record_id, "reviewed", reason)
        return result

    def promote_observation_to_preference(self, observation_id: str, actor: str, key: str, reason: str = "") -> WriteResult:
        ensure_observation_promotable(self.db_path, observation_id)
        value = observation_content(self.db_path, observation_id)
        boundary, source = self._record_write_context("observation", observation_id)
        self._link_preference_conflict(
            observation_id, actor, key, value, reason, boundary,
        )
        result = self.upsert_preference(
            actor, key, value, boundary, source, promotion_reason(observation_id, reason),
        )
        self.link_memory("observation", observation_id, "promotes_to", result.record_type, result.record_id, reason)
        self.set_review_status("observation", observation_id, "promoted", reason)
        self.set_review_status(result.record_type, result.record_id, "reviewed", reason)
        return result

    def set_review_status(self, record_type: str, record_id: str, status: str, reason: str = "") -> WriteResult:
        set_review_status(self.db_path, record_type, record_id, status, reason)
        return WriteResult(record_type, record_id, status)

    def list_memory_links(self, record_type: str = "", record_id: str = "", limit: int = 50) -> list[dict[str, Any]]:
        return list_memory_links(self.db_path, record_type, record_id, limit)

    def get_memory_link(self, link_id: str) -> dict[str, Any] | None:
        return get_memory_link(self.db_path, link_id)

    def trace_record(self, record_type: str, record_id: str, limit: int = 25, depth: int = 1) -> dict[str, Any]:
        return trace_record(self.db_path, record_type, record_id, limit, depth)

    def trace_record_markdown(self, record_type: str, record_id: str, limit: int = 25, depth: int = 1) -> str:
        return trace_markdown(self.trace_record(record_type, record_id, limit, depth))

    def latest_conflict_link(self, record_type: str, record_id: str) -> dict[str, Any] | None:
        return latest_conflict_link(self.db_path, record_type, record_id)

    def review_queue(self, status: str = "unreviewed", limit: int = 50, record_type: str = "") -> list[dict[str, Any]]:
        return review_queue(self.db_path, status, limit, record_type)

    def review_queue_markdown(self, status: str = "unreviewed", limit: int = 50, record_type: str = "") -> str:
        return review_queue_markdown(self.review_queue(status, limit, record_type))

    def resolve_conflict(self, link_id: str, resolution: str, reason: str = "", restore_value: str = "") -> WriteResult:
        link = conflict_link(str(self.db_path), link_id)
        self._restore_existing_projection(link, resolution, restore_value, reason)
        result = self.record_event("conflict_resolution", resolution_summary(link, resolution, reason, restore_value), reason=reason)
        self.link_memory(result.record_type, result.record_id, "resolves", "memory_link", link_id, reason)
        self._apply_resolution_status(link, resolution, reason)
        return result

    def _restore_existing_projection(self, link: dict[str, Any], resolution: str, restore_value: str, reason: str) -> None:
        if resolution != "keep-existing" or not restore_value:
            return
        if link["target_record_type"] == "preference":
            pref = self.get_preference_by_id(str(link["target_record_id"]))
            if pref:
                boundary = boundary_from_metadata(pref.metadata)
                provenance = self.adapter.record_provenance("preference", pref.record_id)
                source = source_from_provenance(provenance, boundary)
                self.upsert_preference(
                    str(pref.metadata["actor"]), pref.title, restore_value,
                    boundary, source, reason,
                )
        if link["target_record_type"] == "project":
            project = self.get_project(str(link["target_record_id"]))
            if project:
                self.upsert_project(project.title, restore_value, project.status, reason)

    def _apply_resolution_status(self, link: dict[str, Any], resolution: str, reason: str) -> None:
        if resolution in {"accept-new", "supersede-existing"}:
            self.set_review_status(str(link["source_record_type"]), str(link["source_record_id"]), "promoted", reason)
            self.set_review_status(str(link["target_record_type"]), str(link["target_record_id"]), "reviewed", reason)
        elif resolution == "keep-existing":
            self.set_review_status(str(link["source_record_type"]), str(link["source_record_id"]), "rejected", reason)
            self.set_review_status(str(link["target_record_type"]), str(link["target_record_id"]), "reviewed", reason)

    def _link_project_conflict(self, observation_id: str, name: str, summary: str, reason: str) -> None:
        current = current_project_summary(self.db_path, name)
        if current and current[1] != summary:
            self.link_memory("observation", observation_id, "conflicts_with", "project", current[0], reason)

    def _link_preference_conflict(
        self,
        observation_id: str,
        actor: str,
        key: str,
        value: str,
        reason: str,
        boundary: MemoryBoundary,
    ) -> None:
        current = self.get_preference(actor, key, boundary)
        if current and current.summary != value:
            self.link_memory(
                "observation", observation_id, "conflicts_with",
                "preference", current.record_id, reason,
            )

    def upsert_project(self, name: str, summary: str = "", status: str = "active", reason: str = "") -> WriteResult:
        return self.adapter.upsert_project(name, summary, status, reason)

    def upsert_task(
        self,
        title: str,
        summary: str = "",
        status: str = "open",
        boundary: MemoryBoundary | dict[str, Any] | None = None,
        source: SourceRef | dict[str, Any] | None = None,
        reason: str = "",
    ) -> WriteResult:
        return self.adapter.upsert_task(title, summary, status, boundary, source, reason)

    def upsert_preference(
        self,
        actor: str,
        key: str,
        value: str,
        boundary: MemoryBoundary | dict[str, Any] | None = None,
        source: SourceRef | dict[str, Any] | None = None,
        reason: str = "",
    ) -> WriteResult:
        return self.adapter.upsert_preference(actor, key, value, boundary, source, reason)

    def link_memory(self, source_type: str, source_id: str, link_type: str, target_type: str, target_id: str, reason: str) -> WriteResult:
        return self.adapter.link_memory(source_type, source_id, link_type, target_type, target_id, reason)

    def conflict_memory(self, left_type: str, left_id: str, right_type: str, right_id: str, reason: str) -> WriteResult:
        return self.adapter.conflict_memory(left_type, left_id, right_type, right_id, reason)

    def supersede_memory(self, old_type: str, old_id: str, new_type: str, new_id: str, reason: str) -> WriteResult:
        if {old_type, new_type} & {"task", "preference"}:
            old_boundary = self._record_boundary(old_type, old_id)
            new_boundary = self._record_boundary(new_type, new_id)
            if not same_boundary(old_boundary, new_boundary):
                raise ValueError("cross-boundary projection supersession is not allowed")
        return self.adapter.supersede_memory(old_type, old_id, new_type, new_id, reason)

    def search_context(self, query: str, limit: int = 5, boundary: MemoryBoundary | None = None, allow_cross_scope: bool = False) -> list[MemorySnippet]:
        candidates, expansion = self.adapter.search_context_with_expansion(
            query, max(limit * 4, limit),
        )
        kept, _, _ = filter_recall(candidates, boundary, allow_cross_scope)
        kept = self.adapter.filter_context_by_query_coverage(kept, query, expansion)
        kept = _prefer_fresh_explicit_generation(kept, query)
        return kept[:limit]

    def search_context_with_policy(self, query: str, limit: int = 5, boundary: MemoryBoundary | None = None, allow_cross_scope: bool = False) -> tuple[list[MemorySnippet], int, str]:
        kept, omitted, policy_result, _ = self.search_context_with_policy_and_expansion(
            query, limit, boundary, allow_cross_scope,
        )
        return kept, omitted, policy_result

    def search_context_with_policy_and_expansion(
        self,
        query: str,
        limit: int = 5,
        boundary: MemoryBoundary | None = None,
        allow_cross_scope: bool = False,
    ) -> tuple[list[MemorySnippet], int, str, QueryExpansionEvidence]:
        kept, omitted, policy, expansion, _ = (
            self.search_context_with_policy_and_expansion_diagnostics(
                query, limit, boundary, allow_cross_scope,
            )
        )
        return kept, omitted, policy, expansion

    def search_context_with_policy_and_expansion_diagnostics(
        self,
        query: str,
        limit: int = 5,
        boundary: MemoryBoundary | None = None,
        allow_cross_scope: bool = False,
    ) -> tuple[list[MemorySnippet], int, str, QueryExpansionEvidence, RecallExclusionSummary]:
        candidates, expansion, diagnostics = self.adapter.search_context_with_expansion_diagnostics(
            query, max(limit * 4, limit),
        )
        inactive, inactive_boundary = _inactive_exclusion_counts(
            self.adapter, diagnostics, boundary, allow_cross_scope,
        )
        kept, boundary_omitted, policy_result = filter_recall(
            candidates, boundary, allow_cross_scope,
        )
        before_coverage = len(kept)
        kept = self.adapter.filter_context_by_query_coverage(kept, query, expansion)
        coverage_omitted = before_coverage - len(kept)
        kept = _prefer_fresh_explicit_generation(kept, query)
        record_limit_omitted = max(0, len(kept) - limit)
        exclusions = RecallExclusionSummary(
            no_eligible_match=not kept and not inactive and not (boundary_omitted + inactive_boundary),
            inactive_filtered=inactive,
            boundary_or_policy_excluded=boundary_omitted + inactive_boundary,
            query_coverage_filtered=coverage_omitted,
            record_limit_omitted=record_limit_omitted,
        )
        return kept[:limit], boundary_omitted, policy_result, expansion, exclusions

    def get_relevant_context(self, text: str, limit: int = 5, boundary: MemoryBoundary | None = None, allow_cross_scope: bool = False) -> list[MemorySnippet]:
        return self.search_context(text, limit, boundary, allow_cross_scope)

    def begin_turn(
        self,
        intent: str,
        request_id: str,
        scope: dict[str, Any],
        contract_version: str = "lifecycle-v1",
        session: dict[str, Any] | None = None,
        resume_seed: str = "",
        relationship_mode: str = "none",
        budget: dict[str, Any] | None = None,
        strict: bool = False,
    ) -> BeginTurnResponse:
        return lifecycle_begin_turn(
            self, intent, request_id, scope, contract_version, session,
            resume_seed, relationship_mode, budget, strict,
        )

    def commit_turn(
        self,
        request_id: str,
        idempotency_key: str,
        scope: dict[str, Any],
        candidates: list[dict[str, Any]],
        contract_version: str = "lifecycle-v1",
        session: dict[str, Any] | None = None,
        selection_policy: str = "explicit_candidates",
        strict: bool = False,
    ) -> CommitTurnResponse:
        return lifecycle_commit_turn(
            self, request_id, idempotency_key, scope, candidates,
            contract_version, session, selection_policy, strict,
        )

    def flush_session(
        self,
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
        contract_version: str = "lifecycle-v1",
        session: dict[str, Any] | None = None,
        strict: bool = False,
    ) -> FlushSessionResponse:
        return lifecycle_flush_session(
            self, request_id, idempotency_key, scope, reason, active_task,
            transcript_summary, decisions, open_questions, artifacts, risks,
            next_actions, source_record_refs, budget, contract_version,
            session, strict,
        )

    def get_relevant_context_pack(self, text: str, limit: int = 5, max_chars: int = 2000, boundary: MemoryBoundary | None = None, allow_cross_scope: bool = False) -> ContextPack:
        snippets, omitted, policy_result, expansion = self.search_context_with_policy_and_expansion(
            text, limit, boundary, allow_cross_scope,
        )
        pack = pack_snippets(text, snippets, max_chars)
        return replace(
            pack,
            policy_result=policy_result,
            omitted_records=pack.omitted_records + omitted,
            query_expansion=expansion,
        )

    def get_relationship_context_pack(
        self,
        text: str,
        seed_limit: int = 3,
        limit: int = 10,
        max_chars: int = 3000,
        boundary: MemoryBoundary | None = None,
        allow_cross_scope: bool = False,
    ) -> RelationshipContextPack:
        bounded_seed_limit = min(max(1, seed_limit), max(1, limit))
        seeds, omitted, policy, expansion, exclusions = (
            self.search_context_with_policy_and_expansion_diagnostics(
                text, bounded_seed_limit, boundary, allow_cross_scope,
            )
        )
        return build_relationship_context_pack(
            self.adapter, self.db_path, text, seeds, limit, max_chars,
            boundary, allow_cross_scope, omitted, policy, expansion, exclusions,
        )

    def list_projects(self) -> list[ProjectionRecord]:
        return self.adapter.list_projects()

    def get_project(self, name_or_id: str) -> ProjectionRecord | None:
        return self.adapter.get_project(name_or_id)

    def list_tasks(
        self,
        boundary: MemoryBoundary | dict[str, Any] | None = None,
    ) -> list[ProjectionRecord]:
        return self.adapter.list_tasks(boundary)

    def get_task(
        self,
        task_id: str,
        boundary: MemoryBoundary | dict[str, Any] | None = None,
    ) -> ProjectionRecord | None:
        return self.adapter.get_task(task_id, boundary)

    def list_preferences(
        self,
        actor: str | None = None,
        boundary: MemoryBoundary | dict[str, Any] | None = None,
    ) -> list[ProjectionRecord]:
        return self.adapter.list_preferences(actor, boundary)

    def get_preference(
        self,
        actor: str,
        key: str,
        boundary: MemoryBoundary | dict[str, Any] | None = None,
    ) -> ProjectionRecord | None:
        return self.adapter.get_preference(actor, key, boundary)

    def get_preference_by_id(self, preference_id: str) -> ProjectionRecord | None:
        return self.adapter.get_preference_by_id(preference_id)

    def correct(self, record_type: str, record_id: str, reason: str) -> WriteResult:
        if record_type in {"task", "preference"}:
            result = self._projection_lifecycle_event(
                "correction", "corrects", record_type, record_id, reason,
            )
        else:
            result = self.adapter.correct(record_type, record_id, reason)
        self.set_review_status(record_type, record_id, "superseded", reason)
        return result

    def forget(self, record_type: str, record_id: str, reason: str) -> WriteResult:
        if record_type in {"task", "preference"}:
            result = self._projection_lifecycle_event(
                "forget", "forgets", record_type, record_id, reason,
            )
        else:
            result = self.adapter.forget(record_type, record_id, reason)
        self.set_review_status(record_type, record_id, "forgotten", reason)
        return result

    def _projection_lifecycle_event(
        self,
        event_type: str,
        link_type: str,
        record_type: str,
        record_id: str,
        reason: str,
    ) -> WriteResult:
        _, source = self._record_write_context(record_type, record_id)
        summary = f"{event_type.title()} requested for {record_type}:{record_id}. Reason: {reason}"
        result = self.record_event_with_source(source, event_type, summary, reason)
        self.link_memory(result.record_type, result.record_id, link_type, record_type, record_id, reason)
        return result

    def _record_boundary(self, record_type: str, record_id: str) -> MemoryBoundary:
        provenance = self.adapter.record_provenance(record_type, record_id)
        snippet = MemorySnippet(record_type, record_id, "", "", provenance=provenance)
        return boundary_from_snippet(snippet)

    def _record_write_context(
        self,
        record_type: str,
        record_id: str,
    ) -> tuple[MemoryBoundary, SourceRef]:
        provenance = self.adapter.record_provenance(record_type, record_id)
        boundary = self._record_boundary(record_type, record_id)
        return boundary, source_from_provenance(provenance, boundary)

    def export_json(self, output_path: str | Path) -> dict[str, Any]:
        return export_json(self.db_path, output_path)

    def import_json(self, input_path: str | Path) -> dict[str, Any]:
        return import_json(self.db_path, input_path)

    def backup(self, output_path: str | Path) -> dict[str, Any]:
        return backup_database(self.db_path, output_path)

    def doctor(self) -> dict[str, Any]:
        return doctor(self.db_path)

    def repair_search_index(self) -> dict[str, Any]:
        return repair_search_index(self.db_path)

    def export_okf_bundle(self, output_dir: str | Path) -> dict[str, Any]:
        from .okf import export_okf_bundle

        return export_okf_bundle(self, output_dir)

    def validate_okf_bundle(self, bundle_dir: str | Path) -> dict[str, Any]:
        from .okf import validate_bundle, validation_result

        return validation_result(validate_bundle(bundle_dir))

    def create_l15_snapshot(
        self,
        agent_id: str = "",
        thread_id: str = "",
        job_id: str = "",
        reason: str = "manual",
        transcript_summary: str = "",
        active_task: str = "",
        decisions: list[str] | None = None,
        open_questions: list[str] | None = None,
        artifacts: list[str] | None = None,
        risks: list[str] | None = None,
        next_actions: list[str] | None = None,
        source_record_refs: list[str] | None = None,
        max_chars: int = 2000,
        scope_type: str = "project",
        privacy: str = "project_only",
        project_id: str = "default",
        workspace_id: str = "",
    ) -> L15SnapshotReceipt:
        agent_id = agent_id or require_store_owner(self.db_path, self.owner_agent_id)
        boundary = boundary_from_refs({"scope_type": scope_type, "privacy": privacy, "project_id": project_id, "workspace_id": workspace_id, "agent_id": agent_id})
        return create_l15_snapshot(self, agent_id, thread_id, job_id, reason, transcript_summary, active_task, decisions, open_questions, artifacts, risks, next_actions, source_record_refs, max_chars, boundary)

    def recall_l15_snapshots(self, query: str, limit: int = 3, boundary: MemoryBoundary | None = None, allow_cross_scope: bool = False) -> list[MemorySnippet]:
        return self.search_context(f"L1.5 context snapshot {query}", limit, boundary, allow_cross_scope)

    # -----------------------------
    # Thread/context handoff
    # -----------------------------

    def flush_thread_context(
        self,
        agent_id: str = "",
        thread_id: str = "",
        job_id: str = "",
        reason: str = "manual",
        transcript_summary: str = "",
        active_task: str = "",
        decisions: list[str] | None = None,
        open_questions: list[str] | None = None,
        artifacts: list[str] | None = None,
        risks: list[str] | None = None,
        next_actions: list[str] | None = None,
        max_chars: int = 2000,
        scope_type: str = "project",
        privacy: str = "project_only",
        project_id: str = "default",
        workspace_id: str = "",
        external_refs: dict[str, Any] | None = None,
    ) -> FlushThreadContextReceipt:
        agent_id = agent_id or require_store_owner(self.db_path, self.owner_agent_id)
        decisions = decisions or []
        open_questions = open_questions or []
        artifacts = artifacts or []
        risks = risks or []
        next_actions = next_actions or []
        body = _handoff_body(active_task, transcript_summary, decisions, open_questions, artifacts, risks, next_actions, max_chars)
        boundary = boundary_from_refs({"scope_type": scope_type, "privacy": privacy, "project_id": project_id, "workspace_id": workspace_id, "agent_id": agent_id})
        handoff = ContextHandoff(agent_id, thread_id, job_id, reason, active_task, decisions, open_questions, artifacts, risks, next_actions, transcript_summary, body, boundary)
        source_refs = _flush_source_refs(
            external_refs, boundary, agent_id, thread_id, job_id, reason,
        )
        source = SourceRef("thread_context_flush", "handoff", agent_id, source_refs)
        result = self.record_event_with_source(source, "thread_context_flush", body, reason)
        seed = _recall_seed(active_task, transcript_summary, next_actions)
        return FlushThreadContextReceipt(source_refs, [result], handoff, seed, [], True, "thread context flushed", "allowed_scoped", boundary)

    # -----------------------------
    # Self-use runtime receipts
    # -----------------------------

    def self_use_recall(self, query: str, limit: int = 5, mode: str = "summary", **boundary_refs: Any) -> RecallReceipt:
        from .self_use_interface import SelfUseMemoryInterface

        return SelfUseMemoryInterface(self).recall(query, limit, mode, **boundary_refs)

    def self_use_store(self, content: str, context: str = "", **refs: Any) -> StoreReceipt:
        from .self_use_interface import SelfUseMemoryInterface

        return SelfUseMemoryInterface(self).store(content, context, **refs)

    def self_use_summarize(self, scope: str, text: str, max_chars: int = 500) -> SummaryReceipt:
        from .self_use_interface import SelfUseMemoryInterface

        return SelfUseMemoryInterface(self).summarize(scope, text, max_chars)

    def self_use_decide(self, task_slice: str, candidates: list[str]) -> DecisionReceipt:
        from .self_use_interface import SelfUseMemoryInterface

        return SelfUseMemoryInterface(self).decide(task_slice, candidates)

    def self_use_record(self, content: str, context: str = "") -> WriteResult:
        return self.self_use_store(content, context).written[0]

    def self_use_query(self, query: str, limit: int = 5) -> list[MemorySnippet]:
        return self.self_use_recall(query, limit).returned


def _flush_source_refs(
    external_refs: dict[str, Any] | None,
    boundary: MemoryBoundary,
    agent_id: str,
    thread_id: str,
    job_id: str,
    reason: str,
) -> dict[str, Any]:
    refs = {
        **(external_refs or {}),
        "agent_id": agent_id,
        "thread_id": thread_id,
        "job_id": job_id,
        "reason": reason,
    }
    return refs_with_boundary(refs, boundary)


def _handoff_body(active_task: str, transcript_summary: str, decisions: list[str], open_questions: list[str], artifacts: list[str], risks: list[str], next_actions: list[str], max_chars: int) -> str:
    parts = [
        f"Active task: {active_task}" if active_task else "Active task: unknown",
        f"Transcript summary: {transcript_summary}" if transcript_summary else "Transcript summary: none provided",
        _section("Decisions", decisions),
        _section("Open questions", open_questions),
        _section("Artifacts", artifacts),
        _section("Risks", risks),
        _section("Next actions", next_actions),
    ]
    body = "\n".join(part for part in parts if part)
    limit = max(0, max_chars)
    if len(body) <= limit:
        return body
    if limit <= 3:
        return body[:limit]
    return body[: limit - 3].rstrip() + "..."


def _section(title: str, values: list[str]) -> str:
    if not values:
        return f"{title}: none"
    lines = [f"{title}:"]
    lines.extend(f"- {value}" for value in values)
    return "\n".join(lines)


def _recall_seed(active_task: str, transcript_summary: str, next_actions: list[str]) -> str:
    text = " ".join([active_task, transcript_summary, *next_actions]).strip()
    return text[:500]
