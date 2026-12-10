"""Validate the M17 OTA-Memory vs pinned-Graphiti boundary comparison evidence."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = ROOT / "evals/m17_graphiti_boundary_comparison_receipt_v1.json"
PROBE = ROOT / "evals/m17_graphiti_mcp_boundaries_probe_v1.json"
OWNER = ROOT / "evals/m17_owner_boundary_comparison_receipt_v1.json"
PROVENANCE = ROOT / "evals/m17_provenance_retention_comparison_receipt_v1.json"
EXPECTED_GRAPHITI_COMMIT = "021d3a57d511f21b10adaf7fa923bd5c1fce5e9d"
EXPECTED_GRAPHITI_TREE = "b7f73e12b6a397465579df63c07c79dd2021cf1e"
EXPECTED_PROBE_SOURCE = "40660d6bbbd232ff75fab64f5ce8c59c12e83084"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def validate_hashes(receipt: dict[str, Any]) -> list[str]:
    artifacts = receipt["artifacts"]
    source = receipt["source"]
    checks = [
        (PROBE, artifacts["graphiti_probe_sha256"]),
        (OWNER, artifacts["ota_owner_boundary_receipt_sha256"]),
        (PROVENANCE, artifacts["ota_provenance_receipt_sha256"]),
        (ROOT / source["probe_script"], source["probe_script_sha256"]),
    ]
    return [
        f"sha256 mismatch: {path.name}"
        for path, expected in checks
        if sha256(path) != expected
    ]


def validate_graphiti_identity(receipt: dict[str, Any], probe: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    identity = probe.get("graphiti", {})
    expected = receipt.get("graphiti_oss", {})
    if identity.get("commit") != EXPECTED_GRAPHITI_COMMIT:
        errors.append("unexpected Graphiti commit")
    if identity.get("tree") != EXPECTED_GRAPHITI_TREE:
        errors.append("unexpected Graphiti tree")
    for key in ("commit", "tree", "version", "mcp_server_version"):
        if identity.get(key) != expected.get(key):
            errors.append(f"Graphiti receipt mismatch: {key}")
    return errors


def validate_graphiti_mcp(probe: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    mcp = probe["mcp"]
    if not mcp.get("all_group_selector_tools_expose_partition_parameter"):
        errors.append("Graphiti group selectors not exposed as expected")
    if not mcp.get("all_direct_uuid_tools_lack_group_or_principal_parameter"):
        errors.append("Graphiti direct UUID boundary changed")
    for name, item in mcp.get("direct_uuid_tools", {}).items():
        if item.get("has_group_or_principal_parameter"):
            errors.append(f"Graphiti direct UUID tool gained principal selector: {name}")
    return errors


def validate_graphiti_core(probe: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    core = probe["core"]
    required = (
        "add_episode_accepts_group_id",
        "supplied_group_id_can_select_database_via_driver_clone",
        "remove_episode_deletes_edges",
        "remove_episode_deletes_episode",
        "remove_episode_deletes_nodes",
    )
    errors.extend(f"Graphiti core probe false: {key}" for key in required if not core.get(key))
    upstream = core.get("upstream_remove_episode_test", {})
    if not upstream.get("calls_remove_episode"):
        errors.append("Graphiti upstream fixture does not call remove_episode")
    if not upstream.get("asserts_zero_nodes_and_edges_after_remove"):
        errors.append("Graphiti upstream removal assertion changed")
    return errors


def validate_graphiti_provenance(probe: dict[str, Any]) -> list[str]:
    surface = probe["provenance_temporal_surface"]
    required = (
        "episodic_source_fields_present",
        "edge_episode_and_temporal_fields_present",
        "node_group_id_present",
    )
    return [f"Graphiti provenance probe false: {key}" for key in required if not surface.get(key)]


def validate_ota_evidence(owner: dict[str, Any], provenance: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    owner_diff = owner["measured_differences"]
    if owner_diff.get("ota_provider_can_choose_owner_agent_id") is not False:
        errors.append("OTA owner selector boundary changed")
    if [owner_diff.get(key) for key in (
        "ota_cross_owner_attempts", "ota_cross_owner_fail_closed", "ota_cross_owner_leakage",
    )] != [12, 12, 0]:
        errors.append("OTA representative owner evidence changed")
    prov_diff = provenance["measured_differences"]
    required = (
        "ota_correction_explicit_link",
        "ota_correction_source_refs_retained",
        "ota_forget_explicit_link",
        "ota_forget_source_refs_retained",
        "ota_inactive_targets_excluded_from_recall",
    )
    errors.extend(f"OTA provenance evidence false: {key}" for key in required if not prov_diff.get(key))
    return errors


def validate_receipt(receipt: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if receipt.get("version") != "m17-graphiti-boundary-comparison-receipt-v1":
        errors.append("unexpected comparison receipt version")
    if receipt.get("source", {}).get("ota_probe_source_commit") != EXPECTED_PROBE_SOURCE:
        errors.append("unexpected Graphiti probe source commit")
    measured = receipt.get("measured_differences", {})
    expected = {
        "ota_provider_can_choose_owner_agent_id": False,
        "ota_cross_owner_attempts": 12,
        "ota_cross_owner_fail_closed": 12,
        "ota_cross_owner_leakage": 0,
        "ota_correction_source_refs_retained": True,
        "ota_forget_source_refs_retained": True,
        "ota_correction_explicit_link": True,
        "ota_forget_explicit_link": True,
        "ota_inactive_targets_excluded_from_recall": True,
        "graphiti_all_group_selector_tools_expose_partition_parameter": True,
        "graphiti_all_direct_uuid_tools_lack_group_or_principal_parameter": True,
        "graphiti_core_add_episode_accepts_group_id": True,
        "graphiti_supplied_group_id_can_select_database_via_driver_clone": True,
        "graphiti_episodic_source_fields_present": True,
        "graphiti_edge_episode_and_temporal_fields_present": True,
        "graphiti_remove_episode_deletes_episode": True,
        "graphiti_remove_episode_deletes_nodes": True,
        "graphiti_remove_episode_deletes_edges": True,
        "graphiti_upstream_remove_episode_fixture_asserts_zero_nodes_and_edges": True,
    }
    errors.extend(f"comparison receipt mismatch: {key}" for key, value in expected.items() if measured.get(key) != value)
    return errors


def validate() -> list[str]:
    receipt = read_json(RECEIPT)
    probe = read_json(PROBE)
    owner = read_json(OWNER)
    provenance = read_json(PROVENANCE)
    errors = validate_receipt(receipt)
    errors.extend(validate_hashes(receipt))
    errors.extend(validate_graphiti_identity(receipt, probe))
    errors.extend(validate_graphiti_mcp(probe))
    errors.extend(validate_graphiti_core(probe))
    errors.extend(validate_graphiti_provenance(probe))
    errors.extend(validate_ota_evidence(owner, provenance))
    return errors


def main() -> None:
    errors = validate()
    if errors:
        raise SystemExit("M17 Graphiti boundary comparison invalid: " + "; ".join(errors))
    print(
        "M17 Graphiti boundary comparison valid: Graphiti has rich provenance, while "
        "OTA's narrower measured edge is host-owned identity plus provenance-preserving deactivation"
    )


if __name__ == "__main__":
    main()
