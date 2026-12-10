# M17 pinned Mem0 oracle-state comparator

Status: comparator harness groundwork for Issue #90. This is **not** a full Mem0 comparative benchmark result.

## Why this comparator exists

The accepted OTA-Memory Memora result isolates explicit lifecycle-state correctness from extraction, retrieval, and answer generation. A fair control therefore needs to ask whether a current OSS competitor can also preserve current state and remove stale state when the intended mutation is already known.

For Mem0, that means using the released explicit state API rather than pretending its normal automatic-extraction path is equivalent to OTA's oracle-transition component benchmark.

## Pinned identities

- OTA-Memory baseline before this harness: `ba70d380ce600eac8ee4067f6d75a4b1407830bc`.
- Mem0 Python release: `v2.0.18`, commit `c427a453a89c5a3fee73cdb2e4c4df6a651e1692`.
- Mem0's release-pinned `memory-benchmarks` submodule: `4b61c5d31b9c668a12b4f5e78064248a02c82d2b`.
- Memora dataset/protocol source: `a6493188efc836d6511ed5e4163fe3ba87da30ff`.

## Why the normal Mem0 OSS benchmark is a separate track

Mem0's official benchmark suite documents the normal OSS path as a self-hosted Mem0 server with Qdrant. Its default memory ingestion uses OpenAI for fact extraction and embeddings; the suite also supports fully local model configurations such as Ollama. This benchmark host currently has neither Docker nor Ollama installed.

That is not a reason to compare OTA against an incomplete Mem0 setup. End-to-end Mem0 extraction/retrieval/answer evaluation should wait until the exact extraction model, embedding model, vector store, answerer, judge, and hardware path can be pinned apples-to-apples.

## Executable state-only path

Pinned Mem0 `v2.0.18` exposes the exact lower-level operations needed for a component control:

- `Memory.add(..., infer=False)` stores the supplied memory without LLM fact extraction;
- `Memory.update(memory_id, ...)` replaces the current value for one memory id;
- `Memory.delete(memory_id)` removes the memory;
- Qdrant supports an embedded local filesystem `path` rather than requiring a server;
- FastEmbed is a supported local embedder.

`scripts/benchmark_mem0_memora_oracle_state.py` reuses OTA's accepted Memora annotation/scoring code while adapting the mutation backend to those Mem0 APIs. The harness intentionally lazy-loads Mem0 so normal OTA-Memory CI does not acquire a competitor dependency.

Comparator configuration:

- memory inference: disabled (`infer=False`);
- vector store: local-path Qdrant;
- embedder: FastEmbed `BAAI/bge-small-en-v1.5`, 384 dimensions;
- LLM client: constructed by Mem0 but never invoked on the `infer=False` path;
- telemetry: explicitly disabled with `MEM0_TELEMETRY=False`;
- Mem0 home/config: isolated under a temporary `MEM0_DIR` set **before Mem0 import**;
- scoring: current/stale state by exact memory id/body, not retrieval ranking.

The embedding model is operational rather than a quality variable in this component benchmark because no semantic retrieval score is used.

## Provider-real competitor smoke

An isolated `/tmp` environment installed exact Mem0 `v2.0.18` plus FastEmbed without changing the benchmark project's virtualenv. FastEmbed's first model initialization fetched the public `BAAI/bge-small-en-v1.5` files from Hugging Face without authentication; inference and vector storage then ran locally. The state-only result therefore does not depend on a managed inference/vector service, but a fresh host needs network access once to acquire the embedding model unless it is pre-cached.

The final corrected smoke replayed the complete first sorted Memora persona-period (`weekly/academic_researcher`) before scoring one question:

- 158 source sessions;
- 68 benchmarked memory sessions;
- 68 explicit Mem0 mutations;
- `synthetic_preconditions=0`;
- 23 current memory records at evaluation;
- sampled current targets: 5/5 present;
- sampled stale targets: 0/7 leaked;
- clean-current-state: true;
- deleted-memory hiding: true;
- same-snapshot append-only stale leakage: 7/7.

