from __future__ import annotations

import unittest

from reference.decision_packet import DecisionPacketError, build_decision_packet


def response(status: str = "ok", memory_used: bool = True) -> dict:
    value = {
        "operation": "memory.begin_turn",
        "request_id": "req-1",
        "status": status,
        "memory_used": memory_used,
        "policy_result": "allowed_scoped",
        "boundary": {"project_id": "ota-memory"},
    }
    if status == "unavailable":
        return value
    value["context"] = {
        "body": "remember the migration",
        "records": [{
            "record_id": "obs-1",
            "provenance": {"source": "explicit"},
            "freshness": {"age_seconds": 12},
        }],
        "links": [{"link_type": "supports"}],
        "contradictions": [{"link_type": "supersedes", "reason": "newer evidence"}],
    }
    value["receipt"] = {
        "omitted_records": 2,
        "omitted_links": 1,
        "boundary_omitted": 4,
        "truncated": True,
        "policy_exclusions": ["inactive"],
        "omitted_body_fields": ["metadata"],
    }
    return value


class DecisionPacketTests(unittest.TestCase):
    def test_packet_retains_provider_decision_evidence(self) -> None:
        packet = build_decision_packet(response())
        self.assertEqual(packet["request_id"], "req-1")
        self.assertEqual(packet["records"][0]["provenance"]["source"], "explicit")
        self.assertEqual(packet["records"][0]["freshness"]["age_seconds"], 12)
        self.assertEqual(packet["conflicts"][0]["link_type"], "supersedes")
        self.assertEqual(packet["omissions"]["records"], 2)
        self.assertEqual(packet["omissions"]["boundary"], 4)
        self.assertTrue(packet["omissions"]["truncated"])
        self.assertFalse(packet["explicit_empty"])

    def test_no_context_is_explicit_empty(self) -> None:
        value = response("no_context", False)
        value["context"]["body"] = ""
        value["context"]["records"] = []
        packet = build_decision_packet(value)
        self.assertTrue(packet["explicit_empty"])
        self.assertEqual(packet["records"], [])

    def test_unavailable_is_explicit_status_without_internal_error_material(self) -> None:
        value = response("unavailable", False)
        value["errors"] = ["private internal failure detail"]
        packet = build_decision_packet(value)
        self.assertEqual(packet["status"], "unavailable")
        self.assertEqual(packet["records"], [])
        self.assertNotIn("errors", packet)

    def test_usable_response_requires_receipt_evidence(self) -> None:
        value = response()
        del value["receipt"]
        with self.assertRaisesRegex(DecisionPacketError, "requires receipt evidence"):
            build_decision_packet(value)

    def test_invalid_empty_or_omission_shapes_fail_closed(self) -> None:
        value = response("no_context", False)
        with self.assertRaisesRegex(DecisionPacketError, "zero records"):
            build_decision_packet(value)

        value = response()
        value["receipt"]["omitted_records"] = -1
        with self.assertRaisesRegex(DecisionPacketError, "non-negative integer"):
            build_decision_packet(value)


if __name__ == "__main__":
    unittest.main()
