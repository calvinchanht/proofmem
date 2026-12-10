"""Validate the M17 LongMemEval retrieval evidence bundle."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = ROOT / "evals/m17_longmemeval_retrieval_receipt_v1.json"
ROWS = ROOT / "evals/m17_longmemeval_retrieval_rows_v1.jsonl"
SUMMARY = ROOT / "evals/m17_longmemeval_retrieval_summary_v1.json"
BM25 = ROOT / "evals/m17_longmemeval_official_bm25_summary_v1.json"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_rows() -> list[dict[str, Any]]:
    return [json.loads(line) for line in ROWS.read_text(encoding="utf-8").splitlines() if line]


def mean_metrics(rows: list[dict[str, Any]]) -> dict[str, float]:
    names = rows[0]["metrics"] if rows else {}
    return {name: sum(float(row["metrics"][name]) for row in rows) / len(rows) for name in names}


def close(left: float, right: float) -> bool:
    return math.isclose(float(left), float(right), rel_tol=0.0, abs_tol=1e-12)


def validate_hashes(receipt: dict[str, Any]) -> list[str]:
    errors = []
    checks = [
        (ROWS, receipt["ota"]["rows_sha256"]),
        (SUMMARY, receipt["ota"]["summary_sha256"]),
        (BM25, receipt["official_flat_bm25_same_host"]["summary_sha256"]),
    ]
    for path, expected in checks:
        if sha256(path) != expected:
            errors.append(f"sha256 mismatch: {path.name}")
    return errors


def validate_metrics(receipt: dict[str, Any], summary: dict[str, Any], rows: list[dict[str, Any]]) -> list[str]:
    errors = []
    if len(rows) != 419 or summary.get("scored_questions") != 419:
        errors.append("scored cohort must contain 419 questions")
    computed = mean_metrics(rows)
    for name, value in computed.items():
        if not close(value, summary["metrics"][name]):
            errors.append(f"row aggregate mismatch: {name}")
        if not close(value, receipt["ota"]["metrics"][name]):
            errors.append(f"receipt metric mismatch: {name}")
    return errors


def validate_delta(receipt: dict[str, Any], bm25: dict[str, Any]) -> list[str]:
    errors = []
    for name, delta in receipt["delta_ota_minus_bm25_percentage_points"].items():
        expected = (receipt["ota"]["metrics"][name] - bm25["metrics"][name]) * 100
        if not close(delta, round(expected, 6)):
            errors.append(f"BM25 delta mismatch: {name}")
    return errors


def validate() -> list[str]:
    receipt, summary, bm25, rows = read_json(RECEIPT), read_json(SUMMARY), read_json(BM25), read_rows()
    errors = []
    if receipt.get("version") != "m17-longmemeval-retrieval-receipt-v1":
        errors.append("unexpected receipt version")
    if receipt.get("dataset", {}).get("sha256") != "d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442":
        errors.append("unexpected LongMemEval dataset digest")
    if summary.get("skipped") != {"abstention": 30, "no_user_target": 51}:
        errors.append("unexpected LongMemEval skip counts")
    errors.extend(validate_hashes(receipt))
    errors.extend(validate_metrics(receipt, summary, rows))
    errors.extend(validate_delta(receipt, bm25))
    return errors


def main() -> None:
    errors = validate()
    if errors:
        raise SystemExit("M17 LongMemEval retrieval evidence invalid: " + "; ".join(errors))
    print("M17 LongMemEval retrieval evidence valid: 419 questions; hashes and aggregates match")


if __name__ == "__main__":
    main()
