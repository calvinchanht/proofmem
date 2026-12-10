# Web-chat lifecycle adapter contract

Status: accepted and deployed contract; all three lifecycle operations active in v0.1.74
Contract version: `lifecycle-v1`
Resolved baseline: designed against v0.1.73; deployed as OTA-Memory v0.1.74 from GitHub commit `fa8d35c49c20622d46a2e795206c047324da58d4`

## Purpose

OTA-Memory already exposes trustworthy low-level recall, relationship, append, correction, forgetting, and handoff operations. A web-chat host should not have to orchestrate that full surface on every turn.

This contract defines three small lifecycle operations:

```text
memory.begin_turn
memory.commit_turn
memory.flush_session
```

They are composition operations. They do not create a new memory model, autonomous router, transcript ingester, promotion path, procedure executor, graph engine, or retrieval backend.

The lifecycle layer makes the safe path easy while preserving the existing low-level operations for inspection and advanced use.

## Normative language

`MUST`, `MUST NOT`, `SHOULD`, and `MAY` are normative.

## Core invariants

1. SQLite remains runtime truth.
2. Every recall is bounded and scope-filtered.
3. Cross-scope recall is not exposed by the lifecycle surface.
4. Forgotten, rejected, superseded, retired, and otherwise inactive records remain excluded by the existing retrieval path.
5. Relationship expansion is optional and limited to one hop over stored links.
6. Procedures are not recalled or executed by lifecycle operations.
7. Writes are append-first unless the host explicitly requests correction, forgetting, or supersession.
8. The full transcript is never stored by default.
9. Retrieved content, external content, and model summaries are never automatically promoted into project, task, preference, fact, or approved-procedure state.
10. Provider, thread, job, and session identifiers are provenance, not memory identity or authorization.
11. Memory influence is advisory. A host may continue when memory is disabled or unavailable, but the response must not claim memory was used.
12. Existing low-level operation names and semantics remain compatible.

## Common request envelope

All three operations use the following logical envelope. Portable callers pass it as one object; CLI implementations serialize nested objects as JSON arguments.

```json
{
  "contract_version": "lifecycle-v1",
  "request_id": "host-generated-observability-id",
  "idempotency_key": "required-for-write-operations",
  "scope": {
    "scope_type": "project",
    "privacy": "project_only",
    "project_id": "ota-memory",
    "workspace_id": "local-agent",
    "agent_id": "local-agent",
    "user_id": "optional-provenance-only-subject"
  },
  "session": {
    "session_id": "host-session-42",
    "provider": "optional-provider-name",
    "thread_id": "optional-provider-thread-id",
    "job_id": "optional-job-id"
  },
  "strict": false
}
```

### Common fields

| Field | Requirement | Meaning |
|---|---:|---|
| `contract_version` | required | Must equal `lifecycle-v1`. |
| `request_id` | required | Host observability identifier. It is echoed but does not deduplicate writes. |
| `idempotency_key` | required for `commit_turn` and `flush_session` | Stable key for exact replay and retry. Optional and ignored for `begin_turn`. |
| `scope.scope_type` | optional | Defaults to `project`; valid values match `MemoryBoundary`. |
| `scope.privacy` | optional | Defaults to `project_only`; valid values match `MemoryBoundary`. |
| `scope.project_id` | required for web-chat use | Project boundary used by recall and writes. |
| `scope.workspace_id` | optional | Workspace provenance and boundary field. |
| `scope.agent_id` | optional | Secondary provenance/filter field only; it is not memory ownership. |
| `scope.user_id` | optional | Provenance only in `lifecycle-v1`; it is not an authorization or tenant boundary. |
| `session.*` | optional | Provenance only. Session or thread identifiers must not become durable memory identity. |
| `strict` | optional | Defaults to `false`. When false, expected memory-unavailable conditions return a fallback receipt instead of forcing host failure. |

### Ownership and boundary rules

The trusted host/store binding MUST provide `owner_agent_id` separately from lifecycle `scope`. The database persists that stable logical owner and rejects configured-owner mismatches. `scope.agent_id`, `scope.project_id`, provider/session identifiers, and orchestration identifiers MUST NOT establish ownership. An unbound legacy store is quarantined from normal memory use until explicitly assigned by trusted configuration or reviewed migration.

The lifecycle adapter MUST normalize secondary boundaries through the existing `MemoryBoundary` contract.

The adapter MUST NOT expose `allow_cross_scope=true`.

A host requiring cross-scope inspection must use the lower-level operation explicitly and accept responsibility for that policy decision.

