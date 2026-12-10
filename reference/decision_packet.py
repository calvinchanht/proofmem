"""Compact provider decision packet derived from one lifecycle begin-turn response."""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

DECISION_PACKET_VERSION = "ota-memory-decision-packet-v1"
USABLE_STATUSES = frozenset({"ok", "partial", "replayed"})
EMPTY_STATUSES = frozenset({"no_context", "unavailable"})


class DecisionPacketError(ValueError):
    """A begin-turn response cannot be represented safely for a provider host."""


def build_decision_packet(memory: Mapping[str, Any]) -> dict[str, Any]:
    """Project lifecycle evidence into one compact, provider-safe decision packet."""
    status, request_id, memory_used = _validate_envelope(memory)
    context = _context(memory, status)
    records = _mapping_list(context.get("records", []), "context.records")
    links = _mapping_list(context.get("links", []), "context.links")
    conflicts = _mapping_list(context.get("contradictions", []), "context.contradictions")
    _validate_empty_state(status, memory_used, records)
    receipt = _receipt(memory, status)
    return {
        "packet_version": DECISION_PACKET_VERSION,
        "request_id": request_id,
        "status": status,
        "memory_used": memory_used,
        "explicit_empty": status == "no_context" and not records,
        "body": str(context.get("body") or ""),
        "records": records,
        "links": links,
        "conflicts": conflicts,
        "policy": _policy(memory),
        "omissions": _omissions(receipt),
    }


def _validate_envelope(memory: Mapping[str, Any]) -> tuple[str, str, bool]:
    if not isinstance(memory, Mapping):
        raise DecisionPacketError("begin-turn response must be an object")
    status = _required_string(memory, "status")
    request_id = _required_string(memory, "request_id")
    if _required_string(memory, "operation") != "memory.begin_turn":
        raise DecisionPacketError("decision packet requires memory.begin_turn")
    memory_used = memory.get("memory_used")
    if not isinstance(memory_used, bool):
        raise DecisionPacketError("memory_used must be boolean")
    if status not in USABLE_STATUSES | EMPTY_STATUSES:
        raise DecisionPacketError(f"begin-turn status is not provider-usable: {status}")
    return status, request_id, memory_used


def _context(memory: Mapping[str, Any], status: str) -> Mapping[str, Any]:
    context = memory.get("context")
    if context is None and status == "unavailable":
        return {}
    if not isinstance(context, Mapping):
        raise DecisionPacketError("begin-turn context must be an object")
    return context


def _receipt(memory: Mapping[str, Any], status: str) -> Mapping[str, Any]:
    receipt = memory.get("receipt")
    if receipt is None and status not in USABLE_STATUSES:
        return {}
    if receipt is None:
        raise DecisionPacketError("usable begin-turn response requires receipt evidence")
    if not isinstance(receipt, Mapping):
        raise DecisionPacketError("begin-turn receipt must be an object")
    return receipt


def _validate_empty_state(status: str, memory_used: bool, records: list[dict[str, Any]]) -> None:
    if status == "no_context" and records:
        raise DecisionPacketError("no_context must contain zero records")
    if status in EMPTY_STATUSES and memory_used:
        raise DecisionPacketError(f"{status} cannot claim memory_used")


def _policy(memory: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "result": str(memory.get("policy_result") or ""),
        "boundary": _mapping_copy(memory.get("boundary"), "boundary"),
    }


def _omissions(receipt: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "records": _optional_nonnegative_int(receipt.get("omitted_records"), "omitted_records"),
        "links": _optional_nonnegative_int(receipt.get("omitted_links"), "omitted_links"),
        "boundary": _optional_nonnegative_int(receipt.get("boundary_omitted"), "boundary_omitted"),
        "truncated": bool(receipt.get("truncated", False)),
        "policy_exclusions": _string_list(receipt.get("policy_exclusions", []), "policy_exclusions"),
        "body_fields": _string_list(receipt.get("omitted_body_fields", []), "omitted_body_fields"),
    }


def _required_string(value: Mapping[str, Any], key: str) -> str:
    item = value.get(key)
    if not isinstance(item, str) or not item:
        raise DecisionPacketError(f"{key} must be a non-empty string")
    return item


def _mapping_list(value: Any, label: str) -> list[dict[str, Any]]:
    if not isinstance(value, list) or any(not isinstance(item, Mapping) for item in value):
        raise DecisionPacketError(f"{label} must be an array of objects")
    return [deepcopy(dict(item)) for item in value]


def _mapping_copy(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise DecisionPacketError(f"{label} must be an object")
    return deepcopy(dict(value))


def _optional_nonnegative_int(value: Any, label: str) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise DecisionPacketError(f"{label} must be a non-negative integer or null")
    return value


def _string_list(value: Any, label: str) -> list[str]:
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise DecisionPacketError(f"{label} must be an array of strings")
    return list(value)
