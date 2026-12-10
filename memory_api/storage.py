"""Low-level storage helpers for the local SQLite adapter."""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Any

from .adapter_ids import new_id, now_iso
from .ownership import require_store_owner_from_conn
from .schemas import QueryExpansionEvidence
from .write_policy import classify_action


def audit_write(
    conn: sqlite3.Connection,
    record_type: str,
    record_id: str,
    action: str,
    actor: str = "",
    reason: str = "",
    source_id: str | None = None,
    boundary_json: str = "{}",
) -> None:
    actor = actor.strip() or require_store_owner_from_conn(conn)
    decision = classify_action(action)
    sql = """
    INSERT INTO write_audits(
        id, record_type, record_id, action, actor, reason, policy_result,
        created_at, source_id, boundary_json
    )
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """
    conn.execute(
        sql,
        (
            new_id("aud"), record_type, record_id, action, actor,
            audit_reason(decision.reason, reason), decision.policy_result,
            now_iso(), source_id, boundary_json,
        ),
    )


def audit_reason(policy_reason: str, user_reason: str) -> str:
    return f"{policy_reason}; {user_reason}" if user_reason else policy_reason


def link_records(conn: sqlite3.Connection, source_type: str, source_id: str, link_type: str, target_type: str, target_id: str, reason: str, actor: str = "") -> str:
    actor = actor.strip() or require_store_owner_from_conn(conn)
    link_id = new_id("lnk")
    sql = """
    INSERT INTO memory_links(id, source_record_type, source_record_id, link_type, target_record_type, target_record_id, reason, actor, created_at)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """
    conn.execute(sql, (link_id, source_type, source_id, link_type, target_type, target_id, reason, actor, now_iso()))
    return link_id


def upsert_fts(conn: sqlite3.Connection, record_type: str, record_id: str, title: str, body: str) -> None:
    conn.execute("DELETE FROM memory_fts WHERE record_type = ? AND record_id = ?", (record_type, record_id))
    conn.execute("INSERT INTO memory_fts(record_type, record_id, title, body) VALUES (?, ?, ?, ?)", (record_type, record_id, title, body))


INACTIVE_REVIEW_STATUSES = {"forgotten", "rejected", "superseded", "retracted"}


def active_rows(conn: sqlite3.Connection, rows: list[sqlite3.Row]) -> list[sqlite3.Row]:
    return [row for row in rows if is_active_record(conn, row["record_type"], row["record_id"])]


def is_active_record(conn: sqlite3.Connection, record_type: str, record_id: str) -> bool:
    table, column = source_table(record_type)
    if not table:
        return True
    row = conn.execute(f"SELECT review_status FROM {table} WHERE {column} = ?", (record_id,)).fetchone()
    if not row:
        return False
    status = str(row["review_status"] or "").lower()
    if status in INACTIVE_REVIEW_STATUSES:
        return False
    return not hidden_procedure_candidate(conn, record_type, record_id, status)


def hidden_procedure_candidate(conn: sqlite3.Connection, record_type: str, record_id: str, status: str) -> bool:
    if record_type != "observation":
        return False
    sql = """
    SELECT sources.channel FROM observations
    LEFT JOIN sources ON observations.source_id = sources.id
    WHERE observations.id = ?
    """
    row = conn.execute(sql, (record_id,)).fetchone()
    return bool(row and row["channel"] == "procedure_candidate")


SEMANTIC_EXPANSION_MAX_ADDED_TERMS = 4
SEMANTIC_EXPANSION_RULES = (
    ("customer_trigger_imported_v1", frozenset({"customer", "trigger"}), ("failure", "imported", "workspaces", "records")),
    ("storage_constraint_sqlite_v1", frozenset({"storage", "constraint"}), ("sqlite", "canonical", "indexes", "derived")),
    ("verified_state_pending_v1", frozenset({"verified", "state"}), ("validation", "pending")),
    ("decision_recall_decide_v1", frozenset({"we", "decide"}), ("decision", "decisions")),
    ("decision_recall_decided_v1", frozenset({"we", "decided"}), ("decision", "decisions")),
)


