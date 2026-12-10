"""ProofMem MCP transport: bounded JSON-RPC 2.0 over UTF-8 stdio."""

from __future__ import annotations

import json
import os
import sys
import uuid
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    # Also support a source-checkout invocation of this file.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from memory_api.ota_shim import LocalOtaMemoryShim
from memory_api.ownership import normalize_owner_agent_id, require_store_owner

VERSION = "0.1.86.dev0"
PROTOCOLS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
MAX_FRAME_BYTES = 2 * 1024 * 1024
RESERVED = frozenset({
    "agent_id", "owner_agent_id", "db_path", "database_path", "scope",
    "boundary", "scope_type", "privacy", "project_id", "workspace_id",
    "allow_cross_scope",
})
STRING = {"type": "string", "minLength": 1}
TEXT = {"type": "string"}
OBJECT = {"type": "object"}
STRINGS = {"type": "array", "items": TEXT}


def object_schema(properties: dict, required: tuple = ()) -> dict:
    return {"type": "object", "properties": properties,
            "required": list(required), "additionalProperties": False}


SCOPE = object_schema({"project_id": STRING})
SESSION = object_schema({k: TEXT for k in ("session_id", "provider", "thread_id", "job_id")})
BUDGET = object_schema({
    "max_items": {"type": "integer", "minimum": 1},
    "max_chars": {"type": "integer", "minimum": 1},
    "max_tokens": {"type": "integer", "minimum": 1},
})
COMMON = {"scope": SCOPE, "request_id": STRING, "session": SESSION}
WRITE = {**COMMON, "idempotency_key": STRING}
REPLACEMENT = object_schema({
    "kind": {"type": "string", "enum": ["observation", "outcome", "tool_evidence"]},
    "content": STRING, "summary": STRING, "event_type": STRING,
    "reason": STRING, "source_refs": OBJECT,
}, ("kind",))
CANDIDATE = object_schema({
    "candidate_key": STRING,
    "kind": {"type": "string", "enum": [
        "observation", "outcome", "tool_evidence", "correction", "forget", "supersession"
    ]},
    "content": STRING, "summary": STRING, "event_type": STRING,
    "reason": STRING, "source_refs": OBJECT,
    "target": object_schema({"record_type": STRING, "record_id": STRING},
                            ("record_type", "record_id")),
    "replacement": REPLACEMENT,
}, ("candidate_key", "kind", "reason"))


def tool(name: str, description: str, properties: dict, required: tuple = ()) -> dict:
    return {"name": name, "description": description,
            "inputSchema": object_schema(properties, required)}


TOOLS = [
    tool("memory_begin_turn", "Retrieve bounded, active, project-scoped memory before a turn. Does not implicitly write memory.",
         {**COMMON, "intent": STRING, "resume_seed": TEXT, "budget": BUDGET,
          "relationship_mode": {"type": "string", "enum": ["none", "one_hop"]}},
         ("request_id", "intent")),
    tool("memory_commit_turn", "Persist explicit selected candidates only, with an idempotency key and provenance. Never submit an entire conversation.",
         {**WRITE, "candidates": {"type": "array", "items": CANDIDATE, "maxItems": 50}},
         ("request_id", "idempotency_key", "candidates")),
    tool("memory_flush_session", "Persist a bounded continuation handoff at an actual session boundary.",
         {**WRITE, "reason": STRING, "active_task": TEXT, "transcript_summary": TEXT,
          "decisions": STRINGS, "open_questions": STRINGS, "artifacts": STRINGS,
          "risks": STRINGS, "next_actions": STRINGS, "source_record_refs": STRINGS,
          "budget": OBJECT},
         ("request_id", "idempotency_key")),
    tool("memory_search", "Search active memory using the same scoped, bounded recall as begin_turn.",
         {"query": STRING, "scope": SCOPE, "limit": {"type": "integer", "minimum": 1, "maximum": 20}},
         ("query",)),
    tool("memory_correct_or_forget", "Apply an explicit provenance-preserving correction or logical forget. Does not erase historical bytes.",
         {**WRITE, "action": {"type": "string", "enum": ["correct", "forget"]},
          "record_type": STRING, "record_id": STRING, "reason": STRING,
          "replacement": REPLACEMENT},
         ("request_id", "idempotency_key", "action", "record_type", "record_id", "reason")),
    tool("memory_doctor", "Check the configured owner's local store integrity, migrations and search index.", {}),
]
SCHEMAS = {entry["name"]: entry["inputSchema"] for entry in TOOLS}


