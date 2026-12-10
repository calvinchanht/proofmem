# Comparative web-chat memory benchmark and research plan

Status: active research under Issue #90.

## Claim discipline

OTA-Memory must not claim to be the best web-chat/agent memory system until a reproducible apples-to-apples evaluation supports that statement.

Current OTA-Memory evidence is strong for lifecycle correctness, owner isolation, explicit writes, conformance, rollback, and real-host adoption. Issue #90 now adds an external-standard **LongMemEval retrieval-only** baseline, the text-free LoCoMo OTA retrieval component, and same-host BM25 controls. The LoCoMo control is a measured retrieval non-edge: raw flat BM25 slightly beats OTA on all-evidence recall while OTA has only a tiny top-5 first-hit ordering advantage. It is still **not yet** an apples-to-apples end-to-end QA comparison against pinned Mem0 OSS, Graphiti OSS, Letta, or other current public systems.

The initial research hypothesis is narrower and more defensible:

> OTA-Memory may have an advantage as a trustworthy local-first web-chat continuity control plane, especially when utility is scored together with memory hygiene, stale-state handling, explicit write discipline, provenance, isolation, correct abstention, and operational recoverability.

That hypothesis must be tested and may be falsified.

## Public benchmark landscape (2026-08 snapshot)

Numbers below are vendor/paper-published reference points, **not OTA-Memory comparative proof**. Exact independent reproductions must pin implementation versions, model, judge, prompt, dataset revision, hardware, and retrieval budget.

| System / source | Published result | Important caveat |
| --- | --- | --- |
| Zep / Graphiti research page | LoCoMo 94.7% (1,459/1,540), p95 retrieval 155 ms, median 5,760 context tokens; LongMemEval 90.2% (451/500), p95 162 ms, median 4,408 tokens | Vendor-published Zep methodology uses GPT-5.4 reader/judge and multi-scope retrieval. Do not assume identical results from the OSS Graphiti library without reproduction. |
| Mem0 2026 research/blog | LoCoMo 92.5%, ~6,956 mean tokens/query; LongMemEval 94.4%, ~6,787 mean tokens/query; BEAM 1M 64.1%, BEAM 10M 48.6% | Vendor-published. Mem0 says the token-efficient algorithm is available in platform and OSS, but our comparison must run a pinned OSS path separately from any managed path. |
| Letta filesystem LoCoMo experiment | 74.0% LoCoMo with GPT-4o-mini and filesystem/search tools | Letta explicitly argues LoCoMo alone can reward harness/tool behavior and is insufficient for agentic memory. Letta's separate leaderboard evaluates memory read/write/update behavior. |
| LongMemEval paper | 500 curated questions testing extraction, multi-session reasoning, temporal reasoning, knowledge updates, and abstention; sustained-history settings expose roughly a 30% accuracy drop in evaluated assistants/long-context systems | Strong first public benchmark because knowledge update and abstention map directly to OTA-Memory semantics. |
| EverMemBench (2026) | 1M+ token, multi-party/multi-group benchmark; reports severe multi-hop and memory-awareness limitations | Useful later stress benchmark; higher integration cost than LoCoMo/LongMemEval. |
| BEAM (2025/2026) | Up to 10M-token coherent conversations and 2,000 questions | Useful scale benchmark after basic correctness is established. |
| MemTrace (2026) | Shows pooled final accuracy hides age/update/evidence-use failures; retrievable evidence is often present even when final answers fail | Strong motivation to measure evidence use, not retrieval alone. |
| Memora / FAMA (2026) | Penalizes use of obsolete/invalidated memories and reports frequent stale-memory reuse across memory agents | Directly relevant to OTA-Memory correction/supersession semantics. |
| GateMem (2026) | Joint utility, access control, and active forgetting benchmark for multi-principal shared-memory agents | Important governance comparison. OTA-Memory intentionally avoids shared-store authority, so we should adapt the evaluation without pretending to be a shared-memory product. |
| InMind (2026) | Required memory in context yields 84.0% on indirect queries, while six retrieval systems reach at most 14.4% when the memory must be surfaced by query-conditioned retrieval | Important negative test for any retrieval architecture, including OTA-Memory's host-owned query-triggered recall. |

Primary source identifiers:

- LoCoMo: arXiv:2402.17753.
- LongMemEval: arXiv:2410.10813.
- Mem0: arXiv:2504.19413 plus 2026 Mem0 research updates.
- BEAM: arXiv:2510.27246.
- EverMemBench: arXiv:2602.01313.
- MemTrace: arXiv:2606.17328.
- Memora: arXiv:2604.20006.
- GateMem: arXiv:2606.18829.
- InMind: arXiv:2607.24368.

