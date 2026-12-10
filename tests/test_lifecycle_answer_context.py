from __future__ import annotations

import json
import tempfile
from copy import deepcopy
from pathlib import Path

from memory_api import MemoryOperations
from memory_api.ota_shim import LocalOtaMemoryShim
from reference.web_chat_adapter import WebChatMemoryAdapter
from reference.web_chat_response_controller import WebChatResponseController


CAPABILITIES = {
    "operations": [
        {"name": "memory.begin_turn", "stability": "provisional"},
        {"name": "memory.commit_turn", "stability": "provisional"},
        {"name": "memory.flush_session", "stability": "stable"},
    ]
}


class CaptureProvider:
    def __init__(self) -> None:
        self.payloads: list[dict[str, object]] = []

    def __call__(self, payload: dict[str, object]) -> str:
        self.payloads.append(deepcopy(dict(payload)))
        return "answer generated from supplied context"


def scope() -> dict[str, str]:
    return {
        "scope_type": "project",
        "privacy": "project_only",
        "project_id": "alpha",
        "workspace_id": "workspace-alpha",
        "agent_id": "provider-alpha",
        "user_id": "user-alpha",
    }


def seed_observation(
    memory: MemoryOperations,
    key: str,
    content: str,
) -> str:
    response = memory.commit_turn(
        f"seed-{key}",
        f"seed-key-{key}",
        scope(),
        [{
            "candidate_key": f"seed-{key}",
            "kind": "observation",
            "content": content,
            "reason": "answer-context regression fixture",
        }],
    )
    assert response.status == "ok"
    return response.receipt.results[0].written[0]["record_id"]


def controller_for(database: Path) -> tuple[WebChatResponseController, CaptureProvider]:
    shim = LocalOtaMemoryShim(database, "host-alpha")

    def transport(operation: str, request: dict[str, object]) -> dict[str, object]:
        return shim.call(operation, dict(request))["result"]

    provider = CaptureProvider()
    adapter = WebChatMemoryAdapter(transport, CAPABILITIES)
    return WebChatResponseController(adapter, provider), provider


def answer_context(
    controller: WebChatResponseController,
    provider: CaptureProvider,
    request_id: str,
    intent: str,
) -> dict[str, object]:
    controller.respond(
        {
            "contract_version": "lifecycle-v1",
            "request_id": request_id,
            "scope": scope(),
            "intent": intent,
        },
        {"task": "answer from current durable memory"},
    )
    return provider.payloads[-1]["memory_context"]


def test_correction_removes_stale_text_from_answer_time_provider_context() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        database = Path(tmp) / "memory.sqlite3"
        memory = MemoryOperations(database, "host-alpha")
        memory.init()
        sentinel = "correction-answer-context-sentinel"
        stale = f"{sentinel} old value is amber"
        current = f"{sentinel} current value is cobalt"
        target = seed_observation(memory, "correction", stale)

        response = memory.commit_turn(
            "correct-answer-context",
            "correct-answer-context-key",
            scope(),
            [{
                "candidate_key": "correct-answer-context",
                "kind": "correction",
                "target": {"record_type": "observation", "record_id": target},
                "replacement": {"kind": "observation", "content": current},
                "reason": "replace stale answer evidence",
            }],
        )
        assert response.status == "ok"

        controller, provider = controller_for(database)
        packet = answer_context(controller, provider, "answer-correction", sentinel)
        serialized = json.dumps(packet, sort_keys=True)
        assert stale not in serialized
        assert current in serialized


def test_forget_removes_stale_text_from_answer_time_provider_context() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        database = Path(tmp) / "memory.sqlite3"
        memory = MemoryOperations(database, "host-alpha")
        memory.init()
        sentinel = "forget-answer-context-sentinel"
        stale = f"{sentinel} private detail must not be reused"
        target = seed_observation(memory, "forget", stale)

        response = memory.commit_turn(
            "forget-answer-context",
            "forget-answer-context-key",
            scope(),
            [{
                "candidate_key": "forget-answer-context",
                "kind": "forget",
                "target": {"record_type": "observation", "record_id": target},
                "reason": "explicitly forget stale answer evidence",
            }],
        )
        assert response.status == "ok"

        controller, provider = controller_for(database)
        packet = answer_context(controller, provider, "answer-forget", sentinel)
        serialized = json.dumps(packet, sort_keys=True)
        assert stale not in serialized
        assert packet["records"] == []
        assert packet["explicit_empty"] is True


def test_supersession_exposes_only_replacement_to_answer_time_provider_context() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        database = Path(tmp) / "memory.sqlite3"
        memory = MemoryOperations(database, "host-alpha")
        memory.init()
        sentinel = "supersession-answer-context-sentinel"
        stale = f"{sentinel} old decision is north"
        current = f"{sentinel} new decision is south"
        target = seed_observation(memory, "supersession", stale)

        response = memory.commit_turn(
            "supersede-answer-context",
            "supersede-answer-context-key",
            scope(),
            [{
                "candidate_key": "supersede-answer-context",
                "kind": "supersession",
                "target": {"record_type": "observation", "record_id": target},
                "replacement": {"kind": "observation", "content": current},
                "reason": "supersede stale answer evidence",
            }],
        )
        assert response.status == "ok"

        controller, provider = controller_for(database)
        packet = answer_context(controller, provider, "answer-supersession", sentinel)
        serialized = json.dumps(packet, sort_keys=True)
        assert stale not in serialized
        assert current in serialized
