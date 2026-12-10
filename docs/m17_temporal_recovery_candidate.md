# M17 temporal recovery candidate

This bundle evaluates a bounded retrieval-only temporal recovery on the pinned LongMemEval-S cleaned cohort. It builds on the accepted `strict_one_slot` candidate; it does **not** change `memory_api` runtime behavior and does not authorize production use.

## Candidate

The candidate starts from the exact accepted `strict_one_slot` result and may consult only the already-ranked, owner/boundary-kept candidate list produced before query-coverage filtering.

- Explicit relative-time query (`N days/weeks/months/years ago`, `last/past <period|weekday>`, or Valentine's Day): replace at most the final **two** baseline slots with the first omitted ranked candidates. If fewer than five baseline results exist, only fill up to two open slots.
- Ordering query (`order`, `earliest`, `latest`, `first`, `second`, `third`, `most recently`, `before`, `after`): preserve every baseline result and only fill unused slots, up to five total.
- Query beginning `how long`: preserve every baseline result and only fill unused slots, up to five total.
- Otherwise: exact `strict_one_slot` baseline.

The trigger uses query text only. LongMemEval `question_type`, answer labels, and answer-session IDs are never inputs to candidate selection.

## Frozen source

- Evaluator source commit: `5e7b631df7948e75a1b05da4cee0d64b6a409dfa`
- Evaluator source tree: `4de50e44af770afd20e3517e98ef0949662b784f`
- Evaluator SHA256: `c6d4429990560201f0a198a4dc3c3b54c697abad57a32b43a9e318a8f5899737`
- Accepted baseline evaluator SHA256: `57c43570b221dfa6622bc07857fde7dae43ef8a075b06186add0efbe944eaada`
- LongMemEval cleaned dataset SHA256: `d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442`
- Candidate rows SHA256: `8d8638ff159a91230445eaa02154bc3d27ce2226406d085765ba19831f38485b`

## Retrieval result

Across all 419 accepted scored questions, every `strict_one_slot` baseline ID list and metric is reproduced exactly.

| metric | strict_one_slot | temporal recovery |
| --- | ---: | ---: |
| overall recall_all@5 | 80.91% | **84.25%** |
| overall recall_any@5 | 93.32% | **95.47%** |
| overall nDCG_any@5 | 0.8608 | **0.8787** |
| temporal recall_all@5 | 73.23% | **84.25%** |
| temporal recall_any@5 | 88.19% | **95.28%** |
| temporal nDCG_any@5 | 0.7996 | **0.8572** |
| multi-session recall_all@5 | 69.42% | 69.42% |

The candidate recovers **14** of the 34 frozen temporal `recall_all@5` failures and causes **zero per-question regressions** in `recall_any@5`, `recall_all@5`, or `nDCG_any@5` across the 419-question cohort.

## Prompt-budgeted v2 reader gate

Full-500 prompt materialization exposed a real acceptance issue in the retrieval-only v1 candidate: strict-one-slot control prompts total **25,057,185** bytes, while temporal-v1 candidate prompts total **26,962,824** bytes, a **+7.61%** increase. That exceeds the already-frozen +5% reader prompt budget, so v1 is not the reader-QA execution candidate despite its retrieval gains.

The v2 candidate preserves the relative-time behavior above, but caps ordering and `how long` fills at **one** additional ranked candidate. This is the smallest measured fill budget that preserves the same **14** frozen temporal `recall_all@5` recoveries with zero per-question retrieval regressions.

Frozen v2 source:

- source commit: `04addffb4994231ae58324dfecec4a4e4634cc98`
- source tree: `e449d93592645b6a121ea87d6eb445ab124bdbaf`
- v2 evaluator SHA256: `4dcd6640c455f2be9a9da12d043630e8062604a146a0488e6a99e17f7f4e5173`
- v2 materializer SHA256: `ffd181a247c85bac118c0e6b7cc1e88e348992da11b3b919aa5c9583eb8ba071`
- v2 retrieval rows SHA256: `a4475668318af386096a521be29f8854ddb7bd5b8bf7854507209fa99dc7f507`
- v2 reader packet rows SHA256: `1edf3dbccee3de58250f938671a70cb6809f7eccaae191476d156b24c2acf746`
- full 500-prompt execution payload SHA256: `54962c29bd5d81991b5b176ee8579a034f5832f62a04dc56a936cff752daf0e6`

V2 retrieval keeps `recall_all@5` unchanged from v1: **84.25%** overall and **84.25%** on temporal reasoning, with multi-session recall_all still **69.42%** and zero per-question regressions. It deliberately gives back some v1 `recall_any`/nDCG lift to control context growth.

The canonical v2 full-500 packet changes **93/500** contexts, including **2/30** abstention questions. Candidate prompt bytes are **26,031,821**, a **+974,636 byte / +3.8896%** increase over the strict-one-slot control, which clears the +5% gate. No provider calls are made during materialization.

## Production boundary

This is still retrieval and prompt-packet evidence only. `reader_qa_required_before_production=true` remains mandatory. The full-500 same-reader/same-judge LongMemEval execution must use the hash-bound v2 prompt packet before any production retrieval change can be considered. No automatic write, provider lifecycle, durable-owner, store, fleet, or browser behavior is changed by this evidence bundle.
