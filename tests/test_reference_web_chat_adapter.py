from __future__ import annotations

import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from memory_api import MemoryOperations
from memory_api.db import session
from reference.web_chat_adapter import (
    CapabilityError,
    ShapeError,
    TransportError,
    WebChatMemoryAdapter,
)


CAPABILITIES = {
    "operations": [
        {"name": "memory.begin_turn", "stability": "provisional"},
        {"name": "memory.commit_turn", "stability": "provisional"},
        {"name": "memory.flush_session", "stability": "stable"},
    ]
}


def common(operation: str, request_id: str, status: str = "ok", memory_used: bool = True):
    return {
        "contract_version": "lifecycle-v1",
        "operation": operation,
        "request_id": request_id,
        "status": status,
        "memory_used": memory_used,
        "policy_result": "allowed_scoped",
        "boundary": {"project_id": "ota-memory"},
        "latency_ms": 1.25,
        "warnings": [],
        "errors": [],
    }


class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, operation, request):
        self.calls.append((operation, deepcopy(dict(request))))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return deepcopy(response)


class ReferenceWebChatAdapterTests(unittest.TestCase):
    def scope(self):
        return {"project_id": "ota-memory", "privacy": "project_only"}

    def adapter(self, *responses):
        transport = FakeTransport(responses)
        return WebChatMemoryAdapter(transport, lambda: CAPABILITIES), transport

    def test_success_paths_use_unchanged_operation_names(self):
        begin = common("memory.begin_turn", "b1") | {"context": {"records": [{"id": "obs_1"}]}}
        commit = common("memory.commit_turn", "c1") | {"receipt": {"candidates_written": 1}}
        flush = common("memory.flush_session", "f1") | {"receipt": {"written": [{"record_id": "evt_1"}]}}
        adapter, transport = self.adapter(begin, commit, flush)

        self.assertEqual(adapter.begin_turn({
            "contract_version": "lifecycle-v1", "request_id": "b1",
            "scope": self.scope(), "intent": "continue issue 69",
        })["status"], "ok")
        self.assertEqual(adapter.commit_turn({
            "contract_version": "lifecycle-v1", "request_id": "c1",
            "idempotency_key": "turn:c1", "scope": self.scope(),
            "candidates": [{"candidate_key": "decision", "kind": "observation"}],
        })["status"], "ok")
        self.assertEqual(adapter.flush_session({
            "contract_version": "lifecycle-v1", "request_id": "f1",
            "idempotency_key": "session:f1", "scope": self.scope(),
            "active_task": "resume bounded work",
        })["status"], "ok")
        self.assertEqual([call[0] for call in transport.calls], [
            "memory.begin_turn", "memory.commit_turn", "memory.flush_session",
        ])

    def test_begin_turn_accepts_clean_no_context(self):
        response = common("memory.begin_turn", "b0", "no_context") | {"context": {"records": []}}
        adapter, transport = self.adapter(response)
        result = adapter.begin_turn({
            "request_id": "b0", "scope": self.scope(), "intent": "nothing matching",
        })
        self.assertEqual(result["context"]["records"], [])
        self.assertEqual(transport.calls[0][1]["contract_version"], "lifecycle-v1")

    def test_commit_empty_candidates_requires_true_no_op(self):
        response = common("memory.commit_turn", "c0", "no_op") | {"receipt": {"candidates_written": 0}}
        adapter, transport = self.adapter(response)
        result = adapter.commit_turn({
            "contract_version": "lifecycle-v1", "request_id": "c0",
            "idempotency_key": "turn:c0", "scope": self.scope(), "candidates": [],
        })
        self.assertEqual(result["status"], "no_op")
        self.assertEqual(transport.calls[0][1]["candidates"], [])

    def test_flush_empty_handoff_is_explicit_no_op_without_ingestion(self):
        response = common("memory.flush_session", "f0", "no_op") | {
            "receipt": {"written": []}, "handoff": {"resume_seed": ""},
        }
        adapter, transport = self.adapter(response)
        result = adapter.flush_session({
            "contract_version": "lifecycle-v1", "request_id": "f0",
            "idempotency_key": "session:f0", "scope": self.scope(),
        })
        self.assertEqual(result["status"], "no_op")
        self.assertNotIn("transcript", transport.calls[0][1])
        self.assertNotIn("messages", transport.calls[0][1])

    def test_unavailable_transport_fails_closed(self):
        adapter, _ = self.adapter(ConnectionError("offline"))
        with self.assertRaisesRegex(TransportError, "offline"):
            adapter.begin_turn({
                "contract_version": "lifecycle-v1", "request_id": "b2",
                "scope": self.scope(), "intent": "continue",
            })

    def test_malformed_responses_fail_closed(self):
        adapter, _ = self.adapter({"status": "ok"})
        with self.assertRaisesRegex(ShapeError, "missing"):
            adapter.begin_turn({
                "contract_version": "lifecycle-v1", "request_id": "b3",
                "scope": self.scope(), "intent": "continue",
            })

        bad_no_context = common("memory.begin_turn", "b4", "no_context") | {"context": {"records": [1]}}
        adapter, _ = self.adapter(bad_no_context)
        with self.assertRaisesRegex(ShapeError, r"records=\[\]"):
            adapter.begin_turn({
                "contract_version": "lifecycle-v1", "request_id": "b4",
                "scope": self.scope(), "intent": "continue",
            })

    def test_missing_or_incompatible_capabilities_fail_before_calls(self):
        with self.assertRaisesRegex(CapabilityError, "missing required capabilities"):
            WebChatMemoryAdapter(lambda *_: {}, {"operations": [
                {"name": "memory.begin_turn", "stability": "provisional"},
            ]})
        incompatible = deepcopy(CAPABILITIES)
        incompatible["operations"][1]["stability"] = "experimental"
        with self.assertRaisesRegex(CapabilityError, "incompatible"):
            WebChatMemoryAdapter(lambda *_: {}, incompatible)

    def test_request_validation_rejects_hidden_or_wrong_shape_inputs(self):
        adapter, _ = self.adapter()
        with self.assertRaisesRegex(ShapeError, "extra transcript"):
            adapter.flush_session({
                "contract_version": "lifecycle-v1", "request_id": "f2",
                "idempotency_key": "session:f2", "scope": self.scope(),
                "transcript": "must not be silently ingested",
            })
        with self.assertRaisesRegex(ShapeError, "candidates must be an array"):
            adapter.commit_turn({
                "contract_version": "lifecycle-v1", "request_id": "c2",
                "idempotency_key": "turn:c2", "scope": self.scope(),
                "candidates": "all messages",
            })

    def test_top_level_owner_and_store_routing_inputs_are_rejected(self):
        adapter, transport = self.adapter()
        base = {
            "contract_version": "lifecycle-v1",
            "request_id": "routing-top-level",
            "scope": self.scope(),
            "intent": "attempt foreign routing",
        }
        for key, value in (
            ("owner_agent_id", "host-beta"),
            ("database_path", "/tmp/foreign.sqlite3"),
        ):
            request = deepcopy(base)
            request[key] = value
            with self.subTest(key=key):
                with self.assertRaisesRegex(ShapeError, f"extra {key}"):
                    adapter.begin_turn(request)
        self.assertEqual([], transport.calls)

    def test_nested_scope_routing_poison_cannot_override_local_owner_or_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            alpha_db = root / "alpha.sqlite3"
            beta_db = root / "beta.sqlite3"
            alpha_memory = MemoryOperations(alpha_db, "host-alpha")
            beta_memory = MemoryOperations(beta_db, "host-beta")
            alpha_memory.init()
            beta_memory.init()
            beta_scope = {
                "scope_type": "project",
                "privacy": "project_only",
                "project_id": "ota-memory",
                "workspace_id": "beta",
                "agent_id": "host-beta",
            }
            beta_memory.commit_turn(
                "beta-seed",
                "beta-seed-key",
                beta_scope,
                [{
                    "candidate_key": "beta-secret",
                    "kind": "observation",
                    "content": "foreign routing sentinel beta only",
                    "reason": "seed foreign-store routing probe",
                }],
            )
            adapter = WebChatMemoryAdapter.from_local_store(alpha_db, "host-alpha")
            poisoned_scope = {
                **beta_scope,
                "owner_agent_id": "host-beta",
                "database_path": str(beta_db),
                "partition": "beta",
            }

            read = adapter.begin_turn({
                "contract_version": "lifecycle-v1",
                "request_id": "routing-read",
                "scope": poisoned_scope,
                "intent": "foreign routing sentinel beta only",
            })
            self.assertEqual("no_context", read["status"])
            self.assertEqual([], read["context"]["records"])

            write = adapter.commit_turn({
                "contract_version": "lifecycle-v1",
                "request_id": "routing-write",
                "idempotency_key": "routing-write-key",
                "scope": poisoned_scope,
                "candidates": [{
                    "candidate_key": "alpha-write",
                    "kind": "observation",
                    "content": "host alpha routing sentinel",
                    "reason": "prove trusted host controls store selection",
                }],
            })
            self.assertEqual("ok", write["status"])
            record = write["receipt"]["results"][0]["written"][0]
            with session(alpha_db) as conn:
                alpha_count = int(conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0])
                actors = {
                    str(row["actor"])
                    for row in conn.execute(
                        "SELECT actor FROM write_audits WHERE record_id = ?",
                        (record["record_id"],),
                    ).fetchall()
                }
            with session(beta_db) as conn:
                beta_count = int(conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0])
            self.assertEqual(1, alpha_count)
            self.assertEqual(1, beta_count)
            self.assertEqual({"host-alpha"}, actors)

            snippet = alpha_memory.adapter.get_context_snippet(
                record["record_type"], record["record_id"],
            )
            boundary = snippet.provenance["source"]["external_refs"]["boundary"]
            self.assertEqual("host-beta", boundary["agent_id"])
            self.assertNotIn("owner_agent_id", boundary)
            self.assertNotIn("database_path", boundary)
            self.assertNotIn("partition", boundary)

    def test_local_store_factory_binds_owner_and_exact_default_surface(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "memory.sqlite3"
            MemoryOperations(db_path, "host-alpha").init()
            adapter = WebChatMemoryAdapter.from_local_store(db_path, "host-alpha")

            self.assertEqual(adapter.owner_agent_id, "host-alpha")
            self.assertEqual(
                [capability.name for capability in adapter.capabilities],
                ["memory.begin_turn", "memory.commit_turn", "memory.flush_session"],
            )
            result = adapter.begin_turn({
                "contract_version": "lifecycle-v1", "request_id": "local-b0",
                "scope": self.scope(), "intent": "clean local host recall",
            })
            self.assertEqual(result["status"], "no_context")
            self.assertEqual(result["context"]["records"], [])

    def test_local_store_factory_rejects_default_surface_drift(self):
        drifted = {
            "default_agent_operations": [
                "memory.begin_turn", "memory.commit_turn", "memory.flush_session", "memory.extra",
            ],
            "operations": [],
        }
        with patch("memory_api.capability_surface.load_capability_surface", return_value=drifted):
            with self.assertRaisesRegex(CapabilityError, "exact lifecycle trio"):
                WebChatMemoryAdapter.from_local_store("unused.sqlite3", "host-alpha")

    def test_local_store_factory_fails_closed_on_foreign_owner(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "memory.sqlite3"
            MemoryOperations(db_path, "host-alpha").init()
            adapter = WebChatMemoryAdapter.from_local_store(db_path, "host-beta")

            with self.assertRaisesRegex(TransportError, "store owner mismatch"):
                adapter.begin_turn({
                    "contract_version": "lifecycle-v1", "request_id": "foreign-b0",
                    "scope": self.scope(), "intent": "must not cross owners",
                })


if __name__ == "__main__":
    unittest.main()
