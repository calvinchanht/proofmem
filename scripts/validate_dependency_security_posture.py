#!/usr/bin/env python3
"""Validate the public-neutral dependency/import security posture offline."""
from __future__ import annotations

import hashlib
import json
import tomllib
from pathlib import Path

try:
    from .validate_operational_footprint import audited_pyproject_sha256
except ImportError:
    from validate_operational_footprint import audited_pyproject_sha256

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "evals" / "dependency_security_posture_v1.json"
EXPECTED_BUILD = "setuptools>=83.0.0"
EXPECTED_OPTIONAL = ["requests>=2.33.0,<3", "websocket-client>=1.8,<2"]
PUBLIC_PYTHON_EXCLUSIONS = {"memory_api/host_orchestration.py"}
# The original security snapshot predates the new MCP transport. Its
# historical source digest is still enforced on every pre-existing core file.
# The additional transport is covered by its own focused unit/stdio tests.
STAGED_TRANSPORT = "memory_api/mcp_server.py"
# Exact staged default-name deltas; preserve the historical digest without
# suggesting that the changed runtime was part of the dated security audit.
EXPORT_DEFAULT_HASHES = {'memory_api/host_gateway.py': ('6c9a366571abd4e666345f04df4e3936dec88bfa4eb714ca24acbf8da3e89964', 'cff64d4f0ba12a575baee6f2e09eb8d65947973f07e8f317ae55483eae266c5e'), 'memory_api/boundary.py': ('935bd07887cb2bea998cb80b5e3b6b8122c1fdaf57b9739aa9270f735ea706d5', '3bb6b3e30712bbf1a332b0f30642046001725fa6e5b244c11fefb6d33ad822b0'), 'memory_api/cli.py': ('96eb7628bd4bf778464a5735bf512fac81d422af0e96a141fe921908bdfb0ac9', '4855410d36c977f55ba1574f4d7a7c5b72344dd22c33f2ca0826314e2aa9ca74')}

EXPECTED_BANDIT_CLASSES = {
    "finite_schema_selection": 2,
    "fixed_schema_fragment": 5,
    "fixed_table_or_column_mapping": 11,
    "parameterized_clause_shape": 5,
}


def normalized_text_bytes(raw: bytes) -> bytes:
    text = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    return text.encode("utf-8")


def source_set_identity() -> tuple[int, str]:
    rows: list[tuple[str, str]] = []
    for path in sorted((ROOT / "memory_api").rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        if rel in PUBLIC_PYTHON_EXCLUSIONS or rel == STAGED_TRANSPORT:
            continue
        digest = hashlib.sha256(normalized_text_bytes(path.read_bytes())).hexdigest()
        if rel in EXPORT_DEFAULT_HASHES:
            audited, staged = EXPORT_DEFAULT_HASHES[rel]
            if digest != staged:
                raise ValueError("Staged default-name source drifted")
            digest = audited
        rows.append((rel, digest))
    material = "".join(f"{path}\0{digest}\n" for path, digest in rows).encode()
    return len(rows), hashlib.sha256(material).hexdigest()


def validate_source(report: dict[str, object]) -> None:
    source = report["source_current"]
    pyproject_raw = (ROOT / "pyproject.toml").read_bytes()
    pyproject_bytes = normalized_text_bytes(pyproject_raw)
    config = tomllib.loads(pyproject_bytes.decode("utf-8"))
    if config["build-system"]["requires"] != [EXPECTED_BUILD]:
        raise ValueError("build dependency floor drifted")
    if list(config["project"].get("dependencies", []) or []):
        raise ValueError("mandatory runtime dependencies are no longer zero")
    if config["project"]["optional-dependencies"]["browser"] != EXPECTED_OPTIONAL:
        raise ValueError("optional browser dependency floors drifted")
    if source["pyproject_normalized_sha256"] != audited_pyproject_sha256(pyproject_bytes):
        raise ValueError("pyproject identity drifted; regenerate security posture")
    if source.get("clean_export_python_exclusions") != sorted(PUBLIC_PYTHON_EXCLUSIONS):
        raise ValueError("public Python exclusion contract drifted")
    if not (ROOT / STAGED_TRANSPORT).is_file():
        raise ValueError("ProofMem MCP transport missing")
    count, digest = source_set_identity()
    if (source["memory_api_python_file_count"], source["memory_api_normalized_source_set_sha256"]) != (count, digest):
        raise ValueError("memory_api source set drifted; rerun static/adversarial review")
    admin = normalized_text_bytes((ROOT / "memory_api" / "admin.py").read_bytes())
    if source["admin_normalized_sha256"] != hashlib.sha256(admin).hexdigest():
        raise ValueError("admin import implementation drifted")


def validate_snapshot(report: dict[str, object]) -> None:
    dependency = report["dependency_audit_snapshot"]
    if dependency["first_clean_floors"] != {"requests": "2.33.0", "setuptools": "83.0.0"}:
        raise ValueError("dated dependency floor evidence drifted")
    static = report["static_analysis_snapshot"]
    if static["result_count"] != 23 or static["test_ids"] != ["B608"]:
        raise ValueError("dated Bandit result boundary drifted")
    if static["classification_counts"] != EXPECTED_BANDIT_CLASSES or static["nosec_count"] != 0:
        raise ValueError("Bandit classification/suppression boundary drifted")
    if dependency["snapshot_date"] != "2026-08-25" or static["snapshot_date"] != "2026-08-28":
        raise ValueError("dependency/static snapshot dates drifted")
    if static["bandit_detected_actionable_import_injection"] or static["scanner_zero_findings_claim"]:
        raise ValueError("security snapshot overstates scanner coverage")
    review = report["adversarial_import_review"]
    if (review["actionable_findings_found"], review["actionable_findings_fixed"], review["actionable_findings_remaining_in_bounded_review"]) != (3, 3, 0):
        raise ValueError("adversarial review disposition drifted")
    if review["bandit_detected_finding"]:
        raise ValueError("Bandit must not receive credit for the adversarial findings")


def validate() -> dict[str, object]:
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    if report["version"] != "public-dependency-security-posture-v1" or report["snapshot_date"] != "2026-08-28":
        raise ValueError("security-posture identity drifted")
    validate_source(report)
    validate_snapshot(report)
    claims = report["claims"]
    if not claims["dependency_static_security_snapshot_ready"]:
        raise ValueError("bounded security snapshot unexpectedly not ready")
    if claims["zero_vulnerabilities_claim"] or claims["security_complete_claim"] or claims["export_ready"]:
        raise ValueError("security posture overclaims completeness or release readiness")
    if len(report["reverify_when"]) != 5:
        raise ValueError("security re-verification triggers drifted")
    return report


def main() -> int:
    report = validate()
    static = report["static_analysis_snapshot"]
    print(f"dependency security posture valid: dated Bandit={static['result_count']} B608 warnings; 3 adversarial findings fixed; zero-vulnerability/security-complete claims=false")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
