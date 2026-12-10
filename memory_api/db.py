"""SQLite connection and migration helpers."""

from __future__ import annotations

import hashlib
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator

MIGRATIONS_DIR = Path(__file__).with_name("migrations")
MIGRATION_NAME = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")
CHECKSUM = re.compile(r"^[0-9a-f]{64}$")
FORBIDDEN_TRANSACTION_STATEMENTS = {
    "BEGIN", "COMMIT", "ROLLBACK", "SAVEPOINT", "RELEASE",
}
V2_COLUMNS = ["id", "sql_sha256", "applied_at"]
LEGACY_COLUMNS = ["id", "applied_at"]
FailureInjector = Callable[[str, int | None, str], None]


class MigrationError(RuntimeError):
    """Base error for fail-closed migration handling."""


class MigrationLedgerError(MigrationError):
    """The migration ledger is missing, unsupported, or inconsistent."""


class MigrationChecksumError(MigrationLedgerError):
    """An applied migration checksum differs from shipped SQL bytes."""


def connect(db_path: str | Path) -> sqlite3.Connection:
    """Open a SQLite connection with required pragmas."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def session(db_path: str | Path) -> Iterator[sqlite3.Connection]:
    """Open, commit/rollback, and close a SQLite connection."""
    conn = connect(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(
    db_path: str | Path,
    *,
    migrations_dir: str | Path = MIGRATIONS_DIR,
) -> None:
    """Apply every shipped migration with checksum and atomicity checks."""
    conn = connect(db_path)
    try:
        ensure_migration_table(conn)
        for migration in migration_files(migrations_dir):
            apply_migration(conn, migration)
    finally:
        conn.close()


def create_migration_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE schema_migrations (
            id TEXT PRIMARY KEY,
            sql_sha256 TEXT NOT NULL
                CHECK(length(sql_sha256) = 64)
                CHECK(sql_sha256 NOT GLOB '*[^0-9a-f]*'),
            applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )


def ensure_migration_table(conn: sqlite3.Connection) -> None:
    """Create ledger v2 or reject an implicit legacy-ledger mutation."""
    if not table_exists(conn, "schema_migrations"):
        create_migration_table(conn)
        return
    columns = migration_ledger_columns(conn)
    if columns == V2_COLUMNS:
        return
    if columns == LEGACY_COLUMNS:
        raise MigrationLedgerError(
            "legacy schema_migrations requires explicit backed-up upgrade"
        )
    raise MigrationLedgerError(
        f"unsupported schema_migrations columns: {columns}"
    )


def migration_files(
    migrations_dir: str | Path = MIGRATIONS_DIR,
) -> list[Path]:
    """Return strictly ordered migration files with valid immutable IDs."""
    paths = sorted(Path(migrations_dir).glob("*.sql"))
    prefixes: list[int] = []
    for path in paths:
        match = MIGRATION_NAME.fullmatch(path.name)
        if match is None:
            raise MigrationError(f"invalid migration filename: {path.name}")
        prefixes.append(int(match.group(1)))
    if len(prefixes) != len(set(prefixes)):
        raise MigrationError("migration numeric prefixes must be unique")
    if prefixes != sorted(prefixes):
        raise MigrationError("migration numeric prefixes must be ascending")
    return paths


def migration_sha256(path: str | Path) -> str:
    """Hash exact migration file bytes."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def apply_migration(
    conn: sqlite3.Connection,
    path: Path,
    *,
    failure_injector: FailureInjector | None = None,
) -> None:
    """Apply one migration and its ledger row in one owned transaction."""
    ensure_migration_table(conn)
    migration_id = path.stem
    checksum = migration_sha256(path)
    if migration_applied(conn, migration_id, checksum):
        return
    statements = migration_statements(path)
    execute_migration_transaction(
        conn, migration_id, checksum, statements, failure_injector,
    )


def execute_migration_transaction(
    conn: sqlite3.Connection,
    migration_id: str,
    checksum: str,
    statements: list[str],
    failure_injector: FailureInjector | None,
) -> None:
    if conn.in_transaction:
        raise MigrationError("migration runner requires no active transaction")
    conn.execute("BEGIN IMMEDIATE")
    try:
        execute_statements(conn, statements, failure_injector)
        inject(failure_injector, "before_ledger_insert", None, "")
        conn.execute(
            "INSERT INTO schema_migrations(id, sql_sha256) VALUES (?, ?)",
            (migration_id, checksum),
        )
        inject(failure_injector, "after_ledger_insert", None, "")
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def execute_statements(
    conn: sqlite3.Connection,
    statements: list[str],
    failure_injector: FailureInjector | None,
) -> None:
    for index, statement in enumerate(statements):
        inject(failure_injector, "before_statement", index, statement)
        conn.execute(statement)
        inject(failure_injector, "after_statement", index, statement)


