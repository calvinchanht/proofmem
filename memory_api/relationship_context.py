"""One-hop relationship-aware context over existing memory links."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .boundary import filter_recall
from .context import (
    RenderedBlock,
    body_format,
    bounded_compact_block,
    fits,
    format_compact_snippet,
    format_snippet,
    snippet_alias,
)
from .db import session
from .links import record_exists
from .schemas import MemoryBoundary, MemorySnippet, QueryExpansionEvidence, RecallExclusionSummary


@dataclass(frozen=True)
class RelationshipLink:
    link_id: str
    link_type: str
    source_record_type: str
    source_record_id: str
    target_record_type: str
    target_record_id: str
    actor: str
    reason: str
    created_at: str


@dataclass(frozen=True)
class RelationshipContextPack:
    query: str
    body: str
    seed_snippets: list[MemorySnippet]
    linked_snippets: list[MemorySnippet]
    links: list[RelationshipLink]
    max_chars: int
    used_chars: int
    truncated: bool
    omitted_records: int = 0
    omitted_links: int = 0
    boundary_omitted: int = 0
    policy_result: str = "not_evaluated"
    warnings: list[str] = field(default_factory=list)
    body_format: str = "full-v1"
    compacted_records: int = 0
    compacted_links: int = 0
    omitted_body_fields: list[str] = field(default_factory=list)
    query_expansion: QueryExpansionEvidence = field(default_factory=QueryExpansionEvidence)
    exclusion_summary: RecallExclusionSummary = field(default_factory=RecallExclusionSummary)


def build_relationship_context_pack(
    adapter: Any,
    db_path: str | Path,
    query: str,
    seeds: list[MemorySnippet],
    limit: int = 10,
    max_chars: int = 3000,
    boundary: MemoryBoundary | None = None,
    allow_cross_scope: bool = False,
    seed_omitted: int = 0,
    seed_policy: str = "not_evaluated",
    query_expansion: QueryExpansionEvidence | None = None,
    seed_exclusions: RecallExclusionSummary | None = None,
) -> RelationshipContextPack:
    record_limit = max(1, limit)
    candidate_links = gather_links(db_path, seeds, record_limit)
    linked, missing, suppressed = linked_candidates(
        adapter, db_path, seeds, candidate_links,
    )
    allowed, boundary_omitted, relationship_policy = filter_recall(
        linked, boundary, allow_cross_scope,
    )
    visible_keys = {snippet_key(item) for item in [*seeds, *allowed]}
    visible_links = [
        link for link in candidate_links
        if link_source(link) in visible_keys and link_target(link) in visible_keys
    ]
    return pack_relationship_context(
        query, seeds, allowed, visible_links, record_limit, max_chars,
        missing, suppressed, seed_omitted, boundary_omitted,
        combined_policy(seed_policy, relationship_policy, boundary_omitted),
        query_expansion or QueryExpansionEvidence(),
        seed_exclusions or RecallExclusionSummary(),
    )


def gather_links(
    db_path: str | Path,
    seeds: list[MemorySnippet],
    record_limit: int,
) -> list[RelationshipLink]:
    rows: dict[str, dict[str, Any]] = {}
    per_seed_limit = max(record_limit * 4, 20)
    for seed in seeds:
        for row in record_links(
            db_path, seed.record_type, seed.record_id, per_seed_limit,
        ):
            rows.setdefault(str(row["id"]), row)
    ordered = sorted(
        rows.values(), key=lambda row: (str(row["created_at"]), str(row["id"])),
    )
    return [relationship_link(row) for row in ordered[:per_seed_limit]]


def record_links(
    db_path: str | Path,
    record_type: str,
    record_id: str,
    limit: int,
) -> list[dict[str, Any]]:
    sql = """
    SELECT id, source_record_type, source_record_id, link_type,
           target_record_type, target_record_id, reason, actor, created_at
    FROM memory_links
    WHERE (source_record_type = ? AND source_record_id = ?)
       OR (target_record_type = ? AND target_record_id = ?)
    ORDER BY created_at, id LIMIT ?
    """
    with session(db_path) as conn:
        rows = conn.execute(
            sql, (record_type, record_id, record_type, record_id, max(1, limit)),
        ).fetchall()
    return [dict(row) for row in rows]


def linked_candidates(
    adapter: Any,
    db_path: str | Path,
    seeds: list[MemorySnippet],
    links: list[RelationshipLink],
) -> tuple[list[MemorySnippet], int, int]:
    seed_keys = {snippet_key(item) for item in seeds}
    refs = linked_refs(seed_keys, links)
    snippets: list[MemorySnippet] = []
    missing = 0
    suppressed = 0
    with session(db_path) as conn:
        for record_type, record_id in refs:
            snippet = adapter.get_context_snippet(record_type, record_id)
            if snippet is not None:
                snippets.append(snippet)
            elif record_exists(conn, record_type, record_id):
                suppressed += 1
            else:
                missing += 1
    return snippets, missing, suppressed


def linked_refs(
    seed_keys: set[tuple[str, str]],
    links: list[RelationshipLink],
) -> list[tuple[str, str]]:
    refs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for link in links:
        source = (link.source_record_type, link.source_record_id)
        target = (link.target_record_type, link.target_record_id)
        for ref in (source, target):
            if ref not in seed_keys and ref not in seen:
                refs.append(ref)
                seen.add(ref)
    return refs


def pack_relationship_context(
    query: str,
    seeds: list[MemorySnippet],
    linked: list[MemorySnippet],
    links: list[RelationshipLink],
    record_limit: int,
    max_chars: int,
    missing: int,
    suppressed: int,
    seed_omitted: int,
    boundary_omitted: int,
    policy_result: str,
    query_expansion: QueryExpansionEvidence,
    seed_exclusions: RecallExclusionSummary,
) -> RelationshipContextPack:
    blocks: list[str] = []
    seed_result = include_seed_blocks(query, blocks, seeds, max_chars, record_limit)
    included_seeds, compacted, omitted_fields = seed_result
    relation_result = include_relationship_blocks(
        blocks, included_seeds, linked, links, max_chars, record_limit,
    )
    included_linked, included_links, record_compact, link_compact, fields = relation_result
    compacted += record_compact
    omitted_fields.update(fields)
    return relationship_pack_result(
        query, blocks, seeds, linked, links, included_seeds,
        included_linked, included_links, record_limit, max_chars, missing, suppressed,
        seed_omitted, boundary_omitted, policy_result, compacted, link_compact, omitted_fields,
        query_expansion, seed_exclusions,
    )


def relationship_pack_result(
    query: str, blocks: list[str], seeds: list[MemorySnippet],
    linked: list[MemorySnippet], links: list[RelationshipLink],
    included_seeds: list[MemorySnippet], included_linked: list[MemorySnippet],
    included_links: list[RelationshipLink], record_limit: int, max_chars: int,
    missing: int, suppressed: int, seed_omitted: int, boundary_omitted: int,
    policy_result: str, compacted_records: int, compacted_links: int,
    omitted_fields: set[str], query_expansion: QueryExpansionEvidence,
    seed_exclusions: RecallExclusionSummary,
) -> RelationshipContextPack:
    body = "\n\n".join(blocks)
    included_count = len(included_seeds) + len(included_linked)
    omission = relationship_omission_counts(
        seeds, linked, included_count, missing, suppressed,
        seed_omitted, boundary_omitted,
    )
    omitted_records, total_boundary_omitted, eligible_omitted_records = omission
    omitted_links = len(links) - len(included_links)
    format_name = relationship_body_format(
        included_count, compacted_records, compacted_links,
    )
    exclusion_summary = relationship_exclusion_summary(
        seed_exclusions, len(seeds) + len(linked), included_count,
        record_limit, suppressed, boundary_omitted, compacted_records,
        compacted_links, omitted_fields,
    )
    return RelationshipContextPack(
        query=query, body=body, seed_snippets=included_seeds,
        linked_snippets=included_linked, links=included_links,
        max_chars=max_chars, used_chars=len(body),
        truncated=bool(eligible_omitted_records or omitted_links or "body_tail" in omitted_fields),
        omitted_records=omitted_records, omitted_links=omitted_links,
        boundary_omitted=total_boundary_omitted, policy_result=policy_result,
        body_format=format_name, compacted_records=compacted_records,
        compacted_links=compacted_links,
        omitted_body_fields=sorted(omitted_fields),
        query_expansion=query_expansion,
        exclusion_summary=exclusion_summary,
    )


def relationship_exclusion_summary(
    seed: RecallExclusionSummary,
    candidate_count: int,
    included_count: int,
    record_limit: int,
    suppressed: int,
    boundary_omitted: int,
    compacted_records: int,
    compacted_links: int,
    omitted_fields: set[str],
) -> RecallExclusionSummary:
    limit_omitted = seed.record_limit_omitted + max(0, candidate_count - record_limit)
    budget_eligible = min(candidate_count, record_limit)
    return RecallExclusionSummary(
        no_eligible_match=(
            not included_count and seed.no_eligible_match
            and not suppressed and not boundary_omitted
        ),
        inactive_filtered=seed.inactive_filtered,
        boundary_or_policy_excluded=seed.boundary_or_policy_excluded + boundary_omitted,
        query_coverage_filtered=seed.query_coverage_filtered,
        relationship_limit_omitted=limit_omitted,
        output_budget_omitted=max(0, budget_eligible - included_count),
        output_compacted=bool(
            seed.output_compacted or compacted_records or compacted_links or omitted_fields
        ),
    )


def relationship_omission_counts(
    seeds: list[MemorySnippet],
    linked: list[MemorySnippet],
    included_count: int,
    missing: int,
    suppressed: int,
    seed_omitted: int,
    boundary_omitted: int,
) -> tuple[int, int, int]:
    total_boundary_omitted = seed_omitted + boundary_omitted
    noneligible_omitted = total_boundary_omitted + suppressed
    omitted_records = missing + noneligible_omitted + len(seeds) + len(linked) - included_count
    eligible_omitted = max(0, omitted_records - noneligible_omitted)
    return omitted_records, total_boundary_omitted, eligible_omitted


def relationship_body_format(
    included_count: int,
    compacted_records: int,
    compacted_links: int,
) -> str:
    if compacted_links:
        if not included_count or compacted_records == included_count:
            return "compact-v1"
        return "mixed-v1"
    return body_format(included_count, compacted_records)


def include_seed_blocks(
    query: str,
    blocks: list[str],
    seeds: list[MemorySnippet],
    max_chars: int,
    record_limit: int,
) -> tuple[list[MemorySnippet], int, set[str]]:
    included: list[MemorySnippet] = []
    rendered_blocks: list[RenderedBlock] = []
    for seed in seeds[:record_limit]:
        rendered = choose_record_block(seed, blocks, max_chars)
        if rendered is None:
            if not query_references_snippet(query, seed):
                continue
            repacked = compact_seed_blocks([*included, seed], max_chars)
            if repacked is None:
                continue
            blocks[:] = [item.text for item in repacked]
            included.append(seed)
            rendered_blocks = repacked
            continue
        blocks.append(rendered.text)
        included.append(seed)
        rendered_blocks.append(rendered)
    compacted = sum(int(item.compacted) for item in rendered_blocks)
    omitted_fields = {
        field_name
        for item in rendered_blocks
        for field_name in item.omitted_fields
    }
    return included, compacted, omitted_fields


def query_references_snippet(query: str, snippet: MemorySnippet) -> bool:
    """Return whether the caller explicitly names this exact seed identity."""
    lowered = query.lower()
    identities = {snippet.record_id.strip().lower(), snippet_alias(snippet).strip().lower()}
    return any(identity and identity in lowered for identity in identities)


def compact_seed_blocks(
    seeds: list[MemorySnippet],
    max_chars: int,
) -> list[RenderedBlock] | None:
    """Repack selected relationship seeds compactly only when all still fit."""
    blocks: list[str] = []
    rendered: list[RenderedBlock] = []
    for seed in seeds:
        option = RenderedBlock(
            format_compact_snippet(seed), True, ("provenance", "title"),
        )
        if not fits(blocks, option.text, max(0, max_chars)):
            return None
        blocks.append(option.text)
        rendered.append(option)
    return rendered


def choose_record_block(
    snippet: MemorySnippet,
    blocks: list[str],
    max_chars: int,
) -> RenderedBlock | None:
    options = record_block_options(snippet)
    for option in options:
        if fits(blocks, option.text, max(0, max_chars)):
            return option
    if blocks:
        return None
    return bounded_compact_block(snippet, blocks, max(0, max_chars))


def record_block_options(snippet: MemorySnippet) -> list[RenderedBlock]:
    return [
        RenderedBlock(format_snippet(snippet)),
        RenderedBlock(
            format_compact_snippet(snippet), True, ("provenance", "title"),
        ),
    ]


def include_relationship_blocks(
    blocks: list[str],
    seeds: list[MemorySnippet],
    linked: list[MemorySnippet],
    links: list[RelationshipLink],
    max_chars: int,
    record_limit: int,
) -> tuple[list[MemorySnippet], list[RelationshipLink], int, int, set[str]]:
    included_records = {snippet_key(item): item for item in seeds}
    linked_by_key = {snippet_key(item): item for item in linked}
    aliases = relationship_aliases(seeds, linked)
    included_linked: list[MemorySnippet] = []
    included_links: list[RelationshipLink] = []
    record_compact = link_compact = 0
    omitted_fields: set[str] = set()
    for link in prioritized_links(links, set(included_records)):
        result = include_one_link(
            blocks, link, included_records, linked_by_key,
            max_chars, record_limit, aliases,
        )
        if result is None:
            continue
        other_snippet, additions = result
        record_delta, link_delta, fields = apply_additions(blocks, additions)
        record_compact += record_delta
        link_compact += link_delta
        omitted_fields.update(fields)
        included_links.append(link)
        if other_snippet is not None:
            included_records[snippet_key(other_snippet)] = other_snippet
            included_linked.append(other_snippet)
    return included_linked, included_links, record_compact, link_compact, omitted_fields


def prioritized_links(
    links: list[RelationshipLink],
    included: set[tuple[str, str]],
) -> list[RelationshipLink]:
    indexed = list(enumerate(links))
    return [
        link for _, link in sorted(
            indexed, key=lambda item: (*link_priority(item[1], included), item[0]),
        )
    ]


def link_priority(
    link: RelationshipLink,
    included: set[tuple[str, str]],
) -> tuple[int, int]:
    endpoints = {link_source(link), link_target(link)}
    endpoint_priority = 0 if endpoints <= included else 1 if endpoints & included else 2
    generic_priority = int(link.link_type == "related_to")
    return endpoint_priority, generic_priority


def include_one_link(
    blocks: list[str],
    link: RelationshipLink,
    included_records: dict[tuple[str, str], MemorySnippet],
    linked_by_key: dict[tuple[str, str], MemorySnippet],
    max_chars: int,
    record_limit: int,
    aliases: dict[tuple[str, str], str],
) -> tuple[MemorySnippet | None, list[RenderedBlock]] | None:
    source, target = link_source(link), link_target(link)
    if source not in included_records and target not in included_records:
        return None
    other = target if source in included_records else source
    other_snippet = None if other in included_records else linked_by_key.get(other)
    if other not in included_records:
        if other_snippet is None or len(included_records) >= record_limit:
            return None
    additions = choose_relationship_additions(
        blocks, link, other_snippet, max_chars, aliases,
    )
    return (other_snippet, additions) if additions else None


def choose_relationship_additions(
    blocks: list[str],
    link: RelationshipLink,
    other_snippet: MemorySnippet | None,
    max_chars: int,
    aliases: dict[tuple[str, str], str],
) -> list[RenderedBlock]:
    link_options = relationship_link_options(link, aliases)
    record_options = record_block_options(other_snippet) if other_snippet else [None]
    for link_block in link_options:
        for record_block in record_options:
            additions = [link_block] + ([record_block] if record_block else [])
            if rendered_blocks_fit(blocks, additions, max_chars):
                return additions
    return []


def rendered_blocks_fit(
    blocks: list[str],
    additions: list[RenderedBlock],
    max_chars: int,
) -> bool:
    trial = list(blocks)
    for addition in additions:
        if not fits(trial, addition.text, max(0, max_chars)):
            return False
        trial.append(addition.text)
    return True


def apply_additions(
    blocks: list[str],
    additions: list[RenderedBlock],
) -> tuple[int, int, set[str]]:
    fields: set[str] = set()
    record_compact = link_compact = 0
    for index, addition in enumerate(additions):
        blocks.append(addition.text)
        fields.update(addition.omitted_fields)
        if addition.compacted:
            if index == 0:
                link_compact += 1
            else:
                record_compact += 1
    return record_compact, link_compact, fields


def relationship_aliases(
    seeds: list[MemorySnippet],
    linked: list[MemorySnippet],
) -> dict[tuple[str, str], str]:
    return {
        snippet_key(item): snippet_alias(item)
        for item in [*seeds, *linked]
    }


def relationship_link_options(
    link: RelationshipLink,
    aliases: dict[tuple[str, str], str],
) -> list[RenderedBlock]:
    compact_fields = ("link_actor", "link_created_at", "link_reason")
    return [
        RenderedBlock(format_relationship_link(link)),
        RenderedBlock(
            format_compact_relationship_link(link, aliases),
            True,
            compact_fields,
        ),
    ]


def format_compact_relationship_link(
    link: RelationshipLink,
    aliases: dict[tuple[str, str], str],
) -> str:
    source = aliases.get(link_source(link), link.source_record_id)
    target = aliases.get(link_target(link), link.target_record_id)
    return (
        f"{link.link_type}|{link.source_record_type}:{source}>"
        f"{link.target_record_type}:{target}"
    )


def link_source(link: RelationshipLink) -> tuple[str, str]:
    return link.source_record_type, link.source_record_id


def link_target(link: RelationshipLink) -> tuple[str, str]:
    return link.target_record_type, link.target_record_id


def relationship_link(row: dict[str, Any]) -> RelationshipLink:
    return RelationshipLink(
        str(row["id"]), str(row["link_type"]),
        str(row["source_record_type"]), str(row["source_record_id"]),
        str(row["target_record_type"]), str(row["target_record_id"]),
        str(row["actor"]), str(row["reason"]), str(row["created_at"]),
    )


def format_relationship_link(link: RelationshipLink) -> str:
    header = (
        f"[memory_link:{link.link_id}] {link.link_type}: "
        f"{link.source_record_type}:{link.source_record_id} -> "
        f"{link.target_record_type}:{link.target_record_id}"
    )
    details = f"actor: {link.actor}; created_at: {link.created_at}"
    return "\n".join([header, link.reason, details])


def snippet_key(snippet: MemorySnippet) -> tuple[str, str]:
    return snippet.record_type, snippet.record_id


def combined_policy(
    seed_policy: str,
    relationship_policy: str,
    omitted: int,
) -> str:
    suffix = f"relationship_filtered:{omitted}" if omitted else "relationship_allowed"
    return f"seed={seed_policy}; relationship={relationship_policy}; {suffix}"
