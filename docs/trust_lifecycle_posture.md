# Trust and lifecycle posture

This public-neutral checkpoint summarizes OTA-Memory's **current memory-control contract** for long-running agent integrations. It is a product-contract result, not a retrieval benchmark, not a claim that these ideas are unique in the market, and not a claim that OTA-Memory is the best memory product overall.

## Closed provider lifecycle

The default provider-facing memory surface is exactly three operations:

1. `memory.begin_turn`
2. `memory.commit_turn`
3. `memory.flush_session`

The local adapter fails if that default surface drifts. Provider requests cannot add top-level `owner_agent_id` or `database_path` routing fields. A nested scope can carry caller provenance, but it cannot redirect the trusted owner or database selected by the host.

## Read-before-write discipline

`memory.begin_turn` is read-safe. The accepted regression observes all durable SQLite tables through a separate connection and requires both `PRAGMA data_version` and every durable row count to remain unchanged after a successful begin-turn recall. Durable writes occur only through explicit commit/flush paths.

## Owner boundary

The accepted representative-owner evidence covers four agent owners in one project, each with an owner-bound local store. The measured matrix records:

- **12/12 foreign-owner attempts fail closed**;
- **0 cross-owner leakage**;
- useful own-context recall for 4/4 fixtures;
- clean-empty behavior for 4/4 foreign/no-context probes;
- `owner_agent_id` is not provider-selectable in the lifecycle schemas.

The reference adapter additionally rejects top-level owner/path selectors before transport, proves nested routing poison cannot redirect a write away from the trusted local store, and fails closed when a local store is opened with the wrong owner.

This is a trust-placement and API-contract result. It is not a universal cloud multi-tenancy proof and not a vulnerability claim about other memory products.

## Provenance-preserving deactivation

The accepted lifecycle evidence shows that both **correction** and **forget** retain the original record's source references, create one typed `corrects` / `forgets` link, transition the target to `superseded` / `forgotten`, and exclude the inactive target from ordinary recall.

This is a built-in lifecycle/audit contract. Other systems or applications can implement different history/provenance layers, so this checkpoint does not claim generic provenance or history is unique to OTA-Memory.

## Answer-time stale-evidence filtering

The public regression suite directly exercises three answer-time cases through the reference response controller and provider payload:

- correction: stale text is absent and replacement text is present;
- forget: forgotten text is absent, `records=[]`, and `explicit_empty=true`;
- supersession: stale text is absent and replacement text is present.

These tests prove the measured reference local-host path filters stale correction/forget/supersession evidence **before** the provider receives `memory_context`. They do not prove every external application or custom integration behaves identically.

## Scope limits

This checkpoint supports a narrow positioning statement: OTA-Memory treats memory as a host-controlled durable-owner and explicit-lifecycle boundary, not merely as a retrieval index. It does **not** establish universal retrieval superiority, universal product superiority, unique isolation/history/provenance, or end-to-end QA superiority.

Provider-real LongMemEval, LoCoMo, trigger/write-quality, and FAMA-style answer/cost gates remain separate measurements. No provider call, automatic-write expansion, runtime mutation, or new owner authority is introduced by this synthesis.
