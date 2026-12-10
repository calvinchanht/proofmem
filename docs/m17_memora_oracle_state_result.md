# M17 Memora oracle-transition lifecycle result

Status: accepted evidence candidate for Issue #90, pending repository validation and hosted CI.

## Question

Can OTA-Memory's explicit lifecycle keep the current state visible while preventing superseded, deleted, or expired state from remaining eligible when the intended memory mutation is already known?

This is deliberately narrower than Memora's end-to-end FAMA evaluation. It isolates the state/lifecycle layer from extraction, retrieval ranking, answer generation, and LLM judging.

## Reproducible boundary

- OTA-Memory benchmark source: `d1289b3b70b981d97b35fbc2aca212ae35811b30`, tree `ee6d2ed5277cc1da3b442b0f2a0c91a5cd82aa82`.
- Benchmark script: `scripts/benchmark_memora_oracle_state.py`, SHA-256 `c423b8a09f0f7691452b4adef38d736bb186619004104bf7d0a35f5bcdc03559`.
- Memora: `geniesinc/Memora` commit `a6493188efc836d6511ed5e4163fe3ba87da30ff`, tree `2190343c1b7b34911af1067b6f2e3cddd81477f6`, Apache-2.0.
- Included task classes: `remembering` and `recommending` across weekly, monthly, and quarterly periods for all ten released personas.
- Excluded: `reasoning`, plus the reader-oriented food-expense, step-tracker, and goal state classes.
- No LLM extraction, reader, or judge is used. Released Memora operation annotations provide the intended add/update/delete transitions.

Each relevant session is replayed through production `memory.commit_turn` explicit candidates into an isolated owner-bound SQLite store. Updates use typed supersession; deletes and deterministic calendar expiry use explicit forget. The benchmark separately records an append-only ablation that receives the same snapshots but never deactivates stale state.

## Result

Across **400** end-of-period questions, **3,360** current evidence leaves, and **2,981** stale evidence leaves:

| Metric | OTA lifecycle | Append-only ablation |
| --- | ---: | ---: |
| Current-leaf recall | **100.00%** | not separately penalized; receives the same snapshots |
| Stale-leaf leakage | **0.00%** | **99.8658%** |
| Clean current-state question rate | **100.00%** | not the target of this ablation |
| Inactive-record hiding rate | **100.00%** | N/A |

The replay processed 27,614 source sessions. Of these, 10,591 sessions belong to the benchmarked memory-state classes. OTA executed 10,692 lifecycle commits: the 10,591 annotated memory mutations plus 101 deterministic calendar-expiry forgets. `synthetic_preconditions=0`, so the accepted run did not need to fabricate predecessor state to make an update/delete succeed.

By task type:

| Task | Questions | Current targets | Stale targets | OTA stale leakage | Append-only stale leakage |
| --- | ---: | ---: | ---: | ---: | ---: |
| Remembering | 200 | 2,038 | 1,052 | **0.00%** | 99.6198% |
| Recommending | 200 | 1,322 | 1,929 | **0.00%** | 100.00% |

## Self-review and negative result

The first complete harness at commit `7ad8f7eaceee7435b825c7fb073a92134f556471` appeared to show OTA stale-leaf leakage of **2.0798%** and a clean-current-state rate of **89.25%**. Review showed this was an evaluator defect, not a lifecycle failure: content-document stale targets were represented as untyped scalar values, so a value removed from one proposal or email could be falsely counted as leaked when the same value legitimately remained in a different document.

Commit `d1289b3b70b981d97b35fbc2aca212ae35811b30` fixed the evaluator by typing content evidence with its entity and field and added a cross-entity regression test. No OTA lifecycle semantics changed. The corrected complete run is the evidence reported here.

This correction matters for research integrity: benchmark defects are treated as defects in the benchmark rather than converted into product claims.

## What this proves

The run supports a narrow claim: **given the intended explicit mutation, OTA-Memory's production lifecycle can maintain current state and suppress obsolete state across a large annotated add/update/delete stream without requiring synthetic predecessor repairs.** The append-only ablation demonstrates that Memora's scenarios contain substantial stale-state pressure; simply accumulating snapshots would leave nearly all stale evidence present.

This directly supports Issue #90's lifecycle/governance hypothesis around explicit writes, supersession, forgetting, and stale-state suppression.

## What this does not prove

It does **not** establish Memora FAMA, end-to-end QA quality, write-trigger precision/recall, extraction quality, retrieval ranking, answer quality, or superiority to Mem0, Graphiti, Letta, Memora's reported agents, or any other system. The oracle annotations tell the harness what mutation should occur.

A comparative claim requires an apples-to-apples path in which each system receives the same conversational inputs and is evaluated with the same reader/judge or another clearly equivalent state criterion. The public paper/OSS story should continue to report this result as a lifecycle-state component, not as a competitor leaderboard score.

## Artifacts

- `evals/m17_memora_oracle_state_rows_v1.jsonl`
- `evals/m17_memora_oracle_state_summary_v1.json`
- `evals/m17_memora_oracle_state_receipt_v1.json`
- `scripts/validate_m17_memora_oracle_state.py`

The validator recomputes aggregate metrics from all 400 rows, verifies artifact/script hashes, checks the pinned Memora and OTA identities, and rejects scope or ingestion drift.