def query_expansion(query: str) -> QueryExpansionEvidence:
    original = [term.lower() for term in search_terms(query)]
    original_lower = set(original)
    match_terms = {
        clean_term(part).lower() for part in query.split() if clean_term(part)
    }
    added: list[str] = []
    applied: list[str] = []
    for rule_id, required, additions in SEMANTIC_EXPANSION_RULES:
        if not required.issubset(match_terms):
            continue
        applied.append(rule_id)
        for term in additions:
            if term.lower() in original_lower or term.lower() in {item.lower() for item in added}:
                continue
            if len(added) >= SEMANTIC_EXPANSION_MAX_ADDED_TERMS:
                break
            added.append(term)
        break
    expanded = unique_terms([*original, *added])
    return QueryExpansionEvidence(
        original_terms=original,
        expanded_terms=expanded,
        added_terms=added,
        applied_rules=applied,
        max_added_terms=SEMANTIC_EXPANSION_MAX_ADDED_TERMS,
    )


def expanded_query(query: str, evidence: QueryExpansionEvidence | None = None) -> str:
    resolved = evidence or query_expansion(query)
    suffix = " ".join(resolved.added_terms)
    return f"{query} {suffix}".strip()


SECONDARY_WEAK_TERMS = frozenset({"current", "evidence", "rollout"})
EXACT_RECORD_ID_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_])(?:obs|evt|prj|tsk|pref)_[0-9a-fA-F]{16}(?![A-Za-z0-9_])",
    flags=re.IGNORECASE,
)


SEARCH_STOPWORDS = frozenset({
    "am", "an", "and", "are", "as", "at", "be", "been", "being", "by",
    "can", "could", "did", "do", "does", "for", "from", "had", "has",
    "have", "he", "her", "hers", "him", "his", "how", "in", "is", "it",
    "its", "may", "me", "might", "mine", "must", "my", "no", "not", "of", "on", "or",
    "our", "ours", "please", "shall", "she", "should", "the", "their",
    "theirs", "them", "they", "this", "to", "us", "was", "we", "were",
    "what", "when", "where", "which", "who", "why", "will", "with",
    "work", "would", "you", "your", "yours",
})


def clean_match_query(query: str) -> str:
    return " OR ".join(quote_match_term(term) for term in search_terms(query))


def quote_match_term(term: str) -> str:
    return f'"{term.replace(chr(34), chr(34) * 2)}"'


def search_terms(query: str) -> list[str]:
    terms = [term for term in (clean_term(part) for part in query.split()) if len(term) > 1]
    return unique_terms([term for term in terms if term.lower() not in SEARCH_STOPWORDS])


def fallback_terms(query: str) -> list[str]:
    return unique_terms(version_terms(query) + search_terms(query))


def continuation_current_state_intent(query: str) -> bool:
    """Recognize explicit continuation requests for authoritative current state."""
    tokens = coverage_tokens(query)
    continuity = tokens & {"continue", "resume", "resumed", "resuming"}
    current_state = tokens & {
        "current", "latest", "terminal", "checkpoint", "state", "status", "accepted", "closeout",
    }
    return bool(continuity) and len(current_state) >= 2


def hash_prefix_terms(query: str) -> list[str]:
    candidates = re.findall(
        r"(?<![A-Za-z0-9])[0-9a-fA-F]{7,64}(?![A-Za-z0-9])", query,
    )
    return unique_terms([
        term for term in candidates if re.search(r"[a-fA-F]", term)
    ])


def exact_record_id_terms(query: str) -> list[str]:
    """Return explicitly named OTA-Memory record IDs in caller order."""
    return unique_terms([
        match.group(0).lower() for match in EXACT_RECORD_ID_PATTERN.finditer(query)
    ])


