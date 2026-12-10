"""Local SQLite adapter behind stable memory operations."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from .adapter_ids import encode_json, new_id, now_iso
from .db import init_db
from .ownership import bind_store_owner, normalize_owner_agent_id, owned_session, require_store_owner_from_conn
from .schemas import MemoryBoundary, MemorySnippet, ProjectionRecord, QueryExpansionEvidence, SourceRef, WriteResult
from .links import validate_link_endpoints
from .projection_provenance import boundary_json, boundary_values, coerce_boundary, insert_source, normalized_boundary, projection_write_context
from .storage import active_rows, audit_write, clean_match_query, continuation_current_state_intent, exact_record_id_search, exact_version_search, expanded_query, fallback_search, fetch_latest_audit, fetch_projection_boundary, fetch_source, fetch_source_id, filter_record_keys_by_query_coverage, hash_prefix_search, hash_prefix_terms, is_active_record, lifecycle_checkpoint_detail_intent, lifecycle_checkpoint_search, lifecycle_outcome_search, link_records, query_expansion, ranked_rows, temporal_window_candidates, upsert_fts, version_terms


MEMORY_FTS_SEARCH_SQL = (
    "SELECT record_type, record_id, title, body, rank FROM memory_fts "
    "WHERE memory_fts MATCH ? ORDER BY rank LIMIT ?"
)


def checkpoint_candidates(
    conn: sqlite3.Connection, query: str, candidate_query: str, limit: int,
) -> tuple[list[sqlite3.Row], set[tuple[str, str]]]:
    if not lifecycle_checkpoint_detail_intent(query):
        return [], set()
    rows = lifecycle_checkpoint_search(conn, candidate_query, limit)
    keys = {(str(row["record_type"]), str(row["record_id"])) for row in rows}
    return rows, keys


@dataclass(frozen=True)
class SearchContextDiagnostics:
    """Internal aggregate inputs for privacy-safe recall diagnostics."""

    inactive_keys: tuple[tuple[str, str], ...] = ()


class LocalMemoryAdapter:
    """SQLite implementation of the memory capability contract."""

    def __init__(self, db_path: str | Path, owner_agent_id: str | None = None):
        self.db_path = Path(db_path)
        self.owner_agent_id = (
            normalize_owner_agent_id(owner_agent_id)
            if owner_agent_id is not None else None
        )

    def init(self) -> None:
        init_db(self.db_path)
        if self.owner_agent_id is not None:
            bind_store_owner(self.db_path, self.owner_agent_id)

    def record_source(self, source: SourceRef, reason: str = "") -> WriteResult:
        source_id = new_id("src")
        sql = "INSERT INTO sources(id, kind, channel, actor, external_refs_json, created_at) VALUES (?, ?, ?, ?, ?, ?)"
        values = (source_id, source.kind, source.channel, source.actor, encode_json(source.external_refs), now_iso())
        with owned_session(self.db_path, self.owner_agent_id) as conn:
            conn.execute(sql, values)
            audit_write(conn, "source", source_id, "record_source", source.actor, reason)
        return WriteResult("source", source_id, "created")

    def record_observation(self, content: str, source_id: str | None = None, reason: str = "") -> WriteResult:
        obs_id = new_id("obs")
        sql = "INSERT INTO observations(id, source_id, content, normalized_json, created_at) VALUES (?, ?, ?, '{}', ?)"
        with owned_session(self.db_path, self.owner_agent_id) as conn:
            owner = require_store_owner_from_conn(conn)
            conn.execute(sql, (obs_id, source_id, content, now_iso()))
            upsert_fts(conn, "observation", obs_id, "Observation", content)
            audit_write(conn, "observation", obs_id, "record_observation", owner, reason)
        return WriteResult("observation", obs_id, "created")

    def record_event(self, event_type: str, summary: str, source_id: str | None = None, reason: str = "") -> WriteResult:
        event_id = new_id("evt")
        sql = "INSERT INTO events(id, source_id, event_type, summary, details_json, created_at) VALUES (?, ?, ?, ?, '{}', ?)"
        with owned_session(self.db_path, self.owner_agent_id) as conn:
            owner = require_store_owner_from_conn(conn)
            conn.execute(sql, (event_id, source_id, event_type, summary, now_iso()))
            upsert_fts(conn, "event", event_id, event_type, summary)
            audit_write(conn, "event", event_id, "record_event", owner, reason)
        return WriteResult("event", event_id, "created")

    def record_event_with_source(self, source: SourceRef, event_type: str, summary: str, reason: str = "") -> WriteResult:
        source_id = self.record_source(source, reason).record_id
        return self.record_event(event_type, summary, source_id, reason)

    def record_observation_with_source(self, source: SourceRef, content: str, reason: str = "") -> WriteResult:
        source_id = self.record_source(source, reason).record_id
        return self.record_observation(content, source_id, reason)

    def upsert_project(self, name: str, summary: str = "", status: str = "active", reason: str = "") -> WriteResult:
        project_id = new_id("prj")
        stamp = now_iso()
        with owned_session(self.db_path, self.owner_agent_id) as conn:
            conn.execute(project_upsert_sql(), (project_id, name, status, summary, stamp, stamp))
            row = conn.execute("SELECT id FROM projects WHERE name = ?", (name,)).fetchone()
            upsert_fts(conn, "project", row["id"], name, summary)
            audit_write(conn, "project", row["id"], "upsert_project", reason=reason)
        return WriteResult("project", self._project_id(name), "upserted")

    def upsert_task(
        self,
        title: str,
        summary: str = "",
        status: str = "open",
        boundary: MemoryBoundary | None = None,
        source: SourceRef | None = None,
        reason: str = "",
    ) -> WriteResult:
        task_id = new_id("tsk")
        stamp = now_iso()
        context = projection_write_context(boundary, source)
        sql = """
        INSERT INTO tasks(
            id, title, status, summary, source_id, created_at, updated_at,
            boundary_scope_type, boundary_privacy, boundary_project_id,
            boundary_workspace_id, boundary_agent_id, boundary_origin
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        with owned_session(self.db_path, self.owner_agent_id) as conn:
            source_id = insert_source(conn, context.source)
            values = (
                task_id, title, status, summary, source_id, stamp, stamp,
                *boundary_values(context),
            )
            conn.execute(sql, values)
            upsert_fts(conn, "task", task_id, title, summary)
            audit_write(
                conn, "task", task_id, "upsert_task", context.source.actor,
                reason, source_id, boundary_json(context.boundary),
            )
        return WriteResult("task", task_id, "created")

    def upsert_preference(
        self,
        actor: str,
        key: str,
        value: str,
        boundary: MemoryBoundary | None = None,
        source: SourceRef | None = None,
        reason: str = "",
    ) -> WriteResult:
        pref_id = new_id("pref")
        stamp = now_iso()
        context = projection_write_context(boundary, source)
        with owned_session(self.db_path, self.owner_agent_id) as conn:
            source_id = insert_source(conn, context.source)
            params = (
                pref_id, actor, key, value, source_id, stamp, stamp,
                *boundary_values(context),
            )
            conn.execute(preference_upsert_sql(), params)
            row = conn.execute(
                preference_identity_sql(),
                (actor, key, *boundary_values(context)[:5]),
            ).fetchone()
            record_id = str(row["id"])
            upsert_fts(conn, "preference", record_id, key, value)
            audit_write(
                conn, "preference", record_id, "upsert_preference", actor,
                reason, source_id, boundary_json(context.boundary),
            )
        return WriteResult("preference", record_id, "upserted")

    def link_memory(self, source_type: str, source_id: str, link_type: str, target_type: str, target_id: str, reason: str) -> WriteResult:
        with owned_session(self.db_path, self.owner_agent_id) as conn:
            owner = require_store_owner_from_conn(conn)
            validate_link_endpoints(conn, source_type, source_id, target_type, target_id)
            link_id = link_records(conn, source_type, source_id, link_type, target_type, target_id, reason, owner)
            audit_write(conn, "memory_link", link_id, "link_memory", owner, reason)
        return WriteResult("memory_link", link_id, "created")

    def conflict_memory(self, left_type: str, left_id: str, right_type: str, right_id: str, reason: str) -> WriteResult:
        return self.link_memory(left_type, left_id, "conflicts_with", right_type, right_id, reason)

    def supersede_memory(self, old_type: str, old_id: str, new_type: str, new_id: str, reason: str) -> WriteResult:
        return self.link_memory(new_type, new_id, "supersedes", old_type, old_id, reason)

    def search_context(self, query: str, limit: int = 5) -> list[MemorySnippet]:
        snippets, _ = self.search_context_with_expansion(query, limit)
        return snippets

    def search_context_with_expansion(
        self,
        query: str,
        limit: int = 5,
    ) -> tuple[list[MemorySnippet], QueryExpansionEvidence]:
        snippets, evidence, _ = self.search_context_with_expansion_diagnostics(
            query, limit,
        )
        return snippets, evidence

    def search_context_with_expansion_diagnostics(
        self, query: str, limit: int = 5,
    ) -> tuple[list[MemorySnippet], QueryExpansionEvidence, SearchContextDiagnostics]:
        candidate_limit = max(limit * 4, limit + 20)
        evidence = query_expansion(query)
        candidate_query = expanded_query(query, evidence)
        match_query = clean_match_query(candidate_query)
        with owned_session(self.db_path, self.owner_agent_id) as conn:
            try:
                rows = conn.execute(
                    MEMORY_FTS_SEARCH_SQL, (match_query, candidate_limit),
                ).fetchall() if match_query else []
            except sqlite3.OperationalError:
                rows = fallback_search(conn, candidate_query, candidate_limit)
            if not rows:
                rows = fallback_search(conn, candidate_query, candidate_limit)
            rows = temporal_window_candidates(conn, query, candidate_limit, list(exact_record_id_search(conn, query, candidate_limit)) + list(rows))
            current_state_outcome_keys: set[tuple[str, str]] = set()
            if continuation_current_state_intent(query):
                outcome_rows = lifecycle_outcome_search(conn, candidate_query, candidate_limit)
                current_state_outcome_keys = {
                    (str(row["record_type"]), str(row["record_id"])) for row in outcome_rows
                }
                rows = list(outcome_rows) + list(rows)
            checkpoint_rows, checkpoint_keys = checkpoint_candidates(conn, query, candidate_query, candidate_limit)
            rows = list(checkpoint_rows) + list(rows)
            if version_terms(query):
                rows = list(rows) + exact_version_search(conn, query, candidate_limit) + fallback_search(conn, candidate_query, candidate_limit)
            if hash_prefix_terms(query):
                rows = list(rows) + hash_prefix_search(conn, candidate_query, candidate_limit)
            ranked = ranked_rows(conn, list(rows), query, current_state_outcome_keys, checkpoint_keys)
            active = active_rows(conn, ranked)
            active_keys = {(str(row["record_type"]), str(row["record_id"])) for row in active}
            inactive_keys = tuple(
                (str(row["record_type"]), str(row["record_id"]))
                for row in ranked
                if (str(row["record_type"]), str(row["record_id"])) not in active_keys
            )
            snippets = [self._snippet(conn, row) for row in active[:limit]]
            return snippets, evidence, SearchContextDiagnostics(inactive_keys)

    def filter_context_by_query_coverage(
        self, snippets: list[MemorySnippet], query: str, evidence: QueryExpansionEvidence,
    ) -> list[MemorySnippet]:
        if not snippets:
            return snippets
        keys = [(item.record_type, item.record_id) for item in snippets]
        with owned_session(self.db_path, self.owner_agent_id) as conn:
            kept_keys = set(filter_record_keys_by_query_coverage(conn, keys, query, evidence))
        return [item for item in snippets if (item.record_type, item.record_id) in kept_keys]

    def get_relevant_context(self, text: str, limit: int = 5) -> list[MemorySnippet]:
        return self.search_context(text, limit)

    def get_context_snippet(self, record_type: str, record_id: str) -> MemorySnippet | None:
        sql = """
        SELECT record_type, record_id, title, body, 0.0 AS rank FROM memory_fts
        WHERE record_type = ? AND record_id = ?
        """
        with owned_session(self.db_path, self.owner_agent_id) as conn:
            row = conn.execute(sql, (record_type, record_id)).fetchone()
            if row is None or not is_active_record(conn, record_type, record_id):
                return None
            return self._snippet(conn, row)

    def list_projects(self) -> list[ProjectionRecord]:
        return self._list_projection("project", "SELECT id, name AS title, status, summary FROM projects ORDER BY updated_at DESC")

    def get_project(self, name_or_id: str) -> ProjectionRecord | None:
        sql = "SELECT id, name AS title, status, summary FROM projects WHERE id = ? OR name = ?"
        return self._one_projection("project", sql, (name_or_id, name_or_id))

    def list_tasks(
        self,
        boundary: MemoryBoundary | dict[str, object] | None = None,
    ) -> list[ProjectionRecord]:
        sql = "SELECT id, title, status, summary, source_id, " + boundary_columns() + " FROM tasks"
        sql, params = append_boundary_filter(sql, boundary)
        return self._list_projection("task", sql + " ORDER BY updated_at DESC", params)

    def get_task(
        self,
        task_id: str,
        boundary: MemoryBoundary | dict[str, object] | None = None,
    ) -> ProjectionRecord | None:
        sql = "SELECT id, title, status, summary, source_id, " + boundary_columns() + " FROM tasks WHERE id = ?"
        sql, boundary_params = append_boundary_filter(sql, boundary, has_where=True)
        return self._one_projection("task", sql, (task_id, *boundary_params))

    def list_preferences(
        self,
        actor: str | None = None,
        boundary: MemoryBoundary | dict[str, object] | None = None,
    ) -> list[ProjectionRecord]:
        sql, params = preference_list_query(actor, boundary)
        return self._list_projection("preference", sql, params)

    def get_preference(
        self,
        actor: str,
        key: str,
        boundary: MemoryBoundary | dict[str, object] | None = None,
    ) -> ProjectionRecord | None:
        resolved = normalized_boundary(coerce_boundary(boundary))
        sql = """
        SELECT id, key AS title, belief_status AS status, value AS summary,
               actor, source_id, {columns}
        FROM preferences
        WHERE actor = ? AND key = ? AND {predicate}
        """.format(columns=boundary_columns(), predicate=boundary_predicate())
        return self._one_projection(
            "preference", sql,
            (actor, key, *boundary_identity_values(resolved)),
        )

    def get_preference_by_id(self, preference_id: str) -> ProjectionRecord | None:
        sql = """
        SELECT id, key AS title, belief_status AS status, value AS summary,
               actor, source_id, {columns}
        FROM preferences WHERE id = ?
        """.format(columns=boundary_columns())
        return self._one_projection("preference", sql, (preference_id,))

    def record_provenance(self, record_type: str, record_id: str) -> dict[str, object]:
        with owned_session(self.db_path, self.owner_agent_id) as conn:
            return self._provenance(conn, record_type, record_id)

    def correct(self, record_type: str, record_id: str, reason: str) -> WriteResult:
        result = self.record_event("correction", f"Correction requested for {record_type}:{record_id}. Reason: {reason}", reason=reason)
        self.link_memory(result.record_type, result.record_id, "corrects", record_type, record_id, reason)
        return result

    def forget(self, record_type: str, record_id: str, reason: str) -> WriteResult:
        result = self.record_event("forget", f"Forget/deactivate requested for {record_type}:{record_id}. Reason: {reason}", reason=reason)
        self.link_memory(result.record_type, result.record_id, "forgets", record_type, record_id, reason)
        return result

    def _list_projection(self, record_type: str, sql: str, params: tuple[object, ...] = ()) -> list[ProjectionRecord]:
        with owned_session(self.db_path, self.owner_agent_id) as conn:
            rows = conn.execute(sql, params).fetchall()
        return [projection(record_type, row) for row in rows]

    def _one_projection(self, record_type: str, sql: str, params: tuple[object, ...]) -> ProjectionRecord | None:
        with owned_session(self.db_path, self.owner_agent_id) as conn:
            row = conn.execute(sql, params).fetchone()
        return projection(record_type, row) if row else None

    def _project_id(self, name: str) -> str:
        with owned_session(self.db_path, self.owner_agent_id) as conn:
            return conn.execute("SELECT id FROM projects WHERE name = ?", (name,)).fetchone()["id"]

    def _preference_id(self, actor: str, key: str) -> str:
        with owned_session(self.db_path, self.owner_agent_id) as conn:
            return conn.execute("SELECT id FROM preferences WHERE actor = ? AND key = ?", (actor, key)).fetchone()["id"]

    def _snippet(self, conn: sqlite3.Connection, row: sqlite3.Row) -> MemorySnippet:
        provenance = self._provenance(conn, row["record_type"], row["record_id"])
        return MemorySnippet(row["record_type"], row["record_id"], row["title"], row["body"], float(row["rank"] or 0.0), provenance)

    def _provenance(self, conn: sqlite3.Connection, record_type: str, record_id: str) -> dict[str, object]:
        source_id = fetch_source_id(conn, record_type, record_id)
        provenance: dict[str, object] = {
            "source": fetch_source(conn, source_id),
            "latest_audit": fetch_latest_audit(conn, record_type, record_id),
        }
        provenance.update(fetch_projection_boundary(conn, record_type, record_id))
        return provenance


def project_upsert_sql() -> str:
    return """
    INSERT INTO projects(id, name, status, summary, created_at, updated_at)
    VALUES (?, ?, ?, ?, ?, ?)
    ON CONFLICT(name) DO UPDATE SET status = excluded.status, summary = excluded.summary, updated_at = excluded.updated_at
    """


def preference_upsert_sql() -> str:
    return """
    INSERT INTO preferences(
        id, actor, key, value, source_id, created_at, updated_at,
        boundary_scope_type, boundary_privacy, boundary_project_id,
        boundary_workspace_id, boundary_agent_id, boundary_origin
    )
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT(
        actor, key, boundary_scope_type, boundary_privacy,
        boundary_project_id, boundary_workspace_id, boundary_agent_id
    ) DO UPDATE SET
        value = excluded.value,
        source_id = excluded.source_id,
        boundary_origin = excluded.boundary_origin,
        updated_at = excluded.updated_at
    """


def preference_identity_sql() -> str:
    return """
    SELECT id FROM preferences
    WHERE actor = ? AND key = ?
      AND boundary_scope_type = ? AND boundary_privacy = ?
      AND boundary_project_id = ? AND boundary_workspace_id = ?
      AND boundary_agent_id = ?
    """


def boundary_columns() -> str:
    return """
    boundary_scope_type, boundary_privacy, boundary_project_id,
    boundary_workspace_id, boundary_agent_id, boundary_origin
    """.strip()


def boundary_predicate() -> str:
    return """
    boundary_scope_type = ? AND boundary_privacy = ?
    AND boundary_project_id = ? AND boundary_workspace_id = ?
    AND boundary_agent_id = ?
    """.strip()


def boundary_identity_values(boundary: MemoryBoundary) -> tuple[str, str, str, str, str]:
    return (
        boundary.scope_type, boundary.privacy, boundary.project_id,
        boundary.workspace_id, boundary.agent_id,
    )


def append_boundary_filter(
    sql: str,
    boundary: MemoryBoundary | dict[str, object] | None,
    has_where: bool = False,
) -> tuple[str, tuple[object, ...]]:
    if boundary is None:
        return sql, ()
    resolved = normalized_boundary(coerce_boundary(boundary))
    joiner = " AND " if has_where else " WHERE "
    return sql + joiner + boundary_predicate(), boundary_identity_values(resolved)


def preference_list_query(
    actor: str | None,
    boundary: MemoryBoundary | dict[str, object] | None = None,
) -> tuple[str, tuple[object, ...]]:
    base = "SELECT id, key AS title, belief_status AS status, value AS summary, actor, source_id, " + boundary_columns() + " FROM preferences"
    clauses: list[str] = []
    params: list[object] = []
    if actor:
        clauses.append("actor = ?")
        params.append(actor)
    if boundary is not None:
        clauses.append(boundary_predicate())
        params.extend(boundary_identity_values(normalized_boundary(coerce_boundary(boundary))))
    if clauses:
        base += " WHERE " + " AND ".join(clauses)
    return base + " ORDER BY updated_at DESC", tuple(params)


def projection(record_type: str, row: sqlite3.Row) -> ProjectionRecord:
    metadata = {key: row[key] for key in row.keys() if key not in {"id", "title", "status", "summary"}}
    return ProjectionRecord(record_type, row["id"], row["title"], row["status"], row["summary"], metadata)
