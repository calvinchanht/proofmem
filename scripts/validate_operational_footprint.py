#!/usr/bin/env python3
"""Validate the public-neutral operational-footprint receipt offline."""
from __future__ import annotations

import hashlib
import json
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "evals" / "operational_footprint_v1.json"
EXPECTED_COUNTS = {"ota_memory": 0, "graphiti_oss": 7, "mem0_oss": 8, "letta_oss": 69}
EXPECTED_PINS = {
    "graphiti_oss": ("getzep/graphiti", "0.29.3", "021d3a57d511f21b10adaf7fa923bd5c1fce5e9d", "b7f73e12b6a397465579df63c07c79dd2021cf1e", "ebc4891414a5e2a3677b602551715a5fa307519739f7da1bd686c603b472d624"),
    "mem0_oss": ("mem0ai/mem0", "2.0.18", "c427a453a89c5a3fee73cdb2e4c4df6a651e1692", "a5c7228ce2a59c2391b4e0e22dfe7463bff8c4f9", "612a53df4d8f1fb2dc3131baa33905f473f04371385bb58ff06cd4672dafa7d4"),
    "letta_oss": ("letta-ai/letta", "0.16.8", "1131535716e8a31c9a437f8695e25ac98f203a24", "8d53781fa7c433a2071b578fcbae67b68063fa10", "ba86147a334a4900962b260d1912e263e011e8698377327b9f1a8fd943540c3e"),
}

def normalized_text_bytes(raw: bytes) -> bytes:
    text = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    return text.encode("utf-8")


def audited_pyproject_sha256(current: bytes) -> str:
    """Validate exact approved export metadata, then identify the dated snapshot.

    The original receipt stays historical. This explicit hash pair records the
    packaging-only delta without reconstructing obsolete package/extra names.
    A changed current file must receive a separate review, not pass as audited.
    """
    canonical = normalized_text_bytes(current)
    if hashlib.sha256(canonical).hexdigest() != (
        "91dfcae5f13ea69034ca2c0ec82c89c102c2abc5b333e810cca1b36a79f3b999"
    ):
        raise ValueError("ProofMem package metadata drifted")
    return "19c195eb3dec17810e6acfd3ebc9d0877998a2869a1f0a514e3a88bbe4c3c03c"


def validate() -> dict[str, object]:
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    if report["version"] != "public-operational-footprint-v1":
        raise ValueError("operational footprint version drifted")
    raw = (ROOT / "pyproject.toml").read_bytes()
    canonical = normalized_text_bytes(raw)
    project = tomllib.loads(canonical.decode("utf-8"))["project"]
    if list(project.get("dependencies", []) or []):
        raise ValueError("public package gained mandatory runtime dependencies")
    ota = report["ota"]
    if ota["mandatory_direct_dependency_count"] != 0:
        raise ValueError("OTA dependency count drifted")
    if ota["current_pyproject_sha256"] != audited_pyproject_sha256(canonical):
        raise ValueError("public pyproject bytes changed; regenerate the receipt")
    counts = report["comparison"]["mandatory_direct_dependency_counts"]
    if counts != EXPECTED_COUNTS:
        raise ValueError(f"dependency counts drifted: {counts}")
    for key, expected in EXPECTED_PINS.items():
        row = report["comparators"][key]
        actual = (row["repository"], row["version"], row["commit"], row["tree"], row["pyproject_sha256"])
        if actual != expected:
            raise ValueError(f"{key} pinned identity drifted")
    comparison = report["comparison"]
    if comparison["ota_zero_vs_next_smallest_gap"] != 7 or not comparison["comparative_small_mandatory_distribution_surface_supported"]:
        raise ValueError("narrow distribution-surface result drifted")
    if comparison["universal_operational_cost_edge_supported"] or comparison["universal_product_quality_edge_supported"]:
        raise ValueError("operational footprint overclaims cost or quality")
    return report

def main() -> int:
    report = validate()
    c = report["comparison"]["mandatory_direct_dependency_counts"]
    print(f"operational footprint valid: OTA={c['ota_memory']} Graphiti={c['graphiti_oss']} Mem0={c['mem0_oss']} Letta={c['letta_oss']}; universal cost/quality edge=false")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