## Existing OTA-Memory evidence

These are real project facts but should not be confused with public benchmark accuracy:

- owner-isolation fixtures in Issue #79: 4/4 useful-recall fixtures, 4/4 clean-empty fixtures, 12/12 foreign-owner attempts failed closed, cross-owner leakage=0;
- accepted local real-adopter lifecycle: zero implicit begin-turn writes, explicit candidate-only commit, exact replay with zero duplicate durable effect, useful recall, foreign-owner fail-closed behavior;
- M16 local-first web-chat integration reached terminal `ready` with exact-three provider discovery, compact decision packets, owner-bound conformance, telemetry contracts, operations/rollback guidance, and 54 focused final-slice tests;
- M17 external three-agent formal rollout/acceptance is GREEN on the frozen v0.1.79 cohort;
- natural #84 daily use exposed a real oversized top-record recall failure after v0.1.81; #87 fixed it and v0.1.82 reproduced the exact failing query successfully under the provider-real lifecycle path;
- stable v0.1.82 has source/hosted/immutable-release validation, release checklist, owner doctor, fresh lifecycle conformance, rollback backup, and provider-real no-op write-path evidence.

These show engineering discipline and several safety properties. Issue #90 now adds the first standard public-dataset retrieval measurement, but end-to-end QA and cross-system OSS reproduction still remain.

## First measured external-standard result

On LongMemEval-S cleaned (dataset SHA-256 `d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442`), exact source `a6d6481e9e2a4a1289c35aced4ea90b10f3fd2f6`, OTA-Memory scored the 419 questions retained by the current upstream retrieval-reporting boundary after 30 abstention and 51 no-user-target exclusions.

- session `recall_all@5`: **79.24%**;
- session `recall_all@10`: **80.43%**;
- session `recall_any@5`: **93.32%**;
- session `recall_any@10`: **94.03%**;
- `nDCG_any@5`: **0.8549**;
- clean-run retrieval latency: p50 **28.96 ms**, p95 **65.07 ms**;
- knowledge-update `recall_all@5`: **98.61%**;
- multi-session `recall_all@5`: **64.46%**;
- temporal-reasoning `recall_all@5`: **72.44%**.

A same-host reproduction of LongMemEval's upstream flat-BM25 session baseline scored `recall_all@5=74.22%`, `recall_all@10=82.34%`, and `nDCG_any@5=0.7715`. OTA therefore improved top-5 all-evidence recall by **+5.01 percentage points** and nDCG@5 by **+0.0834**, while losing **1.91 points** at recall_all@10 and much more at deep recall because product query-coverage filtering deliberately returns a smaller candidate set.

This is evidence for a **small top-context ranking/compactness trade-off**, not evidence that OTA-Memory is universally the best retriever. See `docs/m17_longmemeval_retrieval_result.md` and the machine-readable `evals/m17_longmemeval_retrieval_receipt_v1.json`.

### LoCoMo same-host flat-BM25 control

The accepted LoCoMo OTA retrieval component now has a same-host raw FTS5/BM25 ablation over the identical **1,530** text-free scored questions and session corpus. The control keeps the same SQLite FTS5 `porter unicode61` index and removes OTA semantic expansion, product reranking, query-coverage filtering, and fallback search.

The result is a useful negative finding rather than a retrieval win. Flat BM25 scores **76.86%** recall_all@5 versus OTA **76.47%** (+0.39 pp) and **85.75%** recall_all@10 versus OTA **85.10%** (+0.65 pp). OTA is slightly better on recall_any@5 (**88.69%** versus 88.56%) and nDCG_any@5 (**0.7800** versus 0.7797), but the aggregate differences are tiny. Paired recall_all@5 has **1,506 ties, 15 BM25 wins, and 9 OTA wins**. The largest difference is category-1 multi-evidence recall_all@5, where BM25 is **32.14%** versus OTA **28.21%**.

The control is also much cheaper at the retrieval-component layer: run-1 p50 is **2.09 ms** at limit 5 and **2.11 ms** at limit 10, versus OTA **45.35 ms** and **59.84 ms**. OTA returns fewer sessions on average, reflecting its extra filtering and provenance-bearing snippet work, but the control does not show that those extra layers buy a material LoCoMo retrieval advantage.

Conclusion: do **not** market OTA-Memory as having a smarter retriever than simple BM25 on LoCoMo. The stronger surviving hypothesis is the multi-objective lifecycle/trust contract around retrieval: host-owned durable-owner authority, explicit candidate-only writes, typed provenance-preserving lifecycle deactivation, fail-closed isolation, and low operational dependency. `competitor_comparison_performed=false` and `reader_qa_performed=false` remain important scope limits; raw BM25 is a control, not an external memory product.