class InvalidArguments(ValueError):
    """Malformed or unauthorized tool arguments."""


def validate(value: Any, schema: dict) -> None:
    """Validate the small JSON Schema subset used by the advertised tools."""
    kind = schema["type"]
    types = {"object": dict, "array": list, "string": str, "integer": int}
    if type(value) is not types[kind]:
        raise InvalidArguments("Invalid argument type")
    if "enum" in schema and value not in schema["enum"]:
        raise InvalidArguments("Invalid argument choice")
    if kind == "object":
        validate_object(value, schema)
    elif kind == "array":
        if len(value) > schema.get("maxItems", 10000):
            raise InvalidArguments("Too many items")
        for item in value:
            validate(item, schema["items"])
    elif kind == "integer":
        if not schema.get("minimum", value) <= value <= schema.get("maximum", value):
            raise InvalidArguments("Integer outside allowed range")
    elif len(value) < schema.get("minLength", 0):
        raise InvalidArguments("Missing text")


def validate_object(value: dict, schema: dict) -> None:
    props = schema.get("properties", {})
    if not set(schema.get("required", ())).issubset(value):
        raise InvalidArguments("Missing required arguments")
    if schema.get("additionalProperties") is False and set(value) - props.keys():
        raise InvalidArguments("Unknown or host-controlled arguments")
    for key in value.keys() & props.keys():
        validate(value[key], props[key])


def reject_authority(value: Any) -> None:
    """Reject model-controlled boundary fields even inside provenance metadata."""
    if isinstance(value, dict):
        if any(key.lower() in RESERVED for key in value):
            raise InvalidArguments("Host-controlled authority field")
        for child in value.values():
            reject_authority(child)
    elif isinstance(value, list):
        for child in value:
            reject_authority(child)


def result_content(payload: dict, is_error: bool = False) -> dict:
    return {"content": [{"type": "text", "text": json.dumps(
        payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))}],
        "isError": is_error}


