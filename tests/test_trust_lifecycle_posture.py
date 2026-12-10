from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from tests import test_lifecycle as lifecycle_tests
from tests import test_lifecycle_answer_context as answer_context
from tests import test_reference_web_chat_adapter as adapter_tests
from validate_trust_lifecycle_posture import validate


class TrustLifecyclePostureTests(unittest.TestCase):
    def test_receipt_validates_against_current_public_evidence(self) -> None:
        report = validate()
        self.assertEqual(3, report["lifecycle_surface"]["default_operation_count"])
        self.assertEqual(12, report["owner_boundary"]["cross_owner_fail_closed"])
        self.assertEqual(0, report["owner_boundary"]["cross_owner_leakage"])
        self.assertEqual(3, report["answer_time_stale_filtering"]["case_count"])
        self.assertFalse(report["claims"]["universal_best_claim_supported"])

    def test_existing_owner_and_zero_write_regressions_execute(self) -> None:
        suite = unittest.TestSuite([
            lifecycle_tests.LifecycleBeginTurnTests("test_begin_turn_performs_zero_durable_writes"),
            adapter_tests.ReferenceWebChatAdapterTests("test_top_level_owner_and_store_routing_inputs_are_rejected"),
            adapter_tests.ReferenceWebChatAdapterTests("test_nested_scope_routing_poison_cannot_override_local_owner_or_store"),
            adapter_tests.ReferenceWebChatAdapterTests("test_local_store_factory_binds_owner_and_exact_default_surface"),
            adapter_tests.ReferenceWebChatAdapterTests("test_local_store_factory_fails_closed_on_foreign_owner"),
        ])
        result = unittest.TestResult()
        suite.run(result)
        details = [str(err) for _, err in result.errors + result.failures]
        self.assertEqual(5, result.testsRun)
        self.assertEqual([], details)

    def test_answer_time_stale_filtering_cases_execute(self) -> None:
        answer_context.test_correction_removes_stale_text_from_answer_time_provider_context()
        answer_context.test_forget_removes_stale_text_from_answer_time_provider_context()
        answer_context.test_supersession_exposes_only_replacement_to_answer_time_provider_context()


if __name__ == "__main__":
    unittest.main()