### Comparative claim-matrix checkpoint

The accepted comparative claim matrix remains **4 supported / 4 falsified / 5 unmeasured**. All 13 claim statuses and all four major gates are unchanged; later operational-footprint evidence strengthens only the existing target-use-case-alignment and small-local-operational-surface claims. Requirements alignment still does **not** become a best-product conclusion.

Four attractive stories remain falsified and must not reappear in public positioning: universal retrieval superiority, unique stale-state suppression, unique generic provenance/history, and unique server-side isolation. The remaining unmeasured claims still collapse into four major gates: LongMemEval same-reader/same-judge QA, LoCoMo end-to-end comparability, real host-trigger/write/candidate-content precision, and consolidated FAMA-style answer-use plus recovery/latency/token/cost evidence.

The smallest next answer-time gate remains LongMemEval reader QA because its 500-question control/candidate packet, all 30 abstention questions, and result validator are already frozen. The operational evidence does not reduce that gate count: `universal_best_claim_supported=false` and `best_fit_for_target_use_case_conclusion_supported=false` remain the correct evidence state.

### Operational-footprint checkpoint

The surviving "small operational surface" hypothesis now has a pinned source-contract comparison instead of relying only on OTA self-description. At the exact M17 comparison revisions, declared mandatory direct dependency counts are **OTA 0 / Graphiti 7 / Mem0 8 / Letta 69**. OTA therefore has the **smallest declared mandatory direct dependency surface** in this pinned comparison, with a seven-dependency gap to the next-smallest package. Claim-matrix v2 rebinds this accepted result into the existing operational-surface and target-alignment claims while keeping the supported/falsified/unmeasured counts unchanged.

The source-level caveats matter. The pinned source revisions are Graphiti `021d3a57d511f21b10adaf7fa923bd5c1fce5e9d`, Mem0 `c427a453a89c5a3fee73cdb2e4c4df6a651e1692`, and Letta `1131535716e8a31c9a437f8695e25ac98f203a24`; the comparison counts each project's declared mandatory direct package dependencies at those revisions. Mem0 defaults to Qdrant but its Qdrant configuration can use an embedded local path; our accepted state-only control already used embedded Qdrant plus FastEmbed. Graphiti defaults to Neo4j plus OpenAI LLM/embedder/reranker clients when custom implementations are not supplied, but alternative drivers/clients are supported. Letta ships a much broader agent/server product and supports both SQLite-oriented local and PostgreSQL-oriented server paths. The result therefore supports a **distribution/maintenance-surface distinction**, not a universal TCO, service-topology, latency, feature-breadth, or quality edge. The public-neutral reproduction pack is `docs/operational_footprint.md`, `evals/operational_footprint_v1.json`, and its offline validator/test; it does not depend on private Git history.

## First lifecycle-state result

The next #90 measurement uses Memora's released operation annotations to isolate lifecycle-state correctness from extraction and answer generation. Exact OTA source `d1289b3b70b981d97b35fbc2aca212ae35811b30` replayed the `remembering` and `recommending` state stream from pinned Memora commit `a6493188efc836d6511ed5e4163fe3ba87da30ff` through production `memory.commit_turn` candidates.

Across 400 questions, 3,360 current evidence leaves, and 2,981 stale evidence leaves, OTA retained **100% current-leaf recall**, produced **0% stale-leaf leakage**, and hid inactive records on **100%** of questions. An append-only ablation receiving the same oracle snapshots leaked **99.8658%** of stale evidence. The replay executed 10,692 lifecycle commits over 10,591 memory sessions, including 101 deterministic calendar-expiry forgets, with `synthetic_preconditions=0`.

This is intentionally **not Memora FAMA** and not a competitor leaderboard result. The oracle tells the harness which mutation should occur, so the result measures the explicit lifecycle/state machine rather than trigger precision, extraction, retrieval, or answer quality. The earlier harness revision initially reported 2.08% stale leakage because identical scalar values in unrelated content documents were conflated; `d1289b3` typed content targets by entity/field and eliminated that evaluator artifact without changing OTA lifecycle semantics. See `docs/m17_memora_oracle_state_result.md` and `evals/m17_memora_oracle_state_receipt_v1.json`.

### Memora FAMA protocol characterization