def unique_terms(terms: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for term in terms:
        lowered = term.lower()
        if lowered not in seen:
            result.append(term)
            seen.add(lowered)
    return result


def clean_term(term: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "", term)


def substring_search(
    conn: sqlite3.Connection, terms: list[str], limit: int,
) -> list[sqlite3.Row]:
    if not terms:
        return []
    clauses = " OR ".join("title LIKE ? OR body LIKE ?" for _ in terms)
    score = " + ".join("(title LIKE ? OR body LIKE ?)" for _ in terms)
    params = [f"%{term}%" for term in terms for _ in range(2)]
    sql = f"SELECT record_type, record_id, title, body, -({score}) AS rank FROM memory_fts WHERE {clauses} ORDER BY rank, length(body) LIMIT ?"
    return conn.execute(sql, (*params, *params, limit)).fetchall()


def fallback_search(conn: sqlite3.Connection, query: str, limit: int) -> list[sqlite3.Row]:
    return substring_search(conn, fallback_terms(query), limit)


TEMPORAL_AUDIT_TERMS = frozenset({
    "memory", "memories", "recall", "recalled", "remember", "remembered", "remembering",
})
TEMPORAL_DECISION_TERMS = frozenset({"decide", "decided", "decision", "decisions"})
TEMPORAL_AUDIT_FRAMING_TERMS = TEMPORAL_AUDIT_TERMS | TEMPORAL_DECISION_TERMS | frozenset({
    "about", "audit", "automatic", "automatically", "automation", "canonical", "chat", "chats",
    "context", "contexts", "conversation", "conversations", "day", "different", "durable", "durably",
    "earlier", "explain", "live", "location", "locations", "long", "record", "records", "same-day",
    "saved", "session", "sessions", "show", "stored", "task", "tasks", "this", "thread", "threads",
    "today", "todays", "week", "works",
})
CREATED_AT_SQL = {
    "observation": "SELECT created_at FROM observations WHERE id = ?",
    "event": "SELECT created_at FROM events WHERE id = ?",
    "project": "SELECT created_at FROM projects WHERE id = ?",
    "task": "SELECT created_at FROM tasks WHERE id = ?",
    "preference": "SELECT created_at FROM preferences WHERE id = ?",
}
TEMPORAL_WINDOW_SQL = """
SELECT f.record_type, f.record_id, f.title, f.body, 0.0 AS rank, o.created_at AS record_created_at
FROM memory_fts AS f JOIN observations AS o ON f.record_type = 'observation' AND f.record_id = o.id
WHERE o.created_at >= ? AND o.created_at < ?
UNION ALL
SELECT f.record_type, f.record_id, f.title, f.body, 0.0, e.created_at
FROM memory_fts AS f JOIN events AS e ON f.record_type = 'event' AND f.record_id = e.id
WHERE e.created_at >= ? AND e.created_at < ?
UNION ALL
SELECT f.record_type, f.record_id, f.title, f.body, 0.0, p.created_at
FROM memory_fts AS f JOIN projects AS p ON f.record_type = 'project' AND f.record_id = p.id
WHERE p.created_at >= ? AND p.created_at < ?
UNION ALL
SELECT f.record_type, f.record_id, f.title, f.body, 0.0, t.created_at
FROM memory_fts AS f JOIN tasks AS t ON f.record_type = 'task' AND f.record_id = t.id
WHERE t.created_at >= ? AND t.created_at < ?
UNION ALL
SELECT f.record_type, f.record_id, f.title, f.body, 0.0, p.created_at
FROM memory_fts AS f JOIN preferences AS p ON f.record_type = 'preference' AND f.record_id = p.id
WHERE p.created_at >= ? AND p.created_at < ?
ORDER BY record_created_at DESC LIMIT ?
"""


def explicit_time_window(
    query: str, now: datetime | None = None,
) -> tuple[str, str] | None:
    """Resolve explicit UTC-backed recall windows without applying generic recency."""
    current = now or datetime.now(UTC)
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)
    current = current.astimezone(UTC)
    date_matches = unique_terms(re.findall(r"\b(\d{4}-\d{2}-\d{2})\b", query))
    if len(date_matches) > 1:
        return None
    if date_matches:
        try:
            start = datetime.strptime(date_matches[0], "%Y-%m-%d").replace(tzinfo=UTC)
        except ValueError:
            return None
        return time_window_strings(start, start + timedelta(days=1))
    lowered = query.lower()
    if re.search(r"\b(?:earlier\s+)?today\b", lowered):
        start = current.replace(hour=0, minute=0, second=0, microsecond=0)
        return time_window_strings(start, start + timedelta(days=1))
    if re.search(r"\b(?:earlier\s+)?this\s+week\b", lowered):
        day = current.replace(hour=0, minute=0, second=0, microsecond=0)
        start = day - timedelta(days=day.weekday())
        return time_window_strings(start, start + timedelta(days=7))
    return None


def time_window_strings(start: datetime, end: datetime) -> tuple[str, str]:
    return start.isoformat(timespec="seconds"), end.isoformat(timespec="seconds")


def temporal_memory_audit_intent(query: str) -> bool:
    if explicit_time_window(query) is None:
        return False
    tokens = coverage_tokens(query)
    if tokens & TEMPORAL_AUDIT_TERMS:
        return True
    decision_recall = bool(tokens & TEMPORAL_DECISION_TERMS) and bool(tokens & {"what", "which"})
    return decision_recall


def temporal_audit_topic_terms(query: str) -> set[str]:
    """Return topical terms beyond broad temporal-memory audit framing."""
    date_terms = set(re.findall(r"\b\d{4}-\d{2}-\d{2}\b", query.lower()))
    return {
        term.lower() for term in search_terms(query)
        if term.lower() not in TEMPORAL_AUDIT_FRAMING_TERMS and term.lower() not in date_terms
    }


