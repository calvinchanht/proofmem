# Web-chat release and rollback operations

This runbook packages the existing OTA-Memory release, owner, doctor, backup, and conformance contracts for a separately configured web-chat host. It does not define a new deployment service, feature flag, memory operation, or provider runtime.

The compatibility boundary is unchanged: the default agent-facing surface is exactly `memory.begin_turn`, `memory.commit_turn`, and `memory.flush_session` under `lifecycle-v1`. Stable logical `owner_agent_id` is trusted host configuration. Provider/session/thread/job identifiers remain provenance only.

The machine-readable companion is `reference/web_chat_operations_checklist.json`.

## Release invariant

A release is a unique immutable directory under a deployment root's `releases/` directory plus a source-bound `DEPLOYMENT_MANIFEST.json`. New controlled releases bind both the source commit (`remote_commit`) and source Git tree (`remote_tree`) so Git-less deployed validation can preserve the planning receipt's exact source identity. The active release is selected by `current.txt`; runtime databases live outside the immutable release directory.

Source-tree validation is necessary but is not deployment evidence. `docs/release_validation_contract.md` requires validation/checklist execution again from the deployed release before activation.

Do not use `scripts/deploy_local.py` as a staging-only command: its current implementation creates/replaces the named release and immediately writes `current.txt`. For a controlled web-chat upgrade, stage a unique release without changing the pointer, validate it, then advance the pointer as a separate activation step. If an operator intentionally uses `deploy_local.py`, the old pointer and verified runtime backup must already exist and the pointer change must be treated as activation, not staging.

## Preflight

Before changing release selection:

1. Pin the exact source commit/tree intended for deployment and require a clean source checkout.
2. Run the full source Standard Validation and release checklist required by `docs/release_validation_contract.md`.
3. Record the current `current.txt` value as the rollback release pointer.
4. Run doctor against the active runtime using the stable host owner identity:

```text
python -m memory_api.cli doctor --db <runtime.sqlite3> --owner-agent-id <stable-owner>
```

5. Create an online-safe SQLite backup with the existing SQLite backup API path:

```text
python -m memory_api.cli backup --db <runtime.sqlite3> --owner-agent-id <stable-owner> --output <backup.sqlite3>
```

6. Run doctor against the backup with the same owner identity. A backup that cannot pass doctor is not a rollback asset.

Keep the source commit, prior pointer, runtime database identity, backup identity, and validation results together in operator evidence. Do not put raw transcript/messages, secrets, or provider-controlled owner values in that evidence.

## Stage and validate

Create a new, uniquely named release directory without changing `current.txt`. The release manifest must identify the intended source commit and its own release/runtime directories. Never overwrite an existing release name to perform an upgrade.

From the staged release path, rerun the protected validation/checklist surfaces. Immutable releases omit Git metadata, so invoke Standard Validation with `--source-validation-mode manifest_only` and place its `--report` outside the release directory; the manifest plus deterministic release inventory binds that receipt to the staged tree. Verify that its canonical capability manifest still has exactly the three default lifecycle operations. Staging must not mutate the runtime database or alter host enablement.

If staged validation fails, discard only the proven-new staged release. Leave the current pointer and runtime untouched.

## Activate and restart

Host enable/disable is deliberately host-owned; OTA-Memory does not invent a universal service manager or feature flag. Before changing release selection, the host must stop issuing memory calls. This can be a host feature gate, routing gate, process stop, or equivalent explicit mechanism, but its effect must be observable: no new `memory.begin_turn`, `memory.commit_turn`, or `memory.flush_session` calls occur during the transition.

Activation sequence:

1. Disable host memory calls.
2. Atomically replace `current.txt` with the already-validated staged release path.
3. Restart or reload the host only if that host requires it to reread release/configuration state.
4. Run owner-aware doctor against the selected runtime.
5. Run `reference.conformance_runner.run_local_store_conformance(...)` against the host's server-selected runtime and stable owner. The required smoke remains clean `no_context` plus true no-op commit/flush.
6. Re-enable host memory calls only after doctor and conformance pass.

A restart is not evidence by itself. Post-restart doctor and conformance are the acceptance evidence.

## Disable

Disable is always safe and host-controlled. On owner mismatch, doctor failure, capability drift, unexpected durable write, transcript-ingestion attempt, cross-owner exposure, or malformed lifecycle evidence, stop further memory calls before attempting repair or rollback.

Disabling memory must not erase the database, rewrite owner identity, promote observations, or silently substitute a different runtime. The primary web-chat task may continue without memory when product policy permits; unavailable memory must remain explicit rather than fabricated as context.

## Backup and restore

Use the repository's SQLite backup API via `memory_api backup` for a live database. Do not treat a raw filesystem copy of an actively written SQLite database as the canonical backup procedure.

Before restore, disable host memory calls and preserve a forensic copy when the failing runtime may contain evidence needed for diagnosis. Restore only a backup previously verified by doctor and bound to the intended owner. After replacement, rerun doctor with that owner before any memory call.

If only release code changed and runtime state did not, restoring the database is unnecessary and risks discarding valid newer state. Pointer rollback and database restore are separate decisions.

## Rollback

Rollback is fail-closed and ordered:

1. Disable host memory calls before another memory event.
2. Preserve forensic runtime evidence when the failure is material.
3. Restore the previously recorded release pointer.
4. Restore the verified SQLite backup only when runtime state changed incompatibly or was corrupted.
5. Restart/reload the host if required.
6. Run owner-aware doctor.
7. Run owner-bound local conformance.
8. Keep memory disabled until the operator accepts the restored state; then re-enable deliberately.

Do not delete the failed immutable release or forensic runtime merely to make rollback appear clean. They are provenance until explicitly retired.

## lifecycle-v1 upgrade compatibility

An M16 packaging upgrade is compatible only when all of these remain true:

- exact default public operations remain `memory.begin_turn`, `memory.commit_turn`, and `memory.flush_session`;
- stable logical `owner_agent_id` remains server-owned and one-store-one-owner;
- `begin_turn` remains proactive/read-only with zero implicit durable writes;
- `commit_turn` persists only explicit host-selected candidates and true empty input remains a no-op;
- `flush_session` persists only an explicit bounded continuation handoff and true empty content remains a no-op;
- no silent transcript/message ingestion, automatic promotion, cross-owner projection, or new memory semantics are introduced; and
- provider-visible discovery/decision packets remain projections of the canonical lifecycle contract rather than alternate authority.

Any change outside those conditions requires separate product/evidence authority rather than being labeled a packaging upgrade.

## Current deployment note

The present deployment pointer remains a historical/provenance release separate from current source development. M16 source commits must not silently advance it. A future deployment transition requires the preflight/stage/activate evidence above and explicit host selection; source CI success alone does not mutate deployment state.
