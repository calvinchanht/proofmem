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

import memory_api.lifecycle_commit as lifecycle_commit
from memory_api import MemoryOperations, SourceRef
from memory_api.cli import build_parser, command_handlers
from memory_api.db import session
from memory_api.ota_shim import LocalOtaMemoryShim


class LifecycleCommitTurnTests(unittest.TestCase):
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

    def source(self, project_id: str) -> SourceRef:
        boundary = self.scope(project_id)
        boundary.pop("user_id")
        return SourceRef(
            "commit_test", "unit", "test-agent",
            {"boundary": boundary, **boundary},
        )

    def count(self, table: str) -> int:
        with session(self.db_path) as conn:
            return int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])

    def observation_candidate(self, key: str = "decision") -> dict[str, object]:
        return {
            "candidate_key": key,
            "kind": "observation",
            "content": "commit turn explicit observation sentinel",
            "reason": "explicit durable decision",
            "source_refs": {"issue": "#41"},
        }

    def outcome_candidate(self, key: str = "result") -> dict[str, object]:
        return {
            "candidate_key": key,
            "kind": "outcome",
            "summary": "commit turn completed one bounded slice",
            "reason": "explicit turn outcome",
        }

    def test_commit_writes_only_explicit_append_candidates_with_provenance(self) -> None:
        candidates = [
            self.observation_candidate(),
            self.outcome_candidate(),
            {
                "candidate_key": "tool",
                "kind": "tool_evidence",
                "summary": "validation command passed",
                "reason": "explicit tool evidence",
                "source_refs": {"command": "python scripts/validate.py"},
            },
        ]
        response = self.memory.commit_turn(
            "commit-request", "session:turn:commit", self.scope(), candidates,
        )
        self.assertEqual(response.status, "ok")
        self.assertEqual(response.receipt.candidates_written, 3)
        self.assertFalse(response.receipt.automatic_promotion)
        self.assertFalse(response.receipt.full_transcript_ingested)
        self.assertEqual(self.count("observations"), 1)
        self.assertEqual(self.count("events"), 2)
        self.assertEqual(self.count("projects"), 0)
        record = response.receipt.results[0].written[0]
        snippet = self.memory.adapter.get_context_snippet(record["record_type"], record["record_id"])
        refs = snippet.provenance["source"]["external_refs"]
        self.assertEqual(refs["project_id"], "alpha")
        self.assertEqual(refs["candidate_key"], "decision")
        self.assertEqual(refs["user_id"], "example-user")

    def test_commit_append_audits_use_bound_owner_actor(self) -> None:
        db_path = Path(self.tmp.name) / "owner-audit.sqlite3"
        memory = MemoryOperations(db_path, "owner-alpha")
        memory.init()
        scope = self.scope()
        scope["workspace_id"] = "owner-alpha"
        scope["agent_id"] = "owner-alpha"
        response = memory.commit_turn(
            "owner-audit-request", "owner-audit-key", scope,
            [self.observation_candidate("owner-observation"), self.outcome_candidate("owner-outcome")],
        )
        record_ids = [
            written["record_id"]
            for result in response.receipt.results
            for written in result.written
        ]
        with session(db_path) as conn:
            rows = conn.execute(
                "SELECT record_id, actor FROM write_audits "
                "WHERE record_id IN (?, ?) AND action IN ('record_observation', 'record_event') "
                "ORDER BY record_id",
                tuple(record_ids),
            ).fetchall()
        self.assertEqual(2, len(rows))
        self.assertEqual({"owner-alpha"}, {str(row["actor"]) for row in rows})

    def test_exact_replay_returns_original_ids_without_duplicate_writes(self) -> None:
        candidates = [self.observation_candidate()]
        first = self.memory.commit_turn(
            "first-request", "same-key", self.scope(), candidates,
        )
        replay = self.memory.commit_turn(
            "retry-request", "same-key", self.scope(), candidates,
        )
        self.assertEqual(first.status, "ok")
        self.assertEqual(replay.status, "replayed")
        self.assertTrue(replay.idempotency.replayed)
        self.assertEqual(replay.request_id, "retry-request")
        self.assertEqual(
            replay.receipt.results[0].written,
            first.receipt.results[0].written,
        )
        self.assertEqual(self.count("observations"), 1)

    def test_concurrent_exact_replay_has_one_writer(self) -> None:
        candidates = [self.observation_candidate("concurrent")]
        original = lifecycle_commit.execute_candidate

        def slow_execute(*args: object, **kwargs: object):
            time.sleep(0.2)
            return original(*args, **kwargs)

        def invoke(index: int) -> str:
            response = self.memory.commit_turn(
                f"concurrent-{index}", "concurrent-key",
                self.scope(), candidates,
            )
            return response.status

        with patch.object(
            lifecycle_commit, "execute_candidate", side_effect=slow_execute,
        ):
            with ThreadPoolExecutor(max_workers=12) as executor:
                statuses = list(executor.map(invoke, range(12)))

        self.assertEqual(statuses.count("ok"), 1)
        self.assertEqual(statuses.count("replayed"), 11)
        self.assertEqual(self.count("lifecycle_requests"), 1)
        self.assertEqual(self.count("lifecycle_candidate_results"), 1)
        self.assertEqual(self.count("observations"), 1)

    def test_concurrent_conflicting_replay_has_one_writer_and_one_rejection(self) -> None:
        original = lifecycle_commit.execute_candidate

        def slow_execute(*args: object, **kwargs: object):
            time.sleep(0.2)
            return original(*args, **kwargs)

        def invoke(label: str) -> str:
            candidate = self.observation_candidate(f"conflict-{label}")
            candidate["content"] = f"concurrent conflicting payload {label}"
            response = self.memory.commit_turn(
                f"conflict-{label}", "concurrent-conflict-key",
                self.scope(), [candidate],
            )
            return response.status

        with patch.object(
            lifecycle_commit, "execute_candidate", side_effect=slow_execute,
        ):
            with ThreadPoolExecutor(max_workers=2) as executor:
                statuses = list(executor.map(invoke, ("left", "right")))

        self.assertEqual(statuses.count("ok"), 1)
        self.assertEqual(statuses.count("rejected"), 1)
        self.assertEqual(self.count("lifecycle_requests"), 1)
        self.assertEqual(self.count("lifecycle_candidate_results"), 1)
        self.assertEqual(self.count("observations"), 1)

    def test_processing_owner_times_out_without_second_writer(self) -> None:
        processing = SimpleNamespace(
            state="replayed", status="processing", response={},
        )
        with patch.object(
            lifecycle_commit, "reserve_request", return_value=processing,
        ), patch.object(
            lifecycle_commit, "wait_for_terminal_request",
            return_value=processing,
        ):
            response = self.memory.commit_turn(
                "processing-retry", "processing-key", self.scope(),
                [self.observation_candidate("processing")],
            )

        self.assertEqual(response.status, "in_progress")
        self.assertFalse(response.memory_used)
        self.assertTrue(response.idempotency.replayed)
        self.assertEqual(response.receipt.candidates_written, 0)
        self.assertEqual(self.count("observations"), 0)

    def test_conflicting_replay_is_rejected_without_new_effect(self) -> None:
        candidate = self.outcome_candidate()
        first = self.memory.commit_turn(
            "first", "conflict-key", self.scope(), [candidate],
        )
        changed = dict(candidate)
        changed["summary"] = "changed summary"
        conflict = self.memory.commit_turn(
            "changed", "conflict-key", self.scope(), [changed],
        )
        self.assertEqual(first.status, "ok")
        self.assertEqual(conflict.status, "rejected")
        self.assertEqual(conflict.receipt.results[0].error_code, "idempotency_conflict")
        self.assertEqual(self.count("events"), 1)

    def test_partial_retry_replays_success_and_retries_only_failure(self) -> None:
        candidates = [self.observation_candidate(), self.outcome_candidate()]
        with patch.object(
            self.memory, "record_event_with_source",
            side_effect=OSError("temporary event failure"),
        ):
            partial = self.memory.commit_turn(
                "partial", "partial-key", self.scope(), candidates,
            )
        retried = self.memory.commit_turn(
            "retry", "partial-key", self.scope(), candidates,
        )
        terminal = self.memory.commit_turn(
            "terminal", "partial-key", self.scope(), candidates,
        )
        self.assertEqual(partial.status, "partial")
        self.assertEqual(retried.status, "ok")
        self.assertEqual(retried.receipt.candidates_replayed, 1)
        self.assertEqual(retried.receipt.candidates_written, 1)
        self.assertEqual(terminal.status, "replayed")
        self.assertEqual(self.count("observations"), 1)
        self.assertEqual(self.count("events"), 1)

    def test_same_idempotency_key_is_isolated_by_project(self) -> None:
        alpha = self.memory.commit_turn(
            "alpha", "shared-key", self.scope("alpha"),
            [self.observation_candidate("alpha")],
        )
        beta = self.memory.commit_turn(
            "beta", "shared-key", self.scope("beta"),
            [self.observation_candidate("beta")],
        )
        with session(self.db_path) as conn:
            rows = conn.execute(
                "SELECT project_id FROM lifecycle_requests ORDER BY project_id"
            ).fetchall()
        self.assertEqual(alpha.status, "ok")
        self.assertEqual(beta.status, "ok")
        self.assertEqual([row["project_id"] for row in rows], ["alpha", "beta"])
        self.assertEqual(self.count("observations"), 2)

    def test_correction_with_replacement_preserves_links_and_inactivates_target(self) -> None:
        original = self.memory.record_observation_with_source(
            self.source("alpha"), "incorrect commit turn fact",
        )
        candidate = {
            "candidate_key": "correct",
            "kind": "correction",
            "target": {"record_type": "observation", "record_id": original.record_id},
            "replacement": {
                "kind": "observation",
                "content": "corrected commit turn fact",
            },
            "reason": "explicit user correction",
        }
        response = self.memory.commit_turn(
            "correct", "correct-key", self.scope(), [candidate],
        )
        link_types = {item["link_type"] for item in response.receipt.results[0].links}
        self.assertEqual(response.status, "ok")
        self.assertIn("corrects", link_types)
        self.assertIn("supersedes", link_types)
        self.assertEqual({"test-agent"}, {item["actor"] for item in response.receipt.results[0].links})
        link_ids = [item["id"] for item in response.receipt.results[0].links]
        with session(self.db_path) as conn:
            actors = conn.execute(
                "SELECT actor FROM write_audits WHERE record_type = 'memory_link' "
                "AND record_id IN (?, ?)",
                tuple(link_ids),
            ).fetchall()
        self.assertEqual({"test-agent"}, {str(row["actor"]) for row in actors})
        self.assertIsNone(
            self.memory.adapter.get_context_snippet("observation", original.record_id)
        )

    def test_forget_candidate_uses_existing_forget_contract(self) -> None:
        original = self.memory.record_observation_with_source(
            self.source("alpha"), "forget this commit turn fact",
        )
        candidate = {
            "candidate_key": "forget",
            "kind": "forget",
            "target": {"record_type": "observation", "record_id": original.record_id},
            "reason": "explicit forgetting request",
        }
        response = self.memory.commit_turn(
            "forget", "forget-key", self.scope(), [candidate],
        )
        link_types = {item["link_type"] for item in response.receipt.results[0].links}
        self.assertEqual(response.status, "ok")
        self.assertIn("forgets", link_types)
        self.assertIsNone(
            self.memory.adapter.get_context_snippet("observation", original.record_id)
        )

    def test_supersession_requires_explicit_replacement(self) -> None:
        original = self.memory.record_event_with_source(
            self.source("alpha"), "decision", "old commit turn decision",
        )
        candidate = {
            "candidate_key": "supersede",
            "kind": "supersession",
            "target": {"record_type": "event", "record_id": original.record_id},
            "replacement": {
                "kind": "outcome",
                "summary": "new commit turn decision",
            },
            "reason": "explicit replacement",
        }
        response = self.memory.commit_turn(
            "supersede", "supersede-key", self.scope(), [candidate],
        )
        result = response.receipt.results[0]
        self.assertEqual(response.status, "ok")
        self.assertEqual(result.links[0]["link_type"], "supersedes")
        self.assertIsNone(self.memory.adapter.get_context_snippet("event", original.record_id))
        recall = self.memory.begin_turn(
            "commit turn decision", "supersede-recall", self.scope(),
        )
        recalled_ids = {item.record_id for item in recall.context.records}
        self.assertNotIn(original.record_id, recalled_ids)
        self.assertTrue(
            any("new commit turn decision" in item.body for item in recall.context.records)
        )

    def test_cross_project_target_is_rejected_before_any_effect(self) -> None:
        target = self.memory.record_observation_with_source(
            self.source("beta"), "beta-only commit turn target",
        )
        candidate = {
            "candidate_key": "forget-beta",
            "kind": "forget",
            "target": {"record_type": "observation", "record_id": target.record_id},
            "reason": "wrong project request",
        }
        before_events = self.count("events")
        response = self.memory.commit_turn(
            "cross-project", "cross-key", self.scope("alpha"), [candidate],
        )
        self.assertEqual(response.status, "rejected")
        self.assertEqual(
            response.receipt.results[0].error_code, "target_scope_denied",
        )
        self.assertEqual(self.count("events"), before_events)
        self.assertIsNotNone(
            self.memory.adapter.get_context_snippet("observation", target.record_id)
        )

    def test_empty_candidates_no_op_and_request_policy_rejections(self) -> None:
        empty = self.memory.commit_turn(
            "empty", "empty-key", self.scope(), [],
        )
        replay = self.memory.commit_turn(
            "empty-retry", "empty-key", self.scope(), [],
        )
        invalid = self.memory.commit_turn(
            "invalid", "invalid-key", self.scope(), [],
            selection_policy="automatic",
        )
        duplicate = self.memory.commit_turn(
            "duplicate", "duplicate-key", self.scope(),
            [self.observation_candidate("same"), self.outcome_candidate("same")],
        )
        self.assertEqual(empty.status, "no_op")
        self.assertEqual(replay.status, "replayed")
        self.assertEqual(invalid.status, "rejected")
        self.assertEqual(duplicate.status, "rejected")
        self.assertEqual(self.count("observations"), 0)
        self.assertEqual(self.count("events"), 0)

    def test_unavailable_fallback_and_strict_mode(self) -> None:
        blocked = Path(self.tmp.name) / "blocked.sqlite3"
        blocked.mkdir()
        memory = MemoryOperations(blocked, "test-agent")
        fallback = memory.commit_turn(
            "unavailable", "unavailable-key", self.scope(),
            [self.observation_candidate()],
        )
        self.assertEqual(fallback.status, "unavailable")
        self.assertFalse(fallback.memory_used)
        with self.assertRaises(sqlite3.Error):
            memory.commit_turn(
                "strict", "strict-key", self.scope(),
                [self.observation_candidate()], strict=True,
            )

    def test_cli_and_shim_expose_commit_turn(self) -> None:
        candidates = [self.observation_candidate()]
        args = build_parser().parse_args([
            "commit-turn", "--db", str(self.db_path),
            "--request-id", "cli-commit",
            "--idempotency-key", "cli-key",
            "--scope-json", json.dumps(self.scope()),
            "--candidates-json", json.dumps(candidates),
        ])
        cli_response = command_handlers(self.memory)[args.command](args)
        shim_response = LocalOtaMemoryShim(self.db_path, "test-agent").call(
            "memory.commit_turn",
            {
                "request_id": "shim-commit",
                "idempotency_key": "shim-key",
                "scope": self.scope(),
                "candidates": [self.outcome_candidate()],
            },
        )
        self.assertEqual(cli_response.operation, "memory.commit_turn")
        self.assertEqual(cli_response.status, "ok")
        self.assertTrue(shim_response["ok"])
        self.assertEqual(shim_response["result"]["status"], "ok")


if __name__ == "__main__":
    unittest.main()
