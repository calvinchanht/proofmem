# Migration ledger v2 contract

Status: implemented; historical contract retained for the standalone ProofMem release.

This contract addresses migration atomicity and applied-SQL drift. Source implements the checksum-bearing ledger. Lifecycle operation names, retrieval rules, ranking, and budgets remain unchanged.

## Standalone release baseline

ProofMem is the standalone open-source release of the OTA-Memory architecture.
For this release, migrations 0001, 0002, and 0006 use neutral SQL defaults of
`default`. This is an explicit SQL-content rebaseline from the pre-export source,
not a checksum repair or an in-place upgrade for older stores. Original CRLF/LF
bytes are preserved apart from those default substitutions. The frozen JSON
contract describes the original implementation baseline and contains no pinned
migration digests; implementation tests compute expected SHA-256 values directly
from the shipped SQL files.

Fresh stores use these shipped bytes. Older stores whose applied hashes describe
the pre-export SQL fail closed and require a fresh database or a separately
reviewed data migration with backups. Never backfill or overwrite an older store's
checksums using these changed bytes to make it appear compatible. The Windows
line-ending repair command cannot bridge this content change. The immutability
rules below apply within each release lineage.

The machine-readable contract is `evals/migration_ledger_v2_contract.json`.

## Measured current behavior

The characterized v0.1.76 migration runner executes each SQL file with `sqlite3.Connection.executescript`, then inserts the migration ID into `schema_migrations`, and relies on the outer session to commit. The reusable characterization script preserves that baseline behavior independently so the finding remains reproducible after source remediation.

Disposable-database characterization proves four unsafe boundaries:

1. A syntax error after the first DDL statement leaves that DDL committed while no ledger row exists.
2. An interruption after `executescript` and before the ledger insert leaves every migration effect committed while no ledger row exists.
3. A later exception after the ledger insert but before the outer commit rolls back the row while the earlier DDL remains committed.
4. Reusing an already-applied migration ID with modified SQL is skipped, and current doctor remains healthy because the ledger stores no SQL checksum.

A syntax error before the first statement produces no migration effect, and normal success records the ID. These control cases show that the observed partial state is caused by the transaction boundary rather than the fixture setup.

Reproduce the characterization with:

```text
python scripts/characterize_migration_atomicity.py --output <report.json>
```

The report deliberately distinguishes a successful characterization from a safe runtime result:

- `characterization_complete: true` means the known behavior was reproduced exactly.
- `current_behavior_safe: false` records the product finding.

## Frozen migration identity

Each migration is identified by its immutable `NNNN_slug.sql` file stem. Files apply in strict ascending four-digit numeric-prefix order.

The SQL identity is SHA-256 over the exact migration file bytes, encoded as 64 lowercase hexadecimal characters. A published migration ID and its bytes are immutable. A changed migration requires a new numbered file.

Because exact bytes are the identity, Git must not perform platform line-ending conversion on migration SQL. `memory_api/migrations/*.sql` is therefore marked `-text` in `.gitattributes`: this preserves the historical byte sequence exactly, including the intentionally mixed legacy state where migrations 0001-0002 are CRLF blobs and 0003-0007 are LF blobs. Do not normalize existing migration line endings and do not relax checksum comparison; release/check-out tooling must preserve the committed bytes instead.

## Ledger schema

Ledger v2 requires one row per migration:

```text
schema_migrations(
  id TEXT PRIMARY KEY,
  sql_sha256 TEXT NOT NULL,
  applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
)
```

Every row must contain a valid checksum. Missing, malformed, unknown, or mismatched rows are unhealthy.

## Atomic application

The migration runner owns the transaction. One migration file and its matching ledger row are one atomic unit.

Required success result:

- all migration schema and data effects commit;
- exactly one matching checksum-bearing ledger row commits.

Required failure result at any interruption point:

- no migration schema or data effects remain;
- no ledger row remains;
- retry begins from the unchanged pre-migration state.

The runner must begin an immediate transaction, execute migration statements inside it, insert the ledger row before commit, and roll back the entire unit on error. Migration SQL files must not contain transaction-control statements such as `BEGIN`, `COMMIT`, `ROLLBACK`, `SAVEPOINT`, or `RELEASE` because transaction ownership belongs to the runner.

## Doctor behavior

Doctor must fail closed when it finds:

- a missing or malformed checksum;
- a checksum mismatch between an applied row and the shipped SQL file;
- an unknown applied migration ID;
- an applied ID whose SQL file is absent;
- a non-prefix or gapped applied sequence.

Doctor must report ledger version, IDs, expected and stored checksums, mismatches, missing files, and unknown rows. A database cannot be healthy while checksum drift exists.

## Legacy ID-only upgrade

Existing v0.1.76 databases have `schema_migrations(id, applied_at)`. Upgrading them requires:

1. a matching online database backup before any ledger change;
2. validation on a disposable copy before live-copy execution;
3. `PRAGMA integrity_check = ok`;
4. only known IDs forming an exact prefix of the shipped migrations;
5. every applied migration file present;
6. no unrelated current doctor failure;
7. checksum backfill from trusted active-release migration file bytes;
8. a clean ledger-v2 doctor result before cutover.

Unknown or non-prefix legacy rows fail closed. The upgrade must not infer that an arbitrary local SQL file was historically applied.

## Known Windows checkout ledger repair

The v0.1.83 portability audit identified a second, narrower legacy state. Some
Windows artifacts created before the migration `-text` guard contained CRLF-converted
copies of canonical LF migration blobs. A store initialized by such an artifact has
a checksum-bearing v2 ledger whose hashes faithfully describe that artifact, but a
later exact-byte release must reject those hashes.

This state is not an arbitrary checksum mismatch and must not weaken normal doctor
or migration validation. The explicit `repair-windows-migration-ledger` command may
rebind a row only when its stored hash equals the deterministic SHA-256 of the
canonical migration after Git-style LF-to-CRLF checkout conversion. The command also
requires the exact configured store owner, a fresh verified SQLite backup, an exact
known migration prefix, no unrelated doctor failure, a transactional compare-and-swap,
and a clean canonical post-repair doctor. Any other drift fails closed. The repair
changes ledger identity only; it does not execute SQL, change schema, or mutate memory
records.

## Compatibility and rollback

Ledger v2 does not authorize changes to existing migration IDs or SQL, lifecycle APIs, retrieval behavior, ranking, budgets, or SQLite canonical truth. Export, import, and backup paths must preserve checksums.

Rollback remains paired: restore the matching runtime database backup and matching release pointer together. Forward-schema write compatibility must never be assumed.

## Implementation and historical validation

Source implementation now:

- creates checksum-bearing v2 ledgers for new databases;
- parses and executes migration statements inside a runner-owned `BEGIN IMMEDIATE` transaction;
- exposes failure injection before and after every statement, before the ledger insert, and after the insert before commit;
- rejects top-level migration transaction controls;
- verifies checksums before skipping applied IDs;
- makes doctor fail closed on malformed, missing, mismatched, unknown, absent-file, and non-prefix ledger states;
- provides an explicit backup-required CLI upgrade for healthy ID-only ledgers;
- preserves checksums across export/import and SQLite backup paths.

Historical pre-export validation covered disposable-copy upgrades, canonical row
counts, and paired database/runtime rollback. Those results describe the original
release lineage; they do not establish compatibility of its databases with this
standalone SQL baseline. Current local validation exercises fresh stores,
transaction failures, checksum drift, export/import, and checkout portability.
