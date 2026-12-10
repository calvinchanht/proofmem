"""Simple scope/privacy boundary policy for memory recall and writes."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from .schemas import MemoryBoundary, MemorySnippet, PolicyDecision

VALID_SCOPE_TYPES = {"project", "workspace", "agent", "team", "global"}
VALID_PRIVACY = {"project_only", "linked_projects", "shared_team", "public_reference"}


def default_boundary() -> MemoryBoundary:
    """Conservative default for legacy and unspecified records."""

    return MemoryBoundary(scope_type="project", privacy="project_only", project_id="default", workspace_id="", agent_id="local-agent")


def normalize_boundary(
    scope_type: str = "project",
    privacy: str = "project_only",
    project_id: str = "default",
    workspace_id: str = "",
    agent_id: str = "local-agent",
) -> MemoryBoundary:
    """Return a valid boundary, falling back to conservative defaults."""

    clean_scope = scope_type if scope_type in VALID_SCOPE_TYPES else "project"
    clean_privacy = privacy if privacy in VALID_PRIVACY else "project_only"
    return MemoryBoundary(clean_scope, clean_privacy, project_id or "default", workspace_id or "", agent_id or "local-agent")


def boundary_from_refs(refs: dict[str, Any] | None = None) -> MemoryBoundary:
    """Extract a boundary from source refs or use the default project boundary."""

    refs = refs or {}
    if not refs:
        return default_boundary()
    nested = refs.get("boundary") if isinstance(refs.get("boundary"), dict) else {}
    return normalize_boundary(
        scope_type=str(refs.get("scope_type") or nested.get("scope_type") or "project"),
        privacy=str(refs.get("privacy") or nested.get("privacy") or "project_only"),
        project_id=str(refs.get("project_id") or nested.get("project_id") or "default"),
        workspace_id=str(refs.get("workspace_id") or nested.get("workspace_id") or ""),
        agent_id=str(refs.get("agent_id") or nested.get("agent_id") or "local-agent"),
    )


def refs_with_boundary(refs: dict[str, Any] | None, boundary: MemoryBoundary) -> dict[str, Any]:
    """Attach a normalized boundary to source refs for provenance."""

    result = dict(refs or {})
    result["boundary"] = asdict(boundary)
    result.setdefault("scope_type", boundary.scope_type)
    result.setdefault("privacy", boundary.privacy)
    result.setdefault("project_id", boundary.project_id)
    return result


def complete_boundary_refs(refs: dict[str, Any]) -> bool:
    nested = refs.get("boundary") if isinstance(refs.get("boundary"), dict) else refs
    required = {"scope_type", "privacy", "project_id", "workspace_id", "agent_id"}
    return isinstance(nested, dict) and required.issubset(nested)


def boundary_from_snippet(snippet: MemorySnippet) -> MemoryBoundary:
    provenance = snippet.provenance or {}
    stored = provenance.get("boundary")
    origin = str(provenance.get("boundary_origin") or "")
    if isinstance(stored, dict) and origin in {"explicit", "source_derived", "reviewed_migration"}:
        return boundary_from_refs(stored)
    source = provenance.get("source", {})
    refs = source.get("external_refs", {}) if isinstance(source, dict) else {}
    if origin == "legacy":
        return boundary_from_refs(refs) if isinstance(refs, dict) and complete_boundary_refs(refs) else default_boundary()
    return boundary_from_refs(refs if isinstance(refs, dict) else {})


def assess_recall(record: MemoryBoundary, requested: MemoryBoundary | None = None, allow_cross_scope: bool = False) -> PolicyDecision:
    """Decide whether a record boundary may be used for the requested recall scope."""

    requested = requested or default_boundary()
    if allow_cross_scope:
        return PolicyDecision("recall", True, "allowed_cross_scope", "cross-scope recall explicitly allowed", record)
    if record.privacy == "public_reference":
        return PolicyDecision("recall", True, "allowed_public_reference", "public reference memory is recallable", record)
    if record.privacy == "project_only" and record.project_id != requested.project_id:
        return PolicyDecision("recall", False, "denied_cross_project", f"record project {record.project_id} differs from requested project {requested.project_id}", record)
    if record.scope_type == "agent" and requested.agent_id and record.agent_id and record.agent_id != requested.agent_id:
        return PolicyDecision("recall", False, "denied_cross_agent", f"record agent {record.agent_id} differs from requested agent {requested.agent_id}", record)
    if record.scope_type == "team" and requested.scope_type not in {"team", "global"}:
        return PolicyDecision("recall", False, "denied_team_boundary", "team memory requires a team/global request", record)
    if record.scope_type == "global" and requested.scope_type != "global":
        return PolicyDecision("recall", False, "denied_global_boundary", "global memory requires explicit global request", record)
    return PolicyDecision("recall", True, "allowed_scoped", "scope/privacy boundary allowed recall", record)


def filter_recall(snippets: list[MemorySnippet], requested: MemoryBoundary | None = None, allow_cross_scope: bool = False) -> tuple[list[MemorySnippet], int, str]:
    """Filter snippets by boundary and return kept snippets, omitted count, and policy summary."""

    kept: list[MemorySnippet] = []
    omitted = 0
    results: list[str] = []
    for snippet in snippets:
        decision = assess_recall(boundary_from_snippet(snippet), requested, allow_cross_scope)
        results.append(decision.policy_result)
        if decision.allowed:
            kept.append(snippet)
        else:
            omitted += 1
    if omitted:
        return kept, omitted, f"filtered:{omitted}; results={','.join(sorted(set(results)))}"
    return kept, 0, f"allowed; results={','.join(sorted(set(results))) or 'none'}"