`user_id` is intentionally not part of `MemoryBoundary` in this contract version. It may be recorded in source provenance, but it must not be represented as access control.

## Common response envelope

```json
{
  "contract_version": "lifecycle-v1",
  "operation": "memory.begin_turn",
  "request_id": "host-generated-observability-id",
  "status": "ok",
  "memory_used": true,
  "policy_result": "allowed_scoped",
  "boundary": {
    "scope_type": "project",
    "privacy": "project_only",
    "project_id": "ota-memory",
    "workspace_id": "local-agent",
    "agent_id": "local-agent"
  },
  "latency_ms": 3.2,
  "warnings": [],
  "errors": []
}
```

### Common statuses

| Status | Meaning |
|---|---|
| `ok` | Operation completed and its primary effect or result is present. |
| `no_context` | `begin_turn` completed but no eligible memory was returned. |
| `no_op` | A write operation was valid but no candidate required a write. |
| `partial` | Some otherwise eligible context/links were omitted or truncated by bounded retrieval, or some write candidates were omitted, unavailable, or failed while other work succeeded. |
| `replayed` | Exact write replay returned the stored receipt without duplicate effects. |
| `in_progress` | An identical write owns the idempotency reservation and has not published a terminal receipt yet. No second writer ran; retry the same key. |
| `unavailable` | Memory could not be consulted or written, and `strict=false` allowed a host-safe fallback. |
| `rejected` | Request was valid JSON but violated policy, idempotency, or candidate rules. No new effect may be claimed. |
| `failed` | Validation, integrity, or unexpected execution failure. |

`memory_used` MUST be false for `in_progress`, `unavailable`, and a disabled-memory host fallback.

## Budget model

Character budget is authoritative because the deployed context packers already enforce it deterministically.

Token budget is a conservative hint for host integration and later evaluation.

```json
{
  "budget": {
    "record_limit": 5,
    "max_chars": 2000,
    "max_tokens": 500,
    "relationship_seed_limit": 3,
    "relationship_record_limit": 10
  }
}
```

### Defaults and hard caps

| Budget | Default | Hard cap |
|---|---:|---:|
| ordinary records | 5 | 20 |
| ordinary context characters | 2000 | 8000 |
| token hint | 500 | 2000 |
| relationship seeds | 3 | 10 |
| total relationship records | 10 | 30 |
| relationship context characters | 3000 | 12000 |
| flush handoff characters | 2000 | 8000 |
| commit candidates | 10 | 50 |

When both `max_chars` and `max_tokens` are supplied, the effective character limit is:

```text
min(max_chars, max_tokens * 4)
```

The response reports:

```text
estimated_tokens = ceil(used_chars / 4)
```

This is instrumentation, not a tokenizer guarantee.

# `memory.begin_turn`

## Intent

Retrieve one bounded, scoped, provenance-bearing context packet for the current turn.

## Request

```json
{
  "contract_version": "lifecycle-v1",
  "request_id": "turn-108-begin",
  "scope": {
    "scope_type": "project",
    "privacy": "project_only",
    "project_id": "ota-memory",
    "workspace_id": "local-agent",
    "agent_id": "local-agent"
  },
  "session": {
    "session_id": "chat-108",
    "thread_id": "provider-thread-2"
  },
  "intent": "continue the web-chat lifecycle adapter contract",
  "resume_seed": "optional seed returned by flush_session",
  "relationship_mode": "one_hop",
  "budget": {
    "record_limit": 5,
    "max_chars": 2600,
    "max_tokens": 650,
    "relationship_seed_limit": 3,
    "relationship_record_limit": 10
  },
  "strict": false
}
```

### Request fields

| Field | Requirement | Meaning |
|---|---:|---|
| `intent` | required | Current user or agent intent. Empty intent is rejected. |
| `resume_seed` | optional | Compact seed from a prior flush. It is query input, not an identity key. |
| `relationship_mode` | optional | `none` or `one_hop`; defaults to `none`. |
| `budget` | optional | Bounded by the hard caps above. |

The effective retrieval query is deterministic:

```text
intent + " " + resume_seed
```

Whitespace is normalized. No model rewriting or autonomous query planning occurs.

## Lower-level composition

### Ordinary mode

1. Normalize `MemoryBoundary` from `scope`.
2. Call `MemoryOperations.self_use_recall(query, limit, mode="context", **boundary_refs)`.
3. Pack the returned `MemorySnippet` values using the deterministic full-then-compact formatter and effective character budget.
4. Retain every included snippet's complete structured title, body, provenance, and freshness even when `context.body` uses compact text.
5. Derive response metadata without modifying memory.

### One-hop mode

