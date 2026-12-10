from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from memory_api.admin import doctor, export_json, import_json, upgrade_migration_ledger
from memory_api.db import (
    MIGRATIONS_DIR,
    MigrationChecksumError,
    MigrationError,
    MigrationLedgerError,
    apply_migration,
    connect,
    ensure_migration_table,
    init_db,
    migration_files,
    migration_sha256,
)

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).parent / "fixtures/migration_atomicity/0007_success.sql"


class InjectedMigrationFailure(RuntimeError):
    pass


class MigrationLedgerV2ImplementationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def database(self, name: str = "memory.sqlite3") -> Path:
        return self.root / name

    def table_names(self, db_path: Path) -> list[str]:
        conn = sqlite3.connect(db_path)
        try:
            rows = conn.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
                "ORDER BY name"
            ).fetchall()
            return [row[0] for row in rows]
        finally:
            conn.close()

    def ledger_rows(self, db_path: Path) -> list[tuple[str, str]]:
        conn = sqlite3.connect(db_path)
        try:
            return conn.execute(
                "SELECT id, sql_sha256 FROM schema_migrations ORDER BY id"
            ).fetchall()
        finally:
            conn.close()

    def rebuild_as_legacy(self, db_path: Path) -> None:
        conn = sqlite3.connect(db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "ALTER TABLE schema_migrations RENAME TO schema_migrations_v2"
            )
            conn.execute(
                "CREATE TABLE schema_migrations ("
                "id TEXT PRIMARY KEY, "
                "applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
            )
            conn.execute(
                "INSERT INTO schema_migrations(id, applied_at) "
                "SELECT id, applied_at FROM schema_migrations_v2"
            )
            conn.execute("DROP TABLE schema_migrations_v2")
            conn.commit()
        finally:
            conn.close()

    def copied_migrations(self, name: str = "migrations") -> Path:
        output = self.root / name
        shutil.copytree(MIGRATIONS_DIR, output)
        return output

    def failure_injector(
        self, target_event: str, target_index: int | None
    ):
        def inject(event: str, index: int | None, statement: str) -> None:
            del statement
            if event == target_event and index == target_index:
                raise InjectedMigrationFailure(f"{event}:{index}")

        return inject

    def assert_atomic_failure(
        self, event: str, index: int | None, case_name: str
    ) -> None:
        db_path = self.database(f"{case_name}.sqlite3")
        conn = connect(db_path)
        try:
            ensure_migration_table(conn)
            with self.assertRaises(InjectedMigrationFailure):
                apply_migration(
                    conn,
                    FIXTURE,
                    failure_injector=self.failure_injector(event, index),
                )
        finally:
            conn.close()
        self.assertEqual(self.table_names(db_path), ["schema_migrations"])
        self.assertEqual(self.ledger_rows(db_path), [])
        retry = connect(db_path)
        try:
            apply_migration(retry, FIXTURE)
        finally:
            retry.close()
        self.assertIn("migration_probe_a", self.table_names(db_path))
        self.assertEqual(self.ledger_rows(db_path)[0][0], "0007_success")

    def test_fresh_database_uses_exact_byte_checksums(self) -> None:
        db_path = self.database()
        init_db(db_path)
        health = doctor(db_path)["migration_ledger"]
        expected = {
            path.stem: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in migration_files()
        }
        self.assertTrue(health["ok"])
        self.assertEqual(health["ledger_version"], "v2")
        self.assertEqual(health["columns"], ["id", "sql_sha256", "applied_at"])
        self.assertEqual(health["stored_checksums"], expected)

    def test_failure_before_and_after_every_statement_is_atomic(self) -> None:
        for index in (0, 1):
            for event in ("before_statement", "after_statement"):
                with self.subTest(event=event, index=index):
                    self.assert_atomic_failure(event, index, f"{event}-{index}")

    def test_failure_at_both_ledger_boundaries_is_atomic(self) -> None:
        for event in ("before_ledger_insert", "after_ledger_insert"):
            with self.subTest(event=event):
                self.assert_atomic_failure(event, None, event)

    def test_transaction_control_statements_are_rejected(self) -> None:
        db_path = self.database()
        migration = self.root / "0007_forbidden.sql"
        migration.write_text(
            "BEGIN IMMEDIATE;\nCREATE TABLE forbidden_probe(id INTEGER);\nCOMMIT;\n",
            encoding="utf-8",
        )
        conn = connect(db_path)
        try:
            ensure_migration_table(conn)
            with self.assertRaisesRegex(MigrationError, "transaction control"):
                apply_migration(conn, migration)
        finally:
            conn.close()
        self.assertEqual(self.table_names(db_path), ["schema_migrations"])

    def test_apply_detects_checksum_drift_before_skipping(self) -> None:
        db_path = self.database()
        init_db(db_path)
        altered = self.root / "0006_scoped_projection_provenance.sql"
        source = MIGRATIONS_DIR / altered.name
        altered.write_bytes(source.read_bytes() + b"\n-- drift\n")
        conn = connect(db_path)
        try:
            with self.assertRaises(MigrationChecksumError):
                apply_migration(conn, altered)
        finally:
            conn.close()

    def test_doctor_reports_checksum_drift(self) -> None:
        db_path = self.database()
        init_db(db_path)
        migrations = self.copied_migrations()
        target = migrations / "0006_scoped_projection_provenance.sql"
        target.write_bytes(target.read_bytes() + b"\n-- drift\n")
        health = doctor(db_path, migrations_dir=migrations)
        self.assertFalse(health["ok"])
        self.assertEqual(
            health["migration_ledger"]["mismatched_migration_ids"],
            ["0006_scoped_projection_provenance"],
        )

    def test_doctor_reports_invalid_and_missing_checksums(self) -> None:
        db_path = self.database()
        init_db(db_path)
        conn = sqlite3.connect(db_path)
        try:
            conn.execute("PRAGMA ignore_check_constraints = ON")
            conn.execute(
                "UPDATE schema_migrations SET sql_sha256 = '' WHERE id = '0001_initial'"
            )
            conn.execute(
                "UPDATE schema_migrations SET sql_sha256 = 'xyz' WHERE id = '0002_memory_links'"
            )
            conn.commit()
        finally:
            conn.close()
        ledger = doctor(db_path)["migration_ledger"]
        self.assertEqual(ledger["missing_checksum_ids"], ["0001_initial"])
        self.assertEqual(ledger["invalid_checksum_ids"], ["0002_memory_links"])
        self.assertFalse(ledger["ok"])

    def test_doctor_reports_unknown_missing_file_and_gap(self) -> None:
        db_path = self.database()
        init_db(db_path)
        conn = sqlite3.connect(db_path)
        try:
            conn.execute(
                "INSERT INTO schema_migrations(id, sql_sha256) VALUES (?, ?)",
                ("9999_unknown", "0" * 64),
            )
            conn.execute(
                "DELETE FROM schema_migrations WHERE id = '0003_procedures'"
            )
            conn.commit()
        finally:
            conn.close()
        ledger = doctor(db_path)["migration_ledger"]
        self.assertEqual(ledger["unknown_ledger_rows"], ["9999_unknown"])
        self.assertEqual(ledger["missing_migration_files"], ["9999_unknown"])
        self.assertTrue(ledger["non_prefix_or_gapped"])
        self.assertFalse(ledger["ok"])

    def test_legacy_ledger_requires_explicit_upgrade(self) -> None:
        db_path = self.database()
        init_db(db_path)
        self.rebuild_as_legacy(db_path)
        with self.assertRaisesRegex(MigrationLedgerError, "explicit backed-up upgrade"):
            init_db(db_path)
        ledger = doctor(db_path)["migration_ledger"]
        self.assertEqual(ledger["ledger_version"], "legacy")
        self.assertTrue(ledger["upgradeable"])
        self.assertFalse(ledger["ok"])

    def test_guarded_legacy_upgrade_creates_backup_and_v2_health(self) -> None:
        db_path = self.database()
        backup = self.database("before-upgrade.sqlite3")
        init_db(db_path)
        self.rebuild_as_legacy(db_path)
        result = upgrade_migration_ledger(db_path, backup)
        self.assertEqual(result["status"], "ok")
        self.assertTrue(backup.exists())
        self.assertEqual(doctor(db_path)["migration_ledger"]["ledger_version"], "v2")
        backup_conn = sqlite3.connect(backup)
        try:
            columns = [
                row[1]
                for row in backup_conn.execute(
                    "PRAGMA table_info(schema_migrations)"
                )
            ]
        finally:
            backup_conn.close()
        self.assertEqual(columns, ["id", "applied_at"])

    def test_legacy_upgrade_rejects_unknown_or_non_prefix_rows(self) -> None:
        for mutation in ("unknown", "gap"):
            with self.subTest(mutation=mutation):
                db_path = self.database(f"legacy-{mutation}.sqlite3")
                backup = self.database(f"legacy-{mutation}.backup.sqlite3")
                init_db(db_path)
                self.rebuild_as_legacy(db_path)
                conn = sqlite3.connect(db_path)
                try:
                    if mutation == "unknown":
                        conn.execute(
                            "INSERT INTO schema_migrations(id) VALUES ('9999_unknown')"
                        )
                    else:
                        conn.execute(
                            "DELETE FROM schema_migrations WHERE id = '0003_procedures'"
                        )
                    conn.commit()
                finally:
                    conn.close()
                with self.assertRaises(ValueError):
                    upgrade_migration_ledger(db_path, backup)
                self.assertFalse(backup.exists())

    def test_cli_upgrade_command_uses_explicit_backup(self) -> None:
        db_path = self.database("cli-legacy.sqlite3")
        backup = self.database("cli-legacy.backup.sqlite3")
        init_db(db_path)
        self.rebuild_as_legacy(db_path)
        result = subprocess.run(
            [
                sys.executable, "-m", "memory_api.cli",
                "upgrade-migration-ledger", "--db", str(db_path),
                "--backup", str(backup),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        payload = json.loads(result.stdout)
        self.assertEqual(payload["status"], "ok")
        self.assertTrue(backup.exists())
        self.assertTrue(doctor(db_path)["ok"])

    def test_export_import_preserves_migration_checksums(self) -> None:
        source = self.database("source.sqlite3")
        output = self.database("imported.sqlite3")
        exported = self.root / "export.json"
        init_db(source)
        export_json(source, exported)
        import_json(output, exported)
        self.assertEqual(self.ledger_rows(output), self.ledger_rows(source))
        self.assertTrue(doctor(output)["ok"])

    def test_missing_shipped_file_is_reported(self) -> None:
        db_path = self.database()
        init_db(db_path)
        migrations = self.copied_migrations("missing-file")
        (migrations / "0006_scoped_projection_provenance.sql").unlink()
        ledger = doctor(db_path, migrations_dir=migrations)["migration_ledger"]
        self.assertEqual(
            ledger["missing_migration_files"],
            ["0006_scoped_projection_provenance"],
        )
        self.assertFalse(ledger["ok"])


if __name__ == "__main__":
    unittest.main()
