"""Bounded conformance runners for the lifecycle-v1 web-chat reference adapter.

The fixture mode remains deterministic and fake-only. The local-store mode uses
only the owner-bound trusted gateway against a caller-supplied local database;
it never opens provider, browser, remote runtime, or deployment connections.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from copy import deepcopy
from pathlib import Path
from typing import Any

from reference.web_chat_adapter import (
    BEGIN_TURN,
    COMMIT_TURN,
    FLUSH_SESSION,
    CapabilityError,
    ShapeError,
    TransportError,
    WebChatMemoryAdapter,
)

FIXTURE_SCHEMA_VERSION = "web-chat-conformance-v1"
RECEIPT_SCHEMA_VERSION = "web-chat-conformance-receipt-v1"
LOCAL_RECEIPT_SCHEMA_VERSION = "web-chat-local-conformance-receipt-v1"
MAX_FIXTURE_BYTES = 64 * 1024
MAX_CASES = 64
CLASSIFICATIONS = frozenset(
    {
        "success",
        "no_context",
        "no_op",
        "malformed_envelope",
        "missing_capability",
        "transport_failure",
        "hidden_transcript_rejected",
    }
)
HIDDEN_TRANSCRIPT_KEYS = frozenset({"transcript", "messages"})

CapabilityFactory = Callable[[Mapping[str, Any]], Any]
TransportFactory = Callable[[Mapping[str, Any]], Callable[..., Mapping[str, Any]]]


class FixtureError(ValueError):
    """The local conformance fixture is invalid or exceeds runner bounds."""


def load_fixture_cases(
    path: str | Path,
    *,
    max_bytes: int = MAX_FIXTURE_BYTES,
    max_cases: int = MAX_CASES,
) -> tuple[dict[str, Any], ...]:
    """Load and validate a bounded JSON fixture document."""
    raw = _read_bounded(Path(path), max_bytes)
    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FixtureError("fixture must be valid UTF-8 JSON") from exc
    cases = _validate_document(document, max_cases)
    return tuple(deepcopy(dict(case)) for case in cases)


def run_conformance_cases(
    cases: Sequence[Mapping[str, Any]],
    capability_factory: CapabilityFactory,
    transport_factory: TransportFactory,
) -> dict[str, Any]:
    """Execute cases through the landed adapter and return a safe receipt."""
    _require_factories(capability_factory, transport_factory)
    normalized = _validate_cases(cases, MAX_CASES)
    observed: dict[str, list[str]] = defaultdict(list)
    mismatched: list[str] = []
    for case in normalized:
        classification = classify_case(case, capability_factory, transport_factory)
        observed[classification].append(case["id"])
        if classification != case["expected_classification"]:
            mismatched.append(case["id"])
    return _summary_receipt(normalized, observed, mismatched)


def run_local_store_conformance(
    database_path: str | Path,
    owner_agent_id: str,
    *,
    request_suffix: str = "",
) -> dict[str, Any]:
    """Exercise the exact lifecycle trio over the owner-bound local gateway.

    The smoke sequence is deliberately write-conservative: an empty-store read,
    an empty candidate commit, and an empty session flush. The returned receipt
    contains only operation classifications and no database path or owner value.
    """
    try:
        adapter = WebChatMemoryAdapter.from_local_store(database_path, owner_agent_id)
    except (CapabilityError, TransportError, ShapeError) as exc:
        raise FixtureError("local-store conformance setup failed closed") from exc
    token = _request_suffix_token(request_suffix)
    requests = (
        (BEGIN_TURN, {"request_id": f"local-conformance-b0{token}", "scope": {"project_id": "ota-memory-conformance"}, "intent": "verify clean local context"}),
        (COMMIT_TURN, {"request_id": f"local-conformance-c0{token}", "idempotency_key": f"local-conformance-turn-c0{token}", "scope": {"project_id": "ota-memory-conformance"}, "candidates": []}),
        (FLUSH_SESSION, {"request_id": f"local-conformance-f0{token}", "idempotency_key": f"local-conformance-session-f0{token}", "scope": {"project_id": "ota-memory-conformance"}}),
    )
    expected = {BEGIN_TURN: "no_context", COMMIT_TURN: "no_op", FLUSH_SESSION: "no_op"}
    observed: dict[str, str] = {}
    for operation, request in requests:
        try:
            response = _execute(adapter, operation, request)
        except (CapabilityError, TransportError, ShapeError) as exc:
            raise FixtureError(f"local-store conformance failed closed at {operation}") from exc
        classification = _response_category(response)
        if classification != expected[operation]:
            raise FixtureError(f"local-store conformance classification mismatch at {operation}")
        observed[operation] = classification
    return {
        "schema_version": LOCAL_RECEIPT_SCHEMA_VERSION,
        "owner_bound": adapter.owner_agent_id is not None,
        "operation_classifications": observed,
        "counts": {"total": len(observed), "matched": len(observed), "mismatched": 0},
    }


def _request_suffix_token(value: str) -> str:
    suffix = str(value or "").strip()
    safe = suffix.replace("-", "").replace("_", "").isalnum()
    if suffix and (len(suffix) > 64 or not safe):
        raise FixtureError("request_suffix must be <=64 URL-safe identifier characters")
    return f"-{suffix}" if suffix else ""


def classify_case(
    case: Mapping[str, Any],
    capability_factory: CapabilityFactory,
    transport_factory: TransportFactory,
) -> str:
    """Return one deterministic, privacy-safe outcome category for a case."""
    normalized = _validate_case(case)
    try:
        capability_source = capability_factory(deepcopy(normalized))
    except Exception:
        return "missing_capability"
    try:
        transport = transport_factory(deepcopy(normalized))
    except Exception:
        return "transport_failure"
    try:
        adapter = WebChatMemoryAdapter(transport, capability_source)
        response = _execute(adapter, normalized["operation"], normalized["request"])
    except CapabilityError:
        return "missing_capability"
    except TransportError:
        return "transport_failure"
    except ShapeError:
        return _shape_failure_category(normalized)
    return _response_category(response)


def _read_bounded(path: Path, max_bytes: int) -> bytes:
    if not isinstance(max_bytes, int) or isinstance(max_bytes, bool) or max_bytes <= 0:
        raise FixtureError("max_bytes must be a positive integer")
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise FixtureError("fixture cannot be read") from exc
    if size > max_bytes:
        raise FixtureError("fixture exceeds byte limit")
    try:
        return path.read_bytes()
    except OSError as exc:
        raise FixtureError("fixture cannot be read") from exc


def _validate_document(document: Any, max_cases: int) -> Sequence[Mapping[str, Any]]:
    if not isinstance(document, Mapping):
        raise FixtureError("fixture document must be an object")
    if document.get("schema_version") != FIXTURE_SCHEMA_VERSION:
        raise FixtureError("fixture schema_version is unsupported")
    return _validate_cases(document.get("cases"), max_cases)


def _validate_cases(cases: Any, max_cases: int) -> tuple[dict[str, Any], ...]:
    if not isinstance(cases, Sequence) or isinstance(cases, (str, bytes, bytearray)):
        raise FixtureError("fixture cases must be an array")
    if not isinstance(max_cases, int) or isinstance(max_cases, bool) or max_cases <= 0:
        raise FixtureError("max_cases must be a positive integer")
    if len(cases) > max_cases:
        raise FixtureError("fixture exceeds case limit")
    normalized = tuple(_validate_case(case) for case in cases)
    ids = [case["id"] for case in normalized]
    if len(ids) != len(set(ids)):
        raise FixtureError("fixture case ids must be unique")
    return normalized


def _validate_case(case: Any) -> dict[str, Any]:
    if not isinstance(case, Mapping):
        raise FixtureError("each fixture case must be an object")
    normalized = deepcopy(dict(case))
    case_id = normalized.get("id")
    operation = normalized.get("operation")
    expected = normalized.get("expected_classification")
    if not isinstance(case_id, str) or not case_id.strip():
        raise FixtureError("fixture case id must be a non-empty string")
    if operation not in {BEGIN_TURN, COMMIT_TURN, FLUSH_SESSION}:
        raise FixtureError(f"fixture case {case_id} has unsupported operation")
    if expected not in CLASSIFICATIONS:
        raise FixtureError(f"fixture case {case_id} has unsupported classification")
    if not isinstance(normalized.get("request"), Mapping):
        raise FixtureError(f"fixture case {case_id} request must be an object")
    return normalized


def _require_factories(capability_factory: Any, transport_factory: Any) -> None:
    if not callable(capability_factory):
        raise FixtureError("capability_factory must be callable")
    if not callable(transport_factory):
        raise FixtureError("transport_factory must be callable")


def _execute(
    adapter: WebChatMemoryAdapter,
    operation: str,
    request: Mapping[str, Any],
) -> dict[str, Any]:
    if operation == BEGIN_TURN:
        return adapter.begin_turn(request)
    if operation == COMMIT_TURN:
        return adapter.commit_turn(request)
    if operation == FLUSH_SESSION:
        return adapter.flush_session(request)
    raise FixtureError("unsupported operation")


def _shape_failure_category(case: Mapping[str, Any]) -> str:
    if case["operation"] != FLUSH_SESSION:
        return "malformed_envelope"
    keys = set(case["request"])
    if keys & HIDDEN_TRANSCRIPT_KEYS:
        return "hidden_transcript_rejected"
    return "malformed_envelope"


def _response_category(response: Mapping[str, Any]) -> str:
    status = response["status"]
    if status == "no_context":
        return "no_context"
    if status == "no_op":
        return "no_op"
    return "success"


def _summary_receipt(
    cases: Sequence[Mapping[str, Any]],
    observed: Mapping[str, Sequence[str]],
    mismatched: Sequence[str],
) -> dict[str, Any]:
    case_ids = [case["id"] for case in cases]
    mismatch_set = set(mismatched)
    matched = [case_id for case_id in case_ids if case_id not in mismatch_set]
    return {
        "schema_version": RECEIPT_SCHEMA_VERSION,
        "counts": {"total": len(case_ids), "matched": len(matched), "mismatched": len(mismatched)},
        "case_ids": {key: list(observed[key]) for key in sorted(observed)},
        "failure_categories": ({"classification_mismatch": list(mismatched)} if mismatched else {}),
    }
