"""Focused transport, owner-isolation and real stdio regressions."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from memory_api.mcp_server import (
    InvalidArguments, ProofMemServer, SCHEMAS, serve,
)
from memory_api.ownership import StoreOwnershipError

ROOT = Path(__file__).resolve().parents[1]
FACT = "orchard cobalt sentinel \u00e9 \u6e2c\u8a66"
NAMES = {
    "memory_begin_turn", "memory_commit_turn", "memory_flush_session",
    "memory_search", "memory_correct_or_forget", "memory_doctor",
}


def commit_args(key="commit", scope=None):
    result = {
        "request_id": key, "idempotency_key": key,
        "candidates": [{
            "candidate_key": "fact", "kind": "observation",
            "content": FACT, "reason": "explicit selection",
        }],
    }
    if scope is not None:
        result["scope"] = scope
    return result


def rpc(ident, method, params=None):
    return {"jsonrpc": "2.0", "id": ident, "method": method,
            "params": params or {}}


def call(ident, name, arguments=None):
    return rpc(ident, "tools/call", {"name": name, "arguments": arguments or {}})


def initialize():
    return rpc(1, "initialize", {"protocolVersion": "2025-06-18",
                                "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}})


def unpack(response):
    result = response["result"]
    if result["isError"]:
        raise AssertionError(result)
    return json.loads(result["content"][0]["text"])


class McpServerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / "memory.sqlite3"
        self.server = ProofMemServer(self.db, "test-owner")

    def test_exact_six_tools_and_protocol_negotiation(self):
        init = self.server.handle(initialize())
        self.assertEqual(init["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(init["result"]["serverInfo"]["name"], "proofmem")
        self.assertIsNone(self.server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        listed = self.server.handle(rpc(2, "tools/list"))["result"]["tools"]
        self.assertEqual(len(listed), 6)
        self.assertEqual({x["name"] for x in listed}, NAMES)
        for t in listed:
            schema = t["inputSchema"]
            self.assertFalse(schema["additionalProperties"])
            self.assertFalse({"db_path", "database_path", "owner_agent_id", "agent_id"} & schema["properties"].keys())
            if "scope" in schema["properties"]:
                self.assertEqual(set(schema["properties"]["scope"]["properties"]), {"project_id"})

    def test_environment_owner_and_db_cannot_be_overridden(self):
        for args in (
            {"query": "sentinel", "owner_agent_id": "foreign"},
            {"query": "sentinel", "database_path": "another.sqlite3"},
            {"query": "sentinel", "scope": {"agent_id": "foreign"}},
            {"query": "sentinel", "scope": {"agent_id": "test-owner"}},
            {"query": "sentinel", "scope": {"privacy": "public_reference"}},
        ):
            with self.subTest(args=args), self.assertRaises(InvalidArguments):
                self.server.invoke("memory_search", args)
        with self.assertRaises(InvalidArguments):
            self.server.invoke("memory_doctor", {"db_path": "another.sqlite3"})

    def test_nested_provenance_cannot_forge_boundary(self):
        args = commit_args()
        args["candidates"][0]["source_refs"] = {"nested": {"agent_id": "foreign"}}
        with self.assertRaises(InvalidArguments):
            self.server.invoke("memory_commit_turn", args)
        args["candidates"][0]["source_refs"] = {"project_id": "other"}
        with self.assertRaises(InvalidArguments):
            self.server.invoke("memory_commit_turn", args)
        self.assertEqual(self.server.invoke("memory_search", {"query": "orchard cobalt sentinel"})["context"]["records"], [])

    def test_foreign_store_and_unbound_existing_file_fail_closed(self):
        self.server.invoke("memory_commit_turn", commit_args())
        with self.assertRaises(StoreOwnershipError):
            ProofMemServer(self.db, "foreign-owner")
        unbound = Path(self.temp.name) / "unbound.sqlite3"
        unbound.touch()
        with self.assertRaises(StoreOwnershipError):
            ProofMemServer(unbound, "test-owner")
        self.assertEqual(len(self.server.invoke("memory_search", {"query": "orchard cobalt sentinel"})["context"]["records"]), 1)

    def test_scope_and_project_isolation_with_idempotent_commit(self):
        args = commit_args(scope={"project_id": "alpha"})
        first = self.server.invoke("memory_commit_turn", args)
        self.assertEqual(first["status"], "ok")
        replay = self.server.invoke("memory_commit_turn", args)
        self.assertTrue(replay["idempotency"]["replayed"])
        self.assertEqual(first["receipt"]["results"][0]["written"], replay["receipt"]["results"][0]["written"])
        alpha = self.server.invoke("memory_search", {"query": "orchard cobalt sentinel", "scope": {"project_id": "alpha"}})
        beta = self.server.invoke("memory_search", {"query": "orchard cobalt sentinel", "scope": {"project_id": "beta"}})
        self.assertEqual(len(alpha["context"]["records"]), 1)
        self.assertEqual(beta["context"]["records"], [])
        self.assertEqual(alpha["boundary"]["agent_id"], "test-owner")

    def test_cross_project_forget_denied_and_correct_preserves_links(self):
        initial = self.server.invoke("memory_commit_turn", commit_args(scope={"project_id": "alpha"}))
        record = initial["receipt"]["results"][0]["written"][0]
        args = {"request_id": "deny", "idempotency_key": "deny", "scope": {"project_id": "beta"},
                "action": "forget", "record_type": record["record_type"], "record_id": record["record_id"], "reason": "explicit test"}
        denied = self.server.invoke("memory_correct_or_forget", args)
        self.assertEqual(denied["status"], "rejected")
        self.assertEqual(len(self.server.invoke("memory_search", {"query": "orchard cobalt sentinel", "scope": {"project_id": "alpha"}})["context"]["records"]), 1)
        args.update(request_id="correct", idempotency_key="correct", scope={"project_id": "alpha"}, action="correct",
                    replacement={"kind": "observation", "content": "orchard cobalt replacement"})
        corrected = self.server.invoke("memory_correct_or_forget", args)
        self.assertEqual(corrected["status"], "ok")
        self.assertIn("corrects", {x["link_type"] for x in corrected["receipt"]["results"][0]["links"]})
        found = self.server.invoke("memory_search", {"query": "orchard cobalt", "scope": {"project_id": "alpha"}})
        self.assertNotIn(record["record_id"], {x["record_id"] for x in found["context"]["records"]})
        self.assertNotIn(FACT, found["context"]["body"])

    def test_notifications_never_write_and_errors_are_protocol_messages(self):
        frames = [
            initialize(),
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "method": "tools/call", "params": {"name": "memory_commit_turn", "arguments": commit_args()}},
            rpc(2, "missing"),
            rpc(3, "tools/call", {"name": "memory_search", "arguments": {"query": 123}}),
            rpc(4, "ping"),
        ]
        stream = io.BytesIO(b"\n".join(json.dumps(f).encode() for f in frames) + b"\nnot-json\n")
        out = io.BytesIO()
        serve(self.server, stream, out)
        results = [json.loads(l) for l in out.getvalue().splitlines()]
        self.assertEqual([x["id"] for x in results], [1, 2, 3, 4, None])
        self.assertEqual(results[1]["error"]["code"], -32601)
        self.assertTrue(results[2]["result"]["isError"])
        self.assertEqual(results[4]["error"]["code"], -32700)
        self.assertEqual(self.server.invoke("memory_search", {"query": "orchard cobalt sentinel"})["context"]["records"], [])

    def test_invalid_unicode_duplicate_keys_and_large_frame_do_not_poison_next_message(self):
        stream = io.BytesIO(b'{"jsonrpc":"2.0","id":1,"id":2,"method":"ping"}\n'
                            + b'{"jsonrpc":"2.0","id":"\\ud800","method":"ping"}\n'
                            + b'x' * (2 * 1024 * 1024 + 2) + b'\n'
                            + json.dumps(rpc(9, "ping")).encode() + b'\n')
        output = io.BytesIO()
        serve(self.server, stream, output)
        results = [json.loads(l) for l in output.getvalue().splitlines()]
        self.assertEqual([r["error"]["code"] for r in results[:3]], [-32700] * 3)
        self.assertEqual(results[3], {"jsonrpc": "2.0", "id": 9, "result": {}})

    def test_flush_session_is_bounded_and_doctor_healthy(self):
        result = self.server.invoke("memory_flush_session", {
            "request_id": "flush", "idempotency_key": "flush",
            "active_task": "prepare next session", "next_actions": ["Review evidence"],
            "reason": "explicit rollover",
        })
        self.assertEqual(result["status"], "ok")
        self.assertTrue(self.server.invoke("memory_doctor", {})["ok"])


class McpStdioSmokeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / "stdio.sqlite3"

    def run_stdio(self, frames, owner="stdio-owner", module=False):
        env = dict(os.environ, PROOFMEM_OWNER=owner, PROOFMEM_DB=str(self.db),
                   PYTHONIOENCODING="ascii", PYTHONUTF8="0", PYTHONDONTWRITEBYTECODE="1")
        cmd = [sys.executable, "-B"] + (["-m", "memory_api.mcp_server"] if module else ["memory_api/mcp_server.py"])
        payload = "".join(json.dumps(f, ensure_ascii=False) + "\n" for f in frames).encode("utf-8")
        process = subprocess.run(cmd, cwd=ROOT, input=payload, capture_output=True, env=env, timeout=40)
        return process

    def test_end_to_end_stdio_lifecycle_and_suppressed_recall(self):
        frames = [initialize(), {"jsonrpc": "2.0", "method": "notifications/initialized"},
                  rpc(2, "tools/list"), call(3, "memory_doctor"),
                  call(4, "memory_commit_turn", commit_args()),
                  call(5, "memory_begin_turn", {"request_id": "recall", "intent": "orchard cobalt sentinel"}),
                  call(6, "memory_search", {"query": "orchard cobalt sentinel"})]
        proc = self.run_stdio(frames)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, b"")
        replies = [json.loads(line) for line in proc.stdout.decode("utf-8").splitlines()]
        self.assertEqual([r["id"] for r in replies], [1, 2, 3, 4, 5, 6])
        self.assertEqual({x["name"] for x in replies[1]["result"]["tools"]}, NAMES)
        self.assertTrue(unpack(replies[2])["ok"])
        committed = unpack(replies[3])
        self.assertEqual(committed["status"], "ok")
        record = committed["receipt"]["results"][0]["written"][0]
        self.assertIn(FACT, unpack(replies[4])["context"]["body"])
        self.assertIn(FACT, unpack(replies[5])["context"]["body"])
        second = self.run_stdio([
            initialize(), call(7, "memory_correct_or_forget", {
                "request_id": "forget", "idempotency_key": "forget", "action": "forget",
                "record_type": record["record_type"], "record_id": record["record_id"],
                "reason": "explicit request",
            }), call(8, "memory_begin_turn", {"request_id": "after", "intent": "orchard cobalt sentinel"}),
            call(9, "memory_search", {"query": "orchard cobalt sentinel"}),
            call(10, "memory_doctor"),
        ], module=True)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(second.stderr, b"")
        replies = [json.loads(line) for line in second.stdout.decode("utf-8").splitlines()]
        self.assertEqual([r["id"] for r in replies], [1, 7, 8, 9, 10])
        forgotten = unpack(replies[1])
        self.assertEqual(forgotten["status"], "ok")
        self.assertIn("forgets", {x["link_type"] for x in forgotten["receipt"]["results"][0]["links"]})
        for reply in replies[2:4]:
            result = unpack(reply)
            self.assertNotIn(FACT, result["context"]["body"])
            self.assertEqual(result["context"]["records"], [])
        self.assertTrue(unpack(replies[4])["ok"])

    def test_stdio_foreign_owner_cannot_open_existing_database(self):
        original = self.run_stdio([initialize(), call(2, "memory_commit_turn", commit_args())])
        self.assertEqual(original.returncode, 0, original.stderr)
        mismatch = self.run_stdio([initialize(), call(2, "memory_doctor")], owner="foreign-owner")
        self.assertNotEqual(mismatch.returncode, 0)
        self.assertEqual(mismatch.stdout, b"")
        self.assertIn(b"StoreOwnerMismatchError", mismatch.stderr)
        self.assertNotIn(str(self.db).encode(), mismatch.stderr)


if __name__ == "__main__":
    unittest.main()