def temporal_window_candidates(
    conn: sqlite3.Connection, query: str, limit: int, rows: list[sqlite3.Row],
) -> list[sqlite3.Row]:
    """Fallback-admit bounded in-window records only when semantic retrieval missed the window."""
    window = explicit_time_window(query)
    if not window or not temporal_memory_audit_intent(query):
        return rows
    params = (*window, *window, *window, *window, *window, limit)
    return [*rows, *conn.execute(TEMPORAL_WINDOW_SQL, params).fetchall()]


def exact_version_search(conn: sqlite3.Connection, query: str, limit: int) -> list[sqlite3.Row]:
    """Guarantee dotted version literals a bounded candidate lane before reranking."""
    return substring_search(conn, version_terms(query), limit)


def lifecycle_outcome_search(
    conn: sqlite3.Connection, query: str, limit: int,
) -> list[sqlite3.Row]:
    """Admit explicit lifecycle outcomes for continuation/current-state queries only."""
    if not continuation_current_state_intent(query):
        return []
    terms = fallback_terms(query)
    if not terms:
        return []
    clauses = " OR ".join("(f.title LIKE ? OR f.body LIKE ?)" for _ in terms)
    score = " + ".join("(f.title LIKE ? OR f.body LIKE ?)" for _ in terms)
    params = [f"%{term}%" for term in terms for _ in range(2)]
    sql = f"""
    SELECT f.record_type, f.record_id, f.title, f.body,
           0.0 AS rank, -({score}) AS match_score
    FROM memory_fts AS f
    JOIN events AS e ON f.record_type = 'event' AND f.record_id = e.id
    JOIN sources AS s ON s.id = e.source_id
    WHERE s.kind = 'lifecycle'
      AND s.channel = 'commit_turn'
      AND json_extract(s.external_refs_json, '$.candidate_kind') = 'outcome'
      AND ({clauses})
    ORDER BY e.created_at DESC, match_score, length(f.body)
    LIMIT ?
    """
    rows = conn.execute(sql, (*params, *params, limit)).fetchall()
    matched = [row for row in rows if float(row["match_score"] or 0.0) <= -3.0]
    return matched[:1]


def lifecycle_checkpoint_detail_intent(query: str) -> bool:
    """Recognize explicit accepted decision/packet checkpoint lookups, not generic resumes."""
    tokens = coverage_tokens(query)
    detail = tokens & {"checkpoint", "decision", "packet"}
    state = tokens & {"accepted", "terminal", "current", "latest"}
    return len(detail) >= 2 and bool(state)


def lifecycle_checkpoint_search(
    conn: sqlite3.Connection, query: str, limit: int,
) -> list[sqlite3.Row]:
    """Admit named lifecycle observation checkpoints for explicit decision/packet detail intent."""
    if not lifecycle_checkpoint_detail_intent(query):
        return []
    terms = fallback_terms(query)
    if not terms:
        return []
    clauses = " OR ".join("(f.title LIKE ? OR f.body LIKE ?)" for _ in terms)
    score = " + ".join("(f.title LIKE ? OR f.body LIKE ?)" for _ in terms)
    params = [f"%{term}%" for term in terms for _ in range(2)]
    sql = f"""
    SELECT f.record_type, f.record_id, f.title, f.body, -({score}) AS rank
    FROM memory_fts AS f
    JOIN observations AS o ON f.record_type = 'observation' AND f.record_id = o.id
    JOIN sources AS s ON s.id = o.source_id
    WHERE s.kind = 'lifecycle'
      AND s.channel = 'commit_turn'
      AND json_extract(s.external_refs_json, '$.candidate_kind') = 'observation'
      AND LOWER(COALESCE(json_extract(s.external_refs_json, '$.candidate_key'), '')) LIKE '%checkpoint%'
      AND ({clauses})
    ORDER BY rank, o.created_at DESC, length(f.body)
    LIMIT ?
    """
    rows = conn.execute(sql, (*params, *params, limit)).fetchall()
    return [row for row in rows if float(row["rank"] or 0.0) <= -3.0]


def hash_prefix_search(conn: sqlite3.Connection, query: str, limit: int) -> list[sqlite3.Row]:
    return substring_search(conn, hash_prefix_terms(query), limit)


