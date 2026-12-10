"""Operation registry for OTA-Memory capability calls.

The registry enriches the local capability surface with the runtime metadata
Callers need before treating an operation as dogfood-ready: dispatch mapping,
receipt/output shape, boundary behavior, and test coverage notes.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .capability_surface import load_capability_surface

SUPPORTED_ARG_TYPES = {"array", "boolean", "integer", "object", "string"}
SUPPORTED_STABILITIES = {"provisional", "stable"}
SHIM_ONLY_OPERATIONS = {
    "memory.earo.record_design_pattern",
    "memory.earo.record_external_reference",
    "memory.earo.record_memory_component",
    "memory.earo.record_source_claim",
    "memory.promote_observation_to_preference",
    "memory.promote_observation_to_project",
}
RECEIPT_OPERATION_PREFIXES = ("memory.self_use.",)
RECEIPT_OPERATIONS = {"memory.begin_turn", "memory.commit_turn", "memory.flush_session", "memory.flush_thread_context", "memory.procedure.approve_candidate", "memory.procedure.activate_approved", "memory.procedure.transition_lifecycle"}

SHIM_MAPPINGS = {
    "memory.begin_turn": "begin_turn",
    "memory.commit_turn": "commit_turn",
    "memory.flush_session": "flush_session",
    "memory.record_observation": "record_observation",
    "memory.record_event": "record_event",
    "memory.get_relevant_context": "get_relevant_context",
    "memory.get_relevant_context_pack": "get_relevant_context_pack",
    "memory.get_relationship_context_pack": "get_relationship_context_pack",
    "memory.search_context": "search_context",
    "memory.upsert_project": "upsert_project",
    "memory.upsert_task": "upsert_task",
    "memory.upsert_preference": "upsert_preference",
    "memory.promote_observation_to_project": "promote_observation_to_project",
    "memory.promote_observation_to_preference": "promote_observation_to_preference",
    "memory.link": "link_memory",
    "memory.trace_record": "trace_record",
    "memory.review_queue": "review_queue",
    "memory.resolve_conflict": "resolve_conflict",
    "memory.correct": "correct",
    "memory.forget": "forget",
    "memory.self_use.recall": "self_use_recall",
    "memory.self_use.store": "self_use_store",
    "memory.self_use.summarize": "self_use_summarize",
    "memory.self_use.decide": "self_use_decide",
    "memory.earo.record_external_reference": "record_external_reference",
    "memory.earo.record_source_claim": "record_source_claim",
    "memory.earo.record_design_pattern": "record_design_pattern",
    "memory.earo.record_memory_component": "record_memory_component",
    "memory.procedure.record_candidate": "record_procedure_candidate",
    "memory.procedure.review_candidate": "review_procedure_candidate",
    "memory.procedure.approve_candidate": "approve_procedure_candidate",
    "memory.procedure.activate_approved": "activate_approved_procedure",
    "memory.procedure.transition_lifecycle": "transition_approved_procedure",
    "memory.flush_thread_context": "flush_thread_context",
}

CLI_MAPPINGS = {
    "memory.begin_turn": "begin-turn",
    "memory.commit_turn": "commit-turn",
    "memory.flush_session": "flush-session",
    "memory.record_observation": "record-observation",
    "memory.record_event": "record-event",
    "memory.get_relevant_context": "get-relevant-context",
    "memory.get_relevant_context_pack": "pack-context",
    "memory.get_relationship_context_pack": "pack-relationship-context",
    "memory.search_context": "search",
    "memory.upsert_project": "upsert-project",
    "memory.upsert_task": "upsert-task",
    "memory.upsert_preference": "upsert-preference",
    "memory.link": "link-memory",
    "memory.trace_record": "trace-record",
    "memory.review_queue": "review-queue",
    "memory.resolve_conflict": "resolve-conflict",
    "memory.correct": "correct",
    "memory.forget": "forget",
    "memory.self_use.recall": "self-use-recall",
    "memory.self_use.store": "self-use-store",
    "memory.self_use.summarize": "self-use-summarize",
    "memory.self_use.decide": "self-use-decide",
    "memory.procedure.record_candidate": "record-procedure-candidate",
    "memory.procedure.review_candidate": "review-procedure-candidate",
    "memory.procedure.approve_candidate": "approve-procedure-candidate",
    "memory.procedure.activate_approved": "activate-approved-procedure",
    "memory.procedure.transition_lifecycle": "transition-approved-procedure",
    "memory.flush_thread_context": "flush-thread-context",
}

OUTPUT_SCHEMAS = {
    "memory.record_observation": "WriteResult",
    "memory.record_event": "WriteResult",
    "memory.get_relevant_context": "list[MemorySnippet]",
    "memory.get_relevant_context_pack": "ContextPack",
    "memory.get_relationship_context_pack": "RelationshipContextPack",
    "memory.search_context": "list[MemorySnippet]",
    "memory.upsert_project": "WriteResult",
    "memory.upsert_task": "WriteResult",
    "memory.upsert_preference": "WriteResult",
    "memory.promote_observation_to_project": "WriteResult",
    "memory.promote_observation_to_preference": "WriteResult",
    "memory.link": "WriteResult",
    "memory.trace_record": "dict",
    "memory.review_queue": "list[dict]",
    "memory.resolve_conflict": "WriteResult",
    "memory.correct": "WriteResult",
    "memory.earo.record_external_reference": "WriteResult",
    "memory.earo.record_source_claim": "WriteResult",
    "memory.earo.record_design_pattern": "WriteResult",
    "memory.earo.record_memory_component": "WriteResult",
    "memory.procedure.record_candidate": "WriteResult",
    "memory.procedure.review_candidate": "ProcedureCandidateReview",
    "memory.forget": "WriteResult",
}

RECEIPT_SCHEMAS = {
    "memory.begin_turn": "BeginTurnResponse",
    "memory.commit_turn": "CommitTurnResponse",
    "memory.flush_session": "FlushSessionResponse",
    "memory.self_use.recall": "RecallReceipt",
    "memory.self_use.store": "StoreReceipt",
    "memory.self_use.summarize": "SummaryReceipt",
    "memory.self_use.decide": "DecisionReceipt",
    "memory.flush_thread_context": "FlushThreadContextReceipt",
    "memory.procedure.approve_candidate": "ProcedureApprovalReceipt",
    "memory.procedure.activate_approved": "ProcedureActivationReceipt",
    "memory.procedure.transition_lifecycle": "ProcedureLifecycleReceipt",
}

TEST_COVERAGE = {
    "memory.begin_turn": "tests/test_lifecycle.py",
    "memory.commit_turn": "tests/test_lifecycle_commit.py",
    "memory.flush_session": "tests/test_lifecycle_flush.py",
    "memory.record_observation": "tests/test_memory_api.py::test_ota_shim_dry_run_and_invocation",
    "memory.record_event": "tests/test_memory_api.py::test_source_linked_write",
    "memory.get_relevant_context": "tests/test_memory_api.py::test_relevant_context_excludes_forgotten_and_rejected_records",
    "memory.search_context": "tests/test_memory_api.py::test_search_falls_back_for_punctuation_query",
    "memory.upsert_project": "tests/test_memory_api.py::test_upsert_projection",
    "memory.upsert_task": "tests/test_memory_api.py::test_preference_and_task_reads",
    "memory.upsert_preference": "tests/test_memory_api.py::test_preference_and_task_reads",
    "memory.promote_observation_to_project": "tests/test_memory_api.py::test_promote_observation_to_project_and_preference",
    "memory.promote_observation_to_preference": "tests/test_memory_api.py::test_promote_observation_to_project_and_preference",
    "memory.link": "tests/test_memory_api.py::test_link_memory_creates_traceable_relationship",
    "memory.review_queue": "tests/test_memory_api.py::test_trace_record_and_review_queue",
    "memory.resolve_conflict": "tests/test_memory_api.py::test_resolve_conflict_creates_resolution_event_and_link",
    "memory.get_relevant_context_pack": "tests/test_memory_api.py::test_ota_shim_dry_run_and_invocation",
    "memory.get_relationship_context_pack": "tests/test_relationship_context.py",
    "memory.self_use.recall": "tests/test_self_use_interface.py",
    "memory.self_use.store": "tests/test_self_use_interface.py",
    "memory.self_use.summarize": "tests/test_self_use_interface.py",
    "memory.self_use.decide": "tests/test_self_use_interface.py",
    "memory.flush_thread_context": "tests/test_thread_context_handoff.py",
    "memory.forget": "tests/test_memory_api.py::test_relevant_context_excludes_forgotten_and_rejected_records",
    "memory.correct": "tests/test_memory_api.py",
    "memory.earo.record_external_reference": "tests/test_earo.py",
    "memory.earo.record_source_claim": "tests/test_earo.py",
    "memory.earo.record_design_pattern": "tests/test_earo.py",
    "memory.earo.record_memory_component": "tests/test_earo.py",
    "memory.procedure.record_candidate": "tests/test_procedures.py",
    "memory.procedure.review_candidate": "tests/test_procedures.py",
    "memory.procedure.approve_candidate": "tests/test_procedures.py",
    "memory.procedure.activate_approved": "tests/test_procedure_activation.py",
    "memory.procedure.transition_lifecycle": "tests/test_procedure_lifecycle.py",
    "memory.trace_record": "tests/test_memory_api.py",
}


@dataclass(frozen=True)
class OperationSpec:
    name: str
    intent: str
    stability: str
    mode: str
    args: dict[str, Any]
    output_schema: str
    receipt_schema: str = ""
    boundary_behavior: str = "default_scope_policy"
    cli_mapping: str = ""
    shim_mapping: str = ""
    test_coverage: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def requires_receipt(self) -> bool:
        return self.name in RECEIPT_OPERATIONS or self.name.startswith(RECEIPT_OPERATION_PREFIXES)

    def is_provisional(self) -> bool:
        return self.stability == "provisional"

    def is_shim_only(self) -> bool:
        return self.name in SHIM_ONLY_OPERATIONS


class OperationRegistry:
    """Lookup and validate OTA-Memory operation specs."""

    def __init__(
        self,
        operations: list[OperationSpec],
        default_agent_operations: list[str] | None = None,
    ):
        self._operations = {operation.name: operation for operation in operations}
        self._default_agent_operations = tuple(default_agent_operations or [])

    def names(self) -> list[str]:
        return sorted(self._operations)

    def default_agent_names(self) -> list[str]:
        return list(self._default_agent_operations)

    def require(self, name: str) -> OperationSpec:
        operation = self._operations.get(name)
        if operation is None:
            raise ValueError(f"unsupported OTA memory operation: {name}")
        return operation

    def validate(self) -> list[str]:
        errors = validate_operation_specs(list(self._operations.values()))
        for name in self._default_agent_operations:
            operation = self._operations.get(name)
            if operation is None:
                errors.append(f"default agent operation missing from registry: {name}")
            elif operation.stability != "stable":
                errors.append(f"{name}: default agent operation must be stable")
        if len(self._default_agent_operations) != len(set(self._default_agent_operations)):
            errors.append("default agent operation names must be unique")
        return errors

    def summary(self) -> dict[str, int]:
        operations = list(self._operations.values())
        return {
            "operations": len(operations),
            "receipt_operations": sum(1 for operation in operations if operation.requires_receipt()),
            "shim_mapped": sum(1 for operation in operations if operation.shim_mapping),
            "cli_mapped": sum(1 for operation in operations if operation.cli_mapping),
            "shim_only": sum(1 for operation in operations if operation.is_shim_only()),
            "test_covered": sum(1 for operation in operations if operation.test_coverage),
            "stable": sum(1 for operation in operations if operation.stability == "stable"),
            "provisional": sum(1 for operation in operations if operation.is_provisional()),
            "default_agent": len(self._default_agent_operations),
            "compatibility": len(operations) - len(self._default_agent_operations),
        }


def load_operation_registry(path: str | Path | None = None) -> OperationRegistry:
    surface = load_capability_surface(path) if path else load_capability_surface()
    return OperationRegistry(
        [operation_from_surface(item) for item in surface.get("operations", [])],
        [str(name) for name in surface.get("default_agent_operations", [])],
    )


def operation_from_surface(operation: dict[str, Any]) -> OperationSpec:
    name = str(operation["name"])
    receipt_schema = RECEIPT_SCHEMAS.get(name, "")
    return OperationSpec(
        name=name,
        intent=str(operation["intent"]),
        stability=str(operation["stability"]),
        mode=str(operation["mode"]),
        args=dict(operation.get("args", {})),
        output_schema=receipt_schema or OUTPUT_SCHEMAS.get(name, "dict"),
        receipt_schema=receipt_schema,
        boundary_behavior=boundary_behavior(operation),
        cli_mapping=CLI_MAPPINGS.get(name, ""),
        shim_mapping=SHIM_MAPPINGS.get(name, ""),
        test_coverage=TEST_COVERAGE.get(name, ""),
    )


def boundary_behavior(operation: dict[str, Any]) -> str:
    mode = str(operation.get("mode", ""))
    return "scope_filtered_read" if mode == "read" else "scope_checked_write"


def shim_method_map() -> dict[str, str]:
    return dict(SHIM_MAPPINGS)


def matches_argument_type(value: Any, expected: str) -> bool:
    if expected == "array":
        return isinstance(value, list)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "object":
        return isinstance(value, dict)
    if expected == "string":
        return isinstance(value, str)
    return False


def validate_operation_specs(operations: list[OperationSpec]) -> list[str]:
    errors: list[str] = []
    names = [operation.name for operation in operations]
    if len(names) != len(set(names)):
        errors.append("operation names must be unique")
    for operation in operations:
        errors.extend(validate_operation_spec(operation))
    return errors


def validate_operation_spec(operation: OperationSpec) -> list[str]:
    errors: list[str] = []
    if not operation.name.startswith("memory."):
        errors.append(f"{operation.name}: name must start with memory.")
    if operation.mode not in {"read", "write", "admin"}:
        errors.append(f"{operation.name}: unsupported mode {operation.mode}")
    if operation.stability not in SUPPORTED_STABILITIES:
        errors.append(f"{operation.name}: unsupported stability {operation.stability}")
    if not operation.output_schema:
        errors.append(f"{operation.name}: missing output_schema")
    if operation.requires_receipt() and not operation.receipt_schema:
        errors.append(f"{operation.name}: missing receipt_schema")
    if not operation.shim_mapping:
        errors.append(f"{operation.name}: missing shim_mapping")
    if operation.stability == "stable" and not operation.test_coverage:
        errors.append(f"{operation.name}: stable operation missing test_coverage")
    if not operation.cli_mapping and not operation.is_shim_only():
        errors.append(f"{operation.name}: missing cli_mapping or shim-only declaration")
    if operation.cli_mapping and operation.is_shim_only():
        errors.append(f"{operation.name}: shim-only operation must not declare cli_mapping")
    errors.extend(validate_arg_types(operation))
    return errors


def validate_arg_types(operation: OperationSpec) -> list[str]:
    declared = dict(operation.args.get("optional", {}))
    declared.update(operation.args.get("types", {}))
    return [
        f"{operation.name}: unsupported arg type {arg_type} for {arg_name}"
        for arg_name, arg_type in declared.items()
        if arg_type not in SUPPORTED_ARG_TYPES
    ]
