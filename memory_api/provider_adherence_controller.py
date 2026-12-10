"""Bounded controller for privacy-safe provider adherence repair."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Callable, Mapping

from memory_api.provider_adherence import (
    AdherenceOutcome,
    AdherenceResult,
    RequiredFact,
    validate_provider_answer,
)

REPAIR_INSTRUCTION_FIELD = "provider_adherence_repair_instruction"
_NOT_EVALUATED = "not_evaluated"

ProviderCallable = Callable[[Mapping[str, object]], object]


@dataclass(frozen=True, slots=True)
class ProviderAdherenceReceipt:
    """Privacy-safe terminal receipt; raw payloads and answers are excluded."""

    request_id: str
    call_count: int
    initial_outcome: str
    final_outcome: str
    matched_fact_ids: tuple[str, ...]
    missing_fact_ids: tuple[str, ...]
    leakage_marker_ids: tuple[str, ...]
    terminal_category: str
    repair_attempted: bool


@dataclass(frozen=True, slots=True)
class ProviderAdherenceExecution:
    """Ephemeral execution result.

    ``answer`` is intentionally excluded from representations intended for logs.
    It is populated only when the terminal adherence outcome is complete.
    """

    receipt: ProviderAdherenceReceipt
    answer: str | None = field(default=None, repr=False)


def _receipt(
    request_id: str,
    call_count: int,
    initial: str,
    final: str,
    result: AdherenceResult | None,
    terminal: str,
    repair_attempted: bool,
) -> ProviderAdherenceReceipt:
    return ProviderAdherenceReceipt(
        request_id=request_id,
        call_count=call_count,
        initial_outcome=initial,
        final_outcome=final,
        matched_fact_ids=() if result is None else result.matched_fact_ids,
        missing_fact_ids=() if result is None else result.missing_fact_ids,
        leakage_marker_ids=() if result is None else result.leakage_marker_ids,
        terminal_category=terminal,
        repair_attempted=repair_attempted,
    )


def _execution(
    receipt: ProviderAdherenceReceipt, answer: object = None
) -> ProviderAdherenceExecution:
    safe_answer = answer if receipt.final_outcome == AdherenceOutcome.COMPLETE.value and isinstance(answer, str) else None
    return ProviderAdherenceExecution(receipt=receipt, answer=safe_answer)


def _invalid_request_receipt(request_id: object) -> ProviderAdherenceReceipt:
    safe_id = request_id if isinstance(request_id, str) else "invalid_request"
    return _receipt(
        safe_id,
        0,
        _NOT_EVALUATED,
        _NOT_EVALUATED,
        None,
        "invalid_controller_input",
        False,
    )


def _valid_controller_input(
    request_id: object, provider: object, payload: object
) -> bool:
    if not (
        isinstance(request_id, str)
        and bool(request_id.strip())
        and len(request_id) <= 128
        and callable(provider)
        and isinstance(payload, Mapping)
        and REPAIR_INSTRUCTION_FIELD not in payload
    ):
        return False
    payload_request_id = payload.get("request_id")
    return payload_request_id is None or payload_request_id == request_id


def _call_provider(
    provider: ProviderCallable, payload: Mapping[str, object]
) -> tuple[object | None, bool]:
    try:
        return provider(deepcopy(dict(payload))), True
    except Exception:
        return None, False


def _terminal_for_invalid(result: AdherenceResult, phase: str) -> str | None:
    if result.outcome is AdherenceOutcome.MALFORMED:
        return f"{phase}_malformed"
    if result.outcome is AdherenceOutcome.LEAKAGE_SENSITIVE:
        return f"{phase}_leakage_sensitive"
    return None


def _repair_payload(
    payload: Mapping[str, object], instruction: str
) -> dict[str, object]:
    repaired = deepcopy(dict(payload))
    repaired[REPAIR_INSTRUCTION_FIELD] = instruction
    return repaired


def _initial_terminal(
    request_id: str, result: AdherenceResult
) -> ProviderAdherenceReceipt | None:
    invalid = _terminal_for_invalid(result, "initial")
    if invalid:
        return _receipt(
            request_id, 1, result.outcome.value, result.outcome.value,
            result, invalid, False,
        )
    if result.outcome is AdherenceOutcome.COMPLETE:
        return _receipt(
            request_id, 1, result.outcome.value, result.outcome.value,
            result, "initial_complete", False,
        )
    if result.repair_instruction is None:
        return _receipt(
            request_id, 1, result.outcome.value, result.outcome.value,
            result, "repair_instruction_missing", False,
        )
    return None


def _final_receipt(
    request_id: str, initial: AdherenceResult, final: AdherenceResult
) -> ProviderAdherenceReceipt:
    invalid = _terminal_for_invalid(final, "final")
    if invalid:
        terminal = invalid
    elif final.outcome is AdherenceOutcome.COMPLETE:
        terminal = "repair_complete"
    else:
        terminal = "repair_incomplete"
    return _receipt(
        request_id, 2, initial.outcome.value, final.outcome.value,
        final, terminal, True,
    )


def _execute_provider_adherence(
    request_id: object,
    provider: object,
    initial_payload: object,
    required_facts: object,
    *,
    forbidden_markers: object = (),
) -> ProviderAdherenceExecution:
    if not _valid_controller_input(request_id, provider, initial_payload):
        return _execution(_invalid_request_receipt(request_id))
    answer, succeeded = _call_provider(provider, initial_payload)
    if not succeeded:
        return _execution(_receipt(
            request_id, 1, _NOT_EVALUATED, _NOT_EVALUATED,
            None, "initial_provider_failure", False,
        ))
    initial = validate_provider_answer(
        answer, required_facts, forbidden_markers=forbidden_markers
    )
    terminal = _initial_terminal(request_id, initial)
    if terminal:
        return _execution(terminal, answer)
    repair_payload = _repair_payload(initial_payload, initial.repair_instruction)
    repaired_answer, succeeded = _call_provider(provider, repair_payload)
    if not succeeded:
        return _execution(_receipt(
            request_id, 2, initial.outcome.value, _NOT_EVALUATED,
            initial, "repair_provider_failure", True,
        ))
    final = validate_provider_answer(
        repaired_answer,
        required_facts,
        forbidden_markers=forbidden_markers,
        repair_already_attempted=True,
    )
    return _execution(_final_receipt(request_id, initial, final), repaired_answer)


def execute_provider_adherence_with_answer(
    request_id: object,
    provider: object,
    initial_payload: object,
    required_facts: object,
    *,
    forbidden_markers: object = (),
) -> ProviderAdherenceExecution:
    """Execute bounded adherence and expose only a terminal complete answer.

    The returned answer is ephemeral and excluded from ``repr``. The nested
    receipt remains the durable/loggable privacy-safe surface.
    """

    return _execute_provider_adherence(
        request_id,
        provider,
        initial_payload,
        required_facts,
        forbidden_markers=forbidden_markers,
    )


def execute_provider_adherence(
    request_id: object,
    provider: object,
    initial_payload: object,
    required_facts: object,
    *,
    forbidden_markers: object = (),
) -> ProviderAdherenceReceipt:
    """Execute one provider call and at most one bounded repair call.

    This compatibility API deliberately returns only the privacy-safe receipt.
    Use ``execute_provider_adherence_with_answer`` when an ephemeral checked
    answer is required by a host response path.
    """

    return _execute_provider_adherence(
        request_id,
        provider,
        initial_payload,
        required_facts,
        forbidden_markers=forbidden_markers,
    ).receipt
