"""Dependency-injected reference adapter for the lifecycle-v1 web-chat surface.

This module is conformance groundwork only.  It never opens a gateway, database,
browser, or provider connection; callers supply both capability discovery and the
operation transport.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

BEGIN_TURN = "memory.begin_turn"
COMMIT_TURN = "memory.commit_turn"
FLUSH_SESSION = "memory.flush_session"
REQUIRED_OPERATIONS = (BEGIN_TURN, COMMIT_TURN, FLUSH_SESSION)
CONTRACT_VERSION = "lifecycle-v1"
COMPATIBLE_STABILITIES = frozenset({"provisional", "stable"})


class AdapterError(RuntimeError):
    """Base class for fail-closed adapter errors."""


class CapabilityError(AdapterError):
    """Capability discovery was absent, malformed, missing, or incompatible."""


class TransportError(AdapterError):
    """The injected operation transport was unavailable or failed."""


class ShapeError(AdapterError):
    """A request or response violated the lifecycle-v1 shape."""


@dataclass(frozen=True)
class Capability:
    name: str
    stability: str


class WebChatMemoryAdapter:
    """Small host-side adapter over the three unchanged lifecycle operations.

    ``transport`` receives ``(operation_name, request_mapping)`` and returns a
    mapping. ``capability_source`` is either a zero-argument callable or a
    mapping/sequence describing available operations. Capability validation is
    completed eagerly so a host cannot accidentally call a partial surface.
    """

    def __init__(
        self,
        transport: Callable[[str, Mapping[str, Any]], Mapping[str, Any]],
        capability_source: Callable[[], Any] | Mapping[str, Any] | Sequence[Any],
        *,
        owner_agent_id: str | None = None,
    ) -> None:
        if not callable(transport):
            raise TransportError("transport must be callable")
        self._transport = transport
        self._owner_agent_id = owner_agent_id
        self._capabilities = _discover_capabilities(capability_source)
        _require_lifecycle_capabilities(self._capabilities)

    @classmethod
    def from_local_store(
        cls,
        database_path: str | Path,
        owner_agent_id: str,
    ) -> "WebChatMemoryAdapter":
        """Build the reference host adapter over the trusted owner-bound gateway."""
        from memory_api.capability_surface import load_capability_surface
        from memory_api.host_gateway import TrustedGatewayLifecycleClient

        surface = load_capability_surface()
        defaults = tuple(str(name) for name in surface.get("default_agent_operations", []))
        if defaults != REQUIRED_OPERATIONS:
            raise CapabilityError(
                "default agent capability surface must equal the exact lifecycle trio"
            )
        by_name = {
            str(item.get("name")): item
            for item in surface.get("operations", [])
            if isinstance(item, Mapping)
        }
        capabilities = {
            "operations": [
                {"name": name, "stability": str(by_name.get(name, {}).get("stability", ""))}
                for name in defaults
            ]
        }
        client = TrustedGatewayLifecycleClient(Path(database_path), owner_agent_id)
        return cls(client.call, capabilities, owner_agent_id=client.owner_agent_id)

    @property
    def capabilities(self) -> tuple[Capability, ...]:
        return tuple(self._capabilities[name] for name in sorted(self._capabilities))

    @property
    def owner_agent_id(self) -> str | None:
        """Stable logical store owner for the local trusted-gateway construction path."""
        return self._owner_agent_id

    def begin_turn(self, request: Mapping[str, Any]) -> dict[str, Any]:
        payload = _validate_request(BEGIN_TURN, request)
        response = self._call(BEGIN_TURN, payload)
        _validate_response(BEGIN_TURN, response, payload["request_id"])
        if response["status"] == "no_context":
            context = response.get("context")
            if not isinstance(context, Mapping) or context.get("records") != []:
                raise ShapeError("no_context response must contain context.records=[]")
        return response

    def commit_turn(self, request: Mapping[str, Any]) -> dict[str, Any]:
        payload = _validate_request(COMMIT_TURN, request)
        response = self._call(COMMIT_TURN, payload)
        _validate_response(COMMIT_TURN, response, payload["request_id"])
        receipt = _require_mapping(response, "receipt")
        candidates = payload["candidates"]
        if not candidates:
            if response["status"] != "no_op":
                raise ShapeError("empty candidates require a no_op response")
            if receipt.get("candidates_written") != 0:
                raise ShapeError("no_op response must report candidates_written=0")
        elif response["status"] == "no_op" and receipt.get("candidates_written") != 0:
            raise ShapeError("no_op response must report candidates_written=0")
        return response

    def flush_session(self, request: Mapping[str, Any]) -> dict[str, Any]:
        payload = _validate_request(FLUSH_SESSION, request)
        response = self._call(FLUSH_SESSION, payload)
        _validate_response(FLUSH_SESSION, response, payload["request_id"])
        receipt = _require_mapping(response, "receipt")
        if response["status"] == "no_op" and receipt.get("written") != []:
            raise ShapeError("flush no_op response must contain receipt.written=[]")
        # A host must submit an explicit bounded handoff. The adapter never
        # derives one from a transcript and never retries with hidden content.
        return response

    def _call(self, operation: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        try:
            raw = self._transport(operation, deepcopy(dict(payload)))
        except AdapterError:
            raise
        except Exception as exc:  # transport boundary intentionally normalized
            raise TransportError(f"transport failed for {operation}: {exc}") from exc
        if not isinstance(raw, Mapping):
            raise ShapeError(f"response for {operation} must be an object")
        return deepcopy(dict(raw))


def _discover_capabilities(source: Callable[[], Any] | Mapping[str, Any] | Sequence[Any]) -> dict[str, Capability]:
    try:
        raw = source() if callable(source) else source
    except Exception as exc:
        raise CapabilityError(f"capability discovery failed: {exc}") from exc

    if isinstance(raw, Mapping):
        operations = raw.get("operations", raw)
        if isinstance(operations, Mapping):
            entries = [
                {"name": name, **(dict(value) if isinstance(value, Mapping) else {"stability": value})}
                for name, value in operations.items()
            ]
        else:
            entries = operations
    else:
        entries = raw

    if not isinstance(entries, Sequence) or isinstance(entries, (str, bytes, bytearray)):
        raise CapabilityError("capability discovery must return an operation sequence or mapping")

    discovered: dict[str, Capability] = {}
    for entry in entries:
        if isinstance(entry, str):
            name, stability = entry, "provisional"
        elif isinstance(entry, Mapping):
            name, stability = entry.get("name"), entry.get("stability")
        else:
            raise CapabilityError("capability entries must be strings or objects")
        if not isinstance(name, str) or not name:
            raise CapabilityError("capability name must be a non-empty string")
        if not isinstance(stability, str) or not stability:
            raise CapabilityError(f"capability {name} must declare stability")
        if name in discovered:
            raise CapabilityError(f"duplicate capability: {name}")
        discovered[name] = Capability(name=name, stability=stability)
    return discovered


def _require_lifecycle_capabilities(capabilities: Mapping[str, Capability]) -> None:
    missing = [name for name in REQUIRED_OPERATIONS if name not in capabilities]
    if missing:
        raise CapabilityError("missing required capabilities: " + ", ".join(missing))
    incompatible = [
        name for name in REQUIRED_OPERATIONS
        if capabilities[name].stability not in COMPATIBLE_STABILITIES
    ]
    if incompatible:
        details = ", ".join(f"{name}={capabilities[name].stability}" for name in incompatible)
        raise CapabilityError("incompatible lifecycle capabilities: " + details)


def _validate_request(operation: str, request: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(request, Mapping):
        raise ShapeError(f"request for {operation} must be an object")
    payload = deepcopy(dict(request))
    payload.setdefault("contract_version", CONTRACT_VERSION)
    allowed, required = _request_contract(operation)
    extra = sorted(set(payload) - allowed)
    missing = sorted(key for key in required if key not in payload)
    if extra or missing:
        parts = []
        if missing:
            parts.append("missing " + ", ".join(missing))
        if extra:
            parts.append("extra " + ", ".join(extra))
        raise ShapeError(f"invalid request for {operation}: " + "; ".join(parts))
    if payload.get("contract_version") != CONTRACT_VERSION:
        raise ShapeError(f"contract_version must equal {CONTRACT_VERSION}")
    for key in ("request_id",):
        if not isinstance(payload.get(key), str) or not payload[key].strip():
            raise ShapeError(f"{key} must be a non-empty string")
    if operation in (COMMIT_TURN, FLUSH_SESSION):
        if not isinstance(payload.get("idempotency_key"), str) or not payload["idempotency_key"].strip():
            raise ShapeError("idempotency_key must be a non-empty string")
    scope = payload.get("scope")
    if not isinstance(scope, Mapping) or not isinstance(scope.get("project_id"), str) or not scope["project_id"].strip():
        raise ShapeError("scope.project_id must be a non-empty string")
    if operation == BEGIN_TURN and (not isinstance(payload.get("intent"), str) or not payload["intent"].strip()):
        raise ShapeError("intent must be a non-empty string")
    if operation == COMMIT_TURN:
        candidates = payload.get("candidates")
        if not isinstance(candidates, list):
            raise ShapeError("candidates must be an array")
        if any(not isinstance(candidate, Mapping) for candidate in candidates):
            raise ShapeError("each candidate must be an object")
    return payload


def _request_contract(operation: str) -> tuple[set[str], set[str]]:
    common = {"contract_version", "request_id", "scope", "session", "strict"}
    if operation == BEGIN_TURN:
        allowed = common | {"intent", "resume_seed", "relationship_mode", "budget"}
        return allowed, {"contract_version", "request_id", "scope", "intent"}
    if operation == COMMIT_TURN:
        allowed = common | {"idempotency_key", "candidates", "selection_policy"}
        return allowed, {"contract_version", "request_id", "idempotency_key", "scope", "candidates"}
    if operation == FLUSH_SESSION:
        allowed = common | {
            "idempotency_key", "reason", "active_task", "transcript_summary",
            "decisions", "open_questions", "artifacts", "risks", "next_actions",
            "source_record_refs", "budget",
        }
        return allowed, {"contract_version", "request_id", "idempotency_key", "scope"}
    raise ShapeError(f"unsupported operation: {operation}")


def _validate_response(operation: str, response: Mapping[str, Any], request_id: str) -> None:
    required = {
        "contract_version", "operation", "request_id", "status", "memory_used",
        "policy_result", "boundary", "latency_ms", "warnings", "errors",
    }
    missing = sorted(required - set(response))
    if missing:
        raise ShapeError(f"response for {operation} missing: " + ", ".join(missing))
    if response["contract_version"] != CONTRACT_VERSION:
        raise ShapeError("response contract_version mismatch")
    if response["operation"] != operation:
        raise ShapeError("response operation mismatch")
    if response["request_id"] != request_id:
        raise ShapeError("response request_id mismatch")
    allowed_status = {
        "ok", "no_context", "no_op", "partial", "replayed", "in_progress",
        "unavailable", "rejected", "failed",
    }
    if response["status"] not in allowed_status:
        raise ShapeError("response status is invalid")
    if not isinstance(response["memory_used"], bool):
        raise ShapeError("response memory_used must be boolean")
    if response["status"] in {"in_progress", "unavailable"} and response["memory_used"]:
        raise ShapeError(f"{response['status']} response cannot claim memory_used")
    if not isinstance(response["boundary"], Mapping):
        raise ShapeError("response boundary must be an object")
    if not isinstance(response["latency_ms"], (int, float)) or isinstance(response["latency_ms"], bool):
        raise ShapeError("response latency_ms must be numeric")
    if not isinstance(response["warnings"], list) or not isinstance(response["errors"], list):
        raise ShapeError("response warnings and errors must be arrays")


def _require_mapping(response: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    value = response.get(key)
    if not isinstance(value, Mapping):
        raise ShapeError(f"response {key} must be an object")
    return value
