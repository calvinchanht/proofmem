# M17 LongMemEval retrieval baseline

Status: measured retrieval evidence for Issue #90. This is **not** an end-to-end QA score and is not a claim that OTA-Memory is the best memory system.

## Frozen identity

- OTA-Memory source commit: `a6d6481e9e2a4a1289c35aced4ea90b10f3fd2f6`
- source tree: `00bc4b0982b7bc438a42f9508418577c0a26e301`
- development version: `0.1.83.dev0`
- stable live deployment release remains unchanged: `v0.1.82`
- LongMemEval upstream commit used to audit protocol semantics: `9e0b455f4ef0e2ab8f2e582289761153549043fc`
- dataset: `longmemeval_s_cleaned.json`
- dataset SHA-256: `d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442`
- dataset/license source: `xiaowu0162/longmemeval-cleaned`, MIT

The run uses LongMemEval's session-level corpus convention: one indexed item per session containing concatenated user turns. An `answer` session whose user turns contain no `has_answer=true` label is relabeled `noans`, matching the upstream runner. The metric functions `recall_any`, `recall_all`, and `nDCG` use the same definitions as upstream `src/retrieval/eval_utils.py`.

The cleaned-data reporting cohort contains 419 scored questions: 30 `_abs` abstention questions and 51 questions with no user-side target labels are excluded from retrieval aggregation, matching the current upstream runner behavior.

## OTA-Memory result

The benchmark indexes each question's sessions as explicit benchmark observations carrying session/timestamp source provenance and write audits. The benchmark setup batches these writes into one SQLite transaction per question to remove setup overhead; the actual query is the production `MemoryOperations.search_context` path. No LLM or embedding model is used.

| Metric | OTA-Memory |
| --- | ---: |
| recall_any@1 | 85.44% |
| recall_any@5 | 93.32% |
| recall_any@10 | 94.03% |
| recall_all@5 | **79.24%** |
| recall_all@10 | **80.43%** |
| nDCG_any@5 | **0.8549** |
| nDCG_any@10 | **0.8590** |
| retrieval p50 | **28.96 ms** |
| retrieval p95 | **65.07 ms** |

Retrieval metrics reproduced exactly across the pre-commit and clean-commit full runs. Latency changed with host load, so latency is reported only from the clean-commit run.

### By question type

| Type | n | recall_all@5 | recall_all@10 | recall_any@5 | nDCG_any@5 |
| --- | ---: | ---: | ---: | ---: | ---: |
| knowledge-update | 72 | **98.61%** | 98.61% | 100.00% | 0.9784 |
| multi-session | 121 | 64.46% | 65.29% | 95.87% | 0.8036 |
| single-session-assistant | 5 | 100.00% | 100.00% | 100.00% | 1.0000 |
| single-session-preference | 30 | 73.33% | 80.00% | 73.33% | 0.7087 |
| single-session-user | 64 | **100.00%** | 100.00% | 100.00% | 0.9922 |
| temporal-reasoning | 127 | 72.44% | 74.02% | 88.19% | 0.7935 |

The result has a clear failure shape rather than a universal win: knowledge updates and single-session facts are strong; multi-session aggregation and temporal reasoning are the main retrieval weaknesses.

## Same-host official flat-BM25 baseline

For a controlled first baseline, the LongMemEval upstream flat-BM25 algorithm was reproduced on the same dataset and benchmark host using `rank_bm25==0.2.2`, upstream's literal space-tokenization, user-turn session corpus, target relabeling, exclusions, and upstream `evaluate_retrieval` functions. The current host uses NumPy 2, while upstream still calls removed `np.asfarray`; the run used the semantics-preserving compatibility substitution `np.asarray(values, dtype=float)`.

| Metric | OTA-Memory | official flat-BM25 | OTA delta |
| --- | ---: | ---: | ---: |
| recall_any@5 | **93.32%** | 88.78% | **+4.54 pp** |
| recall_any@10 | **94.03%** | 92.60% | **+1.43 pp** |
| recall_all@5 | **79.24%** | 74.22% | **+5.01 pp** |
| recall_all@10 | 80.43% | **82.34%** | -1.91 pp |
| nDCG_any@5 | **0.8549** | 0.7715 | **+0.0834** |
| nDCG_any@10 | **0.8590** | 0.7939 | **+0.0651** |

This is a useful trade-off result, not a blanket victory. OTA-Memory ranks useful evidence more strongly in the small top-context window, but its query-coverage filter deliberately returns a bounded subset and can discard documents that plain BM25 would still expose at larger `k`. The effect becomes obvious at deep recall: OTA `recall_all@50` is 81.15%, while the same-haystack flat-BM25 baseline reaches 100% by returning the full session set.

For a web-chat system that injects a small bounded context packet, early ranking and compactness can matter more than deep recall. That hypothesis still needs end-to-end reader/QA and token-budget experiments; the current retrieval evidence alone does not prove it.

## Evidence artifacts

- per-question OTA rows: `evals/m17_longmemeval_retrieval_rows_v1.jsonl`
  - SHA-256 `ce603b497758ed897085b9ef18188d13931a747847a8c31f945d12048a1d9e18`
- OTA aggregate: `evals/m17_longmemeval_retrieval_summary_v1.json`
  - SHA-256 `24e390bce6d9355a8665dbcafb048b0afed904dd89c8655c120f8870809dacd0`
- same-host flat-BM25 aggregate: `evals/m17_longmemeval_official_bm25_summary_v1.json`
  - SHA-256 `9f25659cb38335ebdcc83c11d6499a0625af2452644eccb5cc377425668b4d29`
- combined machine-readable receipt: `evals/m17_longmemeval_retrieval_receipt_v1.json`

The 265 MB LongMemEval dataset is intentionally not committed. Reproduction downloads the current upstream cleaned dataset and verifies the exact dataset SHA before running.

## Reproduce OTA retrieval

```bash
python3 scripts/benchmark_longmemeval_retrieval.py \
  --dataset /path/to/longmemeval_s_cleaned.json \
  --output-jsonl /tmp/ota-longmemeval.jsonl \
  --summary-json /tmp/ota-longmemeval-summary.json
```

Verify the dataset SHA first. The benchmark is deterministic at the metric level; record the OTA source SHA/tree and output hashes for every published run.

## What this result does not establish

- It is not end-to-end LongMemEval answer accuracy.
- It does not test the 30 abstention questions; retrieval has no answer location for those by design.
- It does not yet compare a pinned OTA run against pinned Mem0 OSS, Graphiti OSS, Letta, or other current public memory implementations on the same host.
- It does not measure explicit-write precision/recall, stale-memory reuse, supersession/forgetting adherence, cross-owner attacks, or host trigger precision; those belong to the lifecycle/governance tracks.
- It does not prove that the current query-coverage filtering trade-off is optimal.

## Research implication

The first external-standard result supports a narrower hypothesis: OTA-Memory can deliver strong **top-context evidence ranking** with a local, no-embedding retrieval path, while its existing product discipline provides explicit write/update/forget semantics, provenance, owner isolation, correct-empty/no-op behavior, and rollback/doctor operations that retrieval-only benchmarks do not score.

The paper-worthy question is therefore multi-objective: whether that governed lifecycle can retain competitive end-to-end utility at a small context/operational footprint while materially improving stale-state, write-hygiene, isolation, and recovery behavior. That remains to be measured.
