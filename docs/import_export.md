# Import, export, and backup

OTA-Memory has two local safety paths before real persisted memory becomes important.

## JSON export/import

Use JSON export for inspectable, portable development snapshots.

```powershell
python -m memory_api.cli export-json --db .data/proofmem.sqlite3 --output .data/export.json
python -m memory_api.cli import-json --db .data/restored.sqlite3 --input .data/export.json
```

The format is currently:

```text
ota-memory-export-v1
```

Import initializes migrations first, restores stable tables, and rebuilds the FTS search index. Stable tables include approved procedures, their immutable snapshots and lifecycle state, relationship links, and write audits. The `ota-memory-export-v1` reader remains compatible with older exports that do not contain `approved_procedures`.

## SQLite backup

Use SQLite backup for byte-level local backup.

```powershell
python -m memory_api.cli backup --db .data/proofmem.sqlite3 --output .data/backup.sqlite3
```

The implementation uses SQLite's backup API and explicitly closes both connections for Windows compatibility. Backups preserve first-class approved procedures and lifecycle evidence because the complete SQLite database is copied.

## Doctor

Use doctor to inspect migration, table, SQLite integrity, and derived search-index health. On the current schema, missing approved-procedure storage or `memory_fts` storage is unhealthy.

Doctor compares canonical observations, events, projects, tasks, and preferences with exact `(record_type, record_id)` FTS rows. It reports deterministic counts and bounded examples for missing, orphaned, mismatched, and duplicate index identities.

Doctor also validates every polymorphic `memory_links` endpoint against the canonical linkable record map. Unsupported source/target types and missing source/target records make the database unhealthy, while the historical link rows remain intact for inspection. Doctor never deletes or rewrites link evidence.

```powershell
python -m memory_api.cli doctor --db .data/proofmem.sqlite3
```

## Explicit search-index repair

FTS is derived state. Repair is therefore explicit and local; ordinary reads and startup never rebuild it automatically.

```powershell
python -m memory_api.cli repair-search-index --db .data/proofmem.sqlite3
```

The command reports before/after health and the rebuilt row count. It deletes and reconstructs only `memory_fts`; canonical records, sources, links, audits, approved procedures, and lifecycle state are unchanged. Existing recall eligibility still excludes forgotten/rejected records and procedure candidates after repair.
