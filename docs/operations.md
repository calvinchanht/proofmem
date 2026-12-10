# Memory operation naming

OTA-Memory separates portable capability operations from local facade and CLI helpers.

## Portable operation names

Portable compatibility names and the default agent exposure list are defined by `memory_api/capability_surface.json`. New v1 agents receive only `memory.begin_turn`, `memory.commit_turn`, and `memory.flush_session` by default. The remaining `memory.*` names are retained as compatibility/internal capabilities for existing consumers while local SQLite tables, FTS, migrations, and command names remain replaceable implementation details.

The registry-backed mapping is maintained in `memory_api/operation_registry.py`:

- `SHIM_MAPPINGS` maps portable names to `MemoryOperations` methods;
- `CLI_MAPPINGS` records equivalent local CLI commands where they exist;
- `SHIM_ONLY_OPERATIONS` makes deliberate CLI omissions explicit;
- output, receipt, stability, boundary, and test-coverage metadata complete the dispatch contract.

See `docs/api_contract.md` for the complete portable contract and `docs/capability_surface.md` for the machine-readable surface overview. See `docs/procedural_memory.md` for the stronger L4 candidate/review boundary.

## Local helpers that are not portable capabilities

The local Python facade and CLI expose useful implementation helpers beyond the portable surface:

| Local helper area | Examples | Contract status |
|---|---|---|
| Source persistence | `record_source`, source-linked convenience wrappers | Local/internal; portable semantic writes carry provenance. |
| Direct projection reads | `get_project`, `get_task`, `get_preference`, `list_*` | Local facade only until a portable use case justifies them. |
| Usage/release evidence | `log_usage_result`, `log_release`, reports | Local operational evidence. |
| Link inspection | `list_memory_links`, `get_memory_link`, `latest_conflict_link` | Local inspection helpers. |
| Review administration | `set_review_status`, Markdown renderers | Local review workflow. |
| Storage administration | export, import, backup, doctor | Explicitly local-only. |

A public Python method or CLI command does not automatically become a portable OTA operation.

## Dispatch rule

Portable callers should use `LocalOtaMemoryShim` or a future transport adapter that preserves the same manifest and registry contract. Do not dispatch by converting operation names into CLI strings, and do not revive the quarantined top-level `memory_router.py` as a second runtime surface.
