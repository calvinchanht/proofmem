"""Validate the M17 pinned-Mem0 oracle-state stratified pilot evidence."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = ROOT / "evals/m17_mem0_oracle_state_pilot_receipt_v1.json"
ROWS = ROOT / "evals/m17_mem0_oracle_state_pilot_rows_v1.jsonl"
SUMMARY = ROOT / "evals/m17_mem0_oracle_state_pilot_summary_v1.json"
BENCHMARK = ROOT / "scripts/benchmark_mem0_memora_oracle_state.py"

EXPECTED_CASES = ["weekly/sales_manager", "monthly/content_writer"]
EXPECTED_SOURCE_COMMIT = "963f195b0d7648d4d07ebafeaaf25e7edd58d8ee"
EXPECTED_MEMORA_COMMIT = "a6493188efc836d6511ed5e4163fe3ba87da30ff"
EXPECTED_MEM0_COMMIT = "c427a453a89c5a3fee73cdb2e4c4df6a651e1692"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_rows() -> list[dict[str, Any]]:
    return [json.loads(line) for line in ROWS.read_text(encoding="utf-8").splitlines() if line]


def close(left: float, right: float) -> bool:
    return math.isclose(float(left), float(right), rel_tol=0.0, abs_tol=1e-12)


def aggregate_rows(rows: list[dict[str, Any]]) -> dict[str, float | int]:
    current_targets = sum(int(row["current_targets"]) for row in rows)
    current_hits = sum(int(row["current_hits"]) for row in rows)
    stale_targets = sum(int(row["stale_targets"]) for row in rows)
    stale_leaks = sum(int(row["stale_leaks"]) for row in rows)
    append_leaks = sum(int(row["append_only_stale_leaks"]) for row in rows)
    return {
        "questions": len(rows),
        "current_targets": current_targets,
        "stale_targets": stale_targets,
        "current_leaf_recall": current_hits / current_targets if current_targets else 1.0,
        "stale_leaf_leakage": stale_leaks / stale_targets if stale_targets else 0.0,
        "append_only_stale_leaf_leakage": append_leaks / stale_targets if stale_targets else 0.0,
        "clean_current_state_rate": sum(bool(row["clean_current_state"]) for row in rows) / len(rows),
        "inactive_records_hidden_rate": sum(bool(row["inactive_records_hidden"]) for row in rows) / len(rows),
    }


def compare_group(expected: dict[str, Any], actual: dict[str, Any], label: str) -> list[str]:
    errors: list[str] = []
    for name, value in expected.items():
        if name not in actual:
            errors.append(f"{label} missing metric: {name}")
        elif isinstance(value, float):
            if not close(value, actual[name]):
                errors.append(f"{label} mismatch: {name}")
        elif value != actual[name]:
            errors.append(f"{label} mismatch: {name}")
    return errors


def validate_identity(receipt: dict[str, Any], summary: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if receipt.get("version") != "m17-mem0-oracle-state-pilot-receipt-v1":
        errors.append("unexpected receipt version")
    if receipt.get("source", {}).get("commit") != EXPECTED_SOURCE_COMMIT:
        errors.append("unexpected OTA source commit")
    if receipt.get("dataset", {}).get("commit") != EXPECTED_MEMORA_COMMIT:
        errors.append("unexpected Memora commit")
    competitor = receipt.get("competitor", {})
    if competitor.get("commit") != EXPECTED_MEM0_COMMIT or competitor.get("version") != "2.0.18":
        errors.append("unexpected Mem0 identity")
    if receipt.get("selected_cases") != EXPECTED_CASES or summary.get("selected_cases") != EXPECTED_CASES:
        errors.append("unexpected selected cases")
    if summary.get("memora_commit") != EXPECTED_MEMORA_COMMIT:
        errors.append("summary Memora commit mismatch")
    if summary.get("mem0_commit") != EXPECTED_MEM0_COMMIT or summary.get("mem0_version") != "2.0.18":
        errors.append("summary Mem0 identity mismatch")
    if summary.get("scope") != receipt.get("scope"):
        errors.append("scope mismatch")
    if summary.get("ingestion") != receipt.get("ingestion"):
        errors.append("ingestion mismatch")
    return errors


def validate_hashes(receipt: dict[str, Any]) -> list[str]:
    hashes = [
        (ROWS, receipt["artifacts"]["rows_sha256"]),
        (SUMMARY, receipt["artifacts"]["summary_sha256"]),
        (BENCHMARK, receipt["source"]["benchmark_script_sha256"]),
    ]
    return [f"sha256 mismatch: {path.name}" for path, expected in hashes if sha256(path) != expected]


def validate_metrics(receipt: dict[str, Any], summary: dict[str, Any], rows: list[dict[str, Any]]) -> list[str]:
    overall = aggregate_rows(rows)
    expected_overall = {
        "questions": 20, "current_targets": 103, "stale_targets": 93,
        "current_leaf_recall": 1.0, "stale_leaf_leakage": 0.0,
        "append_only_stale_leaf_leakage": 1.0,
        "clean_current_state_rate": 1.0, "inactive_records_hidden_rate": 1.0,
    }
    expected_ingestion = {
        "persona_period_runs": 2, "source_sessions": 791, "memory_sessions": 310,
        "commits": 314, "synthetic_preconditions": 0, "expiry_forgets": 4,
        "active_records": 56, "inactive_records_hidden": True,
    }
    errors = compare_group(overall, summary["metrics"], "summary overall")
    errors.extend(compare_group(overall, receipt["metrics"], "receipt overall"))
    errors.extend(compare_group(expected_overall, overall, "expected overall"))
    errors.extend(compare_group(expected_ingestion, summary["ingestion"], "expected ingestion"))
    return errors


def validate_rows(rows: list[dict[str, Any]]) -> list[str]:
    errors: list[str] = []
    case_pairs = {(str(row["period"]), str(row["persona"])) for row in rows}
    if case_pairs != {("weekly", "sales_manager"), ("monthly", "content_writer")}:
        errors.append("row case set mismatch")
    if any(int(row["current_hits"]) != int(row["current_targets"]) for row in rows):
        errors.append("one or more rows missed current state")
    if any(int(row["stale_leaks"]) != 0 for row in rows):
        errors.append("one or more rows leaked stale state")
    if not all(bool(row["inactive_records_hidden"]) for row in rows):
        errors.append("one or more rows exposed deleted records")
    return errors


def validate() -> list[str]:
    receipt, summary, rows = read_json(RECEIPT), read_json(SUMMARY), read_rows()
    errors = validate_identity(receipt, summary)
    errors.extend(validate_hashes(receipt))
    errors.extend(validate_metrics(receipt, summary, rows))
    errors.extend(validate_rows(rows))
    return errors


def main() -> None:
    errors = validate()
    if errors:
        raise SystemExit("M17 Mem0 oracle-state pilot evidence invalid: " + "; ".join(errors))
    print("M17 Mem0 oracle-state pilot valid: 20 questions; 103/103 current; 0/93 stale; hashes match")


if __name__ == "__main__":
    main()
