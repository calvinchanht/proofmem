from __future__ import annotations

import json
import unittest
from pathlib import Path


EXAMPLE_PATH = Path(__file__).parents[1] / "reference" / "web_chat_telemetry_examples.json"
PUBLIC_OPERATIONS = {
    "memory.begin_turn",
    "memory.commit_turn",
    "memory.flush_session",
}
FORBIDDEN_KEYS = {"transcript", "messages", "database_path", "owner_agent_id"}


class ReferenceWebChatTelemetryExamplesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.document = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
        cls.examples = cls.document["examples"]

    def test_examples_cover_required_m16_dimensions(self) -> None:
        self.assertEqual(self.document["schema_version"], "web-chat-telemetry-examples-v1")
        self.assertTrue(any(item["host_observation"]["influence_state"] == "useful" for item in self.examples))
        self.assertTrue(any(item["assessment"]["correct_empty"] for item in self.examples))
        self.assertTrue(any(item["lifecycle"].get("candidates_written", 0) > 0 for item in self.examples))
        self.assertTrue(any(item["assessment"]["true_no_op"] for item in self.examples))
        self.assertTrue(any(item["host_observation"]["retry_count"] > 0 for item in self.examples))
        self.assertTrue(all(item["lifecycle"]["latency_ms"] >= 0 for item in self.examples))
        self.assertTrue(any("estimated_tokens" in item["lifecycle"] for item in self.examples))
        self.assertTrue(all(item["assessment"]["receipt_complete"] for item in self.examples))

    def test_examples_are_bounded_privacy_safe_and_use_only_public_operations(self) -> None:
        ids = [item["id"] for item in self.examples]
        self.assertEqual(len(ids), len(set(ids)))
        for item in self.examples:
            self.assertIn(item["operation"], PUBLIC_OPERATIONS)
            self.assertIsInstance(item["memory_used"], bool)
            self.assertGreaterEqual(item["host_observation"]["retry_count"], 0)
            self.assertGreaterEqual(item["host_observation"]["tool_call_count"], 1)
        self.assertTrue(FORBIDDEN_KEYS.isdisjoint(_all_keys(self.document)))

    def test_correct_empty_and_true_no_op_examples_are_internally_consistent(self) -> None:
        correct_empty = next(item for item in self.examples if item["assessment"]["correct_empty"])
        self.assertEqual(correct_empty["operation"], "memory.begin_turn")
        self.assertEqual(correct_empty["status"], "no_context")
        self.assertFalse(correct_empty["memory_used"])
        self.assertEqual(correct_empty["lifecycle"]["records_used"], 0)
        self.assertEqual(correct_empty["lifecycle"]["estimated_tokens"], 0)

        no_op = next(item for item in self.examples if item["assessment"]["true_no_op"])
        self.assertEqual(no_op["status"], "no_op")
        self.assertFalse(no_op["memory_used"])
        self.assertEqual(no_op["lifecycle"]["candidates_received"], 0)
        self.assertEqual(no_op["lifecycle"]["candidates_written"], 0)


def _all_keys(value):
    if isinstance(value, dict):
        result = set(value)
        for item in value.values():
            result.update(_all_keys(item))
        return result
    if isinstance(value, list):
        result = set()
        for item in value:
            result.update(_all_keys(item))
        return result
    return set()


if __name__ == "__main__":
    unittest.main()
