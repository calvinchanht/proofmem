"""Validate the M17 OTA-Memory vs pinned-Mem0 provenance-retention evidence."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = ROOT / "evals/m17_provenance_retention_comparison_receipt_v1.json"
PROBE = ROOT / "evals/m17_provenance_retention_probe_v1.json"
EXPECTED_SOURCE_COMMIT = "5b6a2cb41fd59c7c6c6ec208bc5674bcf29e63fc"
EXPECTED_MEM0_COMMIT = "c427a453a89c5a3fee73cdb2e4c4df6a651e1692"
EXPECTED_SOURCE_FIELDS = ["source_uri", "claim_id", "content_sha256"]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def accepted_source_sha256(path: str) -> str:
    content = subprocess.run(
        ["git", "show", f"{EXPECTED_SOURCE_COMMIT}:{path}"],
        cwd=ROOT,
        check=True,
        capture_output=True,
    ).stdout
    return hashlib.sha256(content).hexdigest()


def validate_source_hashes(receipt: dict[str, Any]) -> list[str]:
    source = receipt["source"]
    checks = [
        (source["probe_script"], source["probe_script_sha256"]),
        (source["ota_adapter_source"], source["ota_adapter_source_sha256"]),
        (source["ota_operations_source"], source["ota_operations_source_sha256"]),
        (source["ota_storage_source"], source["ota_storage_source_sha256"]),
    ]
    errors = [
        f"sha256 mismatch: {Path(path).name}"
        for path, expected in checks
        if accepted_source_sha256(path) != expected
    ]
    if sha256(PROBE) != receipt["artifacts"]["probe_sha256"]:
        errors.append(f"sha256 mismatch: {PROBE.name}")
    return errors


def validate_ota(ota: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for name, expected_status, link_type in (
        ("correction", "superseded", "corrects"),
        ("forget", "forgotten", "forgets"),
    ):
        case = ota[name]
        if not case.get("source_refs_present_before") or not case.get("source_refs_present_after"):
            errors.append(f"OTA {name} source refs missing")
        if not case.get("source_refs_unchanged"):
            errors.append(f"OTA {name} source refs changed")
        if case.get("target_review_status") != expected_status:
            errors.append(f"OTA {name} review status mismatch")
        if case.get("expected_review_status") != expected_status:
            errors.append(f"OTA {name} expected status mismatch")
        if case.get("lifecycle_link_type") != link_type or case.get("lifecycle_link_count") != 1:
            errors.append(f"OTA {name} lifecycle link mismatch")
        if not case.get("inactive_target_excluded_from_recall"):
            errors.append(f"OTA {name} inactive target remained recallable")
    return errors


def validate_mem0(mem0: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if not mem0.get("active_source_metadata_before_update"):
        errors.append("Mem0 active source metadata missing before update")
    if not mem0.get("active_source_metadata_after_update"):
        errors.append("Mem0 active source metadata missing after update")
    if mem0.get("record_available_after_delete"):
        errors.append("Mem0 deleted record unexpectedly remains active")
    if mem0.get("history_events") != ["ADD", "UPDATE", "DELETE"]:
        errors.append("Mem0 history event sequence mismatch")
    if mem0.get("history_retains_arbitrary_source_fields"):
        errors.append("Mem0 history unexpectedly retains probed arbitrary source fields")
    if not mem0.get("history_retains_actor_or_role_fields"):
        errors.append("Mem0 history lost actor/role fields")
    return errors


def validate() -> list[str]:
    receipt, probe = read_json(RECEIPT), read_json(PROBE)
    errors: list[str] = []
    if receipt.get("version") != "m17-provenance-retention-comparison-receipt-v1":
        errors.append("unexpected receipt version")
    if receipt.get("source", {}).get("commit") != EXPECTED_SOURCE_COMMIT:
        errors.append("unexpected OTA source commit")
    if probe.get("mem0_commit") != EXPECTED_MEM0_COMMIT or probe.get("mem0_version") != "2.0.18":
        errors.append("unexpected Mem0 identity")
    if probe.get("source_fields") != EXPECTED_SOURCE_FIELDS or receipt.get("source_fields") != EXPECTED_SOURCE_FIELDS:
        errors.append("source-field fixture mismatch")
    if receipt.get("competitor", {}).get("commit") != EXPECTED_MEM0_COMMIT:
        errors.append("receipt competitor commit mismatch")
    if probe.get("ota_memory") != receipt.get("ota_memory"):
        errors.append("OTA probe/receipt mismatch")
    if probe.get("mem0_oss") != receipt.get("mem0_oss"):
        errors.append("Mem0 probe/receipt mismatch")
    errors.extend(validate_source_hashes(receipt))
    errors.extend(validate_ota(probe["ota_memory"]))
    errors.extend(validate_mem0(probe["mem0_oss"]))
    return errors


def main() -> None:
    errors = validate()
    if errors:
        raise SystemExit("M17 provenance-retention comparison invalid: " + "; ".join(errors))
    print("M17 provenance-retention comparison valid: OTA source refs retained across correction/forget; pinned Mem0 active metadata retained but probed delete history omits arbitrary source fields")


if __name__ == "__main__":
    main()