The pinned Memora release is now source-characterized before any OTA answer-use run. Its 30 persona-period files contain **600 questions**, **2,947 memory-presence criteria**, and **3,468 forgetting-absence criteria**. **396 questions** have at least one forgetting criterion and are therefore pre-identifiable as a stale-pressure subset. The released Track-2 protocol can make one `gpt-4o-mini` reader call per question at temperature 0.7, then independently sends all **6,415** criteria to three judges (`openai/gpt-4.1`, `anthropic/claude-haiku-4.5`, `google/gemini-2.5-flash`) for majority vote. Empty retrieval skips the reader call and uses a local fallback answer, so the fixed full-corpus footprint is **19,245 judge calls** plus **0–600 reader calls**, or **19,245–19,845 provider calls per memory system**. The write-quality benchmark remains separate, and no provider execution occurs in this characterization. See `docs/m17_memora_fama_protocol_characterization.md` and `evals/m17_memora_fama_protocol_characterization_v1.json`.

The lower-call OTA prompt/result protocol is now frozen as `m17-memora-fama-prompt-result-protocol-v1`. It preserves all 600 questions and the 396-question stale-pressure subset, fixes exact provider-neutral reader/judge prompt bytes and a criterion-level result schema, and uses one reader plus one structured judge call per question for **1,200 provider calls per arm**. It also closes the earlier reasoning-state ambiguity without leaking evaluator ground truth: the pinned 27,614-session corpus contains **4,055 food-expense**, **1,270 step**, and **572 goal** reasoning-state records (**5,897 total**). Food/step events are add-only, but the goal annotations' top-level `operation=add` masks **146 effective adds / 426 effective updates** in `operation_details.actual_operation`; the protocol preserves that event history instead of flattening updates into adds. Because the accepted OTA oracle-state harness did not model these reasoning-only classes, all **200 reasoning questions use the same scorer-clean oracle event-history policy in both arms** and are reader/judge coverage rather than lifecycle evidence. The **400 remembering/recommending questions** remain the arm-distinguishing state-sensitive subset; primary paired deltas use that subset plus the 396-question stale-pressure metrics. Memora's derived `memory_evidence`, `forgetting_evidence`, expected answers, and evaluation aggregates remain scorer-only. The artifact is explicitly an **OTA oracle-state FAMA same-reader/same-judge adaptation**, not Table-3 equivalence, retrieval superiority, or automatic-write quality, and it does not authorize provider execution until the exact state-to-context packet builder and one fixed reader/judge execution identity are validated. See `docs/m17_memora_fama_prompt_result_protocol.md` and `evals/m17_memora_fama_prompt_result_protocol_v1.json`.

The exact two-arm reader context packet is now frozen as `m17-memora-fama-context-packet-v1`. It materializes **1,200 rows** (600 per arm) with no provider call and no truncation: all **200 reasoning memory contexts are byte-identical across arms**, while all **400 remembering/recommending pairs have different context hashes**. The fast source-bound simulator matches the accepted oracle-state accounting at 27,614 source sessions / 10,591 included state sessions / 2,039 final active records and was byte-compared with the real production lifecycle harness on bounded source replays, including the largest 2,011-session persona-period. The external full-row JSONL is **77,362,652 bytes**, SHA256 `290a369e71a1d2bfaa66ae86a9267651aa9d8ffebc89e598f17dfee5c3d3f82b`; committed receipt `evals/m17_memora_fama_context_packet_v1.json` records zero forbidden ground-truth/derived context-key violations and reader-request sizes **845–296,011 bytes**. Full rows are deliberately kept outside the repository, and provider context-window fit remains unclaimed until one reader/judge execution identity is frozen. See `docs/m17_memora_fama_context_packet.md`.

### Pinned Mem0 control feasibility

