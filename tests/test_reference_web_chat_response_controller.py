from __future__ import annotations

from copy import deepcopy

import unittest

from memory_api.provider_adherence import RequiredFact
from memory_api.provider_adherence_controller import REPAIR_INSTRUCTION_FIELD
from reference.web_chat_adapter import WebChatMemoryAdapter
from reference.web_chat_response_controller import (
    ResponseControllerError,
    WebChatResponseController,
)


CAPABILITIES = {
    "operations": [
        {"name": "memory.begin_turn", "stability": "provisional"},
        {"name": "memory.commit_turn", "stability": "provisional"},
        {"name": "memory.flush_session", "stability": "stable"},
    ]
}
FACTS = (
    RequiredFact("migration_0005", "migration 0005 passed", ("0005 passed",)),
    RequiredFact("live_copy", "validate the live copy", ("check the live copy",)),
)


def begin_response(
    request_id: str = "req-1",
    status: str = "ok",
    *,
    memory_used: bool = True,
):
    response = {
        "contract_version": "lifecycle-v1",
        "operation": "memory.begin_turn",
        "request_id": request_id,
        "status": status,
        "memory_used": memory_used,
        "policy_result": "allowed_scoped",
        "boundary": {"project_id": "ota-memory"},
        "latency_ms": 1.0,
        "warnings": [],
        "errors": [],
    }
    if status == "no_context":
        response["context"] = {"records": []}
    elif status not in {"unavailable", "failed", "rejected", "in_progress"}:
        response["context"] = {
            "body": "migration 0005 passed; validate the live copy",
            "records": [
                {"fact_id": "migration_0005", "provenance": {"source": "memory"}, "freshness": {"age_seconds": 5}},
                {"fact_id": "live_copy", "provenance": {"source": "memory"}, "freshness": {"age_seconds": 7}},
            ],
            "links": [{"link_type": "supports"}],
            "contradictions": [{"link_type": "supersedes"}],
        }
        response["receipt"] = {
            "omitted_records": 1,
            "omitted_links": 2,
            "boundary_omitted": 3,
            "truncated": False,
            "policy_exclusions": ["inactive"],
            "omitted_body_fields": ["metadata"],
        }
    return response


class FakeTransport:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def __call__(self, operation, request):
        self.calls.append((operation, deepcopy(dict(request))))
        return deepcopy(self.response)


class FakeProvider:
    def __init__(self, *answers: object) -> None:
        self.answers = list(answers)
        self.payloads: list[dict[str, object]] = []

    def __call__(self, payload):
        self.payloads.append(deepcopy(dict(payload)))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def begin_request(request_id: str = "req-1") -> dict[str, object]:
    return {
        "contract_version": "lifecycle-v1",
        "request_id": request_id,
        "scope": {"project_id": "ota-memory"},
        "intent": "continue migration",
    }


def controller(memory_response, provider):
    transport = FakeTransport(memory_response)
    adapter = WebChatMemoryAdapter(transport, CAPABILITIES)
    return WebChatResponseController(adapter, provider), transport



