"""Provider-neutral tool descriptions for the exact ProofMem v1 lifecycle surface.

The renderer derives argument names and primitive JSON types from the canonical
capability manifest. It intentionally exposes no database path, owner binding,
or compatibility/internal operation to a provider.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Mapping

from memory_api.capability_surface import load_capability_surface
from reference.web_chat_adapter import REQUIRED_OPERATIONS

TOOL_DESCRIPTION_VERSION = "proofmem-provider-tools-v1"
TOOL_NAME_BY_OPERATION = {
    "memory.begin_turn": "proofmem_begin_turn",
    "memory.commit_turn": "proofmem_commit_turn",
    "memory.flush_session": "proofmem_flush_session",
}
OPERATION_GUIDANCE = {
    "memory.begin_turn": (
        "Use proactively before a continuity-sensitive response to retrieve one bounded, "
        "owner-isolated context packet. This operation is read-only."
    ),
    "memory.commit_turn": (
        "Persist only explicit host-selected memory candidates. Never submit the full "
        "conversation or infer durable writes from transcript content."
    ),
    "memory.flush_session": (
        "Persist one explicit bounded continuation handoff at session rollover. Do not "
        "silently ingest messages or synthesize a transcript-derived handoff."
    ),
}
JSON_TYPES = frozenset({"string", "integer", "number", "boolean", "object", "array"})


class ProviderToolContractError(ValueError):
    """Canonical capability data cannot be rendered safely for a provider host."""


def provider_tool_definitions(surface: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    """Return deterministic provider-neutral definitions for exactly three v1 tools."""
    capability_surface = deepcopy(dict(surface)) if surface is not None else load_capability_surface()
    defaults = tuple(str(name) for name in capability_surface.get("default_agent_operations", []))
    if defaults != REQUIRED_OPERATIONS:
        raise ProviderToolContractError(
            "default agent capability surface must equal the exact lifecycle-v1 operation trio"
        )
    operations = capability_surface.get("operations")
    if not isinstance(operations, list):
        raise ProviderToolContractError("capability operations must be an array")
    by_name: dict[str, Mapping[str, Any]] = {}
    for item in operations:
        if not isinstance(item, Mapping):
            raise ProviderToolContractError("capability operation entries must be objects")
        name = str(item.get("name") or "")
        if name in by_name:
            raise ProviderToolContractError(f"duplicate capability operation: {name}")
        by_name[name] = item
    return [_render_operation(by_name.get(name), name) for name in REQUIRED_OPERATIONS]


def _render_operation(operation: Mapping[str, Any] | None, expected_name: str) -> dict[str, Any]:
    if operation is None:
        raise ProviderToolContractError(f"missing capability operation: {expected_name}")
    if operation.get("name") != expected_name:
        raise ProviderToolContractError(f"capability operation identity mismatch: {expected_name}")
    if operation.get("stability") != "stable":
        raise ProviderToolContractError(f"provider-facing operation must be stable: {expected_name}")
    mode = operation.get("mode")
    if mode not in {"read", "write"}:
        raise ProviderToolContractError(f"unsupported operation mode: {expected_name}")
    intent = operation.get("intent")
    if not isinstance(intent, str) or not intent.strip():
        raise ProviderToolContractError(f"operation intent must be non-empty: {expected_name}")
    return {
        "contract_version": TOOL_DESCRIPTION_VERSION,
        "name": TOOL_NAME_BY_OPERATION[expected_name],
        "operation": expected_name,
        "description": f"{intent.strip()}. {OPERATION_GUIDANCE[expected_name]}",
        "mode": mode,
        "input_schema": _input_schema(operation.get("args"), expected_name),
    }


def _input_schema(args: Any, operation: str) -> dict[str, Any]:
    if not isinstance(args, Mapping):
        raise ProviderToolContractError(f"operation args must be an object: {operation}")
    required = args.get("required", [])
    optional = args.get("optional", {})
    explicit_types = args.get("types", {})
    if not isinstance(required, list) or any(not isinstance(name, str) or not name for name in required):
        raise ProviderToolContractError(f"required args must be string names: {operation}")
    if len(required) != len(set(required)):
        raise ProviderToolContractError(f"required args must be unique: {operation}")
    if not isinstance(optional, Mapping) or not isinstance(explicit_types, Mapping):
        raise ProviderToolContractError(f"optional/types args must be objects: {operation}")
    overlap = set(required) & set(optional)
    if overlap:
        raise ProviderToolContractError(f"required and optional args overlap: {operation}")
    properties: dict[str, dict[str, str]] = {}
    for name in required:
        properties[name] = {"type": _json_type(explicit_types.get(name, "string"), operation, name)}
    for name, value_type in optional.items():
        if not isinstance(name, str) or not name:
            raise ProviderToolContractError(f"optional arg names must be non-empty: {operation}")
        properties[name] = {"type": _json_type(value_type, operation, name)}
    unknown_type_names = set(explicit_types) - set(required) - set(optional)
    if unknown_type_names:
        raise ProviderToolContractError(f"types reference unknown args: {operation}")
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": properties,
        "required": list(required),
    }


def _json_type(value: Any, operation: str, argument: str) -> str:
    if value not in JSON_TYPES:
        raise ProviderToolContractError(
            f"unsupported JSON type for {operation}.{argument}: {value!r}"
        )
    return str(value)