def error_response(request_id: Any, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


class ProofMemServer:
    """One trusted host-configured owner and database for this process."""

    def __init__(self, db_path: str | Path, owner: str):
        self.db_path = Path(db_path).expanduser().resolve()
        self.owner = normalize_owner_agent_id(owner)
        self.shim = LocalOtaMemoryShim(self.db_path, self.owner)
        # Existing stores must already belong to this owner. An old unbound
        # store needs an explicit reviewed migration/binding outside MCP.
        if self.db_path.exists():
            require_store_owner(self.db_path, self.owner)
        self.shim.memory.init()
        require_store_owner(self.db_path, self.owner)
        self.initialized = False

    def scoped_arguments(self, args: dict) -> dict:
        args = dict(args)
        scope = args.pop("scope", {})
        reject_authority(args)
        project = scope.get("project_id", "default").strip()
        if not project or len(project) > 200:
            raise InvalidArguments("Invalid project scope")
        args["scope"] = {"scope_type": "project", "privacy": "project_only",
                         "project_id": project, "workspace_id": "", "agent_id": self.owner}
        return args

    def invoke(self, name: str, args: dict) -> dict:
        if name not in SCHEMAS:
            raise InvalidArguments("Unknown tool")
        validate(args, SCHEMAS[name])
        # Do not let a stale server instance access a replaced foreign store.
        require_store_owner(self.db_path, self.owner)
        if name == "memory_doctor":
            return self.shim.memory.doctor()
        args = self.scoped_arguments(args)
        if name == "memory_search":
            query = args.pop("query")
            limit = args.pop("limit", 5)
            args.update(intent=query, request_id="search-" + uuid.uuid4().hex,
                        budget={"max_items": limit}, relationship_mode="none")
            name = "memory_begin_turn"
        if name == "memory_correct_or_forget":
            args = self.deactivation_arguments(args)
            name = "memory_commit_turn"
        operation = name.replace("memory_", "memory.", 1)
        # The core applies its own strict validation, owner checks, bounded
        # budgets, scope checks, and replay/provenance guarantees.
        return self.shim.call(operation, args)["result"]

    @staticmethod
    def deactivation_arguments(args: dict) -> dict:
        action = args.pop("action")
        candidate = {"candidate_key": "deactivate", "kind": "correction" if action == "correct" else "forget",
                     "target": {"record_type": args.pop("record_type"), "record_id": args.pop("record_id")},
                     "reason": args.pop("reason")}
        if "replacement" in args:
            if action != "correct":
                raise InvalidArguments("Forget cannot include a replacement")
            candidate["replacement"] = args.pop("replacement")
        args["candidates"] = [candidate]
        return args

    def call_tool(self, params: dict) -> dict:
        if not isinstance(params.get("name"), str):
            raise InvalidArguments("Tool name is required")
        if set(params) - {"name", "arguments", "_meta"}:
            raise InvalidArguments("Unknown call parameter")
        try:
            result = self.invoke(params["name"], params.get("arguments", {}))
            failed = result.get("status") in {"rejected", "unavailable", "conflict", "partial"} or result.get("ok") is False
            return result_content(result, failed)
        except InvalidArguments as exc:
            return result_content({"error": str(exc)}, True)
        except Exception as exc:
            # No payloads, sensitive paths, or exception messages on stderr.
            print("ProofMem tool failed: " + type(exc).__name__, file=sys.stderr)
            return result_content({"error": "Operation failed closed"}, True)

    def dispatch(self, method: str, params: dict) -> dict:
        if method == "initialize":
            if self.initialized or not isinstance(params.get("protocolVersion"), str):
                raise InvalidArguments("Invalid initialization")
            version = params["protocolVersion"]
            self.initialized = True
            return {"protocolVersion": version if version in PROTOCOLS else PROTOCOLS[-1],
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "proofmem", "version": VERSION}}
        if method == "ping":
            return {}
        if not self.initialized:
            raise InvalidArguments("Initialize first")
        if method == "tools/list":
            return {"tools": TOOLS}
        if method == "tools/call":
            return self.call_tool(params)
        raise KeyError(method)

    def handle(self, request: Any) -> dict | None:
        if not isinstance(request, dict):
            return error_response(None, -32600, "Invalid Request")
        ident = request.get("id")
        valid_id = ident is None or type(ident) in (str, int)
        method = request.get("method")
        if request.get("jsonrpc") != "2.0" or not isinstance(method, str) or not valid_id:
            return error_response(ident if valid_id else None, -32600, "Invalid Request")
        # No notifications can trigger durable tools or produce responses.
        if "id" not in request:
            return None
        params = request.get("params", {})
        if not isinstance(params, dict):
            return error_response(ident, -32602, "Invalid params")
        try:
            return {"jsonrpc": "2.0", "id": ident, "result": self.dispatch(method, params)}
        except InvalidArguments as exc:
            return error_response(ident, -32602, str(exc))
        except KeyError:
            return error_response(ident, -32601, "Method not found")
        except Exception as exc:
            print("ProofMem request failed: " + type(exc).__name__, file=sys.stderr)
            return error_response(ident, -32603, "Internal error")


def invalid_constant(_: str) -> None:
    raise ValueError("Non-JSON numeric constant")


def unique_object(pairs: list[tuple]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def serve(server: ProofMemServer, input_stream: Any, output_stream: Any) -> None:
    """Use binary stdio so UTF-8 and LF framing do not depend on host locale."""
    while raw := input_stream.readline(MAX_FRAME_BYTES + 1):
        if len(raw) > MAX_FRAME_BYTES:
            while not raw.endswith(b"\n"):
                raw = input_stream.readline(MAX_FRAME_BYTES + 1)
                if not raw:
                    break
            response = error_response(None, -32700, "Frame too large")
        else:
            try:
                request = json.loads(raw.decode("utf-8"), parse_constant=invalid_constant,
                                     object_pairs_hook=unique_object)
                # Reject unpaired surrogates and non-finite numeric values before
                # dispatch, not after a potential durable operation.
                json.dumps(request, ensure_ascii=False, allow_nan=False).encode("utf-8")
                response = server.handle(request)
            except (UnicodeError, ValueError, RecursionError):
                response = error_response(None, -32700, "Parse error")
        if response is not None:
            output_stream.write(json.dumps(response, ensure_ascii=False, allow_nan=False,
                                          separators=(",", ":")).encode("utf-8") + b"\n")
            output_stream.flush()


def main() -> int:
    try:
        # Keep newly created stores and SQLite sidecars private by default.
        os.umask(0o077)
        owner = os.environ.get("PROOFMEM_OWNER", "local-agent")
        database = os.environ.get("PROOFMEM_DB", "./proofmem.sqlite3")
        if not database.strip():
            raise ValueError("Empty database path")
        server = ProofMemServer(database, owner)
        serve(server, sys.stdin.buffer, sys.stdout.buffer)
        return 0
    except Exception as exc:
        print("ProofMem server failed: " + type(exc).__name__, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