def inject(
    failure_injector: FailureInjector | None,
    event: str,
    index: int | None,
    statement: str,
) -> None:
    if failure_injector is not None:
        failure_injector(event, index, statement)


def migration_statements(path: str | Path) -> list[str]:
    raw = Path(path).read_bytes()
    try:
        sql = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise MigrationError(f"migration is not UTF-8: {Path(path).name}") from exc
    statements = split_sql_statements(sql)
    reject_transaction_statements(statements)
    if not statements:
        raise MigrationError(f"migration has no SQL statements: {Path(path).name}")
    return statements


def split_sql_statements(sql: str) -> list[str]:
    """Split SQL with SQLite's parser-aware completion predicate."""
    statements: list[str] = []
    buffer = ""
    for char in sql:
        buffer += char
        if char == ";" and sqlite3.complete_statement(buffer):
            if sql_has_content(buffer):
                statements.append(buffer.strip())
            buffer = ""
    if sql_has_content(buffer):
        raise MigrationError("migration contains an incomplete SQL statement")
    return statements


def sql_has_content(sql: str) -> bool:
    cleaned = re.sub(r"/\*.*?\*/", " ", sql, flags=re.DOTALL)
    cleaned = re.sub(r"--[^\n]*", " ", cleaned)
    return bool(cleaned.strip())


def reject_transaction_statements(statements: list[str]) -> None:
    for statement in statements:
        keyword = first_statement_keyword(statement)
        if keyword in FORBIDDEN_TRANSACTION_STATEMENTS:
            raise MigrationError(
                f"migration transaction control is forbidden: {keyword}"
            )


def first_statement_keyword(statement: str) -> str:
    cleaned = re.sub(r"\A(?:\s|--[^\n]*(?:\n|$)|/\*.*?\*/)*", "", statement, flags=re.DOTALL)
    match = re.match(r"([A-Za-z]+)", cleaned)
    return match.group(1).upper() if match else ""


def migration_applied(
    conn: sqlite3.Connection,
    migration_id: str,
    expected_checksum: str | None = None,
) -> bool:
    columns = migration_ledger_columns(conn)
    checksum_column = "sql_sha256" in columns
    selected = "id, sql_sha256" if checksum_column else "id"
    row = conn.execute(
        f"SELECT {selected} FROM schema_migrations WHERE id = ?",
        (migration_id,),
    ).fetchone()
    if row is None:
        return False
    if expected_checksum is not None:
        verify_applied_checksum(row, expected_checksum, checksum_column)
    return True


def verify_applied_checksum(
    row: sqlite3.Row,
    expected_checksum: str,
    checksum_column: bool,
) -> None:
    if not checksum_column:
        raise MigrationLedgerError("applied migration has no checksum")
    stored = str(row["sql_sha256"] or "")
    if stored != expected_checksum:
        raise MigrationChecksumError(
            f"migration checksum mismatch for {row['id']}"
        )


def applied_migrations(db_path: str | Path) -> list[str]:
    """Return applied migration IDs without mutating a legacy ledger."""
    conn = connect(db_path)
    try:
        if not table_exists(conn, "schema_migrations"):
            return []
        rows = conn.execute(
            "SELECT id FROM schema_migrations ORDER BY id"
        ).fetchall()
        return [str(row["id"]) for row in rows]
    finally:
        conn.close()


def migration_ledger_health(
    conn: sqlite3.Connection,
    migrations_dir: str | Path = MIGRATIONS_DIR,
) -> dict[str, object]:
    """Compare ledger rows with shipped migration IDs and byte digests."""
    files, inventory_errors = safe_migration_files(migrations_dir)
    expected = {path.stem: migration_sha256(path) for path in files}
    if not table_exists(conn, "schema_migrations"):
        return missing_ledger_health(expected, inventory_errors)
    columns = migration_ledger_columns(conn)
    rows = read_migration_rows(conn, columns)
    return ledger_health_result(columns, rows, expected, inventory_errors)


def safe_migration_files(
    migrations_dir: str | Path,
) -> tuple[list[Path], list[str]]:
    try:
        return migration_files(migrations_dir), []
    except MigrationError as exc:
        return [], [str(exc)]


def read_migration_rows(
    conn: sqlite3.Connection,
    columns: list[str],
) -> list[dict[str, object]]:
    if "id" not in columns:
        return []
    selected = "id, sql_sha256" if "sql_sha256" in columns else "id"
    return [
        dict(row)
        for row in conn.execute(
            f"SELECT {selected} FROM schema_migrations ORDER BY id"
        ).fetchall()
    ]


