"""Reference web-chat response path with bounded provider adherence.

This module is direct host-integration groundwork. It composes the landed
lifecycle adapter with the landed provider-adherence controller while keeping
provider answers ephemeral and loggable evidence privacy-safe.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

from memory_api.provider_adherence import RequiredFact
from memory_api.provider_adherence_controller import (
    ProviderAdherenceReceipt,
    ProviderCallable,
    execute_provider_adherence_with_answer,
)
from reference.decision_packet import DecisionPacketError, build_decision_packet
from reference.web_chat_adapter import WebChatMemoryAdapter

_MEMORY_CONTEXT_FIELD = "memory_context"
_REQUEST_ID_FIELD = "request_id"
_USABLE_MEMORY_STATUSES = frozenset({"ok", "partial", "replayed"})
_EMPTY_MEMORY_STATUSES = frozenset({"no_context", "unavailable"})


class ResponseControllerError(RuntimeError):
    """Fail-closed response-path error containing privacy-safe metadata only."""

    def __init__(
        self,
        category: str,
        request_id: str,
        receipt: ProviderAdherenceReceipt | None = None,
    ) -> None:
        super().__init__(category)
        self.category = category
        self.request_id = request_id
        self.receipt = receipt


@dataclass(frozen=True, slots=True)
class WebChatResponse:
    """Ephemeral checked response; provider answer is excluded from ``repr``."""

    request_id: str
    memory_status: str
    provider_call_count: int
    adherence_receipt: ProviderAdherenceReceipt | None
    answer: str = field(repr=False)


class WebChatResponseController:
    """Compose lifecycle recall with one bounded provider-adherence repair."""

    def __init__(
        self,
        adapter: WebChatMemoryAdapter,
        provider: ProviderCallable,
    ) -> None:
        if not isinstance(adapter, WebChatMemoryAdapter):
            raise TypeError("adapter must be a WebChatMemoryAdapter")
        if not callable(provider):
            raise TypeError("provider must be callable")
        self._adapter = adapter
        self._provider = provider

    def respond(
        self,
        begin_request: Mapping[str, Any],
        provider_payload: Mapping[str, object],
        required_facts: Sequence[RequiredFact] = (),
        *,
        forbidden_markers: Sequence[str] = (),
    ) -> WebChatResponse:
        """Return a provider answer only when the response path is acceptable.

        When recovered facts are declared, memory must be usable and the final
        provider answer must be adherence-complete after at most one repair.
        Clean no-context or unavailable memory remains non-blocking when the
        caller declares no required recovered facts.
        """

        memory = self._adapter.begin_turn(begin_request)
        request_id = str(memory["request_id"])
        facts = tuple(required_facts)
        status = str(memory["status"])
        self._require_memory_boundary(status, facts, request_id)
        payload = self._provider_payload(provider_payload, memory, request_id)
        if not facts:
            return self._response_without_required_facts(payload, request_id, status)
        return self._response_with_required_facts(
            payload, request_id, status, facts, tuple(forbidden_markers)
        )

    def _response_without_required_facts(
        self, payload: Mapping[str, object], request_id: str, status: str
    ) -> WebChatResponse:
        answer = self._call_without_required_facts(payload, request_id)
        return WebChatResponse(
            request_id=request_id,
            memory_status=status,
            provider_call_count=1,
            adherence_receipt=None,
            answer=answer,
        )

    def _response_with_required_facts(
        self,
        payload: Mapping[str, object],
        request_id: str,
        status: str,
        facts: tuple[RequiredFact, ...],
        forbidden_markers: tuple[str, ...],
    ) -> WebChatResponse:
        execution = execute_provider_adherence_with_answer(
            request_id, self._provider, payload, facts,
            forbidden_markers=forbidden_markers,
        )
        if execution.answer is None:
            raise ResponseControllerError(
                execution.receipt.terminal_category, request_id, execution.receipt
            )
        return WebChatResponse(
            request_id=request_id, memory_status=status,
            provider_call_count=execution.receipt.call_count,
            adherence_receipt=execution.receipt, answer=execution.answer,
        )

    @staticmethod
    def _require_memory_boundary(
        status: str,
        facts: tuple[RequiredFact, ...],
        request_id: str,
    ) -> None:
        if status in _USABLE_MEMORY_STATUSES:
            return
        if status in _EMPTY_MEMORY_STATUSES and not facts:
            return
        if status in _EMPTY_MEMORY_STATUSES:
            raise ResponseControllerError("required_facts_without_memory", request_id)
        raise ResponseControllerError("memory_response_not_usable", request_id)

    @staticmethod
    def _provider_payload(
        payload: Mapping[str, object],
        memory: Mapping[str, Any],
        request_id: str,
    ) -> dict[str, object]:
        if not isinstance(payload, Mapping):
            raise ResponseControllerError("invalid_provider_payload", request_id)
        if _MEMORY_CONTEXT_FIELD in payload:
            raise ResponseControllerError("reserved_memory_context_field", request_id)
        existing_request_id = payload.get(_REQUEST_ID_FIELD)
        if existing_request_id is not None and existing_request_id != request_id:
            raise ResponseControllerError("request_identity_mismatch", request_id)
        prepared = deepcopy(dict(payload))
        prepared[_REQUEST_ID_FIELD] = request_id
        try:
            prepared[_MEMORY_CONTEXT_FIELD] = build_decision_packet(memory)
        except DecisionPacketError as exc:
            raise ResponseControllerError("invalid_memory_decision_packet", request_id) from exc
        return prepared

    def _call_without_required_facts(
        self,
        payload: Mapping[str, object],
        request_id: str,
    ) -> str:
        try:
            answer = self._provider(deepcopy(dict(payload)))
        except Exception:
            raise ResponseControllerError("provider_failure", request_id) from None
        if not isinstance(answer, str):
            raise ResponseControllerError("malformed_provider_answer", request_id)
        return answer
