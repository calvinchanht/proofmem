"""Boundary and source helpers for durable task/preference projections."""

from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass
from typing import Any

from .adapter_ids import encode_json, new_id, now_iso
from .boundary import boundary_from_refs, default_boundary, normalize_boundary, refs_with_boundary
from .schemas import MemoryBoundary, SourceRef


@dataclass(frozen=True)
class ProjectionWriteContext:
    boundary: MemoryBoundary
    boundary_origin: str
    source: SourceRef


def projection_write_context(
    boundary: MemoryBoundary | dict[str, Any] | None,
    source: SourceRef | dict[str, Any] | None,
) -> ProjectionWriteContext:
    """Resolve one projection write without inferring scope from projection text."""

    boundary = coerce_boundary(boundary)
    source = coerce_source(source)
    if boundary is not None:
        resolved = normalized_boundary(boundary)
        origin = "explicit"
    elif source is not None:
        resolved = boundary_from_refs(source.external_refs)
        origin = "source_derived"
    else:
        resolved = default_boundary()
        origin = "legacy"
    normalized_source = source_with_boundary(source, resolved)
    return ProjectionWriteContext(resolved, origin, normalized_source)



def coerce_boundary(value: MemoryBoundary | dict[str, Any] | None) -> MemoryBoundary | None:
    if value is None or isinstance(value, MemoryBoundary):
        return value
    if not isinstance(value, dict):
        raise ValueError("boundary must be an object")
    nested = value.get("boundary") if isinstance(value.get("boundary"), dict) else value
    return normalize_boundary(
        str(nested.get("scope_type") or "project"),
        str(nested.get("privacy") or "project_only"),
        str(nested.get("project_id") or "default"),
        str(nested.get("workspace_id") or ""),
        str(nested.get("agent_id") or "local-agent"),
    )


def coerce_source(value: SourceRef | dict[str, Any] | None) -> SourceRef | None:
    if value is None or isinstance(value, SourceRef):
        return value
    if not isinstance(value, dict):
        raise ValueError("source must be an object")
    refs = value.get("external_refs", {})
    if not isinstance(refs, dict):
        raise ValueError("source.external_refs must be an object")
    return SourceRef(
        str(value.get("kind") or "manual"),
        str(value.get("channel") or "local"),
        str(value.get("actor") or "local-agent"),
        refs,
    )


def boundary_from_metadata(metadata: dict[str, Any]) -> MemoryBoundary:
    return normalize_boundary(
        str(metadata.get("boundary_scope_type") or "project"),
        str(metadata.get("boundary_privacy") or "project_only"),
        str(metadata.get("boundary_project_id") or "default"),
        str(metadata.get("boundary_workspace_id") or ""),
        str(metadata.get("boundary_agent_id") or default_boundary().agent_id),
    )


def source_from_provenance(
    provenance: dict[str, Any],
    boundary: MemoryBoundary,
) -> SourceRef:
    source = provenance.get("source") if isinstance(provenance, dict) else None
    return source_with_boundary(coerce_source(source if isinstance(source, dict) else None), boundary)


def same_boundary(left: MemoryBoundary, right: MemoryBoundary) -> bool:
    return asdict(left) == asdict(right)

def normalized_boundary(boundary: MemoryBoundary | None) -> MemoryBoundary:
    if boundary is None:
        return default_boundary()
    return normalize_boundary(
        boundary.scope_type,
        boundary.privacy,
        boundary.project_id,
        boundary.workspace_id,
        boundary.agent_id,
    )


def source_with_boundary(source: SourceRef | None, boundary: MemoryBoundary) -> SourceRef:
    current = source or SourceRef(kind="api", channel="projection_write", actor="local-agent")
    refs = refs_with_boundary(current.external_refs, boundary)
    refs.update(
        scope_type=boundary.scope_type,
        privacy=boundary.privacy,
        project_id=boundary.project_id,
        workspace_id=boundary.workspace_id,
        agent_id=boundary.agent_id,
    )
    return SourceRef(current.kind, current.channel, current.actor, refs)


def insert_source(conn: sqlite3.Connection, source: SourceRef) -> str:
    source_id = new_id("src")
    sql = """
    INSERT INTO sources(id, kind, channel, actor, external_refs_json, created_at)
    VALUES (?, ?, ?, ?, ?, ?)
    """
    conn.execute(
        sql,
        (
            source_id,
            source.kind,
            source.channel,
            source.actor,
            encode_json(source.external_refs),
            now_iso(),
        ),
    )
    return source_id


def boundary_values(context: ProjectionWriteContext) -> tuple[str, str, str, str, str, str]:
    boundary = context.boundary
    return (
        boundary.scope_type,
        boundary.privacy,
        boundary.project_id,
        boundary.workspace_id,
        boundary.agent_id,
        context.boundary_origin,
    )


def boundary_json(boundary: MemoryBoundary) -> str:
    return encode_json(asdict(boundary))
