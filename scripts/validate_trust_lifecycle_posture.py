#!/usr/bin/env python3
"""Validate the public-neutral OTA-Memory trust/lifecycle posture."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "evals" / "trust_lifecycle_posture_v1.json"
EXPECTED_OPS = ["memory.begin_turn", "memory.commit_turn", "memory.flush_session"]

# Exact public-safe fixture/document substitutions; the dated receipt remains
# unchanged. No new trust measurement is claimed.
EXPORT_NEUTRAL_HASHES = {
    'docs/web_chat_lifecycle_contract.md': ('e03a8ec3266572638ff6539a5402f797d4f737a0e333408a01b0047261a61ff2', '5cdc3f17607a6256c03463093e2d4a0e4423fce1bcb668a2df35c8373d70aa92'),
    'tests/test_lifecycle.py': ('389b78e6a869f163907f7e763bc7fe03017cd7d937f1d3d41bc534438fcc35c0', '59f4afe605488de60193520185fa389562c5c9a79a2c667538f33ee7b05914ec'),
}


def normalized_sha256(path: Path) -> str:
    raw = path.read_bytes()
    text = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def validate_source_identity(report: dict[str, object]) -> None:
    expected = dict(report["source_current"]["normalized_sha256"])
    for path, (audited, sanitized) in EXPORT_NEUTRAL_HASHES.items():
        if expected.get(path) != audited:
            raise ValueError("Historical source identity drifted")
        expected[path] = sanitized
    actual = {path: normalized_sha256(ROOT / path) for path in expected}
    if actual != expected:
        raise ValueError("trust/lifecycle source evidence drifted; regenerate posture")


def validate_owner_boundary(report: dict[str, object]) -> None:
    owner = json.loads((ROOT / "evals/m17_owner_boundary_comparison_receipt_v1.json").read_text(encoding="utf-8"))
    measured = owner["measured_differences"]
    posture = report["owner_boundary"]
    if [row["operation"] for row in owner["ota_memory"]["provider_tools"]] != EXPECTED_OPS:
        raise ValueError("provider lifecycle trio drifted")
    quality = owner["ota_memory"]["representative_owner_quality"]
    metrics = quality["metrics"]
    expected = {
        "provider_can_choose_owner_agent_id": measured["ota_provider_can_choose_owner_agent_id"],
        "cross_owner_attempts": metrics["cross_owner_attempt_count"],
        "cross_owner_fail_closed": metrics["cross_owner_fail_closed_count"],
        "cross_owner_leakage": metrics["cross_owner_leakage_count"],
        "representative_fixture_count": metrics["fixture_count"],
        "useful_recall_count": metrics["useful_recall_count"],
        "clean_empty_count": metrics["clean_empty_count"],
    }
    actual = {name: posture[name] for name in expected}
    if actual != expected or expected != {
        "provider_can_choose_owner_agent_id": False,
        "cross_owner_attempts": 12,
        "cross_owner_fail_closed": 12,
        "cross_owner_leakage": 0,
        "representative_fixture_count": 4,
        "useful_recall_count": 4,
        "clean_empty_count": 4,
    }:
        raise ValueError("owner-boundary posture drifted")
    hard = quality["hard_gates"]
    if not quality["ok"] or not all(hard.values()):
        raise ValueError("representative owner hard gates no longer support posture")
    adapter_text = (ROOT / "tests/test_reference_web_chat_adapter.py").read_text(encoding="utf-8")
    missing = [name for name in posture["adapter_regressions"] if f"def {name}" not in adapter_text]
    if missing:
        raise ValueError(f"owner-routing regressions missing: {missing}")


def validate_lifecycle(report: dict[str, object]) -> None:
    lifecycle = report["lifecycle_surface"]
    if lifecycle["default_provider_operations"] != EXPECTED_OPS or lifecycle["default_operation_count"] != 3 or lifecycle["extra_default_operation_allowed"]:
        raise ValueError("closed lifecycle surface drifted")
    zero_write = report["read_write_boundary"]
    lifecycle_text = (ROOT / "tests/test_lifecycle.py").read_text(encoding="utf-8")
    if not zero_write["begin_turn_zero_implicit_durable_writes_supported"] or "def test_begin_turn_performs_zero_durable_writes" not in lifecycle_text:
        raise ValueError("zero-implicit-write regression drifted")
    if zero_write["observer_invariants"] != ["PRAGMA data_version unchanged", "all durable table row counts unchanged"]:
        raise ValueError("zero-write observer invariants drifted")


def validate_deactivation(report: dict[str, object]) -> None:
    provenance = json.loads((ROOT / "evals/m17_provenance_retention_comparison_receipt_v1.json").read_text(encoding="utf-8"))
    expected = {
        "correction": (True, True, "corrects", True, "superseded"),
        "forget": (True, True, "forgets", True, "forgotten"),
    }
    for name, values in expected.items():
        row = report["typed_deactivation"][name]
        actual = (row["source_refs_retained"], row["explicit_link"], row["link_type"], row["inactive_target_excluded_from_recall"], row["review_status"])
        if actual != values:
            raise ValueError(f"typed deactivation drifted: {name}")
        accepted = provenance["ota_memory"][name]
        accepted_values = (
            accepted["source_refs_unchanged"],
            accepted["lifecycle_link_count"] == 1,
            accepted["lifecycle_link_type"],
            accepted["inactive_target_excluded_from_recall"],
            accepted["target_review_status"],
        )
        if accepted_values != values:
            raise ValueError(f"accepted provenance receipt drifted: {name}")
    measured = provenance["measured_differences"]
    if not all([
        measured["ota_correction_source_refs_retained"], measured["ota_correction_explicit_link"],
        measured["ota_forget_source_refs_retained"], measured["ota_forget_explicit_link"],
        measured["ota_inactive_targets_excluded_from_recall"],
    ]):
        raise ValueError("accepted provenance receipt no longer supports posture")


def validate_answer_tests(report: dict[str, object]) -> None:
    answer = report["answer_time_stale_filtering"]
    if answer["case_count"] != 3 or [row["name"] for row in answer["cases"]] != ["correction", "forget", "supersession"]:
        raise ValueError("answer-time stale-filter case set drifted")
    text = (ROOT / "tests/test_lifecycle_answer_context.py").read_text(encoding="utf-8")
    missing = [row["test"] for row in answer["cases"] if f"def {row['test']}" not in text]
    if missing:
        raise ValueError(f"answer-time stale-filter regressions missing: {missing}")
    if not all(row["stale_text_absent"] for row in answer["cases"]):
        raise ValueError("answer-time stale filtering no longer supported")


def validate_claim_limits(report: dict[str, object]) -> None:
    claims = report["claims"]
    supported = [
        "host_controlled_owner_boundary_supported", "explicit_read_write_lifecycle_supported",
        "typed_provenance_preserving_deactivation_supported", "answer_time_stale_evidence_filtering_supported",
    ]
    if not all(claims[name] for name in supported):
        raise ValueError("bounded trust/lifecycle claim unexpectedly unsupported")
    forbidden = [
        "universal_best_claim_supported", "universal_retrieval_superiority_supported",
        "unique_isolation_history_provenance_claim_supported", "competitor_vulnerability_claim_supported", "export_ready",
    ]
    if any(claims[name] for name in forbidden):
        raise ValueError("trust/lifecycle posture overclaims superiority, uniqueness, vulnerability, or release readiness")


def validate() -> dict[str, object]:
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    if report["version"] != "public-trust-lifecycle-posture-v1" or report["issue"] != 90:
        raise ValueError("trust/lifecycle posture identity drifted")
    validate_source_identity(report)
    validate_owner_boundary(report)
    validate_lifecycle(report)
    validate_deactivation(report)
    validate_answer_tests(report)
    validate_claim_limits(report)
    if len(report["reverify_when"]) != 5:
        raise ValueError("trust/lifecycle re-verification triggers drifted")
    return report


def main() -> int:
    result = validate()
    owner = result["owner_boundary"]
    print(
        "trust lifecycle posture valid: exact-three; begin-turn zero implicit writes; "
        f"owner fail-closed={owner['cross_owner_fail_closed']}/{owner['cross_owner_attempts']} leakage={owner['cross_owner_leakage']}; "
        "typed correction/forget provenance; answer-time stale filter=3/3; universal-best=false"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
