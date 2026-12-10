from __future__ import annotations

import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from memory_api.operations import MemoryOperations
from reference.conformance_runner import (
    FixtureError,
    load_fixture_cases,
    run_conformance_cases,
    run_local_store_conformance,
)


FIXTURE_PATH = Path(__file__).parent / "fixtures" / "web_chat_conformance_cases.json"
DEFAULT_CAPABILITIES = [
    {"name": "memory.begin_turn", "stability": "provisional"},
    {"name": "memory.commit_turn", "stability": "provisional"},
    {"name": "memory.flush_session", "stability": "stable"},
]


class FakeTransport:
    def __init__(self, config):
        self.config = deepcopy(dict(config))
        self.calls = []

    def __call__(self, operation, request):
        self.calls.append((operation, deepcopy(dict(request))))
        if "error" in self.config:
            raise ConnectionError(self.config["error"])
        return deepcopy(self.config["response"])


def capability_factory(case):
    capabilities = case.get("fake", {}).get("capabilities", DEFAULT_CAPABILITIES)
    return {"operations": deepcopy(capabilities)}


def transport_factory(case):
    return FakeTransport(case.get("fake", {}).get("transport", {"response": {}}))


class ReferenceConformanceRunnerTests(unittest.TestCase):
    def test_fixture_cases_cover_required_classifications(self):
        cases = load_fixture_cases(FIXTURE_PATH)
        expected = {case["expected_classification"] for case in cases}
        self.assertEqual(
            expected,
            {
                "success",
                "no_context",
                "no_op",
                "malformed_envelope",
                "missing_capability",
                "transport_failure",
                "hidden_transcript_rejected",
            },
        )
        self.assertEqual(
            {case["operation"] for case in cases},
            {"memory.begin_turn", "memory.commit_turn", "memory.flush_session"},
        )

    def test_runner_matches_all_bounded_fixture_cases(self):
        cases = load_fixture_cases(FIXTURE_PATH)
        receipt = run_conformance_cases(cases, capability_factory, transport_factory)

        self.assertEqual(receipt["counts"], {"total": 10, "matched": 10, "mismatched": 0})
        self.assertEqual(receipt["failure_categories"], {})
        self.assertEqual(receipt["case_ids"]["no_context"], ["begin-no-context"])
        self.assertEqual(receipt["case_ids"]["no_op"], ["commit-true-no-op", "flush-true-no-op"])
        self.assertEqual(receipt["case_ids"]["missing_capability"], ["commit-missing-capability"])
        self.assertEqual(receipt["case_ids"]["transport_failure"], ["begin-transport-failure"])
        self.assertEqual(
            receipt["case_ids"]["hidden_transcript_rejected"],
            ["flush-hidden-transcript-rejected"],
        )

    def test_receipt_contains_no_fixture_payload_or_error_text(self):
        cases = load_fixture_cases(FIXTURE_PATH)
        receipt = run_conformance_cases(cases, capability_factory, transport_factory)
        encoded = json.dumps(receipt, sort_keys=True)

        self.assertNotIn("PRIVATE_TRANSCRIPT_SENTINEL", encoded)
        self.assertNotIn("offline", encoded)
        self.assertNotIn("resume bounded issue work", encoded)
        self.assertEqual(
            set(receipt),
            {"schema_version", "counts", "case_ids", "failure_categories"},
        )

    def test_classification_mismatch_reports_category_and_case_id_only(self):
        cases = list(load_fixture_cases(FIXTURE_PATH))
        cases[0]["expected_classification"] = "no_context"
        receipt = run_conformance_cases(cases[:1], capability_factory, transport_factory)

        self.assertEqual(receipt["counts"], {"total": 1, "matched": 0, "mismatched": 1})
        self.assertEqual(receipt["case_ids"], {"success": ["begin-success"]})
        self.assertEqual(
            receipt["failure_categories"],
            {"classification_mismatch": ["begin-success"]},
        )

    def test_loader_rejects_oversized_or_invalid_documents(self):
        with self.assertRaisesRegex(FixtureError, "byte limit"):
            load_fixture_cases(FIXTURE_PATH, max_bytes=10)

        with tempfile.TemporaryDirectory() as temp_dir:
            bad_path = Path(temp_dir) / "bad.json"
            bad_path.write_text('{"schema_version":"wrong","cases":[]}', encoding="utf-8")
            with self.assertRaisesRegex(FixtureError, "schema_version"):
                load_fixture_cases(bad_path)

    def test_loader_rejects_case_overflow_and_duplicate_ids(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            fixture_path = Path(temp_dir) / "cases.json"
            first = deepcopy(load_fixture_cases(FIXTURE_PATH)[0])
            second = deepcopy(first)
            second["id"] = "second-case"
            document = {"schema_version": "web-chat-conformance-v1", "cases": [first, second]}
            fixture_path.write_text(json.dumps(document), encoding="utf-8")
            with self.assertRaisesRegex(FixtureError, "case limit"):
                load_fixture_cases(fixture_path, max_cases=1)

            document["cases"][1]["id"] = document["cases"][0]["id"]
            fixture_path.write_text(json.dumps(document), encoding="utf-8")
            with self.assertRaisesRegex(FixtureError, "unique"):
                load_fixture_cases(fixture_path)

    def test_local_store_conformance_exercises_owner_bound_exact_trio(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            database_path = Path(temp_dir) / "memory.db"
            MemoryOperations(database_path, "host-alpha").init()

            receipt = run_local_store_conformance(database_path, "host-alpha")

        self.assertEqual(receipt["schema_version"], "web-chat-local-conformance-receipt-v1")
        self.assertTrue(receipt["owner_bound"])
        self.assertEqual(receipt["counts"], {"total": 3, "matched": 3, "mismatched": 0})
        self.assertEqual(
            receipt["operation_classifications"],
            {
                "memory.begin_turn": "no_context",
                "memory.commit_turn": "no_op",
                "memory.flush_session": "no_op",
            },
        )
        encoded = json.dumps(receipt, sort_keys=True)
        self.assertNotIn("host-alpha", encoded)
        self.assertNotIn("memory.db", encoded)

    def test_local_store_conformance_rejects_foreign_owner_without_path_leak(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            database_path = Path(temp_dir) / "private-memory.db"
            MemoryOperations(database_path, "host-alpha").init()

            with self.assertRaisesRegex(FixtureError, "failed closed") as caught:
                run_local_store_conformance(database_path, "host-beta")

        self.assertNotIn("private-memory.db", str(caught.exception))
        self.assertNotIn("host-alpha", str(caught.exception))
        self.assertNotIn("host-beta", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
