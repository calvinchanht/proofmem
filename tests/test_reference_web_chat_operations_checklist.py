from __future__ import annotations

import json
import unittest
from pathlib import Path


CHECKLIST_PATH = Path(__file__).parents[1] / "reference" / "web_chat_operations_checklist.json"
EXACT_TRIO = [
    "memory.begin_turn",
    "memory.commit_turn",
    "memory.flush_session",
]


class ReferenceWebChatOperationsChecklistTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.document = json.loads(CHECKLIST_PATH.read_text(encoding="utf-8"))

    def test_checklist_preserves_exact_public_and_owner_bound_contract(self) -> None:
        self.assertEqual(self.document["schema_version"], "web-chat-operations-checklist-v1")
        self.assertEqual(self.document["public_operations"], EXACT_TRIO)
        invariants = self.document["invariants"]
        self.assertTrue(invariants["owner_agent_id_is_host_configuration"])
        self.assertTrue(invariants["silent_transcript_ingestion_forbidden"])
        self.assertTrue(invariants["automatic_promotion_forbidden"])
        self.assertTrue(invariants["cross_owner_projection_forbidden"])
        self.assertEqual(invariants["backup_method"], "sqlite_backup_api")
        self.assertEqual(invariants["compatibility_contract"], "lifecycle-v1")

    def test_operational_order_keeps_validation_disable_and_rollback_fail_closed(self) -> None:
        phases = {item["id"]: item["required"] for item in self.document["phases"]}
        self.assertEqual(set(phases), {"preflight", "stage", "activate", "rollback"})
        self.assertIn("doctor_backup_with_owner", phases["preflight"])
        self.assertIn("do_not_change_current_pointer", phases["stage"])
        self.assertLess(
            phases["activate"].index("disable_host_memory_calls"),
            phases["activate"].index("atomically_advance_current_pointer"),
        )
        self.assertLess(
            phases["rollback"].index("disable_host_memory_calls_before_more_memory_events"),
            phases["rollback"].index("restore_previous_release_pointer"),
        )
        self.assertIn("doctor_restored_runtime_with_owner", phases["rollback"])
        self.assertIn("run_owner_bound_local_conformance", phases["rollback"])

    def test_staging_does_not_misrepresent_deploy_local_as_pointer_safe(self) -> None:
        invariants = self.document["invariants"]
        self.assertTrue(invariants["deploy_local_is_not_a_staging_only_command"])
        self.assertTrue(invariants["source_only_validation_is_not_deployment_evidence"])
        stage = next(item for item in self.document["phases"] if item["id"] == "stage")
        self.assertIn("create_unique_immutable_release_directory", stage["required"])
        self.assertIn("run_deployed_standard_validation", stage["required"])
        self.assertIn("run_deployed_release_checklist", stage["required"])


if __name__ == "__main__":
    unittest.main()