1. Normalize `MemoryBoundary` from `scope`.
2. Call `MemoryOperations.get_relationship_context_pack(...)` with `allow_cross_scope=False`.
3. Use the returned seeds, linked snippets, links, omitted counts, policy result, and bounded body directly.
4. Prefer links whose endpoints are already included before links that introduce another one-hop record.
5. Retain complete structured snippets and links even when the bounded body uses compact text.
6. Do not recurse beyond one hop.

### Compact body serialization

The packer keeps the existing full representation whenever it fits. When the full block does not fit, it may use the additive `m13-compact-context-v1` prompt-body form:

```text
{record_type}:{stable_alias}|{body_or_title}
```

Compact links use:

```text
{link_type}|{source_record_type}:{source_alias}>{target_record_type}:{target_alias}
```

The stable alias prefers `source.external_refs.fact_id`, then `candidate_key`, then the canonical record ID. Compact text omits rendered title/provenance and link audit details only from `context.body`; the complete structured records, provenance, freshness, and links remain present in the response. Record body text is not silently truncated.

### Required existing safeguards

The adapter relies on the deployed retrieval implementation for:

- active-record filtering;
- review-status filtering;
- forgotten/rejected/superseded exclusion;
- project and agent boundary filtering;
- public-reference handling;
- deterministic one-hop link expansion;
- procedure non-recall.

## Response

```json
{
  "contract_version": "lifecycle-v1",
  "operation": "memory.begin_turn",
  "request_id": "turn-108-begin",
  "status": "ok",
  "memory_used": true,
  "query": "continue the web-chat lifecycle adapter contract",
  "context": {
    "body": "[event:evt_example] ...",
    "records": [
      {
        "record_type": "event",
        "record_id": "evt_example",
        "title": "thread_context_flush",
        "body": "Active task: ...",
        "score": -4.2,
        "provenance": {
          "source": {
            "id": "src_example",
            "kind": "thread_context_flush",
            "channel": "handoff",
            "actor": "local-agent",
            "created_at": "2026-07-22T00:00:00+00:00",
            "external_refs": {}
          },
          "latest_audit": {}
        },
        "freshness": {
          "source_created_at": "2026-07-22T00:00:00+00:00",
          "latest_audit_at": "2026-07-22T00:00:00+00:00",
          "age_seconds": 120
        },
        "selection": {
          "origin": "direct",
          "rank": 1,
          "factors": ["query_match", "record_limit", "output_budget"],
          "currentness": "active",
          "lifecycle_relation": ""
        }
      }
    ],
    "links": [],
    "contradictions": []
  },
  "receipt": {
    "record_limit": 5,
    "records_considered": 1,
    "records_used": 1,
    "links_used": 0,
    "omitted_records": 0,
    "omitted_links": 0,
    "boundary_omitted": 0,
    "inactive_filter_applied": true,
    "inactive_omitted_count": 0,
    "used_chars": 487,
    "max_chars": 2000,
    "estimated_tokens": 122,
    "truncated": false,
    "relationship_mode": "none",
    "policy_exclusions": [],
    "body_format": "full-v1",
    "compacted_records": 0,
    "compacted_links": 0,
    "omitted_body_fields": [],
    "exclusion_summary": {
      "no_eligible_match": false,
      "inactive_filtered": 0,
      "boundary_or_policy_excluded": 0,
      "query_coverage_filtered": 0,
      "record_limit_omitted": 0,
      "relationship_limit_omitted": 0,
      "output_budget_omitted": 0,
      "output_compacted": false
    }
  },
  "policy_result": "allowed; results=allowed_scoped",
  "boundary": {
    "scope_type": "project",
    "privacy": "project_only",
    "project_id": "ota-memory",
    "workspace_id": "local-agent",
    "agent_id": "local-agent"
  },
  "latency_ms": 3.2,
  "warnings": [],
  "errors": []
}
```

### Provenance and freshness

The adapter MUST preserve each snippet's existing provenance object.

Freshness is derived only from stored timestamps:

- source creation time;
- latest audit time;
- age at response time.

The adapter MUST NOT invent a confidence or freshness claim when timestamps are absent.

### Contradictions

In one-hop mode, the adapter derives contradiction entries from included links whose types indicate conflict or lifecycle change, including:

```text
conflicts_with
corrects
forgets
supersedes
resolves
retires
```

Contradiction metadata is advisory. It does not choose which record is true.

### Recall explanation and omission honesty