The first pinned OSS control targets Mem0 Python `v2.0.18` at exact commit `c427a453a89c5a3fee73cdb2e4c4df6a651e1692`. Its exact `evaluation` gitlink is `mem0ai/memory-benchmarks@4b61c5d31b9c668a12b4f5e78064248a02c82d2b`, but source-bound characterization shows that documented LoCoMo OSS path is **not yet an exact v2.0.18 reproducible comparator**: the benchmark Docker service installs `mem0ai` from unpinned Git ref `feat/v3-pipeline`, uses `qdrant/qdrant:latest`, an undigested `python:3.12-slim` base plus lower-bounded packages, and by default downloads LoCoMo from upstream `main`. The runner also defaults to categories 1-4 only (**1,540 questions**, excluding all 446 adversarial questions), top-200 retrieval, OpenAI-backed extraction/embeddings, and separate GPT-5 answerer/judge calls. Its OSS client sends each historical session `timestamp`, but the pinned FastAPI `AddRequest` does not declare that field and the handler does not forward a timestamp to `Memory.add`, so the documented HTTP path does not source-bind the intended session-time signal end to end. Exact parent v2.0.18 source makes the version mismatch explicit: `Memory.add(..., timestamp=...)` immediately raises the OSS temporal-feature error because that parameter is platform-only and unsupported in OSS. A local dataset path can be supplied, but that alone does not pin the product stack, make v2.0.18 support the benchmark client's ingest-time contract, or align scoring with the frozen 1,986-question OTA protocol. Therefore no upstream Mem0 score is imported as apples-to-apples evidence. The exact comparator adaptation now freezes released Mem0 v2.0.18 itself. Its normal V3 inference path is additive-only: it uses existing memories for extraction context/deduplication but persists new ADD records, so the comparator transports each historical session time through generic `metadata.created_at` on those new records using UTC ISO-8601 derived from the same upstream UTC epoch seconds (`datetime.fromtimestamp(epoch, timezone.utc).isoformat()`). The separate public update API is not used; source review confirms that path preserves original `created_at` while setting `updated_at` from wall-clock time. The unsupported `timestamp=` parameter also remains unused, so this is **not** an official Mem0 temporal-feature claim or an upstream-benchmark-equivalence claim. Source-bound semantic defaults are Qdrant plus OpenAI `gpt-5-mini` extraction with temperature 0.1, top_p 0.1, and max_completion_tokens 2000, and `text-embedding-3-small`/1536 embeddings. Endpoint/host/collection transport remains outside this semantic configuration identity and must be isolated separately; exact `pyproject.toml` and `poetry.lock` bytes are retained as dependency identity. Scoring is aligned to the accepted 1,986-question protocol. The successor context-alignment contract resolves the unit mismatch without pretending extracted memories equal ranked sessions: Mem0 search uses the raw LoCoMo question, one isolated user id per conversation, top-200 at threshold 0.1 with native ranking, then the accepted same-reader scaffold receives the longest whole-memory prefix under a fixed **24,520 UTF-8 byte** context ceiling. That ceiling is the maximum context used by either accepted OTA/BM25 top-5 control across all 3,972 prompts; a rejected per-question OTA-derived budget would have unfairly forced Mem0 to zero context on five OTA retrieval failures. The fixed ceiling is therefore intentionally competitor-favorable, allows Mem0 more context than a control on individual questions, forbids memory truncation/skip and score/id leakage, and requires later reporting of actual context bytes/tokens. Provider execution and any Mem0 quality result remain absent. See `evals/m17_locomo_mem0_product_path_v1.json`, `evals/m17_locomo_mem0_comparator_v1.json`, and `evals/m17_locomo_mem0_context_alignment_v1.json`.

For the narrower oracle-state control, however, the released Mem0 API is executable locally without an LLM call: `Memory.add(..., infer=False)` plus explicit `update`/`delete`, embedded Qdrant, and FastEmbed. `scripts/benchmark_mem0_memora_oracle_state.py` adapts the accepted Memora state stream to that public surface with telemetry disabled and a temporary Mem0 home set before import; normal OTA CI lazy-loads Mem0 and therefore acquires no competitor dependency.

The first provider-real comparator smoke replayed all 68 benchmarked mutations from `weekly/academic_researcher` (158 source sessions) before scoring one question: `synthetic_preconditions=0`, 5/5 current leaves present, 0/7 stale leaves leaked, deleted-memory hiding true, and the same-snapshot append-only control leaked 7/7 stale leaves. A subsequent committed-source stratified pilot then ran `weekly/sales_manager` plus `monthly/content_writer`: 20 questions, 791 source sessions, 310 annotated memory sessions, 314 explicit Mem0 mutations including four expiry deletes, 103/103 current leaves present, **0/93 stale leaves leaked**, 20/20 clean-current-state, and deleted ids hidden on all questions. The append-only control leaked **93/93** stale leaves. Exact evidence is frozen under `evals/m17_mem0_oracle_state_pilot_*_v1` and validated by `scripts/validate_m17_mem0_oracle_state_pilot.py`.

This is still a **state-transition component result**, not Memora FAMA or a full Mem0 end-to-end score. But it is enough to reject one easy OTA differentiation story: explicit oracle-fed update/delete stale-state suppression is not unique to OTA-Memory. The research should now prioritize the combined governance/isolation/provenance/host-integration boundary and apples-to-apples extraction/retrieval/answer quality rather than spending 10,692 competitor mutations to enlarge an already-perfect state-only pilot. See `docs/m17_mem0_oracle_comparator.md`.

### Owner-authority boundary evidence

The first governance/isolation comparison now measures **where agent identity authority lives** rather than treating namespace labels as equivalent security models. OTA's provider-neutral lifecycle surface is closed and does not expose `owner_agent_id` or `database_path`; stable ownership is trusted host/store configuration. The representative same-project owner matrix produced **12/12 foreign-owner fail-closed attempts and 0/12 leakage**.

