"""Validate the frozen migration-ledger-v2 contract."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONTRACT = ROOT / "evals/migration_ledger_v2_contract.json"
EXPECTED_IDS = [
    "0001_initial",
    "0002_memory_links",
    "0003_procedures",
    "0004_lifecycle_replay",
    "0005_lifecycle_project_replay",
    "0006_scoped_projection_provenance",
]
EXPECTED_CASES = {
    "syntax_error_before_first_statement",
    "syntax_error_after_first_statement",
    "interruption_after_script_before_ledger",
    "interruption_after_ledger_before_outer_commit",
    "normal_success",
    "changed_sql_same_id",
}
EXPECTED_DOCTOR_FAILURES = {
    "missing sql_sha256 value",
    "invalid sql_sha256 format",
    "applied checksum mismatch",
    "unknown applied migration id",
    "applied migration id without a shipped SQL file",
    "non-prefix or gapped applied migration sequence",
}
EXPECTED_COMPATIBILITY_TRUE = {
    "no_existing_migration_id_changes",
    "no_existing_migration_sql_changes",
    "no_lifecycle_operation_changes",
    "no_retrieval_rule_changes",
    "no_ranking_or_budget_changes",
    "sqlite_remains_runtime_truth",
    "export_import_and_backup_must_preserve_checksums",
}


def require_equal(
    actual: Any, expected: Any, message: str, errors: list[str]
) -> None:
    if actual != expected:
        errors.append(message)


def validate_header(contract: dict[str, Any], errors: list[str]) -> None:
    require_equal(
        contract.get("contract_version"),
        "migration-ledger-v2",
        "contract version mismatch",
        errors,
    )
    require_equal(
        contract.get("status"),
        "frozen-before-implementation",
        "contract status mismatch",
        errors,
    )


def validate_baseline(contract: dict[str, Any], errors: list[str]) -> None:
    baseline = contract.get("baseline", {})
    require_equal(
        baseline.get("active_release"),
        "v0.1.76",
        "active release baseline mismatch",
        errors,
    )
    require_equal(
        baseline.get("existing_migration_ids"),
        EXPECTED_IDS,
        "existing migration IDs changed",
        errors,
    )
    require_equal(
        baseline.get("existing_ledger_columns"),
        ["id", "applied_at"],
        "legacy ledger columns mismatch",
        errors,
    )


def validate_measured_failure(contract: dict[str, Any], errors: list[str]) -> None:
    measured = contract.get("measured_failure", {})
    require_equal(
        measured.get("report_version"),
        "migration-atomicity-characterization-v1",
        "characterization report version mismatch",
        errors,
    )
    require_equal(
        set(measured.get("required_cases", [])),
        EXPECTED_CASES,
        "required characterization cases mismatch",
        errors,
    )
    if len(measured.get("required_findings", [])) != 4:
        errors.append("measured failure findings incomplete")


def validate_identity(contract: dict[str, Any], errors: list[str]) -> None:
    identity = contract.get("migration_identity", {})
    expected = {
        "file_pattern": "NNNN_slug.sql",
        "ordering": "strict ascending four-digit numeric prefix",
        "id_source": "file stem",
        "id_immutable_after_publication": True,
        "digest_algorithm": "sha256",
        "digest_input": "exact migration file bytes",
        "digest_encoding": "lowercase hexadecimal",
        "digest_length": 64,
    }
    for key, value in expected.items():
        require_equal(
            identity.get(key), value, f"migration identity mismatch: {key}", errors
        )


def validate_ledger_schema(contract: dict[str, Any], errors: list[str]) -> None:
    ledger = contract.get("ledger_schema", {})
    require_equal(
        ledger.get("table"), "schema_migrations", "ledger table mismatch", errors
    )
    names = [item.get("name") for item in ledger.get("columns", [])]
    require_equal(
        names,
        ["id", "sql_sha256", "applied_at"],
        "ledger columns mismatch",
        errors,
    )
    if ledger.get("one_row_per_migration_id") is not True:
        errors.append("one-row ledger invariant weakened")
    if ledger.get("checksum_required_for_every_row") is not True:
        errors.append("migration checksums must be required")
    validate_checksum_column(ledger, errors)


def validate_checksum_column(ledger: dict[str, Any], errors: list[str]) -> None:
    checksum = next(
        (item for item in ledger.get("columns", []) if item.get("name") == "sql_sha256"),
        {},
    )
    required = {"NOT NULL", "64 lowercase hexadecimal characters"}
    if required - set(checksum.get("constraints", [])):
        errors.append("checksum constraints incomplete")


def validate_atomicity(contract: dict[str, Any], errors: list[str]) -> None:
    atomicity = contract.get("atomicity", {})
    expected = {
        "unit": "one migration file and its matching ledger row",
        "transaction_owner": "migration runner",
        "begin_mode": "IMMEDIATE",
        "ledger_insert_before_commit": True,
        "failure_outcome": "no migration schema or data effects and no ledger row",
        "migration_files_must_not_control_transactions": True,
    }
    messages = {
        "unit": "atomicity unit mismatch",
        "transaction_owner": "transaction ownership mismatch",
        "begin_mode": "transaction begin mode mismatch",
        "ledger_insert_before_commit": "ledger insert must precede commit",
        "failure_outcome": "atomic failure outcome weakened",
        "migration_files_must_not_control_transactions": (
            "migration transaction-control prohibition weakened"
        ),
    }
    for key, value in expected.items():
        require_equal(atomicity.get(key), value, messages[key], errors)
    tokens = {"BEGIN", "COMMIT", "ROLLBACK", "SAVEPOINT", "RELEASE"}
    require_equal(
        set(atomicity.get("forbidden_transaction_tokens", [])),
        tokens,
        "forbidden transaction token set mismatch",
        errors,
    )


def validate_doctor(contract: dict[str, Any], errors: list[str]) -> None:
    doctor = contract.get("doctor", {})
    require_equal(
        set(doctor.get("must_fail_closed_on", [])),
        EXPECTED_DOCTOR_FAILURES,
        "doctor fail-closed checks mismatch",
        errors,
    )
    if doctor.get("healthy_result_requires_no_checksum_drift") is not True:
        errors.append("doctor checksum drift gate weakened")
    if len(doctor.get("must_report", [])) != 7:
        errors.append("doctor report fields incomplete")


def validate_legacy(contract: dict[str, Any], errors: list[str]) -> None:
    legacy = contract.get("legacy_upgrade", {})
    require_equal(
        legacy.get("supported_source_columns"),
        ["id", "applied_at"],
        "legacy source columns mismatch",
        errors,
    )
    required_true = {
        "backup_required_before_change": "legacy backup requirement weakened",
        "disposable_copy_validation_required_before_live_copy": (
            "disposable-copy requirement weakened"
        ),
    }
    for key, message in required_true.items():
        if legacy.get(key) is not True:
            errors.append(message)
    require_equal(
        legacy.get("unknown_or_non_prefix_policy"),
        "fail_closed",
        "legacy unknown-ID policy mismatch",
        errors,
    )
    if len(legacy.get("preconditions", [])) != 5:
        errors.append("legacy upgrade preconditions incomplete")


def validate_compatibility(contract: dict[str, Any], errors: list[str]) -> None:
    compatibility = contract.get("compatibility", {})
    for key in EXPECTED_COMPATIBILITY_TRUE:
        if compatibility.get(key) is not True:
            errors.append(f"compatibility invariant weakened: {key}")


def validate_rollback(contract: dict[str, Any], errors: list[str]) -> None:
    rollback = contract.get("rollback", {})
    require_equal(
        rollback.get("restore_pair"),
        ["matching runtime database backup", "matching release pointer"],
        "rollback pair mismatch",
        errors,
    )
    if rollback.get("restore_together") is not True:
        errors.append("paired rollback requirement weakened")
    if rollback.get("forward_schema_write_compatibility_must_not_be_assumed") is not True:
        errors.append("forward-schema compatibility warning missing")


def validate_contract(contract: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    validators = [
        validate_header,
        validate_baseline,
        validate_measured_failure,
        validate_identity,
        validate_ledger_schema,
        validate_atomicity,
        validate_doctor,
        validate_legacy,
        validate_compatibility,
        validate_rollback,
    ]
    for validator in validators:
        validator(contract, errors)
    if len(contract.get("required_validation", [])) != 12:
        errors.append("required validation matrix incomplete")
    return errors


def main() -> int:
    contract = json.loads(DEFAULT_CONTRACT.read_text(encoding="utf-8"))
    errors = validate_contract(contract)
    if errors:
        print("\n".join(f"- {item}" for item in errors))
        return 1
    print("migration ledger v2 contract valid")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
