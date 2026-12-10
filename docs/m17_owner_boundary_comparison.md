# M17 owner-authority boundary comparison

Status: bounded comparative evidence for Issue #90. This is an API/trust-boundary comparison, **not** a security-vulnerability score or an end-to-end memory benchmark.

## Why this comparison matters

The stratified Mem0 oracle-state pilot showed that explicit add/update/delete state correctness is not a unique OTA-Memory advantage. Pinned Mem0 kept 103/103 current leaves and leaked 0/93 stale leaves when Memora annotations supplied the intended mutation. The next useful question is therefore not “can a competitor update memory?” but “who is allowed to choose the durable memory owner when an autonomous agent calls the memory system?”

For web-chat agents, that distinction is operationally important. A model-visible `agent_id`, database path, or tenant selector can become part of the model's authority unless the host independently constrains it. OTA-Memory v1 was designed so stable ownership is trusted host/store configuration rather than provider-controlled scope.

## Pinned evidence

OTA-Memory probe/harness source: commit `25e2a12361e6a8cf09572f8f37f541150fe2f74f`, tree `a85fdccdfa28c9895645e9fc6e0094819c129a7f`.

Pinned Mem0 OSS:

- Python version `2.0.18`;
- commit `c427a453a89c5a3fee73cdb2e4c4df6a651e1692`;
- local Qdrant + FastEmbed configuration, no managed inference call;
- probe artifact `evals/m17_mem0_owner_boundary_probe_v1.json`.

Comparison receipt: `evals/m17_owner_boundary_comparison_receipt_v1.json`.

## OTA-Memory boundary result

The provider-neutral OTA lifecycle renderer exposes exactly three closed schemas: `memory.begin_turn`, `memory.commit_turn`, and `memory.flush_session`. In the executable provider definitions:

- `owner_agent_id` is **not** a provider argument;
- `database_path` is **not** a provider argument;
- `additionalProperties=false` for all three schemas.

Stable `owner_agent_id` is bound separately by trusted host/store configuration. A configured owner mismatch fails closed before normal recall or write behavior.

The representative owner-isolation quality gate uses four stable owner identities—owner-alpha, owner-beta, owner-gamma, and owner-delta—associated with the same project id. Across every foreign-owner/store combination:

- foreign-owner attempts: **12**;
- fail-closed attempts: **12/12**;
- cross-owner leakage: **0/12**;
- useful owner recall: **4/4**;
- clean empty-state behavior: **4/4**.

The same-project condition matters: project association is deliberately insufficient to grant access across stable agent owners.

## Pinned Mem0 OSS boundary result

Mem0's library API has useful entity scoping. `add()` accepts `user_id`, `agent_id`, and `run_id`, while `get_all()` and `search()` accept application-supplied `filters`. In the real two-agent temporary-store probe, distinct `agent-alpha` and `agent-beta` filters returned disjoint records as expected.

The direct-ID methods have a different authority model. Pinned Mem0 `get`, `update`, `delete`, and `history` expose `memory_id` but no authenticated-principal/`agent_id`/`user_id` argument. The probe created a beta-labelled memory, retrieved it directly by id, updated it directly by id, and read its history; the update succeeded and history reported `ADD`, `UPDATE`.

That is **not a Mem0 vulnerability finding**. Mem0 OSS is a library surface: the embedding application can and should authenticate callers, decide which entity ids they may use, and prevent unauthorized memory-id access. The measured difference is where the owner-authority guarantee lives.

## What is different

For the tested surfaces:

- **OTA-Memory v1:** durable agent ownership is part of the memory/host contract itself. The provider cannot choose another store owner, and mismatched owner configuration fails closed.
- **Mem0 OSS `Memory` library:** namespace filters work, but the caller/application supplies those entity ids and direct id operations rely on the embedding application to authorize them.

This makes **host-enforced agent ownership** a more defensible OTA differentiation hypothesis than basic stale-state deletion. It is especially relevant for autonomous web-chat agents, where the model/provider should not gain tenant-selection authority merely because it can call a memory tool.

## Limits and next evidence

This comparison must stay narrow:

- it does not claim Mem0 is insecure when deployed behind a correct authorizer;
- it does not evaluate Mem0's managed platform authorization layer;
- OTA's local owner-bound store design is not itself proof of universal cloud multi-tenant security;
- it does not establish better extraction, retrieval ranking, QA accuracy, or latency.

The strongest product/research story should combine this owner-authority result with separate evidence for provenance retention, explicit write governance, correct-empty/no-op behavior, rollback/recovery, and end-to-end memory usefulness. Only after those axes are compared against multiple current systems should the project make a universal-best claim or select a public name around a proven edge.