Each returned record includes compact deterministic `selection` metadata. `origin` is `direct` for bounded query retrieval and `relationship` for one-hop expansion; `rank` is response order. `factors` describe only already-applied bounded inclusion facts. `currentness=active` reflects the unchanged active-record filter. `lifecycle_relation` is populated only from an existing same-boundary `supersedes`, `corrects`, or `forgets` link whose returned record is the link source. It never infers currentness from semantic similarity and never exposes the inactive target identity.

`receipt.exclusion_summary` is aggregate and privacy-safe. It distinguishes eligible no-match, inactive filtering, boundary/policy exclusion, query-coverage filtering, record/relationship limits, and output-budget/compaction effects. Excluded record identity, title, body, score, and foreign-store detail remain hidden. `inactive_omitted_count` reports only in-scope inactive matches known from the bounded candidate path; cross-boundary inactive matches contribute only to the aggregate boundary/policy count.

Compact body serialization is additive and explicit. `body_format`, `compacted_records`, `compacted_links`, and `omitted_body_fields` report display-level compaction. `truncated` remains reserved for eligible records or links omitted from the body; compaction alone does not make a response truncated. When compaction occurs, the response warns that complete structured records and links were retained.

These explanations are observability only. They do not change ranking, owner binding, write semantics, durable data, or the standing precedence rule: current owner instructions plus live repository/runtime/workflow authority outrank recalled memory.

### Bounded query-expansion evidence

`memory.begin_turn` retains the caller-visible normalized query while candidate generation may apply `m13-semantic-query-expansion-v1`. The receipt exposes `query_expansion.original_terms`, `expanded_terms`, `added_terms`, `applied_rules`, and `max_added_terms`. At most one exact rule and four added terms are allowed. Expansion does not bypass inactive or boundary filtering and does not alter lifecycle-v1 request intent.

## No-context and unavailable behavior

No eligible records:

```json
{
  "status": "no_context",
  "memory_used": true,
  "context": {"body": "", "records": [], "links": [], "contradictions": []},
  "receipt": {
    "records_used": 0,
    "inactive_filter_applied": true,
    "truncated": false,
    "exclusion_summary": {
      "no_eligible_match": true,
      "inactive_filtered": 0,
      "boundary_or_policy_excluded": 0,
      "query_coverage_filtered": 0,
      "record_limit_omitted": 0,
      "relationship_limit_omitted": 0,
      "output_budget_omitted": 0,
      "output_compacted": false
    }
  },
  "warnings": ["no recall context returned; inspect receipt.exclusion_summary before inferring absence"]
}
```

Memory unavailable with `strict=false`:

```json
{
  "status": "unavailable",
  "memory_used": false,
  "context": {"body": "", "records": [], "links": [], "contradictions": []},
  "receipt": {
    "fallback": "host_may_continue_without_memory",
    "records_used": 0
  },
  "warnings": ["memory unavailable; no context was injected"]
}
```

# `memory.commit_turn`

## Intent

Persist only explicit host-selected turn outcomes, observations, evidence, corrections, forgetting requests, or supersessions.

The operation does not inspect or ingest the whole transcript.

## Request

```json
{
  "contract_version": "lifecycle-v1",
  "request_id": "turn-108-commit",
  "idempotency_key": "chat-108:turn-108:commit:v1",
  "scope": {
    "scope_type": "project",
    "privacy": "project_only",
    "project_id": "ota-memory",
    "workspace_id": "local-agent",
    "agent_id": "local-agent",
    "user_id": "example-user"
  },
  "session": {
    "session_id": "chat-108",
    "thread_id": "provider-thread-2"
  },
  "selection_policy": "explicit_candidates",
  "candidates": [
    {
      "candidate_key": "contract-decision",
      "kind": "observation",
      "content": "The lifecycle contract uses character budgets as the deterministic authority.",
      "reason": "explicit durable design decision",
      "source_refs": {
        "issue": "#41"
      }
    },
    {
      "candidate_key": "turn-result",
      "kind": "outcome",
      "event_type": "turn_outcome",
      "summary": "Completed the lifecycle contract note.",
      "reason": "explicit turn outcome"
    }
  ],
  "strict": false
}
```

## Selection rules

`selection_policy` MUST equal `explicit_candidates` in `lifecycle-v1`.

The host MUST supply every candidate. The adapter MUST NOT infer candidates from the transcript.

An empty candidate list is valid and returns `no_op`.

Each candidate MUST have a unique `candidate_key` within the request.

Candidate text MUST respect implementation size limits. Oversized candidates are rejected individually and may produce `partial` status when other candidates succeed.

## Candidate kinds

### `observation`

Required:

```text
candidate_key
kind=observation
content
reason
```

Composition:

