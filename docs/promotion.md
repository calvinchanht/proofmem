# Promotion and correction semantics

OTA-Memory separates raw memory from canonical projections.

Current MVP rules:

- observations are append-first candidate memory;
- projects and preferences are canonical projections;
- promotion from observation to projection must create a memory link;
- correction, forgetting, conflict, and supersession remain linked events rather than destructive rewrites.

CLI helpers:

```powershell
python -m memory_api.cli promote-observation-project --db .data/memory.sqlite3 --observation-id obs_x --name OTA-Memory
python -m memory_api.cli promote-observation-preference --db .data/memory.sqlite3 --observation-id obs_x --actor example-user --key code_quality
```


## Review status transitions

Promotion now marks the source observation as `promoted` and the target project/preference as `reviewed`.

Manual transition:

```powershell
python -m memory_api.cli set-review-status --db .data/memory.sqlite3 --record-type observation --record-id obs_x --status reviewed
```

## Conflict-before-overwrite

If promotion would overwrite an existing project summary or preference value, OTA-Memory creates a `conflicts_with` link before updating the canonical projection.


## Conflict resolution

```powershell
python -m memory_api.cli resolve-conflict --db .data/memory.sqlite3 --link-id lnk_x --resolution accept-new --reason "reviewed"
```

Supported resolutions:

- `accept-new`
- `keep-existing`
- `supersede-existing`
- `needs-review`

Resolution creates a `conflict_resolution` event and a `resolves` link to the original conflict link.


## Keep-existing restoration

`keep-existing` can take an explicit restore value:

```powershell
python -m memory_api.cli resolve-conflict --db .data/memory.sqlite3 --link-id lnk_x --resolution keep-existing --restore-value "old canonical value"
```

This is safer than status-only conflict resolution when a promotion has already overwritten a projection.
