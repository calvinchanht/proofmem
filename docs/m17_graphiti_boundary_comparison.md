# M17 Graphiti boundary comparison

Status: bounded comparative evidence for Issue #90. This is a pinned **source-contract** comparison of trust-boundary and lifecycle/provenance surfaces. It is not a runtime authorization test, exploit claim, retrieval benchmark, or end-to-end QA comparison.

## Why this comparison matters

Earlier #90 evidence ruled out a simple story that explicit update/delete stale-state suppression is unique to OTA-Memory: pinned Mem0 matched OTA on the oracle-fed state-transition component. The next accepted checkpoints found two more promising OTA axes: host-enforced stable agent ownership and provenance-preserving correction/forget deactivation.

Graphiti is a useful second OSS comparison because it has first-class group partitioning, graph relationships, episodic sources, and bi-temporal facts. A fair comparison therefore has to preserve Graphiti's real strengths instead of treating provenance or history as an OTA-only feature.

## Pinned identities and evidence

Graphiti OSS source checkout:

- repository: `getzep/graphiti`;
- Graphiti version: `0.29.3`;
- commit: `021d3a57d511f21b10adaf7fa923bd5c1fce5e9d`;
- tree: `b7f73e12b6a397465579df63c07c79dd2021cf1e`;
- MCP server version: `1.0.2`.

OTA probe source:

- commit: `40660d6bbbd232ff75fab64f5ce8c59c12e83084`;
- tree: `572495294da0134b2545079a8be4e195d831ce0e`;
- script: `scripts/probe_graphiti_mcp_boundaries.py`.

Frozen evidence:

- Graphiti source-contract probe: `evals/m17_graphiti_mcp_boundaries_probe_v1.json`;
- comparison receipt: `evals/m17_graphiti_boundary_comparison_receipt_v1.json`;
- validator: `scripts/validate_m17_graphiti_boundary_comparison.py`;
- accepted OTA owner evidence: `evals/m17_owner_boundary_comparison_receipt_v1.json`;
- accepted OTA provenance evidence: `evals/m17_provenance_retention_comparison_receipt_v1.json`.

The probe parses the pinned source and records SHA-256 hashes of every inspected Graphiti file. It does not launch Graphiti, a graph database, the MCP server, an embedding model, or an LLM.

## Graphiti partition surface

The pinned Graphiti MCP server exposes model-visible partition selectors on all probed group-scoped tools:

- `add_memory(group_id=...)`;
- `search_nodes(group_ids=...)`;
- `search_memory_facts(group_ids=...)`;
- `get_episodes(group_ids=...)`;
- `summarize_saga(group_id=...)`.

The probed direct UUID tools are different:

- `delete_entity_edge(uuid)`;
- `delete_episode(uuid)`;
- `get_entity_edge(uuid)`.

Those direct UUID function signatures contain no group/principal parameter.

At the Graphiti core layer, `add_episode` accepts `group_id`, and the inspected implementation can clone/select a driver/database from the supplied group. This means the pinned source treats partition selection as an application/tool input. That is a meaningful architectural contrast with OTA-Memory's accepted owner-boundary evidence, where `owner_agent_id` is trusted host/store configuration and is not present in the provider-facing lifecycle schemas.

This is **not** a Graphiti vulnerability claim. An embedding server can authenticate callers, fix or rewrite group scopes, constrain database routing, validate UUID capabilities, or otherwise impose authorization outside the probed function signatures. The source-contract result only identifies where responsibility appears in this pinned public surface.

## Graphiti provenance and temporal model

The probe also produces an important negative result for OTA positioning: Graphiti has genuinely rich provenance and temporal-history primitives.

Pinned Graphiti episodic nodes expose fields including:

- `source`;
- `source_description`;
- `episode_metadata`;
- `content`;
- `valid_at`;
- `entity_edges`.

Pinned entity edges expose fields including:

- `episodes`;
- `fact`;
- `reference_time`;
- `valid_at`;
- `invalid_at`;
- `expired_at`;
- attributes and embeddings.

Nodes also carry `group_id`. Therefore OTA-Memory should **not** claim that provenance, episodic source tracking, graph relationships, or temporal validity themselves are unique advantages over Graphiti.

## Removal semantics observed in source/tests

The pinned `remove_episode(episode_uuid)` path calls deletion operations for the episode and selected nodes/edges. The probed upstream fixture calls `remove_episode` and asserts zero nodes and zero edges after removing its single-episode graph fixture.

That evidence is narrower than a general deletion-retention claim. It does not characterize every multi-episode/shared-entity case, external audit database, backup, or application wrapper. It does show that Graphiti's tested built-in removal path is materially different from OTA's accepted correction/forget evidence, where the original durable record remains locally queryable for audit, retains arbitrary source refs, gains an explicit typed lifecycle link, changes review state, and is excluded from normal recall.

## OTA comparison boundary

Accepted OTA owner-boundary evidence reports:

- provider-visible `owner_agent_id`: false;
- provider-visible `database_path`: false;
- representative same-project foreign-owner attempts: 12;
- fail-closed: 12/12;
- cross-owner leakage: 0/12.

Accepted OTA provenance evidence reports that both explicit correction and forget:

- preserve the original record's arbitrary source refs;
- create one typed lifecycle relationship (`corrects` or `forgets`);
- change the old record to an inactive review state;
- exclude that inactive target from normal recall.

The stronger measured OTA hypothesis is therefore not "more provenance". It is the combination of **host-enforced partition/owner authority** with **provenance-preserving explicit deactivation**: the model/provider does not select a different durable owner, and lifecycle removal from recall does not require erasing the original source evidence.

## Limits

Keep the claim narrow:

- this probe does not exercise Graphiti runtime authorization, graph-database tenancy, network routing, or deployment configuration;
- model-visible `group_id`/`group_ids` is not itself evidence of insecurity;
- UUID-only tool signatures do not establish cross-group access;
- the upstream single-episode removal fixture does not prove behavior for every shared graph topology;
- Graphiti's provenance/temporal model is a real strength and directly rules out a broad OTA provenance-uniqueness claim;
- this does not compare extraction quality, retrieval ranking, QA accuracy, latency, context footprint, backup/restore, or user-perceived usefulness;
- managed Zep behavior and vendor-published benchmark results are outside this pinned Graphiti OSS source-contract receipt.

## Research implication

The open-source/paper direction should test the combined hypothesis rather than market generic memory quality: **trusted host-owned identity + explicit write/deactivation governance + durable provenance + bounded context behavior**. Future competitor work should test the same boundary against another pinned OSS system and add end-to-end utility/recovery measurements before any final product-name or universal-best claim.