def exact_record_id_search(
    conn: sqlite3.Connection, query: str, limit: int,
) -> list[sqlite3.Row]:
    """Admit explicitly named records before normal FTS reranking."""
    rows: list[sqlite3.Row] = []
    for record_id in exact_record_id_terms(query)[: max(1, limit)]:
        row = conn.execute(
            "SELECT record_type, record_id, title, body, 0.0 AS rank "
            "FROM memory_fts WHERE LOWER(record_id) = ? LIMIT 1",
            (record_id,),
        ).fetchone()
        if row is not None:
            rows.append(row)
    return rows


def record_literal_terms(
    conn: sqlite3.Connection, record_keys: list[tuple[str, str]]
) -> dict[tuple[str, str], set[str]]:
    clauses = " OR ".join("(record_type = ? AND record_id = ?)" for _ in record_keys)
    params = [value for key in record_keys for value in key]
    rows = conn.execute(
        f"SELECT record_type, record_id, title, body FROM memory_fts WHERE {clauses}", params
    ).fetchall()
    return {
        (row["record_type"], row["record_id"]): {
            clean_term(part).lower()
            for part in f'{row["title"]} {row["body"]}'.split()
            if clean_term(part)
        }
        for row in rows
    }


def covered_search_terms(
    conn: sqlite3.Connection, record_keys: list[tuple[str, str]], terms: list[str]
) -> set[str]:
    clauses = " OR ".join("(record_type = ? AND record_id = ?)" for _ in record_keys)
    params = [value for key in record_keys for value in key]
    covered: set[str] = set()
    for term in terms:
        sql = f"SELECT 1 FROM memory_fts WHERE memory_fts MATCH ? AND ({clauses}) LIMIT 1"
        if conn.execute(sql, (quote_match_term(term), *params)).fetchone():
            covered.add(term.lower())
    return covered


def source_version_matched_keys(
    conn: sqlite3.Connection, record_keys: list[tuple[str, str]], query: str
) -> set[tuple[str, str]]:
    query_versions = {term.lower() for term in version_terms(query)}
    matched: set[tuple[str, str]] = set()
    for key in record_keys:
        source = fetch_source(conn, fetch_source_id(conn, *key))
        source_version = str(source.get("external_refs", {}).get("version", "")).lower()
        if source_version and source_version in query_versions:
            matched.add(key)
    return matched

def explicit_record_keys(
    record_keys: list[tuple[str, str]], query: str,
) -> set[tuple[str, str]]:
    record_ids = set(exact_record_id_terms(query))
    return {key for key in record_keys if key[1].lower() in record_ids}

def insufficient_query_coverage(
    continuity: bool, explicit_keys: set[tuple[str, str]],
    stemmed_coverage: set[str], expanded_terms: set[str],
) -> bool:
    return (
        not continuity
        and not explicit_keys
        and len(stemmed_coverage) < 2
        and not (stemmed_coverage & expanded_terms)
    )

def literal_term_matches(
    conn: sqlite3.Connection, record_keys: list[tuple[str, str]], terms: list[str],
) -> dict[tuple[str, str], set[str]]:
    literal_terms = record_literal_terms(conn, record_keys)
    matches = {key: set() for key in record_keys}
    for term in terms:
        lowered = term.lower()
        for key in record_keys:
            if lowered in literal_terms.get(key, set()):
                matches[key].add(lowered)
    return matches

