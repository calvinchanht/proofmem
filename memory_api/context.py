"""Context packing utilities for retrieved memory snippets."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .schemas import ContextPack, MemorySnippet


@dataclass(frozen=True)
class RenderedBlock:
    """One full or compact prompt-body representation."""

    text: str
    compacted: bool = False
    omitted_fields: tuple[str, ...] = ()
    truncated: bool = False


def pack_snippets(
    query: str,
    snippets: list[MemorySnippet],
    max_chars: int = 2000,
) -> ContextPack:
    """Build a deterministic body while retaining complete snippets."""
    candidates = exact_version_group(query, snippets)
    blocks: list[str] = []
    included: list[MemorySnippet] = []
    compacted = 0
    rendered_truncated = False
    omitted_fields: set[str] = set()
    for snippet in candidates:
        rendered = choose_snippet_block(snippet, blocks, max(0, max_chars))
        if rendered is None:
            continue
        blocks.append(rendered.text)
        included.append(snippet)
        compacted += int(rendered.compacted)
        rendered_truncated = rendered_truncated or rendered.truncated
        omitted_fields.update(rendered.omitted_fields)
    body = "\n\n".join(blocks)
    omitted = max(0, len(snippets) - len(included))
    return ContextPack(
        query=query,
        body=body,
        snippets=included,
        max_chars=max_chars,
        used_chars=len(body),
        truncated=bool(omitted or rendered_truncated),
        omitted_records=omitted,
        body_format=body_format(len(included), compacted),
        compacted_records=compacted,
        omitted_body_fields=sorted(omitted_fields),
    )


def choose_snippet_block(
    snippet: MemorySnippet,
    blocks: list[str],
    budget: int,
) -> RenderedBlock | None:
    """Prefer the existing full block, then the frozen compact form."""
    full = RenderedBlock(format_snippet(snippet))
    if fits(blocks, full.text, budget):
        return full
    compact = RenderedBlock(
        format_compact_snippet(snippet),
        True,
        ("provenance", "title"),
    )
    if fits(blocks, compact.text, budget):
        return compact
    if blocks:
        return None
    return bounded_compact_block(snippet, blocks, budget)


def bounded_compact_block(
    snippet: MemorySnippet, blocks: list[str], budget: int,
) -> RenderedBlock | None:
    """Fit a prompt-only prefix when one complete record exceeds the budget."""
    available = available_block_chars(blocks, budget)
    prefix = f"{snippet.record_type}:{snippet_alias(snippet)}|"
    content_budget = available - len(prefix)
    if content_budget <= 0:
        return None
    content = snippet.body.strip() or snippet.title.strip()
    bounded = truncate_prompt_content(content, content_budget)
    if not bounded:
        return None
    return RenderedBlock(
        prefix + bounded, True, ("body_tail", "provenance", "title"), True,
    )


def available_block_chars(blocks: list[str], budget: int) -> int:
    current = sum(len(item) for item in blocks) + max(0, len(blocks) - 1) * 2
    separator = 2 if blocks else 0
    return max(0, budget - current - separator)


def truncate_prompt_content(content: str, limit: int) -> str:
    if len(content) <= limit:
        return content
    if limit <= 3:
        return content[:limit]
    return content[: limit - 3].rstrip() + "..."


def body_format(included_count: int, compacted_count: int) -> str:
    if not included_count:
        return "empty-v1"
    if not compacted_count:
        return "full-v1"
    if compacted_count == included_count:
        return "compact-v1"
    return "mixed-v1"


def format_compact_snippet(snippet: MemorySnippet) -> str:
    """Prompt-only compact form; structured snippet data stays complete."""
    content = snippet.body.strip() or snippet.title.strip()
    return f"{snippet.record_type}:{snippet_alias(snippet)}|{content}"


def snippet_alias(snippet: MemorySnippet) -> str:
    source = snippet.provenance.get("source") if snippet.provenance else None
    refs = source.get("external_refs", {}) if isinstance(source, dict) else {}
    if isinstance(refs, dict):
        for key in ("fact_id", "candidate_key"):
            value = str(refs.get(key) or "").strip()
            if value:
                return value
    return snippet.record_id


def exact_version_group(
    query: str,
    snippets: list[MemorySnippet],
) -> list[MemorySnippet]:
    """Prefer exact-version snippets and drop other versioned noise."""
    wanted = set(version_terms(query))
    if not wanted:
        return dedupe_snippets(snippets)
    exact = [item for item in snippets if snippet_version(item) in wanted]
    unversioned = [item for item in snippets if not snippet_version(item)]
    grouped = sorted(exact, key=version_group_key) + unversioned
    return dedupe_snippets(grouped) if exact else dedupe_snippets(snippets)


def version_group_key(snippet: MemorySnippet) -> tuple[int, str]:
    """Keep release evidence before usage and other exact-version records."""
    title = snippet.title.lower()
    body = snippet.body.lower()
    if title == "release" or "deployed:" in body:
        return (0, snippet.record_id)
    if title == "usage_result" or "release_checklist" in body:
        return (1, snippet.record_id)
    return (2, snippet.record_id)


def dedupe_snippets(snippets: list[MemorySnippet]) -> list[MemorySnippet]:
    seen: set[tuple[str, str]] = set()
    kept: list[MemorySnippet] = []
    for snippet in snippets:
        key = (snippet.record_type, snippet.record_id)
        if key not in seen:
            kept.append(snippet)
            seen.add(key)
    return kept


def snippet_version(snippet: MemorySnippet) -> str:
    source = snippet.provenance.get("source") if snippet.provenance else None
    refs = source.get("external_refs", {}) if isinstance(source, dict) else {}
    return str(refs.get("version", "")).lower() if isinstance(refs, dict) else ""


def version_terms(query: str) -> list[str]:
    return [term.lower() for term in re.findall(r"v\d+(?:\.\d+)+", query)]


def fits(blocks: list[str], block: str, budget: int) -> bool:
    separator = 2 if blocks else 0
    current = sum(len(item) for item in blocks) + max(0, len(blocks) - 1) * 2
    return current + separator + len(block) <= budget


def format_snippet(snippet: MemorySnippet) -> str:
    """Format one complete snippet for prompt/context assembly."""
    header = f"[{snippet.record_type}:{snippet.record_id}] {snippet.title}"
    provenance = format_provenance(snippet.provenance)
    parts = [header, snippet.body]
    if provenance:
        parts.append(f"provenance: {provenance}")
    return "\n".join(parts)


def format_provenance(provenance: dict[str, object]) -> str:
    """Return a compact provenance display string."""
    source = provenance.get("source") if provenance else None
    audit = provenance.get("latest_audit") if provenance else None
    parts: list[str] = []
    if isinstance(source, dict) and source:
        parts.append(format_source(source))
    if isinstance(audit, dict) and audit:
        parts.append(format_audit(audit))
    return "; ".join(parts)


def format_source(source: dict[str, object]) -> str:
    actor = source.get("actor", "?")
    channel = source.get("channel", "?")
    refs = source.get("external_refs", {})
    return f"source={actor}/{channel} {format_refs(refs)}".strip()


def format_refs(refs: object) -> str:
    if not isinstance(refs, dict) or not refs:
        return ""
    pairs = [f"{key}={value}" for key, value in sorted(refs.items())]
    return "(" + ", ".join(pairs) + ")"


def format_audit(audit: dict[str, object]) -> str:
    action = audit.get("action", "?")
    policy = audit.get("policy_result", "?")
    return f"audit={action}/{policy}"
