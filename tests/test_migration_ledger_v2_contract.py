from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

from scripts.validate_migration_ledger_v2_contract import validate_contract

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "evals/migration_ledger_v2_contract.json"


class MigrationLedgerV2ContractTest(unittest.TestCase):
    def setUp(self) -> None:
        self.contract = json.loads(CONTRACT.read_text(encoding="utf-8"))

    def test_frozen_contract_is_valid(self) -> None:
        self.assertEqual(validate_contract(self.contract), [])

    def test_atomic_failure_outcome_cannot_be_weakened(self) -> None:
        mutated = copy.deepcopy(self.contract)
        mutated["atomicity"]["failure_outcome"] = "ledger row may be absent"
        self.assertIn("atomic failure outcome weakened", validate_contract(mutated))

    def test_checksum_cannot_be_optional(self) -> None:
        mutated = copy.deepcopy(self.contract)
        mutated["ledger_schema"]["checksum_required_for_every_row"] = False
        self.assertIn("migration checksums must be required", validate_contract(mutated))

    def test_checksum_mismatch_must_fail_doctor(self) -> None:
        mutated = copy.deepcopy(self.contract)
        mutated["doctor"]["must_fail_closed_on"].remove(
            "applied checksum mismatch"
        )
        self.assertIn("doctor fail-closed checks mismatch", validate_contract(mutated))

    def test_disposable_copy_gate_cannot_be_removed(self) -> None:
        mutated = copy.deepcopy(self.contract)
        mutated["legacy_upgrade"][
            "disposable_copy_validation_required_before_live_copy"
        ] = False
        self.assertIn("disposable-copy requirement weakened", validate_contract(mutated))

    def test_migration_files_cannot_control_transactions(self) -> None:
        mutated = copy.deepcopy(self.contract)
        mutated["atomicity"]["migration_files_must_not_control_transactions"] = False
        self.assertIn(
            "migration transaction-control prohibition weakened",
            validate_contract(mutated),
        )

    def test_paired_rollback_cannot_be_weakened(self) -> None:
        mutated = copy.deepcopy(self.contract)
        mutated["rollback"]["restore_together"] = False
        self.assertIn("paired rollback requirement weakened", validate_contract(mutated))


if __name__ == "__main__":
    unittest.main()