Pinned Mem0 OSS `2.0.18` correctly returned disjoint records when the application supplied different `agent_id` filters. Its direct `get`, `update`, `delete`, and `history` methods, however, are keyed by `memory_id` and do not accept an authenticated-principal/entity argument. A real temporary-store probe directly retrieved and updated the beta-labelled record by id, with history showing `ADD` then `UPDATE`. This is **not a vulnerability claim**: a Mem0 embedding application or managed service can enforce authorization around the library. The measured difference is that OTA v1 includes host-enforced stable agent ownership in the memory integration contract itself, rather than requiring the model-facing application to reconstruct that guarantee. See `docs/m17_owner_boundary_comparison.md` and `evals/m17_owner_boundary_comparison_receipt_v1.json`.

This is currently a stronger differentiation hypothesis than stale-state deletion, but it is not yet a universal-best claim.

### Provenance-retaining lifecycle deactivation

A second governance comparison now asks what source evidence survives correction/forgetting. OTA's real local-store probe retains arbitrary source `external_refs` (`source_uri`, `claim_id`, `content_sha256`) on the original durable record after both correction and forget, marks that target `superseded`/`forgotten`, creates one explicit `corrects`/`forgets` link, and excludes the inactive target from normal recall.

Pinned Mem0 OSS `2.0.18` retains the same arbitrary metadata while the record is active and through update. After `delete(memory_id)`, the active record is gone; built-in `history(memory_id)` still reports `ADD`, `UPDATE`, `DELETE` with event/text/timestamp and actor/role fields, but the probed arbitrary source fields are not present in those history rows. The real probe reproduced byte-identically from committed source. This is **not** a claim that a Mem0 application cannot persist provenance elsewhere; the measured difference is that OTA's built-in lifecycle keeps source-bearing inactive records plus explicit lifecycle links while suppressing them from recall. See `docs/m17_provenance_retention_comparison.md` and `evals/m17_provenance_retention_comparison_receipt_v1.json`.

### Pinned Graphiti trust-boundary source contract

A second OSS system now tests whether those governance axes survive comparison with a memory product that already has strong graph/provenance primitives. A pinned source-contract probe targets Graphiti OSS `0.29.3` at commit `021d3a57d511f21b10adaf7fa923bd5c1fce5e9d` (MCP server `1.0.2`). The probed MCP tools expose `group_id`/`group_ids` on add/search/get-episodes/saga surfaces, while direct UUID get/delete signatures contain no group/principal parameter; at core level, caller-supplied `group_id` can select a driver/database through cloning. This is an **application/tool-boundary observation, not a vulnerability claim**: an embedding server can authenticate callers, fix group scope, constrain database routing, or authorize UUID capabilities outside those function signatures.

The same probe also rules out an overbroad OTA claim. Graphiti has genuine episodic source metadata and bi-temporal edge fields, and its pinned upstream single-episode removal fixture expects the episode-associated nodes/edges to be deleted. That means OTA should not market generic provenance, temporal history, or graph relationships as unique. The narrower contrast is where partition authority lives and whether normal-recall deactivation preserves source-bearing inactive records plus explicit lifecycle links. See `docs/m17_graphiti_boundary_comparison.md` and `evals/m17_graphiti_boundary_comparison_receipt_v1.json`.

Across the pinned Mem0 and Graphiti controls, **host-enforced owner identity plus provenance-preserving lifecycle deactivation** remained a stronger differentiation hypothesis than stale-state deletion or provenance alone.

### Pinned Letta trust-boundary source contract

A third OSS control now checks that hypothesis against a broader stateful-agent server rather than a memory library or graph-memory MCP surface. Pinned Letta OSS `0.16.8`, commit `1131535716e8a31c9a437f8695e25ac98f203a24`, tree `8d53781fa7c433a2071b578fcbae67b68063fa10`, has **real organization-scoped data access**: block creation assigns the selected actor's organization and block list/read/update/delete paths pass the actor through organization-aware ORM access checks. OTA therefore should not claim that server-side isolation is unique.

The narrower trust-placement difference survives the source-contract probe. Letta's inspected REST dependency accepts a `user_id` header as the actor selector, while optional OSS secure mode uses one server password and the inspected middleware does not itself bind that credential to the actor header. This is not a vulnerability claim; deployments can add trusted authentication/authorization layers outside this surface. OTA's durable owner remains absent from its provider lifecycle schemas and fixed by trusted host/store configuration.