def filter_record_keys_by_query_coverage(
    conn: sqlite3.Connection, record_keys: list[tuple[str, str]], query: str,
    evidence: QueryExpansionEvidence,
) -> list[tuple[str, str]]:
    terms = search_terms(expanded_query(query, evidence))
    raw_terms = {clean_term(part).lower() for part in query.split() if clean_term(part)}
    continuity = bool(raw_terms & {"continue", "resume", "resumed", "resuming"})
    if len(terms) < 3:
        return record_keys
    if not record_keys:
        return []
    stemmed_coverage = covered_search_terms(conn, record_keys, terms)
    expanded_terms = {term.lower() for term in evidence.added_terms}
    matches = literal_term_matches(conn, record_keys, terms)
    explicit_keys = explicit_record_keys(record_keys, query)
    explicit_keys.update(temporal_fallback_keys(conn, record_keys, query))
    if insufficient_query_coverage(continuity, explicit_keys, stemmed_coverage, expanded_terms):
        return []
    kept: list[tuple[str, str]] = []
    contributed: set[str] = set()
    max_literal_matches = max((len(value) for value in matches.values()), default=0)
    secondary_match_floor = max(1, (max_literal_matches + 1) // 2)
    source_version_matches = source_version_matched_keys(conn, record_keys, query)
    for key in record_keys:
        key_terms = matches[key]
        if key in explicit_keys:
            kept.append(key)
            contributed.update(key_terms)
            continue
        if not kept and key_terms and key_terms <= SECONDARY_WEAK_TERMS and max_literal_matches > len(key_terms):
            continue
        if kept and key_terms and key_terms <= SECONDARY_WEAK_TERMS:
            continue
        strong_new_terms = key_terms - contributed - SECONDARY_WEAK_TERMS
        key_match_floor = 2 if key in source_version_matches else secondary_match_floor
        if not kept or len(key_terms) >= key_match_floor or len(strong_new_terms) >= 2:
            kept.append(key)
            contributed.update(key_terms)
    return kept


def temporal_fallback_keys(
    conn: sqlite3.Connection,
    record_keys: list[tuple[str, str]],
    query: str,
) -> set[tuple[str, str]]:
    if not temporal_memory_audit_intent(query):
        return set()
    temporal_keys = temporal_window_matched_keys(conn, record_keys, query)
    if not temporal_keys:
        return set()
    topic_terms = temporal_audit_topic_terms(query)
    if topic_terms and covered_search_terms(conn, list(temporal_keys), sorted(topic_terms)):
        return set()
    return temporal_keys


def temporal_window_matched_keys(
    conn: sqlite3.Connection,
    record_keys: list[tuple[str, str]],
    query: str,
) -> set[tuple[str, str]]:
    window = explicit_time_window(query)
    if not window:
        return set()
    matched: set[tuple[str, str]] = set()
    for record_type, record_id in record_keys:
        stamp = record_key_created_at(conn, record_type, record_id)
        if window[0] <= stamp < window[1]:
            matched.add((record_type, record_id))
    return matched


def fetch_source_id(conn: sqlite3.Connection, record_type: str, record_id: str) -> str | None:
    table, column = source_table(record_type)
    if not table:
        return None
    row = conn.execute(f"SELECT source_id FROM {table} WHERE {column} = ?", (record_id,)).fetchone()
    return row["source_id"] if row else None


def source_table(record_type: str) -> tuple[str | None, str]:
    tables = {"observation": ("observations", "id"), "event": ("events", "id"), "project": ("projects", "id"), "task": ("tasks", "id"), "preference": ("preferences", "id")}
    return tables.get(record_type, (None, "id"))


def fetch_projection_boundary(
    conn: sqlite3.Connection,
    record_type: str,
    record_id: str,
) -> dict[str, Any]:
    table = {"task": "tasks", "preference": "preferences"}.get(record_type)
    if not table:
        return {}
    sql = f"""
    SELECT boundary_scope_type, boundary_privacy, boundary_project_id,
           boundary_workspace_id, boundary_agent_id, boundary_origin
    FROM {table} WHERE id = ?
    """
    try:
        row = conn.execute(sql, (record_id,)).fetchone()
    except sqlite3.OperationalError:
        return {}
    if not row:
        return {}
    return {
        "boundary": {
            "scope_type": row["boundary_scope_type"],
            "privacy": row["boundary_privacy"],
            "project_id": row["boundary_project_id"],
            "workspace_id": row["boundary_workspace_id"],
            "agent_id": row["boundary_agent_id"],
        },
        "boundary_origin": row["boundary_origin"],
    }


def fetch_source(conn: sqlite3.Connection, source_id: str | None) -> dict[str, Any]:
    if not source_id:
        return {}
    row = conn.execute("SELECT id, kind, channel, actor, external_refs_json, created_at FROM sources WHERE id = ?", (source_id,)).fetchone()
    return decoded_source(row) if row else {"source_id": source_id}


def decoded_source(row: sqlite3.Row) -> dict[str, Any]:
    source = dict(row)
    source["external_refs"] = json.loads(source.pop("external_refs_json") or "{}")
    return source


def fetch_latest_audit(conn: sqlite3.Connection, record_type: str, record_id: str) -> dict[str, object]:
    sql = """
    SELECT action, actor, reason, policy_result, created_at, source_id, boundary_json
    FROM write_audits
    WHERE record_type = ? AND record_id = ?
    ORDER BY created_at DESC, id DESC LIMIT 1
    """
    row = conn.execute(sql, (record_type, record_id)).fetchone()
    if not row:
        return {}
    result = dict(row)
    result["boundary"] = json.loads(str(result.pop("boundary_json") or "{}"))
    return result



def lifecycle_outcome_record_keys(
    conn: sqlite3.Connection,
    rows: list[sqlite3.Row],
) -> set[tuple[str, str]]:
    """Classify lifecycle outcome events already present in the bounded candidate set."""
    result: set[tuple[str, str]] = set()
    for row in rows:
        key = (str(row["record_type"]), str(row["record_id"]))
        if key[0] != "event":
            continue
        source = fetch_source(conn, fetch_source_id(conn, *key))
        external_refs = source.get("external_refs", {})
        if (
            source.get("kind") == "lifecycle"
            and source.get("channel") == "commit_turn"
            and isinstance(external_refs, dict)
            and external_refs.get("candidate_kind") == "outcome"
        ):
            result.add(key)
    return result


def active_selected_outcome_floor(
    conn: sqlite3.Connection,
    base_keys: dict[tuple[str, str], tuple[float, float, int]],
    outcome_keys: set[tuple[str, str]],
) -> float | None:
    selected_scores = [
        base_keys[key][0]
        for key in outcome_keys
        if key in base_keys and is_active_record(conn, key[0], key[1])
    ]
    return max(selected_scores) + 1e-9 if selected_scores else None


def adjusted_current_state_rank_key(
    row: sqlite3.Row,
    base_keys: dict[tuple[str, str], tuple[float, float, int]],
    lifecycle_outcome_keys: set[tuple[str, str]],
    selected_outcome_keys: set[tuple[str, str]],
    stale_outcome_floor: float | None,
) -> tuple[float, float, int]:
    key = (str(row["record_type"]), str(row["record_id"]))
    base = base_keys[key]
    if (
        stale_outcome_floor is not None
        and key in lifecycle_outcome_keys
        and key not in selected_outcome_keys
        and base[0] <= stale_outcome_floor
    ):
        return (stale_outcome_floor, base[1], base[2])
    return base


def ranked_rows(
    conn: sqlite3.Connection,
    rows: list[sqlite3.Row],
    query: str,
    current_state_outcome_keys: set[tuple[str, str]] | None = None,
    checkpoint_keys: set[tuple[str, str]] | None = None,
) -> list[sqlite3.Row]:
    """Apply bounded identity, continuity, and explicit time-window relevance boosts."""
    unique = unique_rows(rows)
    outcome_keys = current_state_outcome_keys or set()
    detail_keys = checkpoint_keys or set()
    window = explicit_time_window(query)
    stamps = {
        (str(row["record_type"]), str(row["record_id"])): record_created_at(conn, row)
        for row in unique
    } if window else {}
    base_keys = {
        (str(row["record_type"]), str(row["record_id"])): rank_key(
            row, query, outcome_keys, detail_keys, window,
            stamps.get((str(row["record_type"]), str(row["record_id"])), ""),
        )
        for row in unique
    }
    lifecycle_keys = lifecycle_outcome_record_keys(conn, unique) if outcome_keys else set()
    floor = active_selected_outcome_floor(conn, base_keys, outcome_keys)
    return sorted(
        unique,
        key=lambda row: adjusted_current_state_rank_key(
            row, base_keys, lifecycle_keys, outcome_keys, floor,
        ),
    )


def unique_rows(rows: list[sqlite3.Row]) -> list[sqlite3.Row]:
    seen: set[tuple[str, str]] = set()
    result: list[sqlite3.Row] = []
    for row in rows:
        key = (row["record_type"], row["record_id"])
        if key not in seen:
            result.append(row)
            seen.add(key)
    return result


def rank_key(
    row: sqlite3.Row,
    query: str,
    current_state_outcome_keys: set[tuple[str, str]] | None = None,
    checkpoint_keys: set[tuple[str, str]] | None = None,
    temporal_window: tuple[str, str] | None = None,
    created_at: str = "",
) -> tuple[float, float, int]:
    text = f"{row['title']} {row['body']}".lower()
    boost = (
        exact_version_boost(text, query)
        + release_boost(row, text, query)
        + hash_prefix_boost(text, query)
        + exact_record_id_boost(row, query)
        + (
            0.0
            if current_state_outcome_keys
            and (str(row["record_type"]), str(row["record_id"])) in current_state_outcome_keys
            else exact_generation_boost(text, query)
        )
        + query_coverage_boost(text, query)
        + (
            0.0
            if checkpoint_keys and lifecycle_checkpoint_detail_intent(query)
            else current_state_outcome_boost(row, query, current_state_outcome_keys)
        )
        + lifecycle_checkpoint_boost(row, query, checkpoint_keys)
        + temporal_window_boost(created_at, temporal_window)
    )
    penalty = thread_context_handoff_penalty(row, query)
    recency = temporal_window_recency(created_at, temporal_window)
    return (float(row['rank'] or 0.0) - boost + penalty, recency, len(row['body']))


def record_created_at(conn: sqlite3.Connection, row: sqlite3.Row) -> str:
    if "record_created_at" in row.keys():
        return str(row["record_created_at"] or "")
    return record_key_created_at(conn, str(row["record_type"]), str(row["record_id"]))


def record_key_created_at(
    conn: sqlite3.Connection, record_type: str, record_id: str,
) -> str:
    sql = CREATED_AT_SQL.get(record_type)
    if not sql:
        return ""
    stamp = conn.execute(sql, (record_id,)).fetchone()
    return str(stamp["created_at"] or "") if stamp else ""


def temporal_window_boost(
    created_at: str, window: tuple[str, str] | None,
) -> float:
    return 16.0 if window and window[0] <= created_at < window[1] else 0.0


def temporal_window_recency(
    created_at: str, window: tuple[str, str] | None,
) -> float:
    if not window or not (window[0] <= created_at < window[1]):
        return 0.0
    try:
        return -datetime.fromisoformat(created_at).timestamp()
    except ValueError:
        return 0.0


def thread_context_handoff_penalty(row: sqlite3.Row, query: str) -> float:
    """Keep thread handoffs as continuation aids instead of generic topical winners."""
    if str(row["title"]).lower() != "thread_context_flush":
        return 0.0
    tokens = coverage_tokens(query)
    handoff_intent = tokens & {
        "continue", "continuation", "resume", "resumed", "resuming", "handoff", "thread", "session",
    }
    return 0.0 if handoff_intent else 8.0


def current_state_outcome_boost(
    row: sqlite3.Row,
    query: str,
    current_state_outcome_keys: set[tuple[str, str]] | None,
) -> float:
    if not current_state_outcome_keys or not continuation_current_state_intent(query):
        return 0.0
    key = (str(row["record_type"]), str(row["record_id"]))
    return 20.0 if key in current_state_outcome_keys else 0.0


def lifecycle_checkpoint_boost(
    row: sqlite3.Row,
    query: str,
    checkpoint_keys: set[tuple[str, str]] | None,
) -> float:
    if not checkpoint_keys or not lifecycle_checkpoint_detail_intent(query):
        return 0.0
    key = (str(row["record_type"]), str(row["record_id"]))
    return 12.0 if key in checkpoint_keys else 0.0


def query_coverage_boost(text: str, query: str) -> float:
    query_tokens = coverage_tokens(" ".join(search_terms(query)))
    if not query_tokens & {"continue", "resume", "resumed", "resuming"}:
        return 0.0
    if len(query_tokens) < 3:
        return 0.0
    matched = len(query_tokens & coverage_tokens(text))
    return min(8.0, matched * 0.5)


def coverage_tokens(text: str) -> set[str]:
    return {
        token.lower()
        for token in re.findall(r"[A-Za-z0-9]+", text)
        if len(token) > 1
    }


def generation_terms(text: str) -> list[str]:
    """Return explicit generation identities such as generation-17 or g17."""
    matches = re.findall(
        r"\b(?:generation\s*[-:#]?\s*|g[-_: ]?)(\d{1,4})\b",
        text,
        flags=re.IGNORECASE,
    )
    return unique_terms(matches)


def exact_generation_boost(text: str, query: str) -> float:
    """Prefer an explicitly named generation during authoritative continuation recall."""
    if not continuation_current_state_intent(query):
        return 0.0
    requested = set(generation_terms(query))
    if not requested:
        return 0.0
    return 20.0 if requested & set(generation_terms(text)) else 0.0


def exact_version_boost(text: str, query: str) -> float:
    return 20.0 if any(term.lower() in text for term in version_terms(query)) else 0.0


def release_boost(row: sqlite3.Row, text: str, query: str) -> float:
    has_release_word = 'release' in text or str(row['title']).lower() == 'release'
    return 10.0 if has_release_word and version_terms(query) else 0.0


def hash_prefix_boost(text: str, query: str) -> float:
    return 20.0 if any(term.lower() in text for term in hash_prefix_terms(query)) else 0.0


def exact_record_id_boost(row: sqlite3.Row, query: str) -> float:
    """Make an explicitly named record identity outrank topical near-matches."""
    record_ids = exact_record_id_terms(query)
    record_id = str(row["record_id"]).lower()
    if record_id not in record_ids:
        return 0.0
    return 1000.0 - float(record_ids.index(record_id))


def version_terms(query: str) -> list[str]:
    return re.findall(r"v\d+(?:\.\d+)+", query, flags=re.IGNORECASE)
