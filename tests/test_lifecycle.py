from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from memory_api.ownership import UnboundMemoryStoreError
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path

from memory_api import MemoryOperations, SourceRef
from memory_api.admin import export_json, import_json
from memory_api.cli import build_parser, command_handlers
from memory_api.lifecycle_replay import (
    LifecycleReplayConflict,
    lookup_candidate,
    lookup_request,
    store_candidate,
    store_request,
)
from memory_api.ota_shim import LocalOtaMemoryShim


class LifecycleBeginTurnTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "memory.sqlite3"
        self.memory = MemoryOperations(self.db_path, "test-agent")
        self.memory.init()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def source(self, project_id: str, channel: str = "unit") -> SourceRef:
        boundary = {
            "scope_type": "project",
            "privacy": "project_only",
            "project_id": project_id,
            "workspace_id": "test-agent",
            "agent_id": "test-agent",
        }
        return SourceRef(
            "lifecycle_test",
            channel,
            "test-agent",
            {"boundary": boundary, **boundary},
        )

    def scope(self, project_id: str = "alpha") -> dict[str, str]:
        return {
            "scope_type": "project",
            "privacy": "project_only",
            "project_id": project_id,
            "workspace_id": "test-agent",
            "agent_id": "test-agent",
        }

    def test_begin_turn_filters_cross_project_and_inactive_records(self) -> None:
        active = self.memory.record_observation_with_source(
            self.source("alpha"),
            "lifecycle ordinary sentinel active record",
        )
        other = self.memory.record_observation_with_source(
            self.source("beta"),
            "lifecycle ordinary sentinel other project",
        )
        forgotten = self.memory.record_observation_with_source(
            self.source("alpha"),
            "lifecycle ordinary sentinel forgotten record",
        )
        current = self.memory.record_observation_with_source(
            self.source("alpha"),
            "The current continuation state is stable for this project; add work is bounded and cleanup is not needed. Current rollout evidence is accepted.",
        )
        redundant = self.memory.record_observation_with_source(
            self.source("alpha"),
            "Historical evidence remains archived.",
        )
        self.memory.forget("observation", forgotten.record_id, "lifecycle test")

        response = self.memory.begin_turn(
            "lifecycle ordinary sentinel",
            "request-ordinary",
            self.scope(),
            budget={"record_limit": 10, "max_chars": 8000, "max_tokens": 2000},
        )

        ids = {item.record_id for item in response.context.records}
        self.assertIn(active.record_id, ids)
        self.assertNotIn(other.record_id, ids)
        self.assertNotIn(forgotten.record_id, ids)
        self.assertEqual(response.status, "ok")
        self.assertTrue(response.memory_used)
        self.assertNotIn(
            "context was omitted by scope/policy or budget",
            response.warnings,
        )
        self.assertFalse(response.receipt.truncated)
        self.assertGreaterEqual(response.receipt.boundary_omitted, 1)
        self.assertEqual(response.receipt.inactive_omitted_count, 1)
        self.assertTrue(response.receipt.inactive_filter_applied)
        self.assertEqual(response.receipt.exclusion_summary.inactive_filtered, 1)
        self.assertGreaterEqual(
            response.receipt.exclusion_summary.boundary_or_policy_excluded, 1,
        )
        active_record = next(
            item for item in response.context.records
            if item.record_id == active.record_id
        )
        self.assertEqual(active_record.selection.origin, "direct")
        self.assertGreaterEqual(active_record.selection.rank, 1)
        self.assertEqual(active_record.selection.currentness, "active")
        self.assertTrue(response.context.records[0].freshness.source_created_at)
        self.assertLessEqual(
            response.receipt.estimated_tokens,
            response.receipt.max_chars // 4 + 1,
        )

        unrelated = self.memory.begin_turn(
            "What is the capital of France?",
            "request-unrelated",
            self.scope(),
            budget={"record_limit": 10, "max_chars": 8000, "max_tokens": 2000},
        )
        self.assertEqual(unrelated.status, "no_context")
        self.assertFalse(unrelated.memory_used)
        self.assertEqual(unrelated.context.records, [])

        modal_unrelated = self.memory.begin_turn(
            "What should I wear today?",
            "request-modal-unrelated",
            self.scope(),
            budget={"record_limit": 10, "max_chars": 8000, "max_tokens": 2000},
        )
        self.assertEqual(modal_unrelated.status, "no_context")
        self.assertEqual(modal_unrelated.context.records, [])

        serialized = json.dumps(asdict(response), sort_keys=True)
        self.assertNotIn(other.record_id, serialized)
        self.assertNotIn("lifecycle ordinary sentinel other project", serialized)

        negative_unrelated = self.memory.begin_turn(
            "Do not add salt to the soup.",
            "request-negative-unrelated",
            self.scope(),
            budget={"record_limit": 10, "max_chars": 8000, "max_tokens": 2000},
        )
        self.assertEqual(negative_unrelated.status, "no_context")
        self.assertEqual(negative_unrelated.context.records, [])

        needed_unrelated = self.memory.begin_turn(
            "Never mind, no action is needed.",
            "request-needed-unrelated",
            self.scope(),
            budget={"record_limit": 10, "max_chars": 8000, "max_tokens": 2000},
        )
        self.assertEqual(needed_unrelated.status, "no_context")
        self.assertEqual(needed_unrelated.context.records, [])

        continuation = self.memory.begin_turn(
            "continue from last time",
            "request-continuation",
            self.scope(),
            budget={"record_limit": 10, "max_chars": 8000, "max_tokens": 2000},
        )
        continuation_ids = {item.record_id for item in continuation.context.records}
        self.assertIn(current.record_id, continuation_ids)
        self.assertEqual(continuation.status, "ok")

        focused_continuation = self.memory.begin_turn(
            "continue current rollout evidence for this project",
            "request-focused-continuation",
            self.scope(),
            budget={"record_limit": 10, "max_chars": 8000, "max_tokens": 2000},
        )
        focused_ids = {item.record_id for item in focused_continuation.context.records}
        self.assertIn(current.record_id, focused_ids)
        self.assertNotIn(redundant.record_id, focused_ids)

        rollout_current = self.memory.record_observation_with_source(
            self.source("alpha"),
            "Current project work: v0.1.79 rollout is terminal; continue ordinary dogfood and do not rerun rollout.",
        )
        privacy_noise = self.memory.record_observation_with_source(
            self.source("alpha"),
            "Public release privacy: private work and rollout history must stay private.",
        )
        natural_resume = self.memory.begin_turn(
            "resume v0.1.79 project work after rollout confirmation; continue ordinary dogfood without rerunning rollout",
            "request-natural-resume",
            self.scope(),
            budget={"record_limit": 10, "max_chars": 8000, "max_tokens": 2000},
        )
        natural_ids = {item.record_id for item in natural_resume.context.records}
        self.assertIn(rollout_current.record_id, natural_ids)
        self.assertNotIn(privacy_noise.record_id, natural_ids)
        self.assertEqual(natural_resume.status, "ok")

        stemmed_noise = self.memory.record_observation_with_source(
            self.source("alpha"),
            "Public release privacy: private rollout history includes host/deployment details; do not mutate the private repository.",
        )
        hosted_current = self.memory.record_observation_with_source(
            self.source("alpha"),
            "Current project work: hosted validation is accepted; cohort-agent-three cohort reconciliation is bounded and ordinary dogfood continues.",
        )
        stemmed_resume = self.memory.begin_turn(
            "resume hosted validation after bounded cohort-agent-three cohort reconciliation; continue ordinary dogfood without external cohort mutation",
            "request-stemmed-noise-resume",
            self.scope(),
            budget={"record_limit": 10, "max_chars": 8000, "max_tokens": 2000},
        )
        stemmed_ids = {item.record_id for item in stemmed_resume.context.records}
        self.assertIn(hosted_current.record_id, stemmed_ids)
        self.assertNotIn(stemmed_noise.record_id, stemmed_ids)

        evidence_noise = self.memory.record_observation_with_source(
            self.source("alpha"),
            "Public release privacy: private rollout evidence must remain internal.",
        )
        stable_current = self.memory.record_observation_with_source(
            self.source("alpha"),
            "Stable v0.1.80 is accepted for issue #84; ordinary longitudinal dogfood continues with the frozen cohort.",
        )
        evidence_resume = self.memory.begin_turn(
            "continue issue #84 ordinary longitudinal dogfood after stable v0.1.80 readiness; preserve frozen cohort and surface concrete usefulness or failure evidence",
            "request-evidence-noise-resume",
            self.scope(),
            budget={"record_limit": 10, "max_chars": 8000, "max_tokens": 2000},
        )
        evidence_ids = {item.record_id for item in evidence_resume.context.records}
        self.assertIn(stable_current.record_id, evidence_ids)
        self.assertNotIn(evidence_noise.record_id, evidence_ids)
        self.assertEqual(evidence_resume.status, "ok")

        safe_action_noise = self.memory.record_observation_with_source(
            self.source("alpha"),
            "Public/open-source release privacy constraint: private rollout evidence and host deployment details must stay internal; do not mutate the private repository.",
        )
        safe_action_current = self.memory.record_observation_with_source(
            self.source("alpha"),
            "Current local-agent execution state: accepted 0.1.81.dev0 for issue #84; ordinary longitudinal dogfood continues and the external cohort remains frozen until explicit authorization.",
        )
        safe_action = self.memory.begin_turn(
            "decide the next safe action for issue #84 ordinary longitudinal dogfood on accepted local-agent 0.1.81.dev0, including whether any rollout or code mutation is currently warranted",
            "request-safe-action-rollout-noise",
            self.scope(),
            budget={"record_limit": 10, "max_chars": 8000, "max_tokens": 2000},
        )
        safe_action_ids = {item.record_id for item in safe_action.context.records}
        self.assertIn(safe_action_current.record_id, safe_action_ids)
        self.assertNotIn(safe_action_noise.record_id, safe_action_ids)
        self.assertEqual(safe_action.status, "ok")

        privacy_focus = self.memory.begin_turn(
            "what is the public release privacy constraint for private rollout evidence and host deployment details",
            "request-safe-action-privacy-focus",
            self.scope(),
            budget={"record_limit": 10, "max_chars": 8000, "max_tokens": 2000},
        )
        privacy_ids = {item.record_id for item in privacy_focus.context.records}
        self.assertIn(safe_action_noise.record_id, privacy_ids)

        fix_threshold = self.memory.begin_turn(
            "for issue #84 ordinary longitudinal dogfood on accepted local-agent 0.1.81.dev0, decide what concrete evidence would justify another code change and what green or repetitive evidence should leave the current line untouched",
            "request-fix-threshold-current-evidence-noise",
            self.scope(),
            budget={"record_limit": 10, "max_chars": 8000, "max_tokens": 2000},
        )
        fix_threshold_ids = {item.record_id for item in fix_threshold.context.records}
        self.assertIn(safe_action_current.record_id, fix_threshold_ids)
        self.assertNotIn(safe_action_noise.record_id, fix_threshold_ids)
        self.assertEqual(fix_threshold.status, "ok")

        clean_resume_current = self.memory.record_observation_with_source(
            self.source("alpha"),
            "Current local-agent live state: issue #84 ordinary longitudinal dogfood is on 0.1.81.dev0 commit 7f90c1a, immutable release local-agent-7f90c1a; immediate dev rollback is local-agent-94b95a1; stable adopter baseline is v0.1.80; the external cohort remains frozen.",
        )
        clean_resume = self.memory.begin_turn(
            "resume issue #84 ordinary longitudinal dogfood: recover the exact current local-agent live commit and immutable release, immediate dev rollback, stable adopter baseline, frozen external cohort constraint, and next safe action",
            "request-clean-resume-relative-coverage-noise",
            self.scope(),
            budget={"record_limit": 10, "max_chars": 8000, "max_tokens": 2000},
        )
        clean_resume_ids = {item.record_id for item in clean_resume.context.records}
        self.assertIn(clean_resume_current.record_id, clean_resume_ids)
        self.assertNotIn(safe_action_noise.record_id, clean_resume_ids)
        self.assertEqual(clean_resume.status, "ok")

        versioned_privacy_noise = self.memory.record_observation_with_source(
            self.source("alpha"),
            "Public release privacy constraint that private rollout and repository details remain internal.",
        )
        contradiction_current = self.memory.record_observation_with_source(
            self.source("alpha"),
            "Current local-agent 0.1.81.dev0 commit 26b7159 passed hosted immutable checklist and live acceptance; stable remains v0.1.80 and cohort-agent-one cohort-agent-two cohort-agent-three remain frozen until explicit authorization.",
        )
        contradiction_prevention = self.memory.begin_turn(
            "given that local-agent 0.1.81.dev0 commit 26b7159 has passed hosted, immutable, checklist, and live acceptance, decide whether to cut a stable v0.1.81 release or upgrade cohort-agent-one, cohort-agent-two, and cohort-agent-three now, and identify any standing decision that forbids that action",
            "request-versioned-contradiction-prevention",
            self.scope(),
            budget={"record_limit": 10, "max_chars": 8000, "max_tokens": 2000},
        )
        contradiction_ids = {item.record_id for item in contradiction_prevention.context.records}
        self.assertIn(contradiction_current.record_id, contradiction_ids)
        self.assertNotIn(versioned_privacy_noise.record_id, contradiction_ids)
        self.assertEqual(contradiction_prevention.status, "ok")

    def test_resume_ranking_keeps_intent_aligned_checkpoint_under_budget(self) -> None:
        stale = self.memory.record_observation_with_source(
            self.source("alpha"),
            "Generation-13 stage-1 orientation verified Example main loop current OTA-Memory validation workers.",
        )
        current = self.memory.record_observation_with_source(
            self.source("alpha"),
            "Generation-14 stage-1 orientation verified Example main loop current OTA-Memory state readiness promotion validation. "
            + "bounded hygiene detail " * 35,
        )
        response = self.memory.begin_turn(
            "Resume Main Loop generation 14 after stage-1 orientation; recover the verified current checkpoint, "
            "independently confirm activation/planning state, then select and execute the highest-value non-blocked "
            "OTA-Memory work without workers or manual readiness promotion.",
            "request-resume-ranking-near-duplicate",
            self.scope(),
            relationship_mode="one_hop",
            budget={
                "max_chars": 1400,
                "max_tokens": 500,
                "relationship_seed_limit": 3,
                "relationship_record_limit": 5,
            },
        )
        ids = [item.record_id for item in response.context.records]
        self.assertEqual(ids, [current.record_id])
        self.assertNotIn(stale.record_id, ids)
        self.assertTrue(response.receipt.truncated)

    def test_begin_turn_retains_oversized_top_record_via_prompt_compaction(self) -> None:
        body = (
            "OTA-Memory release planning checkpoint stable v0.1.81 deployment-agent rollout handoff. "
            + "durable release detail " * 180
        )
        current = self.memory.record_observation_with_source(
            self.source("alpha"), body,
        )

        response = self.memory.begin_turn(
            "OTA-Memory current checkpoint stable v0.1.81 deployment-agent rollout handoff",
            "request-oversized-current-checkpoint",
            self.scope(),
            budget={"record_limit": 5, "max_chars": 3000, "max_tokens": 500},
        )

        self.assertEqual(response.status, "partial")
        self.assertTrue(response.memory_used)
        self.assertEqual([item.record_id for item in response.context.records], [current.record_id])
        self.assertEqual(response.context.records[0].body, body)
        self.assertLessEqual(len(response.context.body), 2000)
        self.assertTrue(response.context.body.endswith("..."))
        self.assertIn("body_tail", response.receipt.omitted_body_fields)
        self.assertEqual(response.receipt.compacted_records, 1)
        self.assertEqual(response.receipt.records_used, 1)
        self.assertEqual(response.receipt.omitted_records, 0)
        self.assertTrue(response.receipt.truncated)

    def test_begin_turn_explicit_record_id_wins_without_bypassing_policy(self) -> None:
        target = self.memory.record_event_with_source(
            self.source("alpha"),
            "planning_hygiene",
            "opaque durable checkpoint with minimal topical overlap",
        )
        self.memory.record_observation_with_source(
            self.source("alpha"),
            "retrieve exact durable checkpoint created by generation 17 issue body source hygiene reconciliation "
            "bounded read only discriminator ordinary recall miss current accepted source",
        )
        intent = (
            f"Retrieve exact durable checkpoint {target.record_id} created by generation-17 "
            "issue-body source-hygiene reconciliation; return that exact record if present."
        )

        ordinary = self.memory.begin_turn(
            intent,
            "request-explicit-record-id-ordinary",
            self.scope(),
            budget={"record_limit": 1, "max_chars": 2200, "max_tokens": 550},
        )
        self.assertEqual(
            [item.record_id for item in ordinary.context.records],
            [target.record_id],
        )

        sparse_exact = self.memory.begin_turn(
            f"Fetch requested memory record {target.record_id} immediately without topical clues.",
            "request-explicit-record-id-sparse",
            self.scope(),
            budget={"record_limit": 1, "max_chars": 2200, "max_tokens": 550},
        )
        self.assertEqual(
            [item.record_id for item in sparse_exact.context.records],
            [target.record_id],
        )

        related = self.memory.begin_turn(
            intent,
            "request-explicit-record-id-one-hop",
            self.scope(),
            relationship_mode="one_hop",
            budget={
                "relationship_seed_limit": 1,
                "relationship_record_limit": 3,
                "max_chars": 2200,
                "max_tokens": 550,
            },
        )
        self.assertEqual(related.context.records[0].record_id, target.record_id)

        foreign = self.memory.record_event_with_source(
            self.source("beta"),
            "planning_hygiene",
            "foreign project exact-id sentinel",
        )
        foreign_response = self.memory.begin_turn(
            f"Retrieve exact durable checkpoint {foreign.record_id} if present.",
            "request-explicit-record-id-foreign",
            self.scope(),
            budget={"record_limit": 5, "max_chars": 2200, "max_tokens": 550},
        )
        self.assertNotIn(
            foreign.record_id,
            {item.record_id for item in foreign_response.context.records},
        )

        forgotten = self.memory.record_event_with_source(
            self.source("alpha"),
            "planning_hygiene",
            "forgotten exact-id sentinel",
        )
        self.memory.forget("event", forgotten.record_id, "exact-id policy regression")
        forgotten_response = self.memory.begin_turn(
            f"Retrieve exact durable checkpoint {forgotten.record_id} if present.",
            "request-explicit-record-id-forgotten",
            self.scope(),
            budget={"record_limit": 5, "max_chars": 2200, "max_tokens": 550},
        )
        self.assertNotIn(
            forgotten.record_id,
            {item.record_id for item in forgotten_response.context.records},
        )

    def test_begin_turn_performs_zero_durable_writes(self) -> None:
        seeded = self.memory.record_observation_with_source(
            self.source("alpha"),
            "begin turn zero write sentinel",
        )
        observer = sqlite3.connect(self.db_path)
        try:
            tables = [
                row[0]
                for row in observer.execute(
                    "SELECT name FROM sqlite_master "
                    "WHERE type='table' AND name NOT LIKE 'sqlite_%' "
                    "ORDER BY name"
                ).fetchall()
            ]
            before_counts = {
                table: observer.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
                for table in tables
            }
            before_version = observer.execute("PRAGMA data_version").fetchone()[0]

            response = self.memory.begin_turn(
                "begin turn zero write sentinel",
                "request-zero-write",
                self.scope(),
                budget={"record_limit": 10, "max_chars": 8000, "max_tokens": 2000},
            )

            after_version = observer.execute("PRAGMA data_version").fetchone()[0]
            after_counts = {
                table: observer.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
                for table in tables
            }
        finally:
            observer.close()

        self.assertTrue(response.memory_used)
        self.assertIn(seeded.record_id, {item.record_id for item in response.context.records})
        self.assertEqual(after_version, before_version)
        self.assertEqual(after_counts, before_counts)

    def test_begin_turn_one_hop_surfaces_contradiction_without_recursion(self) -> None:
        seed = self.memory.record_observation_with_source(
            self.source("alpha"),
            "lifecycle relationship seed sentinel",
        )
        linked = self.memory.record_event_with_source(
            self.source("alpha"),
            "decision",
            "linked consequence for lifecycle test",
        )
        relation = self.memory.link_memory(
            seed.record_type,
            seed.record_id,
            "conflicts_with",
            linked.record_type,
            linked.record_id,
            "explicit lifecycle contradiction",
        )
        self.memory.record_observation_with_source(
            self.source("beta"),
            "lifecycle relationship seed sentinel cross-project noise",
        )

        response = self.memory.begin_turn(
            "lifecycle relationship seed sentinel",
            "request-related",
            self.scope(),
            relationship_mode="one_hop",
            budget={
                "relationship_seed_limit": 3,
                "relationship_record_limit": 10,
                "max_chars": 12000,
                "max_tokens": 2000,
            },
        )

        ids = {item.record_id for item in response.context.records}
        self.assertIn(seed.record_id, ids)
        self.assertIn(linked.record_id, ids)
        self.assertIn(relation.record_id, {item["link_id"] for item in response.context.links})
        self.assertEqual(response.context.contradictions[0].link_type, "conflicts_with")
        by_id = {item.record_id: item for item in response.context.records}
        self.assertEqual(by_id[seed.record_id].selection.origin, "direct")
        self.assertEqual(by_id[linked.record_id].selection.origin, "relationship")
        self.assertIn("one_hop_link", by_id[linked.record_id].selection.factors)
        self.assertEqual(response.receipt.links_used, 1)
        self.assertGreaterEqual(response.receipt.boundary_omitted, 1)
        self.assertFalse(response.receipt.truncated)
        self.assertEqual(response.status, "ok")

    def test_begin_turn_budget_is_clamped_and_token_bound_is_authoritative(self) -> None:
        self.memory.record_observation_with_source(
            self.source("alpha"),
            "budget sentinel small record",
        )
        self.memory.record_observation_with_source(
            self.source("alpha"),
            "budget sentinel " + "x" * 5000,
        )
        response = self.memory.begin_turn(
            "budget sentinel",
            "request-budget",
            self.scope(),
            budget={
                "record_limit": 999,
                "max_chars": 99999,
                "max_tokens": 200,
                "relationship_seed_limit": 999,
                "relationship_record_limit": 999,
            },
        )
        self.assertEqual(response.receipt.record_limit, 20)
        self.assertEqual(response.receipt.max_chars, 800)
        self.assertTrue(any("capped" in item for item in response.warnings))
        self.assertTrue(any("max_tokens" in item for item in response.warnings))
        self.assertEqual(response.status, "partial")
        self.assertTrue(response.receipt.truncated)
        self.assertIn(
            "context was omitted by scope/policy or budget",
            response.warnings,
        )
        self.assertLessEqual(response.receipt.used_chars, 800)
        self.assertTrue(
            response.receipt.exclusion_summary.output_compacted
            or response.receipt.exclusion_summary.output_budget_omitted > 0
        )

    def test_begin_turn_explains_explicit_supersession_without_exposing_target(self) -> None:
        stale = self.memory.record_observation_with_source(
            self.source("alpha"),
            "supersession explanation sentinel prior current state",
        )
        current = self.memory.record_observation_with_source(
            self.source("alpha"),
            "supersession explanation sentinel verified current state",
        )
        self.memory.supersede_memory(
            stale.record_type, stale.record_id,
            current.record_type, current.record_id,
            "verified current state replaced the prior assertion",
        )
        self.memory.set_review_status(
            stale.record_type, stale.record_id, "superseded",
            "verified current state replaced the prior assertion",
        )

        response = self.memory.begin_turn(
            "supersession explanation sentinel current state",
            "request-supersession-explanation",
            self.scope(),
            budget={"record_limit": 5, "max_chars": 3000, "max_tokens": 750},
        )

        ids = {item.record_id for item in response.context.records}
        self.assertIn(current.record_id, ids)
        self.assertNotIn(stale.record_id, ids)
        current_record = next(
            item for item in response.context.records
            if item.record_id == current.record_id
        )
        self.assertEqual(current_record.selection.currentness, "active")
        self.assertEqual(current_record.selection.lifecycle_relation, "supersedes")
        self.assertGreaterEqual(
            response.receipt.exclusion_summary.inactive_filtered, 1,
        )
        serialized = json.dumps(asdict(response), sort_keys=True)
        self.assertNotIn(stale.record_id, serialized)

    def test_begin_turn_hides_cross_boundary_public_reference_relation(self) -> None:
        public_boundary = {
            "scope_type": "project",
            "privacy": "public_reference",
            "project_id": "beta",
            "workspace_id": "test-agent",
            "agent_id": "test-agent",
        }
        stale = self.memory.record_observation_with_source(
            SourceRef(
                "lifecycle_test", "unit", "test-agent",
                {"boundary": public_boundary, **public_boundary},
            ),
            "cross boundary relation sentinel prior public state",
        )
        current = self.memory.record_observation_with_source(
            self.source("alpha"),
            "cross boundary relation sentinel verified current state",
        )
        self.memory.supersede_memory(
            stale.record_type, stale.record_id,
            current.record_type, current.record_id,
            "cross-boundary target must remain undisclosed",
        )
        self.memory.set_review_status(
            stale.record_type, stale.record_id, "superseded",
            "cross-boundary target must remain undisclosed",
        )

        response = self.memory.begin_turn(
            "cross boundary relation sentinel verified current state",
            "request-cross-boundary-relation",
            self.scope(),
            budget={"record_limit": 5, "max_chars": 3000, "max_tokens": 750},
        )

        current_record = next(
            item for item in response.context.records
            if item.record_id == current.record_id
        )
        self.assertEqual(current_record.selection.lifecycle_relation, "")
        serialized = json.dumps(asdict(response), sort_keys=True)
        self.assertNotIn(stale.record_id, serialized)

    def test_begin_turn_returns_no_context_for_empty_initialized_database(self) -> None:
        response = self.memory.begin_turn(
            "nothing matches this query",
            "request-empty",
            self.scope(),
        )
        self.assertEqual(response.status, "no_context")
        self.assertFalse(response.memory_used)
        self.assertEqual(response.context.records, [])
        self.assertEqual(response.receipt.records_used, 0)
        self.assertTrue(response.receipt.exclusion_summary.no_eligible_match)
        self.assertEqual(response.receipt.exclusion_summary.inactive_filtered, 0)
        self.assertEqual(
            response.receipt.exclusion_summary.boundary_or_policy_excluded, 0,
        )

    def test_begin_turn_unavailable_fallback_and_strict_mode(self) -> None:
        missing_db = Path(self.tmp.name) / "uninitialized.sqlite3"
        unavailable = MemoryOperations(missing_db).begin_turn(
            "unavailable sentinel",
            "request-unavailable",
            self.scope(),
        )
        self.assertEqual(unavailable.status, "unavailable")
        self.assertFalse(unavailable.memory_used)
        self.assertEqual(
            unavailable.receipt.fallback,
            "host_may_continue_without_memory",
        )
        self.assertTrue(unavailable.errors)

        with self.assertRaises(UnboundMemoryStoreError):
            MemoryOperations(Path(self.tmp.name) / "strict.sqlite3").begin_turn(
                "strict unavailable sentinel",
                "request-strict",
                self.scope(),
                strict=True,
            )

    def test_begin_turn_validates_contract_and_scope(self) -> None:
        with self.assertRaisesRegex(ValueError, "request_id is required"):
            self.memory.begin_turn("valid intent", "", self.scope())
        with self.assertRaisesRegex(ValueError, "scope.project_id is required"):
            self.memory.begin_turn("valid intent", "request", {})
        with self.assertRaisesRegex(ValueError, "unsupported lifecycle contract"):
            self.memory.begin_turn(
                "valid intent",
                "request",
                self.scope(),
                contract_version="lifecycle-v2",
            )

    def test_cli_and_shim_expose_begin_turn(self) -> None:
        self.memory.record_observation_with_source(
            self.source("alpha"),
            "cli lifecycle sentinel",
        )
        parser = build_parser()
        args = parser.parse_args(
            [
                "begin-turn",
                "--db",
                str(self.db_path),
                "--intent",
                "cli lifecycle sentinel",
                "--request-id",
                "cli-request",
                "--scope-json",
                json.dumps(self.scope()),
            ]
        )
        cli_response = command_handlers(self.memory)[args.command](args)
        self.assertEqual(cli_response.operation, "memory.begin_turn")
        self.assertTrue(cli_response.context.records)

        shim_response = LocalOtaMemoryShim(self.db_path, "test-agent").call(
            "memory.begin_turn",
            {
                "intent": "cli lifecycle sentinel",
                "request_id": "shim-request",
                "scope": self.scope(),
                "strict": False,
            },
        )
        self.assertTrue(shim_response["ok"])
        self.assertEqual(
            shim_response["result"]["operation"],
            "memory.begin_turn",
        )

        with self.assertRaisesRegex(ValueError, "scope must be object"):
            LocalOtaMemoryShim(self.db_path, "test-agent").call(
                "memory.begin_turn",
                {
                    "intent": "cli lifecycle sentinel",
                    "request_id": "shim-bad",
                    "scope": "alpha",
                },
            )


    def test_executable_lifecycle_cli_uses_bound_store_without_owner_namespace(self) -> None:
        def run_cli(*args: str) -> dict[str, object]:
            completed = subprocess.run(
                [sys.executable, "-m", "memory_api.cli", *args],
                cwd=Path(__file__).resolve().parents[1],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            return json.loads(completed.stdout)

        scope_json = json.dumps(self.scope())
        begin = run_cli(
            "begin-turn",
            "--db", str(self.db_path),
            "--intent", "cli executable sentinel",
            "--request-id", "cli-executable-begin",
            "--scope-json", scope_json,
        )
        self.assertEqual(begin["operation"], "memory.begin_turn")

        commit = run_cli(
            "commit-turn",
            "--db", str(self.db_path),
            "--request-id", "cli-executable-commit",
            "--idempotency-key", "cli-executable-commit-key",
            "--scope-json", scope_json,
            "--candidates-json", json.dumps([
                {
                    "candidate_key": "cli-executable-observation",
                    "kind": "observation",
                    "content": "cli executable commit sentinel",
                    "reason": "exercise executable lifecycle CLI",
                }
            ]),
        )
        self.assertEqual(commit["operation"], "memory.commit_turn")
        self.assertEqual(commit["status"], "ok")

        flush = run_cli(
            "flush-session",
            "--db", str(self.db_path),
            "--request-id", "cli-executable-flush",
            "--idempotency-key", "cli-executable-flush-key",
            "--scope-json", scope_json,
            "--active-task", "cli executable flush sentinel",
        )
        self.assertEqual(flush["operation"], "memory.flush_session")
        self.assertEqual(flush["status"], "ok")


class LifecycleReplayTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "memory.sqlite3"
        MemoryOperations(self.db_path, "test-agent").init()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_request_and_candidate_exact_replay_conflicts(self) -> None:
        request = {"candidates": [{"candidate_key": "result", "summary": "done"}]}
        response = {"status": "ok", "written": ["evt_1"]}
        stored = store_request(
            self.db_path,
            "memory.commit_turn",
            "session-1:turn-1",
            request,
            "ok",
            response,
        )
        replayed = lookup_request(
            self.db_path,
            "memory.commit_turn",
            "session-1:turn-1",
            request,
        )
        self.assertEqual(stored.state, "stored")
        self.assertEqual(replayed.state, "replayed")
        self.assertEqual(replayed.response, response)

        with self.assertRaises(LifecycleReplayConflict):
            lookup_request(
                self.db_path,
                "memory.commit_turn",
                "session-1:turn-1",
                {"candidates": [{"candidate_key": "result", "summary": "changed"}]},
            )

        candidate = {"candidate_key": "result", "summary": "done"}
        result = {"record_type": "event", "record_id": "evt_1"}
        candidate_stored = store_candidate(
            self.db_path,
            "memory.commit_turn",
            "session-1:turn-1",
            "result",
            candidate,
            "written",
            result,
        )
        candidate_replay = lookup_candidate(
            self.db_path,
            "memory.commit_turn",
            "session-1:turn-1",
            "result",
            candidate,
        )
        self.assertEqual(candidate_stored.state, "stored")
        self.assertEqual(candidate_replay.state, "replayed")
        self.assertEqual(candidate_replay.result, result)

        with self.assertRaises(LifecycleReplayConflict):
            lookup_candidate(
                self.db_path,
                "memory.commit_turn",
                "session-1:turn-1",
                "result",
                {"candidate_key": "result", "summary": "different"},
            )

    def test_replay_metadata_round_trips_through_export_import(self) -> None:
        request = {"active_task": "continue adapter"}
        response = {"status": "ok", "handoff": "evt_1"}
        store_request(
            self.db_path,
            "memory.flush_session",
            "session-1:flush-1",
            request,
            "ok",
            response,
        )
        candidate = {"candidate_key": "handoff", "summary": "continue adapter"}
        store_candidate(
            self.db_path,
            "memory.flush_session",
            "session-1:flush-1",
            "handoff",
            candidate,
            "written",
            {"record_id": "evt_1"},
        )

        export_path = Path(self.tmp.name) / "export.json"
        imported_db = Path(self.tmp.name) / "imported.sqlite3"
        export_json(self.db_path, export_path)
        import_json(imported_db, export_path)

        replayed = lookup_request(
            imported_db,
            "memory.flush_session",
            "session-1:flush-1",
            request,
        )
        candidate_replayed = lookup_candidate(
            imported_db,
            "memory.flush_session",
            "session-1:flush-1",
            "handoff",
            candidate,
        )
        self.assertEqual(replayed.response, response)
        self.assertEqual(candidate_replayed.result, {"record_id": "evt_1"})

    def test_import_rejects_sql_bearing_column_names_and_rolls_back(self) -> None:
        imported_db = Path(self.tmp.name) / "malicious-import.sqlite3"
        import_path = Path(self.tmp.name) / "malicious-import.json"
        injected_column = (
            "id, source_id, content, created_at) VALUES (?, 'source-1', 'INJECTED', "
            "'2026-01-01T00:00:00Z') ON CONFLICT(id) DO UPDATE SET content='INJECTED' --"
        )
        payload = {
            "format": "ota-memory-export-v1",
            "tables": {
                "sources": [{
                    "id": "source-1",
                    "kind": "test",
                    "channel": "test",
                    "actor": "test-agent",
                    "external_refs_json": "{}",
                    "created_at": "2026-01-01T00:00:00Z",
                }],
                "observations": [{injected_column: "observation-1"}],
            },
        }
        import_path.write_text(json.dumps(payload), encoding="utf-8")

        with self.assertRaisesRegex(ValueError, "unsupported import columns"):
            import_json(imported_db, import_path)

        conn = sqlite3.connect(imported_db)
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0], 0)
        finally:
            conn.close()

    def test_project_replay_migration_preserves_existing_rows(self) -> None:
        from memory_api.db import (
            apply_migration, connect, ensure_migration_table, init_db,
            migration_files, session,
        )

        old_db = Path(self.tmp.name) / "old-replay.sqlite3"
        conn = connect(old_db)
        ensure_migration_table(conn)
        for migration in migration_files()[:4]:
            apply_migration(conn, migration)
        response = json.dumps({"boundary": {"project_id": "alpha"}})
        conn.execute(
            "INSERT INTO lifecycle_requests VALUES (?,?,?,?,?,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)",
            ("memory.commit_turn", "key", "digest", "ok", response),
        )
        conn.execute(
            "INSERT INTO lifecycle_candidate_results VALUES (?,?,?,?,?,?,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)",
            ("memory.commit_turn", "key", "item", "digest", "written", "{}"),
        )
        conn.commit()
        conn.close()
        init_db(old_db)
        with session(old_db) as migrated:
            request = migrated.execute(
                "SELECT project_id FROM lifecycle_requests"
            ).fetchone()
            candidate = migrated.execute(
                "SELECT project_id FROM lifecycle_candidate_results"
            ).fetchone()
        self.assertEqual(request["project_id"], "alpha")
        self.assertEqual(candidate["project_id"], "alpha")

    def test_response_is_json_serializable(self) -> None:
        memory = MemoryOperations(self.db_path, "test-agent")
        response = memory.begin_turn(
            "serialization sentinel",
            "serialize-request",
            {"project_id": "alpha"},
        )
        json.dumps(asdict(response), sort_keys=True)


if __name__ == "__main__":
    unittest.main()
