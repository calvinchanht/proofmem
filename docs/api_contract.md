# OTA-Memory capability API contract

This document is the human-readable contract for the portable OTA-Memory capability surface.

## Contract authority

The contract is split across four layers, in descending order of authority:

1. `memory_api/capability_surface.json` defines portable operation names, intent, stability, read/write mode, and argument names/types.
2. `memory_api/operation_registry.py` enriches each operation with output or receipt schema, boundary behavior, CLI mapping, shim mapping, shim-only status, and test coverage.
3. `memory_api/ota_shim.py` validates and dispatches portable calls to the local implementation.
4. `memory_api/operations.py` is the local SQLite-backed reference implementation and may expose additional local helpers that are not portable capability calls.

A transport or backend adapter must preserve the manifest operation names and argument contract. It must not infer the portable surface from CLI command names or from every public Python method.

## Provenance model

Portable writes may carry transport-agnostic provenance through `SourceRef`:

```json
{
  "kind": "message | file | browser | automation | manual | system",
  "channel": "telegram | webchat | local | browser | filesystem | api",
  "actor": "owner-alpha | system | other",
  "external_refs": {
    "orchestration_job_id": "optional debug trace",
    "telegram_message_id": "optional",
    "url": "optional",
    "file_path": "optional"
  }
}
```

Orchestration job IDs and transport IDs are optional provenance. They are never memory identity and are not required by the capability surface.

`memory.record_source` remains a local facade helper rather than a portable call. Portable callers should create source-backed observations, events, or EARO records so provenance cannot become an orphan record.

## Default stable v1 agent operations

The default agent-facing contract is exactly three stable lifecycle operations:

| Operation | Intent | Output contract |
|---|---|---|
| `memory.begin_turn` | retrieve one bounded owner-scoped context packet | `BeginTurnResponse` |
| `memory.commit_turn` | persist only explicit selected candidates | `CommitTurnResponse` |
| `memory.flush_session` | persist a bounded continuation handoff | `FlushSessionResponse` |

The machine-readable `default_agent_operations` list is authoritative for default exposure. The trusted gateway must expose exactly the same set. `memory.commit_turn` carries explicit `correction`, `forget`, and `supersession` candidate kinds, so those lifecycle mutations do not require standalone default tools.

## Compatibility/internal catalog

The manifest continues to retain established low-level retrieval, append, projection, relationship, correction/forget, self-use, EARO, procedure, and thread-handoff operations for compatibility with existing local consumers and historical tooling. Their implementations and argument shapes remain available in this release, but they are not advertised to new v1 agents by default.

This compatibility catalog includes previously stable operations such as `memory.record_observation`, `memory.get_relevant_context_pack`, `memory.search_context`, `memory.correct`, and `memory.forget`, plus provisional research/operational operations. Stability records compatibility maturity; **default exposure is a separate contract** controlled by `default_agent_operations`.

`memory.link` continues to validate existing endpoint types before any link or audit write. The two observation-promotion operations remain shim-only. Existing procedure and EARO operations remain frozen compatibility surfaces rather than v1 expansion points.

## Boundary behavior

Registry metadata defines default boundary handling:

- read operations use `scope_filtered_read`;
- write and admin operations use `scope_checked_write`;
- self-use receipts carry their evaluated policy result and boundary where applicable.

Cross-scope behavior must remain explicit. A future vector or graph backend may change retrieval implementation, but not the high-level operation contract or boundary semantics.

## Local-only helpers

The following are intentionally outside the portable capability surface:

- direct projection reads and lists such as `get_project`, `get_task`, `get_preference`, and `list_*`;
- raw source creation through `record_source`;
- release and usage-report helpers;
- export/import/backup/doctor administration;
- review-status and individual-link inspection helpers;
- database, FTS, migration, and storage implementation details.

These helpers may continue to exist in `MemoryOperations` and the CLI. Adding one does not automatically create a portable capability.

## Original design reconciliation

| Original #4 proposal | Current status |
|---|---|
| `memory.search_context` | Implemented and stable. |
| `memory.get_relevant_context` | Implemented and stable. |
| `memory.get_profile` | Deferred; no canonical profile aggregate has been justified. |
| `memory.get_project` | Local facade read only; not currently portable. |
| `memory.get_task` | Local facade read only; not currently portable. |
| `memory.summarize_recent` | Split into stable `memory.get_relevant_context_pack` and provisional `memory.self_use.summarize`. |
| `memory.record_source` | Intentionally local/internal; portable writes attach provenance to semantic records. |
| `memory.record_observation` | Implemented and stable. |
| `memory.record_event` | Implemented and stable. |
| `memory.upsert_task` | Implemented and stable. |
| `memory.upsert_project` | Implemented and stable. |
| `memory.upsert_preference` | Implemented and stable. |
| `memory.correct` | Implemented and stable. |
| `memory.forget` | Implemented and stable as soft deactivation. |

## Dispatch contract

`LocalOtaMemoryShim` is the reference dispatch layer. It:

- rejects unknown operation names;
- validates required, extra, and basic typed arguments against the manifest;
- resolves dispatch through registry shim mappings;
- supports dry-run responses without executing writes;
- converts dataclass results to JSON-safe values;
- optionally records success/failure audit events.

The quarantined top-level `memory_router.py` is not a second supported router. New transports should adapt to the manifest/registry/shim contract rather than reviving that prototype.

## Guardrails

- No arbitrary SQL capability.
- No backend-specific operation names.
- No raw bulk import into canonical memory without classification.
- No automatic promotion of casual observations to canonical preferences or projects.
- No required orchestration, messaging, browser, or provider identifier.
- Every portable operation must have a shim mapping.
- Every stable operation must declare test coverage metadata.
- An operation without a CLI mapping must be explicitly declared shim-only.

## Acceptance checklist

- [x] API names and argument shapes are machine-readable in `capability_surface.json`.
- [x] Output and receipt shapes are declared in the operation registry.
- [x] Read and write capability groups are separated by operation mode.
- [x] Orchestration job IDs are optional provenance, never required identity.
- [x] Source metadata can carry transport-specific references without coupling.
- [x] The initial portable API is backed by the local SQLite implementation.
- [x] Dispatch is validated through the registry-backed local OTA shim.
- [x] A future vector, graph, or remote backend can preserve the same high-level calls.
