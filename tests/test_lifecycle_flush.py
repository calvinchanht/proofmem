from __future__ import annotations

import json
import sqlite3
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import memory_api.lifecycle_flush as lifecycle_flush
from memory_api import MemoryOperations
from memory_api.cli import build_parser, command_handlers
from memory_api.db import session
from memory_api.ota_shim import LocalOtaMemoryShim


class LifecycleFlushSessionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "memory.sqlite3"
        self.memory = MemoryOperations(self.db_path, "test-agent")
        self.memory.init()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def scope(self, project_id: str = "alpha") -> dict[str, str]:
        return {
            "scope_type": "project",
            "privacy": "project_only",
            "project_id": project_id,
            "workspace_id": "test-agent",
            "agent_id": "test-agent",
            "user_id": "example-user",
        }

    def handoff(self) -> dict[str, object]:
        return {
            "reason": "thread_rollover",
            "active_task": "continue lifecycle flush recovery sentinel",
            "transcript_summary": "commit_turn is complete and flush_session is next",
            "decisions": ["use project-scoped durable replay"],
            "open_questions": ["confirm new-session recovery"],
            "artifacts": ["docs/web_chat_lifecycle_contract.md"],
            "risks": ["handoff must remain bounded"],
            "next_actions": ["resume lifecycle flush recovery sentinel"],
            "source_record_refs": ["event:evt_prior"],
            "budget": {"max_chars": 2000, "max_tokens": 500},
            "session": {
                "session_id": "session-old",
                "provider": "openai",
                "thread_id": "thread-old",
                "job_id": "job-old",
            },
        }

    def flush(self, request_id: str, key: str, **overrides: object):
        values = self.handoff()
        values.update(overrides)
        return self.memory.flush_session(
            request_id,
            key,
            self.scope(),
            reason=str(values["reason"]),
            active_task=str(values["active_task"]),
            transcript_summary=str(values["transcript_summary"]),
            decisions=values["decisions"],
            open_questions=values["open_questions"],
            artifacts=values["artifacts"],
            risks=values["risks"],
            next_actions=values["next_actions"],
            source_record_refs=values["source_record_refs"],
            budget=values["budget"],
            session=values["session"],
        )

    def test_flush_writes_scoped_handoff_and_begin_turn_recovers_seed(self) -> None:
        response = self.flush("flush-1", "flush-key-1")

        self.assertEqual(response.status, "ok")
        self.assertTrue(response.memory_used)
        self.assertEqual(response.operation, "memory.flush_session")
        self.assertEqual(len(response.receipt.written), 1)
        self.assertTrue(response.handoff.resume_seed)
        self.assertFalse(response.receipt.truncated)
        self.assertFalse(response.receipt.automatic_promotion)

        written = response.receipt.written[0]
        snippet = self.memory.adapter.get_context_snippet(
            written["record_type"], written["record_id"]
        )
        self.assertIsNotNone(snippet)
        refs = snippet.provenance["source"]["external_refs"]
        self.assertEqual(refs["project_id"], "alpha")
        self.assertEqual(refs["provider"], "openai")
        self.assertEqual(refs["source_record_refs"], ["event:evt_prior"])
        self.assertEqual(refs["lifecycle_operation"], "memory.flush_session")

        resumed = self.memory.begin_turn(
            "resume the prior session",
            "begin-new-session",
            self.scope(),
            session={"session_id": "session-new", "thread_id": "thread-new"},
            resume_seed=response.handoff.resume_seed,
            budget={"record_limit": 10, "max_chars": 8000, "max_tokens": 2000},
        )
        ids = {item.record_id for item in resumed.context.records}
        self.assertIn(written["record_id"], ids)
        self.assertTrue(resumed.memory_used)

        decision_recall = self.memory.begin_turn(
            "What did we decide?",
            "begin-decision-recall",
            self.scope(),
            budget={"record_limit": 10, "max_chars": 8000, "max_tokens": 2000},
        )
        decision_ids = {item.record_id for item in decision_recall.context.records}
        self.assertIn(written["record_id"], decision_ids)
        self.assertEqual(
            decision_recall.receipt.query_expansion.applied_rules,
            ["decision_recall_decide_v1"],
        )

        personal_decision = self.memory.begin_turn(
            "I decided to wear blue today.",
            "begin-personal-decision",
            self.scope(),
            budget={"record_limit": 10, "max_chars": 8000, "max_tokens": 2000},
        )
        self.assertEqual(personal_decision.status, "no_context")
        self.assertEqual(personal_decision.context.records, [])
        self.assertEqual(personal_decision.receipt.query_expansion.applied_rules, [])

        other_project = self.memory.begin_turn(
            "resume the prior session",
            "begin-other-project",
            self.scope("beta"),
            resume_seed=response.handoff.resume_seed,
            budget={"record_limit": 10, "max_chars": 8000, "max_tokens": 2000},
        )
        other_ids = {item.record_id for item in other_project.context.records}
        self.assertNotIn(written["record_id"], other_ids)

    def test_exact_replay_conflict_and_project_isolation(self) -> None:
        first = self.flush("flush-first", "shared-key")
        replay = self.flush("flush-replay", "shared-key")
        conflict = self.flush(
            "flush-conflict", "shared-key",
            active_task="different handoff payload",
        )
        beta = self.memory.flush_session(
            "flush-beta",
            "shared-key",
            self.scope("beta"),
            active_task="beta project handoff",
        )

        self.assertEqual(first.status, "ok")
        self.assertEqual(replay.status, "replayed")
        self.assertTrue(replay.idempotency.replayed)
        self.assertEqual(first.receipt.written, replay.receipt.written)
        self.assertEqual(conflict.status, "rejected")
        self.assertTrue(conflict.errors)
        self.assertEqual(beta.status, "ok")
        self.assertNotEqual(first.receipt.written, beta.receipt.written)

        with session(self.db_path) as conn:
            event_count = conn.execute(
                "SELECT COUNT(*) FROM events WHERE event_type = 'thread_context_flush'"
            ).fetchone()[0]
        self.assertEqual(event_count, 2)

    def test_concurrent_exact_replay_has_one_handoff_writer(self) -> None:
        original = lifecycle_flush.write_handoff

        def slow_write(*args: object, **kwargs: object):
            time.sleep(0.2)
            return original(*args, **kwargs)

        def invoke(index: int) -> str:
            return self.flush(
                f"concurrent-{index}", "concurrent-flush-key",
            ).status

        with patch.object(
            lifecycle_flush, "write_handoff", side_effect=slow_write,
        ):
            with ThreadPoolExecutor(max_workers=12) as executor:
                statuses = list(executor.map(invoke, range(12)))

        self.assertEqual(statuses.count("ok"), 1)
        self.assertEqual(statuses.count("replayed"), 11)
        with session(self.db_path) as conn:
            request_count = conn.execute(
                "SELECT COUNT(*) FROM lifecycle_requests"
            ).fetchone()[0]
            candidate_count = conn.execute(
                "SELECT COUNT(*) FROM lifecycle_candidate_results"
            ).fetchone()[0]
            event_count = conn.execute(
                "SELECT COUNT(*) FROM events WHERE event_type = 'thread_context_flush'"
            ).fetchone()[0]
        self.assertEqual(request_count, 1)
        self.assertEqual(candidate_count, 1)
        self.assertEqual(event_count, 1)

    def test_concurrent_conflicting_replay_has_one_handoff_and_one_rejection(self) -> None:
        original = lifecycle_flush.write_handoff

        def slow_write(*args: object, **kwargs: object):
            time.sleep(0.2)
            return original(*args, **kwargs)

        def invoke(label: str) -> str:
            return self.flush(
                f"conflict-{label}", "concurrent-conflict-flush-key",
                active_task=f"different concurrent handoff {label}",
            ).status

        with patch.object(
            lifecycle_flush, "write_handoff", side_effect=slow_write,
        ):
            with ThreadPoolExecutor(max_workers=2) as executor:
                statuses = list(executor.map(invoke, ("left", "right")))

        self.assertEqual(statuses.count("ok"), 1)
        self.assertEqual(statuses.count("rejected"), 1)
        with session(self.db_path) as conn:
            request_count = conn.execute(
                "SELECT COUNT(*) FROM lifecycle_requests"
            ).fetchone()[0]
            candidate_count = conn.execute(
                "SELECT COUNT(*) FROM lifecycle_candidate_results"
            ).fetchone()[0]
            event_count = conn.execute(
                "SELECT COUNT(*) FROM events WHERE event_type = 'thread_context_flush'"
            ).fetchone()[0]
        self.assertEqual(request_count, 1)
        self.assertEqual(candidate_count, 1)
        self.assertEqual(event_count, 1)

    def test_processing_owner_times_out_without_second_handoff(self) -> None:
        processing = SimpleNamespace(
            state="replayed", status="processing", response={},
        )
        with patch.object(
            lifecycle_flush, "reserve_request", return_value=processing,
        ), patch.object(
            lifecycle_flush, "wait_for_terminal_request",
            return_value=processing,
        ):
            response = self.flush(
                "processing-retry", "processing-flush-key",
            )

        self.assertEqual(response.status, "in_progress")
        self.assertFalse(response.memory_used)
        self.assertTrue(response.idempotency.replayed)
        self.assertEqual(response.receipt.written, [])
        with session(self.db_path) as conn:
            event_count = conn.execute(
                "SELECT COUNT(*) FROM events WHERE event_type = 'thread_context_flush'"
            ).fetchone()[0]
        self.assertEqual(event_count, 0)

    def test_empty_handoff_is_no_op_and_replays_without_event(self) -> None:
        empty = self.memory.flush_session(
            "empty-1", "empty-key", self.scope()
        )
        replay = self.memory.flush_session(
            "empty-2", "empty-key", self.scope()
        )

        self.assertEqual(empty.status, "no_op")
        self.assertEqual(empty.receipt.written, [])
        self.assertEqual(empty.handoff.resume_seed, "")
        self.assertEqual(replay.status, "replayed")
        with session(self.db_path) as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM events WHERE event_type = 'thread_context_flush'"
            ).fetchone()[0]
        self.assertEqual(count, 0)

    def test_budget_truncation_reports_omitted_fields(self) -> None:
        response = self.flush(
            "flush-small", "flush-small-key",
            decisions=["decision " + "x" * 120],
            open_questions=["question " + "y" * 120],
            artifacts=["artifact " + "z" * 120],
            risks=["risk " + "r" * 120],
            next_actions=["next " + "n" * 120],
            budget={"max_chars": 120, "max_tokens": 30},
        )

        self.assertEqual(response.status, "partial")
        self.assertTrue(response.receipt.truncated)
        self.assertLessEqual(len(response.handoff.body), 120)
        self.assertEqual(response.receipt.used_chars, len(response.handoff.body))
        self.assertTrue(response.receipt.omitted_fields)
        self.assertIn("decisions", response.receipt.omitted_fields)
        self.assertLessEqual(response.receipt.estimated_tokens, 30)

    def test_low_level_tiny_budget_never_exceeds_limit(self) -> None:
        receipt = self.memory.flush_thread_context(
            active_task="tiny budget sentinel", max_chars=1,
        )
        self.assertLessEqual(len(receipt.handoff.handoff_body), 1)

    def test_unavailable_fallback_and_strict_mode(self) -> None:
        blocked = Path(self.tmp.name) / "blocked.sqlite3"
        blocked.mkdir()
        memory = MemoryOperations(blocked, "test-agent")
        fallback = memory.flush_session(
            "unavailable", "unavailable-key", self.scope(),
            active_task="unsaved handoff",
        )
        self.assertEqual(fallback.status, "unavailable")
        self.assertFalse(fallback.memory_used)
        self.assertEqual(fallback.receipt.written, [])
        with self.assertRaises(sqlite3.Error):
            memory.flush_session(
                "strict", "strict-key", self.scope(),
                active_task="strict unsaved handoff", strict=True,
            )

    def test_cli_and_shim_expose_flush_session(self) -> None:
        parser = build_parser()
        args = parser.parse_args(
            [
                "flush-session",
                "--db", str(self.db_path),
                "--request-id", "cli-flush",
                "--idempotency-key", "cli-key",
                "--scope-json", json.dumps(self.scope()),
                "--active-task", "cli flush sentinel",
                "--next-actions-json", json.dumps(["resume cli flush sentinel"]),
                "--session-json", json.dumps({"thread_id": "cli-thread"}),
            ]
        )
        cli_response = command_handlers(self.memory)[args.command](args)
        self.assertEqual(cli_response.operation, "memory.flush_session")
        self.assertEqual(cli_response.status, "ok")

        shim_response = LocalOtaMemoryShim(self.db_path, "test-agent").call(
            "memory.flush_session",
            {
                "request_id": "shim-flush",
                "idempotency_key": "shim-key",
                "scope": self.scope(),
                "active_task": "shim flush sentinel",
                "next_actions": ["resume shim flush sentinel"],
                "strict": False,
            },
        )
        self.assertTrue(shim_response["ok"])
        self.assertEqual(
            shim_response["result"]["operation"],
            "memory.flush_session",
        )
        self.assertEqual(shim_response["result"]["status"], "ok")


if __name__ == "__main__":
    unittest.main()