The run used exact Mem0 commit `c427a453a89c5a3fee73cdb2e4c4df6a651e1692`, version `2.0.18`, and exact Memora commit `a6493188efc836d6511ed5e4163fe3ba87da30ff`.

Optional spaCy components were not installed and emitted warnings only. They are outside the state-only claim; installing them merely to silence warnings would broaden the dependency surface without changing the tested operations.

## Self-review findings

Two harness defects were found before acceptance:

1. The first draft tracked every historical updated body as an "inactive version" and could falsely fail if a memory legitimately returned to an older value. The corrected harness validates the current body directly, scores stale evidence from Memora annotations, and uses the inactive-record check only for truly deleted ids.
2. The first smoke imported Mem0 before setting an isolated `MEM0_DIR`, so Mem0 created `$HOME/.mem0/config.json`. That operation-owned residue was removed. The harness now sets a temporary Mem0 home before import; the final smoke verified `$HOME/.mem0` remained absent throughout and after execution.

These were comparator-harness defects, not OTA or Mem0 product failures.

## Stratified pilot result

The first smoke established that the comparator was executable. The next bounded run used the committed selective-case harness at OTA-Memory `963f195b0d7648d4d07ebafeaaf25e7edd58d8ee` and exact selectors `weekly/sales_manager` plus `monthly/content_writer`. The pinned external identities remained Mem0 `v2.0.18` / `c427a453a89c5a3fee73cdb2e4c4df6a651e1692` and Memora `a6493188efc836d6511ed5e4163fe3ba87da30ff`.

The two cases cover:

- 20 remembering/recommending questions;
- 791 source sessions;
- 310 annotated memory sessions;
- 314 explicit Mem0 state mutations after four calendar-expiry deletes;
- `synthetic_preconditions=0`;
- 103 current evidence leaves;
- 93 stale evidence leaves.

Result:

- current leaves: **103/103 present** (`current_leaf_recall=1.0`);
- stale leaves: **0/93 leaked** (`stale_leaf_leakage=0.0`);
- clean-current-state questions: **20/20**;
- deleted/inactive ids hidden: **20/20**;
- same-snapshot append-only control: **93/93 stale leaves leaked** (`1.0`).

The committed evidence bundle is:

- `evals/m17_mem0_oracle_state_pilot_rows_v1.jsonl`;
- `evals/m17_mem0_oracle_state_pilot_summary_v1.json`;
- `evals/m17_mem0_oracle_state_pilot_receipt_v1.json`;
- validator `scripts/validate_m17_mem0_oracle_state_pilot.py`.

The result was first seen on the exploratory worktree and then reproduced from committed source with identical aggregate metrics. One hygiene defect was caught during self-review: a separate pre-run `import mem0` version/path probe omitted `MEM0_DIR` and recreated `$HOME/.mem0/config.json`; its timestamp tied it to that verification operation, it was removed, and absence was reverified. The benchmark process itself sets a temporary `MEM0_DIR` before importing Mem0, and both pinned external checkouts remained clean.

## Interpretation and next measurement

This pilot materially weakens a simple differentiation claim: **oracle-fed explicit update/delete stale-state suppression is not a unique OTA-Memory edge.** Pinned Mem0 matches OTA's clean current/stale state on this stratified component while the append-only ablation fails strongly. A public argument that "OTA wins because competitors cannot update or delete old memory" would not be supported by this evidence.

The stronger OTA hypothesis remains the combined boundary: owner-bound isolation, provenance, explicit write governance, correction/forget contracts, correct-empty/no-op behavior, bounded host-driven context injection, rollback/recovery, and durable operational continuity. Those properties need either direct competitor capability evidence or an end-to-end benchmark that exercises them; they should not be inferred from this state-only result.

Do not launch the 10,692-operation full Mem0 component matrix merely to turn this pilot into a larger perfect score. The current result is already sufficient to answer the state-transition question for two deliberately different pressure profiles, and a full oracle-state sweep would add cost without testing extraction/retrieval/answer quality. Higher-value next work is an apples-to-apples end-to-end track or a governance/isolation comparison. The exact Memora Track-2/FAMA path remains provider-credential/execution-boundary gated and must not be silently substituted with a different judge/model path.
