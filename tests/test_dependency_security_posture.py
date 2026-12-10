from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

from memory_api.admin import import_json

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from validate_dependency_security_posture import normalized_text_bytes, validate

REPORT = ROOT / "evals" / "dependency_security_posture_v1.json"


class DependencySecurityPostureTests(unittest.TestCase):
    def setUp(self) -> None:
        self.report = json.loads(REPORT.read_text(encoding="utf-8"))

    def test_receipt_validates_against_current_source(self) -> None:
        report = validate()
        self.assertEqual(0, report["source_current"]["mandatory_runtime_dependency_count"])
        self.assertEqual("83.0.0", report["dependency_audit_snapshot"]["first_clean_floors"]["setuptools"])
        self.assertEqual("2.33.0", report["dependency_audit_snapshot"]["first_clean_floors"]["requests"])

    def test_scanner_snapshot_stays_dated_and_nonzero(self) -> None:
        static = self.report["static_analysis_snapshot"]
        self.assertEqual("2026-08-28", static["snapshot_date"])
        self.assertEqual(23, static["result_count"])
        self.assertEqual(["B608"], static["test_ids"])
        self.assertFalse(static["bandit_detected_actionable_import_injection"])
        self.assertFalse(static["scanner_zero_findings_claim"])

    def test_security_completeness_is_not_claimed(self) -> None:
        claims = self.report["claims"]
        self.assertFalse(claims["zero_vulnerabilities_claim"])
        self.assertFalse(claims["security_complete_claim"])
        self.assertFalse(claims["export_ready"])

    def test_adversarial_review_records_all_fixed_findings(self) -> None:
        review = self.report["adversarial_import_review"]
        self.assertEqual(3, review["actionable_findings_found"])
        self.assertEqual(3, review["actionable_findings_fixed"])
        self.assertEqual(0, review["actionable_findings_remaining_in_bounded_review"])
        self.assertEqual(
            {"same_source_destination", "missing_source"},
            {item["finding"] for item in review["backup_findings"]},
        )

    def test_source_identity_is_newline_portable(self) -> None:
        self.assertEqual(b"a\nb\n", normalized_text_bytes(b"a\r\nb\r\n"))
        self.assertEqual(b"a\nb\n", normalized_text_bytes(b"a\rb\r"))

    def test_malicious_import_column_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            imported_db = root / "malicious.sqlite3"
            import_path = root / "malicious.json"
            injected = (
                "id, source_id, content, created_at) VALUES (?, 'source-1', 'INJECTED', "
                "'2026-01-01T00:00:00Z') ON CONFLICT(id) DO UPDATE SET content='INJECTED' --"
            )
            payload = {
                "format": "ota-memory-export-v1",
                "tables": {
                    "sources": [{"id":"source-1","kind":"test","channel":"test","actor":"test-agent","external_refs_json":"{}","created_at":"2026-01-01T00:00:00Z"}],
                    "observations": [{injected: "observation-1"}],
                },
            }
            import_path.write_text(json.dumps(payload), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unsupported import columns"):
                import_json(imported_db, import_path)
            conn = sqlite3.connect(imported_db)
            try:
                self.assertEqual(0, conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0])
                self.assertEqual(0, conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0])
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
