# Memory ownership and boundary policy

OTA-Memory v1 is **agent-owned first**. Every usable local memory store is bound to exactly one stable logical `owner_agent_id`.

## Durable owner

The SQLite store contains a singleton `memory_store_binding` row:

```text
owner_agent_id: stable logical agent id
binding_source: configured | reviewed_migration
```

Ownership is not inferred from `project_id`, actor text, workspace names, provider sessions, or orchestration lane/thread/job identifiers.

A fresh host/store binds its owner explicitly. A legacy store with no trusted binding is quarantined from normal recall and writes until a reviewed migration assigns one. A configured owner that disagrees with the stored owner fails closed.

Backup/export remains available so quarantined legacy data can be inspected and migrated safely. JSON export/import preserves the owner binding when one exists; a legacy export without a binding remains unbound after import.

## Secondary boundary fields

Records and recall requests may also carry:

```text
scope_type: project | workspace | agent | team | global
privacy: project_only | linked_projects | shared_team | public_reference
project_id: default | <project id>
workspace_id: optional workspace identifier
agent_id: optional provenance/filter identifier
```

These fields are **not ownership**. They refine recall inside one owner's store. In particular, sharing the same `project_id` never grants another agent visibility into the store.

Legacy boundary defaults may still use a historical owner placeholder for compatibility, but those values cannot establish or override `owner_agent_id`.

## Write behavior

Normal adapter and lifecycle writes require a bound store owner before mutation. `memory.commit_turn` and `memory.flush_session` check ownership before reserving replay/idempotency rows, so an unbound store cannot acquire durable lifecycle state as a side effect of a rejected write.

Source provenance and existing boundary metadata remain attached to writes. Correction, forgetting, and supersession retain their existing explicit lifecycle semantics.

## Recall behavior

Normal recall requires a bound owner. `memory.begin_turn` treats an unbound/quarantined store as memory unavailable when `strict=false`, allowing the host's primary task to continue without memory. `strict=true` exposes the ownership error.

After owner validation, existing boundary filtering still applies within the store, including project/privacy filters and explicit lower-level cross-scope behavior. Cross-scope filtering never means cross-owner access.

## Current non-goals

- No team/global ownership authority.
- No implicit cross-agent visibility.
- No owner inference from existing project or boundary metadata.
- No cross-agent projection in this stage.
