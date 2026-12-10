# Retrieval quality gate

OTA-Memory treats retrieval as a reliability surface. Search and context packing are not allowed to remain best-effort helpers once other layers depend on them.

## Gate

Run:

```bash
python scripts/retrieval_quality.py --min-recall-at-k 1.0
```

The standard validation command also runs this gate:

```bash
python scripts/validate.py
```

`release_checklist.py` runs `scripts/validate.py` unless `--skip-validate` is explicitly used, so release candidates inherit the retrieval regression gate by default.

## Fixture schema

Fixtures live in `evals/retrieval_quality_cases.json`. Each case contains:

- `name`: stable case label for failure output.
- `query`: the retrieval query.
- `limit`: top-K context snippets to inspect.
- seed sections: `projects`, `tasks`, `preferences`, `events`, or `l15_snapshots`.
- `expected`: one or more expected top-K hits with `record_type` and `contains` checks.

The first slice covers project, task, preference, and L1.5 snapshot recall.

## Active-record default

Normal retrieval excludes inactive records by default. Records with `review_status` of `forgotten`, `rejected`, `superseded`, or `retracted` are filtered out of `search_context`, `get_relevant_context`, and context-pack paths after candidate retrieval and before snippets are returned. These records remain auditable through explicit trace, review, and admin operations; they are not removed from storage or the FTS table by default.

## Metrics

The script reports:

- `recall_at_k`: passed cases divided by total cases.
- `passed` / `total`: raw case counts.
- `latency_ms`: per-case wall-clock retrieval time for trend tracking.
- `returned`: record ids returned by the top-K search.

The release threshold is currently strict: `recall_at_k >= 1.0` for the smoke fixture set. Broader ranking metrics such as MRR, NDCG, stale/conflict scoring, and budget-aware usefulness checks should be added after this gate has dogfood history.

## Non-goals

This gate does not add graph retrieval, vector retrieval, or an agentic search router. It is a regression guard for the retrieval behavior OTA-Memory already exposes.
