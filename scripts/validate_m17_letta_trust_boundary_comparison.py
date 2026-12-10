"""Validate the M17 OTA-Memory vs pinned-Letta trust-boundary evidence."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = ROOT / "evals/m17_letta_trust_boundary_comparison_receipt_v1.json"
PROBE = ROOT / "evals/m17_letta_trust_boundaries_probe_v1.json"
OWNER = ROOT / "evals/m17_owner_boundary_comparison_receipt_v1.json"
PROVENANCE = ROOT / "evals/m17_provenance_retention_comparison_receipt_v1.json"
EXPECTED_LETTA_COMMIT = "1131535716e8a31c9a437f8695e25ac98f203a24"
EXPECTED_LETTA_TREE = "8d53781fa7c433a2071b578fcbae67b68063fa10"
EXPECTED_LETTA_VERSION = "0.16.8"
EXPECTED_PROBE_SOURCE_COMMIT = "55f3fc99fa12c3023eafc8861d2d09191e0ba30a"
EXPECTED_PROBE_SOURCE_TREE = "3db882d997259a4bc5523db243eadb29b2f86f6e"
EXPECTED_MEASURED = {
    "ota_provider_can_choose_owner_agent_id": False,
    "ota_cross_owner_attempts": 12,
    "ota_cross_owner_fail_closed": 12,
    "ota_cross_owner_leakage": 0,
    "ota_correction_source_refs_retained": True,
    "ota_forget_source_refs_retained": True,
    "ota_correction_explicit_link": True,
    "ota_forget_explicit_link": True,
    "ota_inactive_targets_excluded_from_recall": True,
    "letta_rest_accepts_user_id_header_as_actor_id": True,
    "letta_actor_lookup_uses_requested_actor_or_default": True,
    "letta_all_block_routes_derive_actor_from_header": True,
    "letta_create_assigns_actor_organization": True,
    "letta_update_reads_block_with_actor": True,
    "letta_delete_reads_block_with_actor": True,
    "letta_retrieve_reads_block_with_actor": True,
    "letta_list_applies_organization_access_predicate": True,
    "letta_organization_access_predicate_uses_actor_organization": True,
    "letta_secure_mode_is_optional": True,
    "letta_secure_mode_uses_single_server_password": True,
    "letta_secure_mode_source_binds_password_to_actor_id": False,
    "letta_block_history_records_actor_type_and_id": True,
    "letta_block_history_records_metadata": True,
    "letta_checkpoint_is_explicit_service_method": True,
    "letta_normal_update_calls_checkpoint": False,
    "letta_production_checkpoint_call_site_count": 0,
    "letta_block_history_has_typed_deactivation_status": False,
    "letta_block_history_has_typed_lifecycle_link": False,
    "letta_block_delete_is_hard_delete": True,
    "letta_block_history_cascades_on_block_delete": True,
    "letta_block_delete_preserves_history_tombstone": False,
}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def validate_hashes(receipt: dict[str, Any]) -> list[str]:
    artifacts = receipt["artifacts"]
    source = receipt["source"]
    checks = [
        (PROBE, artifacts["letta_probe_sha256"]),
        (OWNER, artifacts["ota_owner_boundary_receipt_sha256"]),
        (PROVENANCE, artifacts["ota_provenance_receipt_sha256"]),
        (ROOT / source["probe_script"], source["probe_script_sha256"]),
    ]
    return [
        f"sha256 mismatch: {path.name}"
        for path, expected in checks
        if sha256(path) != expected
    ]


def validate_letta_identity(receipt: dict[str, Any], probe: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    actual = probe.get("letta", {})
    expected = receipt.get("letta_oss", {})
    pinned = {
        "commit": EXPECTED_LETTA_COMMIT,
        "tree": EXPECTED_LETTA_TREE,
        "version": EXPECTED_LETTA_VERSION,
    }
    for key, value in pinned.items():
        if actual.get(key) != value:
            errors.append(f"unexpected Letta {key}")
        if expected.get(key) != value:
            errors.append(f"Letta receipt mismatch: {key}")
    return errors


def validate_letta_identity_boundary(probe: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    identity = probe["rest_identity"]
    required_true = (
        "rest_accepts_user_id_header_as_actor_id",
        "actor_lookup_uses_requested_actor_or_default",
        "all_block_routes_derive_actor_from_header",
        "secure_mode_is_optional",
        "secure_mode_uses_single_server_password",
    )
    errors.extend(f"Letta identity probe false: {key}" for key in required_true if not identity.get(key))
    if identity.get("secure_mode_source_binds_password_to_actor_id") is not False:
        errors.append("Letta secure-mode actor binding changed")
    routes = identity.get("block_routes_derive_actor_from_header", {})
    expected_routes = {"list_blocks", "create_block", "modify_block", "delete_block", "retrieve_block"}
    if set(routes) != expected_routes or not all(routes.values()):
        errors.append("Letta block-route actor derivation changed")
    return errors


def validate_letta_organization_scope(probe: dict[str, Any]) -> list[str]:
    scope = probe["organization_scope"]
    required = (
        "create_assigns_actor_organization",
        "update_reads_block_with_actor",
        "delete_reads_block_with_actor",
        "retrieve_reads_block_with_actor",
        "list_applies_organization_access_predicate",
        "list_explicitly_filters_actor_organization",
        "organization_access_predicate_uses_actor_organization",
    )
    return [f"Letta organization-scope probe false: {key}" for key in required if not scope.get(key)]


def validate_letta_lifecycle(probe: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    lifecycle = probe["lifecycle_history"]
    required_true = (
        "checkpoint_is_explicit_service_method",
        "history_records_actor_type_and_id",
        "history_records_block_metadata",
        "history_foreign_key_cascades_on_block_delete",
        "history_comment_says_deleted_with_block",
        "block_delete_is_hard_delete",
    )
    errors.extend(f"Letta lifecycle probe false: {key}" for key in required_true if not lifecycle.get(key))
    required_false = (
        "normal_update_calls_checkpoint",
        "history_has_typed_deactivation_status",
        "history_has_typed_lifecycle_link",
        "block_delete_preserves_history_tombstone",
    )
    errors.extend(f"Letta lifecycle probe true unexpectedly: {key}" for key in required_false if lifecycle.get(key) is not False)
    if lifecycle.get("production_checkpoint_call_site_count") != 0:
        errors.append("Letta production checkpoint call-site count changed")
    if lifecycle.get("production_checkpoint_call_sites") != []:
        errors.append("Letta production checkpoint call sites changed")
    return errors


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
    if receipt.get("version") != "m17-letta-trust-boundary-comparison-receipt-v1":
        errors.append("unexpected comparison receipt version")
    source = receipt.get("source", {})
    if source.get("ota_probe_source_commit") != EXPECTED_PROBE_SOURCE_COMMIT:
        errors.append("unexpected Letta probe source commit")
    if source.get("ota_probe_source_tree") != EXPECTED_PROBE_SOURCE_TREE:
        errors.append("unexpected Letta probe source tree")
    measured = receipt.get("measured_differences", {})
    errors.extend(
        f"comparison receipt mismatch: {key}"
        for key, value in EXPECTED_MEASURED.items()
        if measured.get(key) != value
    )
    return errors


def validate() -> list[str]:
    receipt = read_json(RECEIPT)
    probe = read_json(PROBE)
    owner = read_json(OWNER)
    provenance = read_json(PROVENANCE)
    errors = validate_receipt(receipt)
    errors.extend(validate_hashes(receipt))
    errors.extend(validate_letta_identity(receipt, probe))
    errors.extend(validate_letta_identity_boundary(probe))
    errors.extend(validate_letta_organization_scope(probe))
    errors.extend(validate_letta_lifecycle(probe))
    errors.extend(validate_ota_evidence(owner, provenance))
    return errors


def main() -> None:
    errors = validate()
    if errors:
        raise SystemExit("M17 Letta trust-boundary comparison invalid: " + "; ".join(errors))
    print(
        "M17 Letta trust-boundary comparison valid: Letta has real organization scoping; "
        "OTA's narrower measured edge remains host-owned durable identity plus typed provenance-preserving deactivation"
    )


if __name__ == "__main__":
    main()
