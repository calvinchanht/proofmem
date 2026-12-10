"""Local manifest for the portable OTA memory capability surface."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "memory_api/capability_surface.json"


def load_capability_surface(path: str | Path = MANIFEST) -> dict[str, Any]:
    """Load the local future-OTA capability contract manifest."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def operation_names(path: str | Path = MANIFEST) -> list[str]:
    """Return all compatibility operation names in the manifest."""
    return [str(item["name"]) for item in load_capability_surface(path)["operations"]]


def default_agent_operation_names(path: str | Path = MANIFEST) -> list[str]:
    """Return the ordered default operation surface presented to v1 agents."""
    surface = load_capability_surface(path)
    return [str(name) for name in surface.get("default_agent_operations", [])]


def validate_capability_surface(path: str | Path = MANIFEST) -> list[str]:
    """Return validation errors for the manifest, or an empty list."""
    surface = load_capability_surface(path)
    errors: list[str] = []
    names = operation_names(path)
    defaults = default_agent_operation_names(path)
    if len(names) != len(set(names)):
        errors.append("operation names must be unique")
    if len(defaults) != len(set(defaults)):
        errors.append("default agent operation names must be unique")
    unknown = sorted(set(defaults) - set(names))
    if unknown:
        errors.append("default agent operations must exist in compatibility surface: " + ", ".join(unknown))
    by_name = {str(item.get("name")): item for item in surface.get("operations", [])}
    for name in defaults:
        if str(by_name.get(name, {}).get("stability")) != "stable":
            errors.append(f"{name}: default agent operation must be stable")
    for operation in surface.get("operations", []):
        errors.extend(validate_operation(operation))
    return errors


def validate_operation(operation: dict[str, Any]) -> list[str]:
    required = ("name", "intent", "stability", "mode")
    errors = [f"{operation.get('name', '?')}: missing {key}" for key in required if not operation.get(key)]
    if str(operation.get("name", "")).startswith("memory.") is False:
        errors.append(f"{operation.get('name', '?')}: name must start with memory.")
    return errors