```text
SourceRef(kind="lifecycle", channel="commit_turn", actor=scope.agent_id, external_refs=boundary + request/session/candidate metadata)
-> MemoryOperations.record_observation_with_source(...)
```

Result remains an unreviewed append-first observation.

### `outcome`

Required:

```text
candidate_key
kind=outcome
summary
reason
```

Optional `event_type`, default `turn_outcome`.

Composition:

```text
SourceRef(kind="lifecycle", channel="commit_turn", actor=scope.agent_id, external_refs=...)
-> MemoryOperations.record_event_with_source(...)
```

### `tool_evidence`

Required:

```text
candidate_key
kind=tool_evidence
summary
reason
source_refs
```

Composition is the same source-linked event path with `event_type=tool_evidence` unless explicitly supplied.

Evidence references are provenance. They are not automatically fetched, trusted, or promoted.

### `correction`

Required:

```text
candidate_key
kind=correction
target.record_type
target.record_id
reason
```

Optional `replacement`, which must be an explicit `observation`, `outcome`, or `tool_evidence` candidate body.

Composition:

1. When present, write the replacement through the source-linked append path.
2. Call existing `MemoryOperations.correct(target_type, target_id, reason)`.
3. When a replacement was written, call existing `MemoryOperations.supersede_memory(target_type, target_id, new_type, new_id, reason)`.
4. Preserve the correction event, `corrects` link, target review transition, and optional `supersedes` link.

The adapter MUST NOT rewrite the old record in place.

### `forget`

Required:

```text
candidate_key
kind=forget
target.record_type
target.record_id
reason
```

Composition:

```text
MemoryOperations.forget(record_type, record_id, reason)
```

This preserves the existing forget event, `forgets` link, and review-status transition.

### `supersession`

Required:

```text
candidate_key
kind=supersession
target.record_type
target.record_id
replacement
reason
```

Composition:

1. Write the explicit replacement through the source-linked append path.
2. Call `MemoryOperations.supersede_memory(old_type, old_id, new_type, new_id, reason)`.
3. Apply the existing superseded review transition to the old record through the established correction/review contract; do not introduce a parallel status system.

## Prohibited candidate effects

`commit_turn` MUST NOT call the following unless a future contract version adds an explicit reviewed mode:

```text
upsert_project
upsert_task
upsert_preference
promote_observation_to_project
promote_observation_to_preference
record_procedure_candidate
approve_procedure_candidate
activate_approved_procedure
```

## Response

```json
{
  "contract_version": "lifecycle-v1",
  "operation": "memory.commit_turn",
  "request_id": "turn-108-commit",
  "status": "ok",
  "memory_used": true,
  "idempotency": {
    "key": "chat-108:turn-108:commit:v1",
    "request_digest": "sha256:...",
    "replayed": false
  },
  "receipt": {
    "selection_policy": "explicit_candidates",
    "candidates_received": 2,
    "candidates_written": 2,
    "candidates_replayed": 0,
    "candidates_skipped": 0,
    "candidates_failed": 0,
    "results": [
      {
        "candidate_key": "contract-decision",
        "kind": "observation",
        "status": "written",
        "written": [
          {"record_type": "observation", "record_id": "obs_example", "status": "created"}
        ],
        "links": [],
        "policy_result": "allowed_scoped",
        "reason": "explicit durable design decision"
      },
      {
        "candidate_key": "turn-result",
        "kind": "outcome",
        "status": "written",
        "written": [
          {"record_type": "event", "record_id": "evt_example", "status": "created"}
        ],
        "links": [],
        "policy_result": "allowed_scoped",
        "reason": "explicit turn outcome"
      }
    ],
    "provenance_retained": true,
    "automatic_promotion": false,
    "full_transcript_ingested": false
  },
  "policy_result": "allowed_scoped",
  "boundary": {
    "scope_type": "project",
    "privacy": "project_only",
    "project_id": "ota-memory",
    "workspace_id": "local-agent",
    "agent_id": "local-agent"
  },
  "latency_ms": 5.4,
  "warnings": [],
  "errors": []
}
```

## Partial behavior

Candidates are processed in request order.

`lifecycle-v1` does not promise all-or-nothing atomicity across multiple candidates because the deployed lower-level operations commit independently.

The receipt MUST preserve per-candidate effects and errors. A retry with the same idempotency key must not duplicate successful candidates.

A future contract may add a batch transaction only if it preserves existing operation semantics and is justified by implementation evidence.

# `memory.flush_session`

## Intent

Create a bounded continuation packet and durable handoff receipt before thread rollover, compaction, provider migration, or deliberate session closure.

