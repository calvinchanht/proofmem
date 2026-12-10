from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from memory_api import MemoryOperations
from memory_api.db import session


class LifecycleAuditDiagnosticsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "memory.sqlite3"
        self.memory = MemoryOperations(self.db_path, "host-alpha")
        self.memory.init()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def scope(self) -> dict[str, str]:
        return {
            "scope_type": "project",
            "privacy": "project_only",
            "project_id": "ota-memory",
            "workspace_id": "provider-workspace",
            "agent_id": "provider-beta",
        }

    def diagnostic_row(self, record_type: str, record_id: str) -> dict[str, object]:
        table = {"observation": "observations", "event": "events"}[record_type]
        with session(self.db_path) as conn:
            row = conn.execute(
                f"""
                SELECT wa.actor AS audit_actor, wa.action, wa.reason,
                       wa.policy_result, wa.created_at, record.source_id,
                       source.kind AS source_kind, source.channel AS source_channel,
                       source.actor AS source_actor, source.external_refs_json
                FROM {table} AS record
                JOIN write_audits AS wa
                  ON wa.record_type = ? AND wa.record_id = record.id
                JOIN sources AS source ON source.id = record.source_id
                WHERE record.id = ?
                ORDER BY wa.created_at DESC, wa.id DESC
                LIMIT 1
                """,
                (record_type, record_id),
            ).fetchone()
        self.assertIsNotNone(row)
        result = dict(row)
        result["external_refs"] = json.loads(str(result.pop("external_refs_json")))
        return result

    def assert_common_diagnostics(
        self, row: dict[str, object], action: str, reason: str,
    ) -> dict[str, object]:
        self.assertEqual("host-alpha", row["audit_actor"])
        self.assertEqual(action, row["action"])
        self.assertIn(reason, str(row["reason"]))
        self.assertEqual("allowed", row["policy_result"])
        self.assertTrue(str(row["created_at"]))
        self.assertTrue(str(row["source_id"]).startswith("src_"))
        self.assertEqual("provider-beta", row["source_actor"])
        refs = row["external_refs"]
        self.assertIsInstance(refs, dict)
        self.assertNotIn("owner_agent_id", refs)
        self.assertNotIn("database_path", refs)
        self.assertEqual("provider-beta", refs["boundary"]["agent_id"])
        return refs

    def test_commit_audit_plus_source_reconstructs_lifecycle_write(self) -> None:
        reason = "explicit audit diagnostic decision"
        response = self.memory.commit_turn(
            "audit-commit-request", "audit-commit-key", self.scope(),
            [{
                "candidate_key": "audit-decision",
                "kind": "observation",
                "content": "audit diagnostic sentinel",
                "reason": reason,
            }],
        )
        record = response.receipt.results[0].written[0]
        row = self.diagnostic_row(record["record_type"], record["record_id"])
        refs = self.assert_common_diagnostics(row, "record_observation", reason)
        self.assertEqual("lifecycle", row["source_kind"])
        self.assertEqual("commit_turn", row["source_channel"])
        self.assertEqual("memory.commit_turn", refs["lifecycle_operation"])
        self.assertEqual("audit-commit-request", refs["request_id"])
        self.assertEqual("audit-commit-key", refs["idempotency_key"])
        self.assertEqual("audit-decision", refs["candidate_key"])

    def test_flush_audit_plus_source_reconstructs_lifecycle_handoff(self) -> None:
        reason = "explicit audit diagnostic handoff"
        response = self.memory.flush_session(
            "audit-flush-request", "audit-flush-key", self.scope(),
            reason=reason, active_task="continue audit diagnostics",
            session={"session_id": "session-a", "thread_id": "thread-a"},
        )
        record = response.receipt.written[0]
        row = self.diagnostic_row(record["record_type"], record["record_id"])
        refs = self.assert_common_diagnostics(row, "record_event", reason)
        self.assertEqual("thread_context_flush", row["source_kind"])
        self.assertEqual("handoff", row["source_channel"])
        self.assertEqual("memory.flush_session", refs["lifecycle_operation"])
        self.assertEqual("audit-flush-request", refs["lifecycle_request_id"])
        self.assertEqual("audit-flush-key", refs["lifecycle_idempotency_key"])
        self.assertEqual("session-a", refs["session_id"])


if __name__ == "__main__":
    unittest.main()