Letta also has meaningful explicit `BlockHistory` checkpoints with arbitrary block metadata, editor actor attribution, undo/redo, and optimistic block versioning, so generic history or actor-attributed history are not OTA-specific concepts. However, the pinned normal block-update path does not automatically checkpoint, the production `letta/` package has no `checkpoint_block_async` call site, and hard block deletion cascades `BlockHistory`. The probed history model has no typed deactivation status or `corrects`/`forgets` lifecycle link. That is a different contract from OTA's accepted evidence, where correction/forget retains source-bearing inactive targets plus explicit lifecycle links while excluding them from normal recall.

Across pinned Mem0, Graphiti, and Letta, the defensible hypothesis is now narrower: **a compact host-owned durable-owner boundary + explicit candidate-only writes + provenance-preserving typed lifecycle deactivation**. Explicit-write governance, recovery/rollback, broader multi-system runtime comparison, and end-to-end usefulness still need comparable evidence before any universal-best claim. See `docs/m17_letta_trust_boundary_comparison.md` and `evals/m17_letta_trust_boundary_comparison_receipt_v1.json`.

## Evaluation tracks

A single number is not enough. Run at least three tracks.

### Track 1 — retrieval/QA compatibility

Purpose: compare with published memory benchmarks.

Start with **LongMemEval** as the primary reproducible benchmark. Its official code is MIT-licensed and the cleaned dataset is published for direct evaluation. Use **LoCoMo** as an important secondary comparability benchmark, but do not bundle its dataset into a commercial-friendly public repository: the upstream LoCoMo repository/data is CC BY-NC 4.0, so the public harness should require the user to obtain it under the upstream terms and should clearly label the non-commercial restriction.

Report:

- final QA accuracy;
- per-category accuracy;
- evidence/context recall and precision where benchmark annotations allow it;
- correct abstention rate;
- context chars/tokens returned;
- p50/p95 memory retrieval latency;
- end-to-end latency separately from memory latency;
- failed-query rate.

Fairness rules:

- same answer model and same judge for every system;
- same benchmark split/revision;
- same hardware for self-hosted systems;
- report ingestion/extraction model calls and cost separately;
- never compare OTA OSS to a vendor managed score as if it were independently reproduced;
- publish exact commits/configs and raw per-question result rows where dataset licenses allow.

### Track 2 — lifecycle / memory quality

Purpose: evaluate the part OTA-Memory actually claims to control.

Dimensions:

1. **write precision** — fraction of durable writes that are justified by the scenario;
2. **write recall** — fraction of durable facts that should be remembered and were captured;
3. **duplicate/bad-write rate**;
4. **update correctness** — current fact wins when superseded, while historical state remains traceable when requested;
5. **stale-memory reuse rate / FAMA-style score**;
6. **correct-empty / abstention** — irrelevant or unknown queries return no memory rather than noise;
7. **trigger precision and recall** — host invokes memory when it can improve the next action and skips legal no-memory cases;
8. **provenance completeness** — recalled evidence retains source/audit information required by the contract;
9. **correction / forgetting / supersession adherence**;
10. **replay/idempotency correctness**.

Letta's read/write/update evaluations, MemTrace, Memora, and current #84 telemetry are useful design references.

### Track 3 — governance and operations

Purpose: measure properties often omitted by retrieval leaderboards.

Report:

- cross-owner leakage rate under same-project and adversarial-query attempts;
- unauthorized write rate;
- deleted/superseded-memory resurfacing rate;
- explicit user correction adherence;
- raw-transcript ingestion count (OTA target = 0 unless explicitly authorized);
- backup -> restore -> doctor success;
- upgrade/downgrade compatibility;
- restart/resume correctness;
- runtime dependency footprint and required external services;
- storage size and write amplification;
- failure behavior when memory is unavailable.

GateMem and AgentLeak provide external governance/privacy reference points, but OTA-Memory's one-store-one-owner architecture should be reported honestly rather than presented as a shared-memory implementation.

## Candidate OTA-Memory edge

The most promising claim is **not** "our retriever is the smartest." The strongest candidate edge is:

### A small, local, explicit, auditable memory lifecycle that remains useful under web-chat constraints

Potential differentiators to measure:

- core package declares no mandatory runtime dependencies;
- local SQLite + FTS operation without required cloud/vector/graph service;
- exact three-operation agent-facing lifecycle;
- host-owned proactive reads instead of relying on the model to remember to call a search tool;
- durable writes only from explicit typed candidates;
- first-class source provenance, write audits, corrections, forgetting, and supersession links;
- one local store bound to one stable logical owner with cross-owner fail-closed behavior;
- compact bounded context with explicit `no_context`, `partial`, and omission receipts;
- backup/doctor/migration/rollback designed as product behavior rather than deployment afterthoughts.

Competitors have strong capabilities that OTA-Memory must acknowledge:

- Zep/Graphiti has sophisticated temporal graph retrieval, hybrid search, and very high vendor-published LoCoMo/LongMemEval scores;
- Mem0 has strong token-efficient benchmark scores and broad integrations;
- Letta has a mature stateful-agent harness and research focused on agentic memory creation/use;
- emerging local-first systems mean "SQLite/local" or even "zero-embedding FTS" alone is not novel. Public 2026 projects such as MAYA Memory Lane and Sage already publish LongMemEval retrieval results for deterministic/local paths, so OTA-Memory must beat or differentiate from those baselines rather than comparing only against cloud/vector systems.

Therefore the paper/OSS story should be a **multi-objective** claim: useful memory under explicit lifecycle governance and low operational complexity, not an unsupported universal-best claim. The strongest edge, if the data supports it, is likely the combination of competitive retrieval with explicit write/update/forget semantics, fail-closed owner isolation, provenance, correct-empty behavior, and operational recovery.

## First target result card

Before public launch, produce one reproducible table containing at minimum:

| Metric | OTA-Memory | Mem0 OSS | Graphiti OSS | Letta | Full-context | Simple RAG |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| LongMemEval accuracy | TBD | TBD | TBD | TBD | TBD | TBD |
| LongMemEval abstention | TBD | TBD | TBD | TBD | TBD | TBD |
| Knowledge-update accuracy | TBD | TBD | TBD | TBD | TBD | TBD |
| Stale-memory reuse / FAMA-style | TBD | TBD | TBD | TBD | TBD | TBD |
| Context tokens/query | TBD | TBD | TBD | TBD | TBD | TBD |
| Retrieval p50/p95 ms | TBD | TBD | TBD | TBD | TBD | TBD |
| Cross-owner leakage | TBD | N/A/config-dependent | N/A/config-dependent | N/A/config-dependent | N/A | N/A |
| Bad/duplicate durable writes | TBD | TBD | TBD | TBD | N/A | N/A |
| External services required | 0 for core | TBD | TBD | TBD | model only | vector/embedding dependent |

The current evidence-bound **partial** version of this card is now frozen in `evals/m17_partial_target_result_card_v1.json` with narrative `docs/m17_partial_target_result_card.md`. It fills only accepted reproducible component/governance cells, keeps provider-dependent answer-time/write-quality cells explicitly unmeasured, and preserves `universal_best_claim_supported=false` plus `best_fit_for_target_use_case_conclusion_supported=false`. The table above remains the required launch-complete target rather than a license to infer missing values.

Every non-OTA value must be independently reproduced or clearly labeled vendor-published.

## Research paper path

A credible paper should answer a question stronger than "we built another memory store."

Candidate title:

> **OTA-Memory: Trustworthy Lifecycle Control for Long-Horizon Web-Chat Memory**

Candidate research questions:

- RQ1: How much QA utility can a local-first bounded memory system retain at low context/latency cost?
- RQ2: Does explicit candidate-only writing reduce memory rot, duplicate writes, and stale-state reuse versus automatic ingestion/extraction?
- RQ3: Does typed supersession/forgetting improve knowledge-update and false-premise behavior?
- RQ4: What utility cost is paid for fail-closed owner isolation and conservative abstention?
- RQ5: Does host-owned proactive triggering outperform model-decided memory tool use on long-running web-chat tasks?
- RQ6: Which failures come from retrieval versus evidence use by the answer model?

Required paper artifacts:

- pinned benchmark datasets and licenses;
- reproducible adapters and run configs;
- per-item outputs plus judge prompts;
- ablations: no memory, simple FTS/RAG, no host trigger, automatic write vs explicit write, no supersession;
- confidence intervals / repeated runs where judges are stochastic;
- latency/token/cost reporting;
- failure taxonomy and negative results;
- privacy/safety evaluation;
- code, result hashes, and CITATION metadata.

## Immediate sequence

1. keep the private canonical repository installable as a clean core wheel/sdist and define the allowlisted package/export boundary;
2. create the separate public repository only after license/security/contribution/export-tree audit and the evidence-backed public name are owner-approved;
3. extend the accepted LongMemEval retrieval baseline into end-to-end QA and pinned OSS competitor adapters; preserve the current retrieval receipt unchanged as the first reproducible checkpoint;
4. add LoCoMo for comparability where its CC BY-NC 4.0 terms are acceptable, without bundling the dataset into the public repository;
5. add lifecycle/governance benchmarks for explicit write precision/recall, stale-memory reuse, supersession/forgetting, isolation, trigger behavior, and operational recovery;
6. only then choose the strongest public claim/name and decide whether the evidence is paper-worthy.