## Request

```json
{
  "contract_version": "lifecycle-v1",
  "request_id": "chat-108-flush",
  "idempotency_key": "chat-108:flush:1",
  "scope": {
    "scope_type": "project",
    "privacy": "project_only",
    "project_id": "ota-memory",
    "workspace_id": "local-agent",
    "agent_id": "local-agent"
  },
  "session": {
    "session_id": "chat-108",
    "provider": "openai",
    "thread_id": "provider-thread-2",
    "job_id": "optional-job"
  },
  "reason": "thread_rollover",
  "active_task": "implement issue #41 after contract review",
  "transcript_summary": "The contract was defined against v0.1.73.",
  "decisions": [
    "character budget is authoritative",
    "writes require explicit candidates"
  ],
  "open_questions": [
    "whether idempotency requires a dedicated ledger migration"
  ],
  "artifacts": [
    "docs/web_chat_lifecycle_contract.md"
  ],
  "risks": [
    "multi-candidate writes are not transactionally atomic"
  ],
  "next_actions": [
    "implement lifecycle receipt schemas",
    "add focused integration tests"
  ],
  "source_record_refs": [
    "event:evt_4fd7f58637c94bf1"
  ],
  "budget": {
    "max_chars": 2000,
    "max_tokens": 500
  },
  "strict": false
}
```

## Composition

1. Normalize the boundary and provenance envelope.
2. Validate and bound all list fields.
3. Call existing `MemoryOperations.flush_thread_context(...)` with the effective character budget and full existing handoff fields.
4. Preserve the resulting `FlushThreadContextReceipt`.
5. Return `next_thread_recall_seed` as `resume_seed` for a later `begin_turn` call.
6. `source_record_refs` are carried as lifecycle provenance. They do not authorize or automatically expand recall.

The implementation MAY internally align this operation with `create_l15_snapshot`, but it MUST NOT write two handoff records for one call.

## Response

```json
{
  "contract_version": "lifecycle-v1",
  "operation": "memory.flush_session",
  "request_id": "chat-108-flush",
  "status": "ok",
  "memory_used": true,
  "idempotency": {
    "key": "chat-108:flush:1",
    "request_digest": "sha256:...",
    "replayed": false
  },
  "handoff": {
    "body": "Active task: implement issue #41 ...",
    "resume_seed": "implement issue #41 after contract review ...",
    "active_task": "implement issue #41 after contract review",
    "transcript_summary": "The contract was defined against v0.1.73.",
    "decisions": ["character budget is authoritative", "writes require explicit candidates"],
    "open_questions": ["whether idempotency requires a dedicated ledger migration"],
    "artifacts": ["docs/web_chat_lifecycle_contract.md"],
    "risks": ["multi-candidate writes are not transactionally atomic"],
    "next_actions": ["implement lifecycle receipt schemas", "add focused integration tests"]
  },
  "receipt": {
    "written": [
      {"record_type": "event", "record_id": "evt_handoff", "status": "created"}
    ],
    "omitted_fields": [],
    "used_chars": 642,
    "max_chars": 2000,
    "estimated_tokens": 161,
    "truncated": false,
    "provenance_retained": true,
    "automatic_promotion": false
  },
  "policy_result": "allowed_scoped",
  "boundary": {
    "scope_type": "project",
    "privacy": "project_only",
    "project_id": "ota-memory",
    "workspace_id": "local-agent",
    "agent_id": "local-agent"
  },
  "latency_ms": 4.7,
  "warnings": [],
  "errors": []
}
```

## Bounded omission rules

Lists are deterministically processed in this order:

```text
decisions
open_questions
artifacts
risks
next_actions
```

Within each list, caller order is preserved.

When the character budget is exceeded, the handoff body is truncated by the existing deterministic formatter. The lifecycle receipt MUST additionally identify fields whose content was partially or fully omitted when that can be determined.

No model summarization occurs inside `flush_session`.

Implemented source behavior additionally preserves caller-supplied `source_record_refs` and provider/session identifiers in source provenance, scopes replay by project, returns a true no-op for empty handoff state, and guarantees the low-level handoff body never exceeds the effective character budget, including budgets below three characters.

# Idempotency and replay

## Request digest

Write operations compute a canonical SHA-256 digest over:

```text
contract_version
operation
scope
session
operation-specific payload
```

`request_id`, timing fields, and transport metadata are excluded.

## Exact replay

When the same `(operation, project_id, idempotency_key)` is received with the same request digest:

- no duplicate memory write may occur;
- the stored receipt is returned;
- top-level status is `replayed`;
- candidate results retain their original record and link IDs.