class WebChatResponseControllerTests(unittest.TestCase):
    def test_complete_first_call_returns_checked_answer_ephemerally(self) -> None:
        answer = "Migration 0005 passed; validate the live copy."
        provider = FakeProvider(answer)
        response_controller, transport = controller(begin_response(), provider)
        payload = {"task": "resume"}

        result = response_controller.respond(begin_request(), payload, FACTS)

        assert result.answer == answer
        assert result.provider_call_count == 1
        assert result.adherence_receipt is not None
        assert result.adherence_receipt.terminal_category == "initial_complete"
        assert provider.payloads[0]["request_id"] == "req-1"
        packet = provider.payloads[0]["memory_context"]
        assert packet["records"]
        assert packet["conflicts"][0]["link_type"] == "supersedes"
        assert packet["omissions"] == {
            "records": 1,
            "links": 2,
            "boundary": 3,
            "truncated": False,
            "policy_exclusions": ["inactive"],
            "body_fields": ["metadata"],
        }
        assert transport.calls[0][0] == "memory.begin_turn"
        assert payload == {"task": "resume"}
        assert answer not in repr(result)


    def test_partial_answer_gets_one_repair_with_same_request_identity(self) -> None:
        provider = FakeProvider(
            "Migration 0005 passed.",
            "Migration 0005 passed; validate the live copy.",
        )
        response_controller, _ = controller(begin_response(), provider)

        result = response_controller.respond(begin_request(), {"task": "resume"}, FACTS)

        assert result.answer == "Migration 0005 passed; validate the live copy."
        assert result.provider_call_count == 2
        assert result.adherence_receipt is not None
        assert result.adherence_receipt.terminal_category == "repair_complete"
        assert [payload["request_id"] for payload in provider.payloads] == ["req-1", "req-1"]
        assert REPAIR_INSTRUCTION_FIELD not in provider.payloads[0]
        assert REPAIR_INSTRUCTION_FIELD in provider.payloads[1]


    def test_incomplete_after_repair_fails_closed_without_emitting_answer(self) -> None:
        provider = FakeProvider("Unknown.", "Migration 0005 passed.")
        response_controller, _ = controller(begin_response(), provider)

        with self.assertRaises(ResponseControllerError) as caught:
            response_controller.respond(begin_request(), {"task": "resume"}, FACTS)

        error = caught.exception
        assert error.category == "repair_incomplete"
        assert error.receipt is not None
        assert error.receipt.call_count == 2
        assert "Migration 0005 passed." not in repr(error)


    def test_provider_failure_and_leakage_fail_closed(self) -> None:
        failing = FakeProvider(RuntimeError("raw provider secret"))
        response_controller, _ = controller(begin_response(), failing)
        with self.assertRaises(ResponseControllerError) as caught:
            response_controller.respond(begin_request(), {"task": "resume"}, FACTS)
        assert caught.exception.category == "initial_provider_failure"
        assert "raw provider secret" not in repr(caught.exception)

        leaking = FakeProvider("Migration 0005 passed at private project path.")
        response_controller, _ = controller(begin_response(), leaking)
        with self.assertRaises(ResponseControllerError) as caught:
            response_controller.respond(
                begin_request(),
                {"task": "resume"},
                FACTS,
                forbidden_markers=("private project path",),
            )
        assert caught.exception.category == "initial_leakage_sensitive"


    def test_clean_no_context_is_non_blocking_when_no_facts_are_required(self) -> None:
        provider = FakeProvider("No saved context is available; continuing normally.")
        response_controller, _ = controller(
            begin_response(status="no_context", memory_used=False), provider
        )

        result = response_controller.respond(begin_request(), {"task": "continue"})

        assert result.memory_status == "no_context"
        assert result.answer.startswith("No saved context")
        assert result.provider_call_count == 1
        assert result.adherence_receipt is None
        assert provider.payloads[0]["memory_context"]["records"] == []
        assert provider.payloads[0]["memory_context"]["explicit_empty"] is True


    def test_unavailable_memory_is_non_blocking_only_without_required_facts(self) -> None:
        provider = FakeProvider("Continue without memory.")
        response_controller, _ = controller(
            begin_response(status="unavailable", memory_used=False), provider
        )
        result = response_controller.respond(begin_request(), {"task": "continue"})
        assert result.answer == "Continue without memory."
        assert result.adherence_receipt is None

        blocked_provider = FakeProvider("unused")
        response_controller, _ = controller(
            begin_response(status="unavailable", memory_used=False), blocked_provider
        )
        with self.assertRaises(ResponseControllerError) as caught:
            response_controller.respond(begin_request(), {"task": "resume"}, FACTS)
        assert caught.exception.category == "required_facts_without_memory"
        assert blocked_provider.answers == ["unused"]


    def test_caller_inputs_are_immutable_and_reserved_context_cannot_be_overridden(self) -> None:
        provider = FakeProvider(
            "Migration 0005 passed; validate the live copy."
        )
        response_controller, _ = controller(begin_response(), provider)
        memory_request = begin_request()
        payload = {"request_id": "req-1", "nested": {"value": 1}}
        memory_before = deepcopy(memory_request)
        payload_before = deepcopy(payload)

        response_controller.respond(memory_request, payload, FACTS)

        assert memory_request == memory_before
        assert payload == payload_before

        response_controller, _ = controller(begin_response(), FakeProvider("unused"))
        with self.assertRaises(ResponseControllerError) as caught:
            response_controller.respond(
                begin_request(), {"memory_context": {"forged": True}}, FACTS
            )
        assert caught.exception.category == "reserved_memory_context_field"


    def test_request_identity_mismatch_and_malformed_no_fact_answer_fail_closed(self) -> None:
        provider = FakeProvider("unused")
        response_controller, _ = controller(begin_response(), provider)
        with self.assertRaises(ResponseControllerError) as caught:
            response_controller.respond(
                begin_request(), {"request_id": "wrong", "task": "resume"}, FACTS
            )
        assert caught.exception.category == "request_identity_mismatch"
        assert provider.answers == ["unused"]

        response_controller, _ = controller(
            begin_response(status="no_context", memory_used=False), FakeProvider({"bad": True})
        )
        with self.assertRaises(ResponseControllerError) as caught:
            response_controller.respond(begin_request(), {"task": "continue"})
        assert caught.exception.category == "malformed_provider_answer"


if __name__ == "__main__":
    unittest.main()
