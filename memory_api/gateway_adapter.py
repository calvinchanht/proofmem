"""Trusted stdin adapter for provider-facing lifecycle calls."""

from __future__ import annotations

import json
import sys
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any, TextIO

from .ota_shim import LocalOtaMemoryShim
from .ownership import StoreOwnershipError

SUPPORTED_OPERATIONS = {
    "memory.begin_turn",
    "memory.commit_turn",
    "memory.flush_session",
}
MAX_REQUEST_CHARS = 200_000


def invoke(payload: dict[str, Any]) -> dict[str, Any]:
    """Invoke one trusted lifecycle request and return its complete receipt."""
    validate_payload(payload)
    operation = str(payload["operation"])
    shim = LocalOtaMemoryShim(
        Path(str(payload["database_path"])),
        owner_agent_id=str(payload["owner_agent_id"]),
    )
    shim.memory.init()
    response = shim.call(operation, dict(payload["arguments"]))
    return to_jsonable(response["result"])


def validate_payload(payload: dict[str, Any]) -> None:
    if set(payload) != {"operation", "database_path", "owner_agent_id", "arguments"}:
        raise ValueError(
            "adapter request requires operation, database_path, owner_agent_id, and arguments only"
        )
    if payload["operation"] not in SUPPORTED_OPERATIONS:
        raise ValueError("unsupported lifecycle operation")
    if not isinstance(payload["database_path"], str) or not payload["database_path"].strip():
        raise ValueError("database_path must be a non-empty string")
    if not isinstance(payload["owner_agent_id"], str) or not payload["owner_agent_id"].strip():
        raise ValueError("owner_agent_id must be a non-empty string")
    if not isinstance(payload["arguments"], dict):
        raise ValueError("arguments must be an object")


def read_request(stream: TextIO) -> dict[str, Any]:
    raw = stream.read(MAX_REQUEST_CHARS + 1)
    if len(raw) > MAX_REQUEST_CHARS:
        raise ValueError("adapter request exceeds maximum size")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("adapter request must be an object")
    return value


def to_jsonable(value: Any) -> Any:
    if is_dataclass(value):
        return {key: to_jsonable(item) for key, item in asdict(value).items()}
    if isinstance(value, dict):
        return {str(key): to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_jsonable(item) for item in value]
    return value


def main() -> int:
    try:
        result = invoke(read_request(sys.stdin))
    except (ValueError, TypeError, json.JSONDecodeError, StoreOwnershipError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(result, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