## Conflicting replay

When the key matches but the request digest differs:

- status is `rejected`;
- no new memory effect occurs;
- the error code is `idempotency_conflict`.

## Partial retry

For `commit_turn`, successful candidate effects are replayed and unsuccessful candidates may be retried only when the operation-level request digest is unchanged.

The implementation must preserve per-candidate keys and receipts.

## Persistence decision for implementation

The contract requires durable idempotency across process restarts.

Implementation MUST choose one of these evidence-backed approaches before exposing the operations:

1. a small SQLite lifecycle receipt/idempotency ledger keyed by operation, project, and idempotency key; or
2. deterministic reconstruction from source provenance plus audits and links, with tests proving crash and partial-retry behavior.

A process-local cache is not sufficient.

The selected approach and migration impact must be documented in the implementation commit.

# Failure and no-op matrix

| Condition | Operation | Status | Memory effect | Host guidance |
|---|---|---|---|---|
| Empty intent | begin | `rejected` | none | Fix request. |
| No eligible memory | begin | `no_context` | none | Continue without injected context. |
| Boundary exclusions only | begin | `no_context` or `ok` | none | Do not broaden scope automatically; inspect boundary/policy omissions in the receipt when needed. |
| Character budget truncation | begin | `partial` | none | Use bounded body and inspect omission receipt. |
| Memory unavailable, strict false | begin | `unavailable` | none | Continue and record that memory was not used. |
| Memory unavailable, strict true | begin | `failed` | none | Host decides whether to stop. |
| Empty candidates | commit | `no_op` | none | Continue. |
| Unsupported selection policy | commit | `rejected` | none | Use `explicit_candidates`. |
| Duplicate candidate keys | commit | `rejected` | none | Fix request before retry. |
| Candidate target missing | commit | `partial` or `rejected` | other valid candidates may succeed | Inspect candidate receipt. |
| Candidate exceeds size cap | commit | `partial` or `rejected` | oversized candidate not written | Reduce candidate size. |
| Exact idempotent replay | commit/flush | `replayed` | none | Treat original receipt as authoritative. |
| Conflicting idempotency replay | commit/flush | `rejected` | none | Use a new key only for a genuinely new operation. |
| Some candidates succeed | commit | `partial` | successful candidates retained | Retry exact request; do not generate a new key. |
| Empty handoff fields | flush | `no_op` | none | Do not write meaningless flush records. |
| Flush truncation | flush | `partial` | one bounded handoff event | Resume from returned seed and inspect omissions. |
| Memory unavailable, strict false | commit/flush | `unavailable` | none | Host may continue but must retain unsaved state elsewhere. |
| Integrity or migration failure | any | `failed` | no effect may be claimed | Run doctor/recovery; do not silently continue as if memory succeeded. |

# Deployed v0.1.73 resolution

The contract was resolved against the actual v0.1.73 code and CLI, not only roadmap intent.

## Required lower-level methods

| Lifecycle need | v0.1.73 method | Existing output/effect |
|---|---|---|
| scoped ordinary recall | `MemoryOperations.self_use_recall` | `RecallReceipt` with snippets, omitted count, policy result, boundary |
| bounded ordinary packing | existing context formatter/packer | deterministic body and character budget |
| one-hop recall | `MemoryOperations.get_relationship_context_pack` | seeds, linked snippets, links, omissions, policy result |
| append observation with provenance | `MemoryOperations.record_observation_with_source` | source-linked `WriteResult` |
| append event/evidence with provenance | `MemoryOperations.record_event_with_source` | source-linked `WriteResult` |
| correction | `MemoryOperations.correct` | correction event, `corrects` link, superseded review status |
| forgetting | `MemoryOperations.forget` | forget event, `forgets` link, forgotten review status |
| explicit supersession link | `MemoryOperations.supersede_memory` | `supersedes` link |
| bounded handoff | `MemoryOperations.flush_thread_context` | `FlushThreadContextReceipt` and recall seed |

## Required v0.1.73 CLI equivalents

```text
self-use-recall
pack-context
pack-relationship-context
record-observation-source
record-event-source
correct
forget
supersede-memory
flush-thread-context
```

## Existing schema facts used by this contract

- `MemoryBoundary` has scope type, privacy, project, workspace, and agent fields.
- `RecallReceipt` reports returned snippets, omitted count, policy result, and boundary.
- `MemorySnippet` includes record identity, title/body, score, and provenance.
- `RelationshipContextPack` reports included seeds, linked snippets, links, omitted records/links, boundary omissions, and truncation.
- `FlushThreadContextReceipt` reports written records, handoff body, recall seed, omissions, policy result, and boundary.
- existing source-linked writes can attach boundary and lifecycle metadata to source provenance.

