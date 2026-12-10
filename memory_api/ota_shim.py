"""Local dry-run/invocation shim for the portable OTA memory capability surface."""

from __future__ import annotations

import json
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

from .operation_registry import load_operation_registry, matches_argument_type, shim_method_map
from .operations import MemoryOperations

METHODS = shim_method_map()


class LocalOtaMemoryShim:
    """Dispatch portable OTA-style calls to the local MemoryOperations facade."""

    def __init__(self, db_path: str | Path, owner_agent_id: str | None = None):
        self.memory = MemoryOperations(db_path, owner_agent_id)
        self.registry = load_operation_registry()

    def call(self, operation: str, arguments: dict[str, Any] | None = None, dry_run: bool = False, audit: dict[str, str] | None = None) -> dict[str, Any]:
        """Validate and optionally invoke an OTA-style memory operation."""
        args = arguments or {}
        try:
            result = self._call_validated(operation, args, dry_run)
        except ValueError as exc:
            self.audit_call(operation, dry_run, "failure", str(exc), audit)
            raise
        audit_result = self.audit_call(operation, dry_run, "success", "", audit)
        return with_audit(result, audit_result)

    def _call_validated(self, operation: str, args: dict[str, Any], dry_run: bool) -> dict[str, Any]:
        spec = self.operation_spec(operation)
        validate_arguments(operation, spec, args)
        if dry_run:
            return dry_run_result(spec, args)
        result = getattr(self.memory, METHODS[operation])(**args)
        return {"ok": True, "operation": operation, "mode": spec["mode"], "result": to_jsonable(result)}

    def operation_spec(self, operation: str) -> dict[str, Any]:
        spec = self.registry.require(operation)
        if not spec.shim_mapping or operation not in METHODS:
            raise ValueError(f"unsupported OTA memory operation: {operation}")
        return spec.to_dict()

    def audit_call(self, operation: str, dry_run: bool, result: str, error: str, audit: dict[str, str] | None) -> dict[str, Any] | None:
        if not audit:
            return None
        self.memory.init()
        details = json.dumps({"operation": operation, "dry_run": dry_run, "error": error})
        summary = call_summary(operation, dry_run, error)
        return to_jsonable(self.memory.log_usage_result(result, summary, audit.get("version", ""), audit.get("job_id", ""), "capability_call", details))


def call_summary(operation: str, dry_run: bool, error: str) -> str:
    mode = "dry-run" if dry_run else "invoke"
    return f"{operation} {mode}" + (f" failed: {error}" if error else "")


def with_audit(result: dict[str, Any], audit_result: dict[str, Any] | None) -> dict[str, Any]:
    if audit_result:
        result = dict(result)
        result["audit"] = audit_result
    return result


def validate_arguments(operation: str, spec: dict[str, Any], args: dict[str, Any]) -> None:
    """Raise ValueError for missing, extra, or invalid argument values."""
    arg_spec = spec.get("args", {})
    required = set(arg_spec.get("required", []))
    optional = set(arg_spec.get("optional", {}).keys())
    missing = sorted(required - set(args.keys()))
    extra = sorted(set(args.keys()) - required - optional)
    type_errors = argument_type_errors(arg_spec, args)
    errors = error_parts(missing, extra, type_errors)
    if errors:
        raise ValueError(f"invalid arguments for {operation}: " + "; ".join(errors))


def argument_type_errors(arg_spec: dict[str, Any], args: dict[str, Any]) -> list[str]:
    types = {key: "string" for key in arg_spec.get("required", [])}
    types.update(arg_spec.get("types", {}))
    types.update(arg_spec.get("optional", {}))
    return [f"{key} must be {expected}" for key, expected in types.items() if key in args and not matches_argument_type(args[key], expected)]


def error_parts(missing: list[str], extra: list[str], type_errors: list[str]) -> list[str]:
    parts = []
    if missing:
        parts.append("missing " + ", ".join(missing))
    if extra:
        parts.append("extra " + ", ".join(extra))
    return parts + type_errors


def dry_run_result(spec: dict[str, Any], arguments: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True, "dry_run": True, "operation": spec["name"], "mode": spec["mode"], "intent": spec["intent"], "arguments": arguments}


def to_jsonable(value: Any) -> Any:
    if is_dataclass(value):
        return asdict(value)
    if isinstance(value, list):
        return [to_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {str(key): to_jsonable(item) for key, item in value.items()}
    return value
