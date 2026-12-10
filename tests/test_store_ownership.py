from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from memory_api.admin import export_json, import_json
from memory_api.db import init_db, session
from memory_api.operations import MemoryOperations
from memory_api.l15 import create_l15_snapshot
from memory_api.ownership import (
    StoreOwnerMismatchError,
    UnboundMemoryStoreError,
    bind_store_owner,
    store_owner,
)
from memory_api.storage import audit_write, link_records


class StoreOwnershipTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = self.root / "memory.sqlite3"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_configured_owner_binds_store_and_allows_normal_memory_use(self) -> None:
        memory = MemoryOperations(self.db, "owner-alpha")
        memory.init()
        memory.record_event("checkpoint", "Owner-bound write")
        self.assertEqual("owner-alpha", store_owner(self.db))
        snippets = memory.search_context("Owner-bound")
        self.assertEqual(1, len(snippets))

    def test_unbound_legacy_store_is_quarantined_from_normal_recall_and_write(self) -> None:
        init_db(self.db)
        with self.assertRaises(UnboundMemoryStoreError):
            MemoryOperations(self.db).search_context("anything")
        with self.assertRaises(UnboundMemoryStoreError):
            MemoryOperations(self.db).record_event("legacy", "must not write")

    def test_reviewed_legacy_binding_unlocks_quarantined_store_without_inference(self) -> None:
        init_db(self.db)
        bind_store_owner(self.db, "owner-beta", "reviewed_migration")
        memory = MemoryOperations(self.db)
        memory.record_event("assigned", "Reviewed owner assignment")
        self.assertEqual("owner-beta", store_owner(self.db))

    def test_unconfigured_writes_attribute_to_durable_owner(self) -> None:
        init_db(self.db)
        bind_store_owner(self.db, "owner-beta", "reviewed_migration")
        memory = MemoryOperations(self.db)
        self.assertIsNone(memory.owner_agent_id)
        observation = memory.record_observation("durable owner observation")
        event = memory.record_event("owner-test", "durable owner event")
        link = memory.link_memory(
            "observation", observation.record_id,
            "supports", "event", event.record_id,
            "durable owner attribution",
        )
        with session(self.db) as conn:
            actors = {
                str(row["actor"])
                for row in conn.execute(
                    "SELECT actor FROM write_audits WHERE record_id IN (?, ?, ?)",
                    (observation.record_id, event.record_id, link.record_id),
                ).fetchall()
            }
            link_actor = conn.execute(
                "SELECT actor FROM memory_links WHERE id = ?", (link.record_id,),
            ).fetchone()["actor"]
        self.assertEqual({"owner-beta"}, actors)
        self.assertEqual("owner-beta", link_actor)

    def test_default_low_level_actor_derives_durable_owner(self) -> None:
        memory = MemoryOperations(self.db, "owner-beta")
        memory.init()
        project = memory.upsert_project("owner audit project")
        memory.set_review_status("project", project.record_id, "reviewed")
        observation = memory.record_observation("link source")
        event = memory.record_event("link-target", "link target")
        with session(self.db) as conn:
            link_id = link_records(
                conn, "observation", observation.record_id,
                "supports", "event", event.record_id, "owner audit link",
            )
            project_actors = {
                str(row["actor"])
                for row in conn.execute(
                    "SELECT actor FROM write_audits WHERE record_id = ?",
                    (project.record_id,),
                ).fetchall()
            }
            link_actor = conn.execute(
                "SELECT actor FROM memory_links WHERE id = ?", (link_id,),
            ).fetchone()["actor"]
        self.assertEqual({"owner-beta"}, project_actors)
        self.assertEqual("owner-beta", link_actor)

    def test_default_low_level_actor_fails_closed_for_unbound_store(self) -> None:
        init_db(self.db)
        with session(self.db) as conn:
            with self.assertRaises(UnboundMemoryStoreError):
                audit_write(conn, "project", "prj_test", "upsert_project")
            with self.assertRaises(UnboundMemoryStoreError):
                link_records(
                    conn, "observation", "obs_test", "supports",
                    "event", "evt_test", "unbound link",
                )

    def test_release_and_usage_sources_derive_durable_owner(self) -> None:
        init_db(self.db)
        bind_store_owner(self.db, "owner-beta", "reviewed_migration")
        memory = MemoryOperations(self.db)
        memory.log_usage_result("success", "owner source probe", "vprobe", "job", "probe")
        memory.log_release("vprobe", "abc123", "deployed", "owner release probe", "job")
        with session(self.db) as conn:
            rows = conn.execute(
                "SELECT channel, actor FROM sources "
                "WHERE channel IN ('self_eval', 'release') ORDER BY channel"
            ).fetchall()
        self.assertEqual(
            [("release", "owner-beta"), ("self_eval", "owner-beta")],
            [(str(row["channel"]), str(row["actor"])) for row in rows],
        )

    def test_release_and_usage_sources_fail_closed_for_unbound_store(self) -> None:
        init_db(self.db)
        memory = MemoryOperations(self.db)
        with self.assertRaises(UnboundMemoryStoreError):
            memory.log_usage_result("success", "unbound usage")
        with self.assertRaises(UnboundMemoryStoreError):
            memory.log_release("vprobe", "abc123", "deployed", "unbound release")

    def test_self_use_writes_derive_durable_owner(self) -> None:
        init_db(self.db)
        bind_store_owner(self.db, "owner-beta", "reviewed_migration")
        memory = MemoryOperations(self.db)
        memory.self_use_store("owner self-use", "store probe")
        memory.self_use_summarize("project", "owner summary")
        with session(self.db) as conn:
            rows = conn.execute(
                "SELECT channel, actor FROM sources "
                "WHERE channel IN ('self', 'summary') ORDER BY channel"
            ).fetchall()
        self.assertEqual(
            [("self", "owner-beta"), ("summary", "owner-beta")],
            [(str(row["channel"]), str(row["actor"])) for row in rows],
        )

    def test_self_use_write_preserves_explicit_agent(self) -> None:
        init_db(self.db)
        bind_store_owner(self.db, "owner-beta", "reviewed_migration")
        memory = MemoryOperations(self.db)
        memory.self_use_store("explicit self-use", agent_id="explicit-agent")
        with session(self.db) as conn:
            row = conn.execute(
                "SELECT actor FROM sources WHERE channel = 'self' ORDER BY id DESC LIMIT 1"
            ).fetchone()
        self.assertEqual("explicit-agent", str(row["actor"]))

    def test_self_use_writes_fail_closed_for_unbound_store(self) -> None:
        init_db(self.db)
        memory = MemoryOperations(self.db)
        with self.assertRaises(UnboundMemoryStoreError):
            memory.self_use_store("unbound self-use")
        with self.assertRaises(UnboundMemoryStoreError):
            memory.self_use_store("unbound explicit", agent_id="explicit-agent")
        with self.assertRaises(UnboundMemoryStoreError):
            memory.self_use_summarize("project", "unbound summary")

    def test_handoff_defaults_derive_durable_owner(self) -> None:
        init_db(self.db)
        bind_store_owner(self.db, "owner-beta", "reviewed_migration")
        memory = MemoryOperations(self.db)
        with self.assertRaises(ValueError):
            create_l15_snapshot(memory, active_task="low-level omitted agent")
        snapshot = memory.create_l15_snapshot(active_task="owner handoff")
        flush = memory.flush_thread_context(active_task="owner flush")
        self.assertEqual("owner-beta", snapshot.boundary.agent_id)
        self.assertEqual("owner-beta", flush.boundary.agent_id)
        with session(self.db) as conn:
            rows = conn.execute(
                "SELECT kind, actor FROM sources WHERE channel = 'handoff'"
            ).fetchall()
        self.assertEqual(
            {"l15_snapshot": "owner-beta", "thread_context_flush": "owner-beta"},
            {str(row["kind"]): str(row["actor"]) for row in rows},
        )

    def test_handoff_defaults_fail_closed_for_unbound_store(self) -> None:
        init_db(self.db)
        memory = MemoryOperations(self.db)
        with self.assertRaises(UnboundMemoryStoreError):
            memory.create_l15_snapshot(active_task="unbound handoff")
        with self.assertRaises(UnboundMemoryStoreError):
            memory.flush_thread_context(active_task="unbound flush")

    def test_unbound_lifecycle_mutations_fail_closed_without_replay_rows(self) -> None:
        init_db(self.db)
        memory = MemoryOperations(self.db)
        scope = {
            "scope_type": "project",
            "privacy": "project_only",
            "project_id": "same-project",
            "agent_id": "untrusted-scope-agent",
        }
        commit = memory.commit_turn(
            "commit-unbound", "commit-key", scope,
            [{"candidate_key": "one", "kind": "observation", "content": "no write"}],
        )
        flush = memory.flush_session(
            "flush-unbound", "flush-key", scope, active_task="no write",
        )
        self.assertEqual("unavailable", commit.status)
        self.assertEqual("unavailable", flush.status)
        with session(self.db) as conn:
            count = conn.execute("SELECT COUNT(*) FROM lifecycle_requests").fetchone()[0]
        self.assertEqual(0, count)

    def test_owner_mismatch_fails_closed(self) -> None:
        memory = MemoryOperations(self.db, "owner-alpha")
        memory.init()
        with self.assertRaises(StoreOwnerMismatchError):
            MemoryOperations(self.db, "owner-beta").init()

    def test_same_project_never_overrides_store_owner(self) -> None:
        owner = MemoryOperations(self.db, "owner-alpha")
        owner.init()
        owner.record_event("private", "Owner-alpha-only memory")
        scope = {
            "scope_type": "project",
            "privacy": "project_only",
            "project_id": "shared-project",
            "agent_id": "owner-beta",
        }
        other = MemoryOperations(self.db, "owner-beta")
        response = other.begin_turn("Owner-alpha-only", "cross-owner", scope)
        self.assertEqual("unavailable", response.status)
        self.assertFalse(response.memory_used)
        self.assertEqual([], response.context.records)
        with self.assertRaises(StoreOwnerMismatchError):
            other.begin_turn("Owner-alpha-only", "cross-owner-strict", scope, strict=True)

    def test_export_preserves_owner_binding_and_legacy_export_without_binding_stays_quarantined(self) -> None:
        memory = MemoryOperations(self.db, "owner-alpha")
        memory.init()
        memory.record_event("checkpoint", "Export owner")
        exported = self.root / "export.json"
        export_json(self.db, exported)
        restored = self.root / "restored.sqlite3"
        import_json(restored, exported)
        self.assertEqual("owner-alpha", store_owner(restored))
        self.assertEqual(1, len(MemoryOperations(restored).search_context("Export owner")))

        legacy_data = json.loads(exported.read_text(encoding="utf-8"))
        legacy_data["tables"].pop("memory_store_binding")
        legacy = self.root / "legacy.json"
        legacy.write_text(json.dumps(legacy_data), encoding="utf-8")
        legacy_db = self.root / "legacy.sqlite3"
        import_json(legacy_db, legacy)
        self.assertIsNone(store_owner(legacy_db))
        with self.assertRaises(UnboundMemoryStoreError):
            MemoryOperations(legacy_db).search_context("Export owner")


if __name__ == "__main__":
    unittest.main()
