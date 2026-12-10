# Context packing

`memory.get_relevant_context` still returns raw snippets for local development, but OTA-Memory now also has a budgeted context-pack helper:

```python
pack = memory.get_relevant_context_pack("roadmap status", limit=5, max_chars=2000)
```

CLI:

```powershell
python -m memory_api.cli pack-context --db .data/proofmem.sqlite3 --text "roadmap status" --limit 5 --max-chars 2000
```

## Context pack shape

A context pack includes:

- `query`
- `body`
- `snippets`
- `max_chars`
- `used_chars`
- `truncated`
- `omitted_records`
- `body_format`
- `compacted_records`
- `omitted_body_fields`

The body is designed as a compact prompt/context block. When the complete existing representation fits, it includes record type and ID, title, body, and compact provenance. When that full block does not fit, `m13-compact-context-v1` may use:

```text
{record_type}:{stable_alias}|{body_or_title}
```

The complete `MemorySnippet`, including title and provenance, remains in `snippets`. Body text is not silently truncated; a record is omitted and counted when neither full nor compact form fits.

## Bounded semantic query expansion

`query_expansion` records the original normalized terms, expanded terms, added terms, applied rule IDs, and the four-term cap. M13.3 applies at most one exact measured rule before existing SQLite candidate generation. The caller-visible query, ranking, active filtering, boundary filtering, and packing remain unchanged.

## Rule

Retrieved memory should remain auditable. Context packing should preserve provenance in compact form instead of silently stuffing anonymous text into prompts.


## Exact-version grouping

When a query contains an exact version token such as `v0.1.12`, context packing keeps snippets for that version and drops snippets whose provenance says they belong to another version. This prevents older but semantically similar release/usage records from crowding out the requested release context.


## Version-aware candidate retrieval

Exact-version grouping depends on candidate retrieval. When a query contains a dotted version token, retrieval now also runs a version-aware fallback using the raw dotted token, then reranks and deduplicates candidates. This avoids missing `v0.1.x` records when FTS tokenization strips punctuation.


## Hash-prefix candidate retrieval

When a query contains a 7-64 character hexadecimal token with at least one `a-f` letter, retrieval treats it as an opaque hash/revision prefix. It adds a substring candidate lookup for **only those hash terms**, then boosts records whose title/body contains the exact prefix. This lets a short Git-style revision such as `d1b341f` recover a record that stores the full digest without broadening ordinary semantic fallback. All-digit dates are excluded, and active/boundary filtering remains unchanged.


## Release + usage retention

Within an exact-version group, release records are ordered before usage records, followed by other records. When budget allows, this keeps the durable release record and the matching usage/checklist result together.
