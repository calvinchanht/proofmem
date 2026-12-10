# Migration strategy

ProofMem applies SQL migrations through `memory_api.db.init_db`.

The standalone release rebaselines migrations 0001, 0002, and 0006 with neutral
defaults of `default`. Pre-export stores with different SQL-content checksums
require a fresh database or a separately reviewed data migration with backups.
Neither ledger backfill nor Windows line-ending repair authorizes changing those
hashes. See the [release baseline](migration_ledger_v2_contract.md#standalone-release-baseline).

## Current layout

```text
memory_api/migrations/
  0001_initial.sql
  0002_memory_links.sql
  0003_procedures.sql
  0004_lifecycle_replay.sql
  0005_lifecycle_project_replay.sql
  0006_scoped_projection_provenance.sql
  0007_store_owner_binding.sql
```

New databases store:

```text
schema_migrations(id, sql_sha256, applied_at)
```

`sql_sha256` is SHA-256 over the exact migration-file bytes. An applied ID with a different checksum fails closed instead of being silently skipped.

## Atomic application

The migration runner owns one `BEGIN IMMEDIATE` transaction per migration file. It executes each parsed SQL statement and inserts the matching checksum-bearing ledger row before commit. Any statement failure or injected interruption rolls back both the migration effects and the row.

Migration files may not own transactions. Top-level `BEGIN`, `COMMIT`, `ROLLBACK`, `SAVEPOINT`, and `RELEASE` statements are rejected.

## Existing ID-only databases

Older databases, including the retained v0.1.76 rollback backup, use:

```text
schema_migrations(id, applied_at)
```

Source code does not upgrade an ID-only ledger implicitly. `init_db` fails closed and requires the explicit administrative path:

```text
python -m memory_api.cli upgrade-migration-ledger \
  --db <database.sqlite3> \
  --backup <fresh-pre-upgrade-backup.sqlite3>
```

The command requires a healthy known-prefix legacy ledger, creates the named backup before changing the database, backfills checksums from trusted shipped migration bytes, and requires a clean ledger-v2 doctor result after the transaction. Unknown IDs, missing files, gaps, unrelated doctor failures, or an existing backup path stop the upgrade.

Always validate this operation on a disposable database copy before touching a live copy. Deployment rollback remains paired: restore the matching database backup and matching release pointer together.

## Windows checkout checksum repair

Some pre-v0.1.83 Windows deployment artifacts were created after Git converted the
published LF migration blobs to CRLF. Those stores have a valid v2 ledger, but its
checksums identify the converted checkout bytes rather than the canonical published
bytes. They require this separate administrative command before a canonical release
can open them:

```text
python -m memory_api.cli repair-windows-migration-ledger \
  --db <database.sqlite3> \
  --backup <fresh-pre-repair-backup.sqlite3> \
  --owner-agent-id <exact-store-owner>
```

The command accepts only the exact SHA-256 values produced by converting each
canonical migration's line endings to a Windows checkout. It requires an exact owner
binding, a known-prefix v2 ledger, healthy integrity/index/link/projection checks, and
a verified fresh SQLite backup. It then compare-and-swaps only the known ledger rows
inside one immediate transaction and requires a clean post-repair doctor. Unknown
hashes, gaps, extra rows, owner mismatch, unrelated health failures, a changed row,
or an existing backup path fail closed. Stop the host memory writer and validate a
disposable database copy before repairing a live store.

## Doctor behavior

Doctor reports ledger version, applied IDs, expected and stored checksums, checksum mismatches, missing or invalid values, missing files, unknown rows, and non-prefix sequences. Overall health is false whenever ledger drift exists.

## Lifecycle replay metadata

Migration `0004_lifecycle_replay` adds two operational tables:

- `lifecycle_requests` binds one operation/project/idempotency key to a canonical request digest and stored response receipt.
- `lifecycle_candidate_results` binds explicit candidate keys to per-candidate digests and results so a partial write retry can avoid duplicating successful candidates.

Migration `0005_lifecycle_project_replay` upgrades the original ledger key to include `project_id`. This permits the same host-generated idempotency key in different projects without cross-project collision while preserving existing receipts.

These tables are SQLite runtime metadata. They do not replace sources, observations, events, links, audits, projections, or procedures. They are included in JSON export/import and SQLite backups.

## Policy

- Published migration IDs and SQL bytes are immutable.
- Every schema change requires a new numbered migration.
- Real user databases require an explicit backup before ledger or schema changes.
- SQLite remains canonical runtime truth.
- Migration application must remain explicit, tested, checksummed, and auditable.
