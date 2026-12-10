"""Admin, backup, export, import, and health helpers."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from .db import (
    MIGRATIONS_DIR,
    connect,
    init_db,
    migration_ledger_health,
    session,
    upgrade_legacy_migration_ledger,
)
from .storage import upsert_fts
from .links import link_integrity_health
from .projection_health import projection_boundary_health

EXPORT_TABLES = [
    "memory_store_binding",
    "sources", "observations", "events", "entities", "entity_aliases", "facts", "relationships",
    "projects", "tasks", "preferences", "approved_procedures", "write_audits", "memory_links",
    "memory_summaries", "lifecycle_requests", "lifecycle_candidate_results",
    "schema_migrations",
]
RESTORE_ORDER = [table for table in EXPORT_TABLES if table != "schema_migrations"]
INDEX_SOURCE_TABLES = {"observations", "events", "projects", "tasks", "preferences"}
REQUIRED_TABLES = set(EXPORT_TABLES) | {"memory_fts"}
INDEX_SAMPLE_LIMIT = 20


def export_json(db_path: str | Path, output_path: str | Path) -> dict[str, Any]:
    """Export stable tables to a JSON file."""
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    data = {"format": "ota-memory-export-v1", "tables": read_tables(db_path)}
    output.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    return {"status": "ok", "output": str(output), "counts": table_counts(data)}


def import_json(db_path: str | Path, input_path: str | Path) -> dict[str, Any]:
    """Import an `ota-memory-export-v1` JSON file into an initialized database."""
    data = json.loads(Path(input_path).read_text(encoding="utf-8"))
    if data.get("format") != "ota-memory-export-v1":
        raise ValueError("unsupported export format")
    init_db(db_path)
    with session(db_path) as conn:
        restore_tables(conn, data.get("tables", {}))
        rebuild_fts(conn)
    return {"status": "ok", "input": str(input_path), "counts": table_counts(data)}


def backup_database(db_path: str | Path, output_path: str | Path) -> dict[str, Any]:
    """Create a SQLite backup file without creating or aliasing the source."""
    source = Path(db_path)
    output = Path(output_path)
    if not source.is_file():
        raise FileNotFoundError(f"backup source database missing: {source}")
    if _backup_paths_alias(source, output):
        raise ValueError("backup output must differ from source database")
    output.parent.mkdir(parents=True, exist_ok=True)
    copy_sqlite(source, output)
    return {"status": "ok", "output": str(output), "bytes": output.stat().st_size}


def _backup_paths_alias(source: Path, output: Path) -> bool:
    """Return whether source/output name the same file, including links."""
    if source.resolve() == output.resolve(strict=False):
        return True
    if output.exists():
        try:
            return source.samefile(output)
        except OSError:
            return False
    return False


def doctor(
    db_path: str | Path,
    *,
    migrations_dir: str | Path = MIGRATIONS_DIR,
) -> dict[str, Any]:
    """Return schema, migration, integrity, and derived-index health."""
    with session(db_path) as conn:
        tables = existing_tables(conn)
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        index_health = search_index_health(conn, tables)
        link_health = link_integrity_health(conn) if "memory_links" in tables else unavailable_link_health()
        projection_health = projection_boundary_health(conn)
        ledger_health = migration_ledger_health(conn, migrations_dir)
    missing = sorted(
        table for table in REQUIRED_TABLES
        if table not in tables and table != "schema_migrations"
    )
    ok = not missing and integrity == "ok"
    ok = ok and index_health["ok"] and link_health["ok"]
    ok = ok and projection_health["ok"] and ledger_health["ok"]
    return {
        "ok": ok,
        "integrity_check": integrity,
        "applied_migrations": ledger_health["applied_migration_ids"],
        "migration_ledger": ledger_health,
        "missing_tables": missing,
        "search_index": index_health,
        "link_integrity": link_health,
        "projection_boundaries": projection_health,
    }


def upgrade_migration_ledger(
    db_path: str | Path,
    backup_path: str | Path,
    *,
    migrations_dir: str | Path = MIGRATIONS_DIR,
) -> dict[str, Any]:
    """Back up and explicitly upgrade one healthy ID-only ledger."""
    before = doctor(db_path, migrations_dir=migrations_dir)
    verify_upgrade_preflight(before)
    backup = Path(backup_path)
    if backup.exists():
        raise ValueError(f"backup path already exists: {backup}")
    backup_result = backup_database(db_path, backup)
    conn = connect(db_path)
    try:
        upgrade_legacy_migration_ledger(conn, migrations_dir)
    finally:
        conn.close()
    after = doctor(db_path, migrations_dir=migrations_dir)
    if not after["ok"]:
        raise RuntimeError("ledger-v2 doctor failed after upgrade")
    return {
        "status": "ok",
        "backup": backup_result,
        "before": before["migration_ledger"],
        "after": after["migration_ledger"],
    }


def verify_upgrade_preflight(report: dict[str, Any]) -> None:
    ledger = report["migration_ledger"]
    if ledger["ledger_version"] != "legacy" or not ledger["upgradeable"]:
        raise ValueError("legacy ledger must be an exact known migration prefix")
    unrelated_ok = report["integrity_check"] == "ok" and not report["missing_tables"]
    unrelated_ok = unrelated_ok and report["search_index"]["ok"]
    unrelated_ok = unrelated_ok and report["link_integrity"]["ok"]
    unrelated_ok = unrelated_ok and report["projection_boundaries"]["ok"]
    if not unrelated_ok:
        raise ValueError("legacy ledger upgrade preflight has unrelated doctor failures")


def unavailable_link_health() -> dict[str, Any]:
    return {
        "ok": False,
        "total_links": 0,
        "unsupported_sources_count": 0,
        "unsupported_targets_count": 0,
        "missing_sources_count": 0,
        "missing_targets_count": 0,
        "unsupported_sources": [],
        "unsupported_targets": [],
        "missing_sources": [],
        "missing_targets": [],
    }


def repair_search_index(db_path: str | Path) -> dict[str, Any]:
    """Explicitly rebuild the derived FTS index and report before/after health."""
    with session(db_path) as conn:
        tables = existing_tables(conn)
        before = search_index_health(conn, tables)
        if before["unavailable_tables"]:
            missing = ", ".join(before["unavailable_tables"])
            raise ValueError(f"search index repair unavailable; missing tables: {missing}")
        rebuild_fts(conn)
        after = search_index_health(conn, tables)
    return {
        "status": "ok" if after["ok"] else "error",
        "rebuilt_rows": after["actual_rows"],
        "before": before,
        "after": after,
    }


def search_index_health(
    conn: sqlite3.Connection,
    tables: set[str] | None = None,
) -> dict[str, Any]:
    """Compare canonical indexable records with exact FTS rows."""
    tables = tables or existing_tables(conn)
    unavailable = sorted((INDEX_SOURCE_TABLES | {"memory_fts"}) - tables)
    if unavailable:
        return unavailable_index_health(unavailable)
    expected = canonical_index_rows(conn)
    actual, duplicate_keys, actual_row_count = actual_index_rows(conn)
    missing = sorted(set(expected) - set(actual))
    orphaned = sorted(set(actual) - set(expected))
    mismatched = sorted(
        key for key in set(expected) & set(actual) if expected[key] != actual[key]
    )
    return index_health_result(
        expected, actual, actual_row_count, missing, orphaned, mismatched,
        duplicate_keys,
    )


def unavailable_index_health(missing_tables: list[str]) -> dict[str, Any]:
    return {
        "ok": False,
        "available": False,
        "expected_rows": 0,
        "actual_rows": 0,
        "missing_count": 0,
        "orphaned_count": 0,
        "mismatched_count": 0,
        "duplicate_count": 0,
        "missing": [],
        "orphaned": [],
        "mismatched": [],
        "duplicates": [],
        "unavailable_tables": missing_tables,
    }


def canonical_index_rows(
    conn: sqlite3.Connection,
) -> dict[tuple[str, str], tuple[str, str]]:
    rows: dict[tuple[str, str], tuple[str, str]] = {}
    add_index_rows(conn, rows, "observations", "Observation", "content", "observation")
    add_index_rows(conn, rows, "events", "event_type", "summary", "event")
    for table, title_col, body_col, kind in projection_sources():
        add_index_rows(conn, rows, table, title_col, body_col, kind)
    return rows


def add_index_rows(
    conn: sqlite3.Connection,
    result: dict[tuple[str, str], tuple[str, str]],
    table: str,
    title_column: str,
    body_column: str,
    record_type: str,
) -> None:
    title_sql = f"'{title_column}'" if table == "observations" else title_column
    sql = f"SELECT id, {title_sql} AS title, {body_column} AS body FROM {table}"
    for row in conn.execute(sql):
        result[(record_type, row["id"])] = (str(row["title"] or ""), str(row["body"] or ""))


def actual_index_rows(
    conn: sqlite3.Connection,
) -> tuple[dict[tuple[str, str], tuple[str, str]], list[tuple[str, str]], int]:
    sql = "SELECT record_type, record_id, title, body FROM memory_fts"
    result: dict[tuple[str, str], tuple[str, str]] = {}
    duplicates: set[tuple[str, str]] = set()
    row_count = 0
    for row in conn.execute(sql):
        key = (row["record_type"], row["record_id"])
        if key in result:
            duplicates.add(key)
        result[key] = (str(row["title"] or ""), str(row["body"] or ""))
        row_count += 1
    return result, sorted(duplicates), row_count


def index_health_result(
    expected: dict[tuple[str, str], tuple[str, str]],
    actual: dict[tuple[str, str], tuple[str, str]],
    actual_row_count: int,
    missing: list[tuple[str, str]],
    orphaned: list[tuple[str, str]],
    mismatched: list[tuple[str, str]],
    duplicates: list[tuple[str, str]],
) -> dict[str, Any]:
    return {
        "ok": not missing and not orphaned and not mismatched and not duplicates,
        "available": True,
        "expected_rows": len(expected),
        "actual_rows": actual_row_count,
        "missing_count": len(missing),
        "orphaned_count": len(orphaned),
        "mismatched_count": len(mismatched),
        "duplicate_count": len(duplicates),
        "missing": index_examples(missing),
        "orphaned": index_examples(orphaned),
        "mismatched": index_examples(mismatched),
        "duplicates": index_examples(duplicates),
        "unavailable_tables": [],
    }


def index_examples(keys: list[tuple[str, str]]) -> list[str]:
    return [f"{record_type}:{record_id}" for record_type, record_id in keys[:INDEX_SAMPLE_LIMIT]]


def read_tables(db_path: str | Path) -> dict[str, list[dict[str, Any]]]:
    with session(db_path) as conn:
        return {table: read_table(conn, table) for table in EXPORT_TABLES if table_exists(conn, table)}


def restore_tables(conn: sqlite3.Connection, tables: dict[str, list[dict[str, Any]]]) -> None:
    for table in reversed(RESTORE_ORDER):
        if table_exists(conn, table):
            conn.execute(f"DELETE FROM {table}")
    for table in RESTORE_ORDER:
        for row in tables.get(table, []):
            insert_row(conn, table, row)


def insert_row(conn: sqlite3.Connection, table: str, row: dict[str, Any]) -> None:
    columns = list(row.keys())
    allowed_columns = {
        item["name"] for item in conn.execute("SELECT name FROM pragma_table_info(?)", (table,))
    }
    unexpected = sorted(set(columns) - allowed_columns)
    if unexpected:
        raise ValueError(f"unsupported import columns for {table}: {unexpected}")
    placeholders = ", ".join("?" for _ in columns)
    sql = f"INSERT OR REPLACE INTO {table}({', '.join(columns)}) VALUES ({placeholders})"
    conn.execute(sql, [row[column] for column in columns])


def rebuild_fts(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM memory_fts")
    rows = canonical_index_rows(conn)
    for record_type, record_id in sorted(rows):
        title, body = rows[(record_type, record_id)]
        upsert_fts(conn, record_type, record_id, title, body)


def projection_sources() -> list[tuple[str, str, str, str]]:
    return [("projects", "name", "summary", "project"), ("tasks", "title", "summary", "task"), ("preferences", "key", "value", "preference")]


def read_table(conn: sqlite3.Connection, table: str) -> list[dict[str, Any]]:
    return [dict(row) for row in conn.execute(f"SELECT * FROM {table}").fetchall()]


def table_exists(conn: sqlite3.Connection, table: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone() is not None


def existing_tables(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'virtual')").fetchall()
    return {row["name"] for row in rows}


def table_counts(data: dict[str, Any]) -> dict[str, int]:
    return {table: len(rows) for table, rows in data["tables"].items()}


def copy_sqlite(source: Path, output: Path) -> None:
    src = sqlite3.connect(source)
    dst = sqlite3.connect(output)
    try:
        src.backup(dst)
        dst.commit()
    finally:
        dst.close()
        src.close()
