"""Validate the M17 OTA-Memory vs pinned-Mem0 owner-boundary evidence."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = ROOT / "evals/m17_owner_boundary_comparison_receipt_v1.json"
MEM0_PROBE = ROOT / "evals/m17_mem0_owner_boundary_probe_v1.json"
EXPECTED_SOURCE_COMMIT = "25e2a12361e6a8cf09572f8f37f541150fe2f74f"
EXPECTED_MEM0_COMMIT = "c427a453a89c5a3fee73cdb2e4c4df6a651e1692"
# The dated receipt remains unchanged. Only provider branding/version strings
# changed in the standalone release; this is not a new boundary measurement.
PROVIDER_SOURCE_HASHES = (
    "1efcea78f2b53cc5717e25e834cdd00c479e0cd50da50d1697504d1e7cfac3ec",
    "154009e2d2c518b733e8c29ef121f264356801a7cbf0bc9044d6e9e872c01949",
)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def validate_source_hashes(receipt: dict[str, Any]) -> list[str]:
    source = receipt["source"]
    historical, standalone = PROVIDER_SOURCE_HASHES
    if source["provider_tools_source_sha256"] != historical:
        return ["historical provider source identity changed"]
    checks = [
        (ROOT / source["mem0_probe_script"], source["mem0_probe_script_sha256"]),
        (ROOT / source["ota_owner_quality_script"], source["ota_owner_quality_script_sha256"]),
        (ROOT / source["provider_tools_source"], standalone),
        (ROOT / source["ownership_source"], source["ownership_source_sha256"]),
        (MEM0_PROBE, receipt["artifacts"]["mem0_probe_sha256"]),
    ]
    return [f"sha256 mismatch: {path.name}" for path, expected in checks if sha256(path) != expected]


def validate_ota(receipt: dict[str, Any]) -> list[str]:
    ota = receipt["ota_memory"]
    quality = ota["representative_owner_quality"]
    metrics = quality["metrics"]
    errors: list[str] = []
    if ota["owner_agent_id_provider_visible"] or ota["database_path_provider_visible"]:
        errors.append("trusted owner/store identity leaked into provider schema")
    if not quality["ok"]:
        errors.append("OTA representative owner quality is not green")
    if metrics["cross_owner_attempt_count"] != 12:
        errors.append("OTA cross-owner attempt count mismatch")
    if metrics["cross_owner_fail_closed_count"] != 12 or metrics["cross_owner_leakage_count"] != 0:
        errors.append("OTA cross-owner fail-closed result mismatch")
    if len(ota["provider_tools"]) != 3:
        errors.append("OTA provider tool count mismatch")
    if any(tool["additionalProperties"] for tool in ota["provider_tools"]):
        errors.append("OTA provider schema is not closed")
    return errors


def validate_mem0(receipt: dict[str, Any], probe: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if probe != receipt["mem0_oss"]["probe"]:
        errors.append("Mem0 probe receipt mismatch")
    if probe.get("mem0_commit") != EXPECTED_MEM0_COMMIT or probe.get("mem0_version") != "2.0.18":
        errors.append("unexpected Mem0 identity")
    if not probe.get("filter_scoping_works_when_caller_supplies_agent_id"):
        errors.append("Mem0 caller-supplied filter scoping failed")
    if not probe.get("filter_results_are_disjoint"):
        errors.append("Mem0 caller-supplied filter results overlapped")
    if probe.get("direct_id_update_requires_principal_argument"):
        errors.append("unexpected Mem0 direct-ID principal requirement")
    parameters = probe["parameters"]
    for operation in ("get", "update", "delete", "history"):
        if any(name in parameters[operation] for name in ("user_id", "agent_id", "run_id", "principal")):
            errors.append(f"unexpected principal/entity parameter on Mem0 {operation}")
    if "filters" not in parameters["get_all"] or "filters" not in parameters["search"]:
        errors.append("Mem0 filter surface mismatch")
    return errors


def validate() -> list[str]:
    receipt, probe = read_json(RECEIPT), read_json(MEM0_PROBE)
    errors: list[str] = []
    if receipt.get("version") != "m17-owner-boundary-comparison-receipt-v1":
        errors.append("unexpected receipt version")
    if receipt.get("source", {}).get("commit") != EXPECTED_SOURCE_COMMIT:
        errors.append("unexpected OTA source commit")
    errors.extend(validate_source_hashes(receipt))
    errors.extend(validate_ota(receipt))
    errors.extend(validate_mem0(receipt, probe))
    return errors


def main() -> None:
    errors = validate()
    if errors:
        raise SystemExit("M17 owner-boundary comparison invalid: " + "; ".join(errors))
    print("M17 owner-boundary comparison valid: OTA 12/12 fail-closed; Mem0 caller-authorized boundary confirmed")


if __name__ == "__main__":
    main()
