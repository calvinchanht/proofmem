# M17 provenance-retention comparison

Status: bounded comparative evidence for Issue #90. This is a lifecycle/audit-surface comparison, **not** a security-vulnerability score or an end-to-end memory benchmark.

## Why this comparison matters

The pinned Mem0 oracle-state pilot showed that explicit update/delete correctness is not unique to OTA-Memory, and the owner-boundary comparison identified host-enforced stable agent ownership as a stronger differentiation axis. The next question is what evidence survives when a durable memory is corrected or forgotten.

For autonomous web-chat agents, deactivation is not only a retrieval concern. Audit-heavy workflows may need to answer where a memory came from, which claim or content object supported it, and which explicit lifecycle action made it inactive without re-exposing stale state to recall.

## Pinned identities and fixture

OTA probe source is commit `5b6a2cb41fd59c7c6c6ec208bc5674bcf29e63fc`, tree `c0b309a1d1bca42676ddf9a7de8adc9a15d74ac6`.

Pinned Mem0 OSS:

- Python version `2.0.18`;
- commit `c427a453a89c5a3fee73cdb2e4c4df6a651e1692`;
- local Qdrant + FastEmbed configuration;
- no managed inference call and an isolated temporary `MEM0_DIR`.

The same arbitrary source fixture fields are used for the comparison: `source_uri`, `claim_id`, and `content_sha256`.

Evidence:

- probe: `evals/m17_provenance_retention_probe_v1.json`;
- comparison receipt: `evals/m17_provenance_retention_comparison_receipt_v1.json`;
- validator: `scripts/validate_m17_provenance_retention_comparison.py`.

## OTA-Memory result

Two isolated OTA lifecycle cases begin with one observation whose source `external_refs` contain all three arbitrary source fields.

After explicit correction:

- the original target becomes `superseded`;
- its source refs remain present and byte-for-byte equivalent at the structured-data level;
- one explicit `corrects` lifecycle link targets that original record;
- the inactive target is excluded from normal recall.

After explicit forget:

- the original target becomes `forgotten`;
- its source refs remain present and unchanged;
- one explicit `forgets` lifecycle link targets that original record;
- the inactive target is excluded from normal recall.

The measured behavior is therefore a provenance-preserving tombstone/link model: stale content is hidden from ordinary context eligibility while its durable source evidence and lifecycle relationship remain queryable in the local store.

## Pinned Mem0 OSS result

The Mem0 control stores the same source fields as active record metadata. The real probe confirms:

- all three source fields are present on the active memory after add;
- all three remain on the active record after `update(memory_id, ...)`;
- `delete(memory_id)` removes the active record, so `get(memory_id)` returns no record afterward;
- built-in `history(memory_id)` reports the expected `ADD`, `UPDATE`, `DELETE` sequence;
- history rows retain useful event/text timestamps plus `actor_id` and `role` fields;
- the probed arbitrary source fields are not present in those built-in history rows after deletion.

A second real run from the committed probe source produced a byte-identical probe artifact (`b13c8b9832f589954ebb4361109b01e969dbe8de67d0aa73a2cf0247a5ecd492`), and no `$HOME/.mem0` residue remained.

## Interpretation

For the tested built-in surfaces, OTA-Memory retains arbitrary source provenance on the deactivated durable record and also records an explicit correction/forget relationship, while keeping the inactive target out of normal recall. Pinned Mem0 preserves arbitrary metadata while the record is active, but its probed built-in post-delete history does not carry those arbitrary source fields.

This makes **provenance-preserving lifecycle deactivation** a second plausible OTA differentiation axis alongside **host-enforced agent ownership**. The two properties combine naturally: the host controls whose durable memory is being changed, and the store preserves why the old record existed and how it became inactive.

## Current OTA refresh after durable-owner attribution

Public-export v7 changes only OTA local observation/event/link actor attribution: inside an already owner-checked SQLite transaction, the adapter now records the durable bound store owner rather than falling back to a legacy identity when `MemoryOperations` was constructed without an explicit owner. Because that code change touches `adapter_local.py`, the original comparison validator now replays its source hashes from accepted v1 commit `5b6a2cb41fd59c7c6c6ec208bc5674bcf29e63fc` instead of requiring today's checkout to match historical bytes.

The v2 refresh re-probes the **OTA side** at exact source `5298702c58d5aa352380d417b2bbbf4c46f8c173` and confirms the same correction/forget provenance-retention behavior: source refs survive unchanged, one typed lifecycle link records each action, the target gets the expected inactive review state, and inactive text stays out of recall. The pinned Mem0 `2.0.18` evidence is inherited byte-for-byte from accepted v1 rather than rerun, because the v7 delta does not change the competitor fixture or comparison question. This inheritance is explicit in the receipt and protected by hashes of the accepted v1 receipt/probe.

Evidence:

- current OTA probe: `evals/m17_provenance_retention_ota_probe_v2.json`;
- v2 comparison receipt: `evals/m17_provenance_retention_comparison_receipt_v2.json`;
- builder: `scripts/build_m17_provenance_retention_comparison_v2.py`;
- validator: `scripts/validate_m17_provenance_retention_comparison_v2.py`.

This refresh is evidence continuity, not a new Mem0 benchmark run or a stronger competitor claim.

## Limits

Keep the claim narrow:

- this does **not** claim Mem0 applications cannot copy provenance into another database, audit log, or wrapper before deletion;
- this does not evaluate Mem0's managed service or any application-specific retention layer;
- Mem0 history still preserves meaningful event/text, timestamp, actor, and role fields;
- OTA's local SQLite provenance is not proof of universal cloud compliance, immutability, or tamper resistance;
- this does not measure extraction quality, retrieval ranking, answer quality, latency, or user-perceived usefulness.

The next useful comparative work should test explicit-write governance and operational recovery/continuity, then combine only independently measured axes into the eventual open-source positioning. The exact Memora Track-2/FAMA provider path remains separately credential/execution-boundary gated.
