"""Explicit repair for migration ledgers created from Windows checkouts."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from .admin import backup_database, doctor
from .db import MIGRATIONS_DIR, connect, migration_files, migration_ledger_health
from .ownership import normalize_owner_agent_id, require_store_owner

REPAIR_CONTRACT = "windows-checkout-ledger-repair-v1"


def repair_windows_checkout_migration_ledger(
    db_path: str | Path,
    backup_path: str | Path,
    owner_agent_id: str,
    *,
    migrations_dir: str | Path = MIGRATIONS_DIR,
) -> dict[str, Any]:
    """Repair only exact legacy CRLF checkout checksums after a fresh backup."""
    owner = normalize_owner_agent_id(owner_agent_id)
    before = doctor(db_path, migrations_dir=migrations_dir)
    plan = windows_checkout_repair_plan(before, migrations_dir)
    verify_repair_preflight(db_path, owner, before, plan)
    backup = Path(backup_path)
    if backup.exists():
        raise ValueError(f"backup path already exists: {backup}")
    backup_result = create_verified_backup(db_path, backup, owner, migrations_dir, plan)
    apply_repair_plan(db_path, owner, migrations_dir, plan)
    after = doctor(db_path, migrations_dir=migrations_dir)
    if not after["ok"]:
        raise RuntimeError("migration ledger doctor failed after Windows repair")
    return repair_receipt(owner, backup_result, before, after, plan)


def windows_checkout_repair_plan(
    report: dict[str, Any],
    migrations_dir: str | Path,
) -> list[dict[str, str]]:
    """Build a plan only for exact canonical-to-CRLF checkout transformations."""
    ledger = report["migration_ledger"]
    files = {path.stem: path for path in migration_files(migrations_dir)}
    expected = ledger["expected_checksums"]
    stored = ledger["stored_checksums"]
    plan = []
    for migration_id in ledger["mismatched_migration_ids"]:
        canonical = str(expected[migration_id])
        legacy = windows_checkout_sha256(files[migration_id])
        if legacy == canonical or stored[migration_id] != legacy:
            raise ValueError(f"unsupported migration checksum drift: {migration_id}")
        plan.append({"migration_id": migration_id, "before": legacy, "after": canonical})
    return plan


def verify_repair_preflight(
    db_path: str | Path,
    owner: str,
    report: dict[str, Any],
    plan: list[dict[str, str]],
) -> None:
    ledger = report["migration_ledger"]
    if ledger["ledger_version"] != "v2" or not plan:
        raise ValueError("repair requires a checksum-bearing ledger with known Windows drift")
    unsafe = any((
        ledger["inventory_errors"], ledger["unknown_ledger_rows"],
        ledger["missing_checksum_ids"], ledger["invalid_checksum_ids"],
        ledger["missing_migration_files"], ledger["non_prefix_or_gapped"],
    ))
    if unsafe or not unrelated_doctor_health(report):
        raise ValueError("Windows ledger repair preflight has unrelated failures")
    require_store_owner(db_path, owner)


def unrelated_doctor_health(report: dict[str, Any]) -> bool:
    return all((
        report["integrity_check"] == "ok",
        not report["missing_tables"],
        report["search_index"]["ok"],
        report["link_integrity"]["ok"],
        report["projection_boundaries"]["ok"],
    ))


def create_verified_backup(
    db_path: str | Path,
    backup_path: Path,
    owner: str,
    migrations_dir: str | Path,
    expected_plan: list[dict[str, str]],
) -> dict[str, Any]:
    result = backup_database(db_path, backup_path)
    report = doctor(backup_path, migrations_dir=migrations_dir)
    plan = windows_checkout_repair_plan(report, migrations_dir)
    verify_repair_preflight(backup_path, owner, report, plan)
    if plan != expected_plan:
        raise RuntimeError("backup migration repair plan differs from source")
    result["sha256"] = file_sha256(backup_path)
    return result


def apply_repair_plan(
    db_path: str | Path,
    owner: str,
    migrations_dir: str | Path,
    plan: list[dict[str, str]],
) -> None:
    conn = connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT owner_agent_id FROM memory_store_binding WHERE singleton = 1"
        ).fetchone()
        if row is None or str(row["owner_agent_id"]) != owner:
            raise RuntimeError("store owner changed during migration ledger repair")
        for item in plan:
            cursor = conn.execute(
                "UPDATE schema_migrations SET sql_sha256 = ? WHERE id = ? AND sql_sha256 = ?",
                (item["after"], item["migration_id"], item["before"]),
            )
            if cursor.rowcount != 1:
                raise RuntimeError(f"migration ledger changed during repair: {item['migration_id']}")
        health = migration_ledger_health(conn, migrations_dir)
        if not health["ok"] or conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("migration ledger repair transaction did not validate")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def repair_receipt(
    owner: str,
    backup: dict[str, Any],
    before: dict[str, Any],
    after: dict[str, Any],
    plan: list[dict[str, str]],
) -> dict[str, Any]:
    return {
        "contract": REPAIR_CONTRACT,
        "status": "ok",
        "owner_bound": bool(owner),
        "backup": {
            "status": backup["status"],
            "bytes": backup["bytes"],
            "sha256": backup["sha256"],
        },
        "repaired_migration_ids": [item["migration_id"] for item in plan],
        "changes": plan,
        "before": before["migration_ledger"],
        "after": after["migration_ledger"],
    }


def windows_checkout_sha256(path: str | Path) -> str:
    data = Path(path).read_bytes()
    windows_bytes = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    return hashlib.sha256(windows_bytes).hexdigest()


def file_sha256(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