def ledger_health_result(
    columns: list[str],
    rows: list[dict[str, object]],
    expected: dict[str, str],
    inventory_errors: list[str],
) -> dict[str, object]:
    version = ledger_version(columns)
    applied = [str(row["id"]) for row in rows]
    stored = {str(row["id"]): row.get("sql_sha256") for row in rows}
    unknown = sorted(set(applied) - set(expected))
    missing_checksums = sorted(key for key, value in stored.items() if not value)
    invalid = sorted(key for key, value in stored.items() if value and not CHECKSUM.fullmatch(str(value)))
    mismatched = sorted(key for key, value in stored.items() if key in expected and value != expected[key])
    prefix_ok = applied == list(expected)[:len(applied)]
    ok = version == "v2" and not any((inventory_errors, unknown, missing_checksums, invalid, mismatched)) and prefix_ok
    return {
        "ok": ok,
        "ledger_version": version,
        "columns": columns,
        "applied_migration_ids": applied,
        "expected_checksums": expected,
        "stored_checksums": stored,
        "mismatched_migration_ids": mismatched,
        "missing_checksum_ids": missing_checksums,
        "invalid_checksum_ids": invalid,
        "missing_migration_files": unknown,
        "unknown_ledger_rows": unknown,
        "non_prefix_or_gapped": not prefix_ok,
        "inventory_errors": inventory_errors,
        "upgradeable": version == "legacy" and prefix_ok and not unknown and not inventory_errors,
    }


def missing_ledger_health(
    expected: dict[str, str],
    inventory_errors: list[str],
) -> dict[str, object]:
    return {
        "ok": False,
        "ledger_version": "missing",
        "columns": [],
        "applied_migration_ids": [],
        "expected_checksums": expected,
        "stored_checksums": {},
        "mismatched_migration_ids": [],
        "missing_checksum_ids": [],
        "invalid_checksum_ids": [],
        "missing_migration_files": [],
        "unknown_ledger_rows": [],
        "non_prefix_or_gapped": False,
        "inventory_errors": inventory_errors,
        "upgradeable": False,
    }


def ledger_version(columns: list[str]) -> str:
    if columns == V2_COLUMNS:
        return "v2"
    if columns == LEGACY_COLUMNS:
        return "legacy"
    return "unsupported"


def migration_ledger_columns(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute("PRAGMA table_info(schema_migrations)").fetchall()
    return [str(row["name"]) for row in rows]


def upgrade_legacy_migration_ledger(
    conn: sqlite3.Connection,
    migrations_dir: str | Path = MIGRATIONS_DIR,
) -> dict[str, object]:
    """Upgrade one validated legacy ledger inside an atomic transaction."""
    health = migration_ledger_health(conn, migrations_dir)
    verify_legacy_upgrade_preconditions(conn, health)
    rows = conn.execute(
        "SELECT id, applied_at FROM schema_migrations ORDER BY id"
    ).fetchall()
    expected = dict(health["expected_checksums"])
    if conn.in_transaction:
        raise MigrationLedgerError("legacy upgrade requires no active transaction")
    conn.execute("BEGIN IMMEDIATE")
    try:
        rebuild_legacy_ledger(conn, rows, expected)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return migration_ledger_health(conn, migrations_dir)


def verify_legacy_upgrade_preconditions(
    conn: sqlite3.Connection,
    health: dict[str, object],
) -> None:
    integrity = str(conn.execute("PRAGMA integrity_check").fetchone()[0])
    if integrity != "ok":
        raise MigrationLedgerError(f"integrity check failed: {integrity}")
    if health["ledger_version"] != "legacy":
        raise MigrationLedgerError("legacy ID-only migration ledger required")
    if not health["upgradeable"]:
        raise MigrationLedgerError("legacy migration ledger is not an exact known prefix")


def rebuild_legacy_ledger(
    conn: sqlite3.Connection,
    rows: list[sqlite3.Row],
    expected: dict[str, str],
) -> None:
    conn.execute("ALTER TABLE schema_migrations RENAME TO schema_migrations_legacy")
    create_migration_table(conn)
    for row in rows:
        migration_id = str(row["id"])
        conn.execute(
            "INSERT INTO schema_migrations(id, sql_sha256, applied_at) VALUES (?, ?, ?)",
            (migration_id, expected[migration_id], row["applied_at"]),
        )
    conn.execute("DROP TABLE schema_migrations_legacy")


def table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    ).fetchone()
    return row is not None