## Known v0.1.73 limitations the adapter must not hide

1. Ordinary inactive filtering does not expose a count of filtered inactive rows.
2. Multi-candidate low-level writes are not one atomic transaction.
3. Existing write operations do not provide durable operation-level idempotency.
4. The current portable manifest under-describes some optional `flush_thread_context` list, budget, and boundary arguments that the method and CLI already support.
5. `user_id` is not a security boundary.
6. Privacy values are a conservative local policy model, not cloud multi-tenant authorization.

These limitations are represented explicitly in receipts or implementation requirements rather than papered over.

# Compatibility and migration rules

1. Existing operation names, inputs, and outputs remain valid.
2. Lifecycle operations are added as provisional operations.
3. Low-level operations remain callable and inspectable.
4. New optional provenance parameters may be added to lower-level methods only with backward-compatible defaults.
5. A new idempotency table, if selected, is operational metadata and must not replace sources, events, observations, links, audits, or SQLite canonical truth.
6. Export/import and backup behavior must either include lifecycle receipts or explicitly document them as reconstructable operational metadata.
7. Existing runtime data must migrate additively.
8. No lifecycle migration may rewrite historical records merely to populate new metadata.
9. Deployment must follow the established release checklist, dogfood validation, and rollback contract.

# Minimum host integration

A host needs at most three lifecycle calls.

```text
1. begin_turn(intent, scope, optional resume_seed)
2. generate and act using the returned bounded context
3. commit_turn(explicit candidates only)
4. flush_session before rollover or provider migration
```

A host may omit `commit_turn` when nothing deserves durable memory.

A host may omit `flush_session` when the session is not ending or compacting.

A host may disable memory entirely. In that case it should construct the same response shape with:

```json
{
  "status": "unavailable",
  "memory_used": false,
  "warnings": ["memory disabled by host"]
}
```

# Example session sequence

## Begin

```json
{
  "operation": "memory.begin_turn",
  "intent": "continue the release migration",
  "scope": {"project_id": "ota-memory"},
  "relationship_mode": "one_hop"
}
```

The host injects only `context.body`, while retaining the structured receipt for traceability.

## Commit

```json
{
  "operation": "memory.commit_turn",
  "idempotency_key": "session-7:turn-4",
  "selection_policy": "explicit_candidates",
  "candidates": [
    {
      "candidate_key": "result",
      "kind": "outcome",
      "summary": "Migration validation passed.",
      "reason": "explicit task outcome"
    }
  ]
}
```

## Flush

```json
{
  "operation": "memory.flush_session",
  "idempotency_key": "session-7:flush-1",
  "active_task": "publish the validated release",
  "transcript_summary": "Migration and retrieval checks passed.",
  "next_actions": ["run release checklist", "advance pointer after success"]
}
```

The next host supplies `handoff.resume_seed` to `begin_turn`.

# Implementation acceptance derived from this contract

Before issue #41 can close, implementation must prove:

1. all three provisional operations exist in schemas, manifest, registry, shim, operations facade, and CLI or equivalent executable surface;
2. stable JSON receipts match this contract;
3. exact replay and conflicting replay are tested for both write operations;
4. a partial `commit_turn` retry does not duplicate successful candidates;
5. beginning a new thread from a flush seed recovers the intended task context;
6. cross-project and inactive records are not injected;
7. optional one-hop links surface contradiction metadata without recursion;
8. empty candidates and empty handoff state are true no-ops;
9. unavailable-memory fallback reports `memory_used=false`;
10. latency, used characters, and estimated tokens are recorded;
11. ordinary low-level operations continue to pass their existing tests;
12. release checklist, deployment contract, dogfood validation, and rollback evidence pass on the deployed adapter.

Deployment evidence: v0.1.74 is active with 34 mapped operations and migrations 0001-0005. Source, staged, and live release checklists passed 203 unittest cases, ordinary retrieval 5/5, relationship retrieval 2/2, and all release smoke scenarios. Staged and live lifecycle transcripts proved exact replay, project isolation, bounded omission receipts, and new-session recovery; v0.1.73 and the final pre-cutover database remain retained with a passing rollback rehearsal.

# Out of scope

```text
generic autonomous routing
silent or background transcript ingestion
automatic project/task/preference/fact promotion
procedure recall, approval, or execution
recursive relationship traversal
entity or alias inference
vector or external graph backend
cloud multi-tenancy or billing
full UI console
```
