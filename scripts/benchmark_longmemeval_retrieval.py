"""Run a protocol-compatible LongMemEval session-retrieval baseline for OTA-Memory."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
import statistics
import sys
import tempfile
from pathlib import Path
from time import perf_counter
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from memory_api import MemoryOperations  # noqa: E402
from memory_api.adapter_ids import new_id, now_iso
from memory_api.ownership import owned_session
from memory_api.projection_provenance import insert_source
from memory_api.schemas import SourceRef
from memory_api.storage import audit_write, upsert_fts

KS = (1, 3, 5, 10, 30, 50)
REASON = "LongMemEval retrieval-only benchmark session index"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", required=True)
    parser.add_argument("--output-jsonl", required=True)
    parser.add_argument("--summary-json", required=True)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--owner-agent-id", default="longmemeval-benchmark")
    return parser.parse_args()


def session_text(session: list[dict[str, Any]]) -> str:
    return " ".join(str(turn.get("content") or "") for turn in session if turn.get("role") == "user")


def official_session_id(session_id: str, session: list[dict[str, Any]]) -> str:
    user_turns = [turn for turn in session if turn.get("role") == "user"]
    if "answer" in session_id and all(not turn.get("has_answer", False) for turn in user_turns):
        return session_id.replace("answer", "noans")
    return session_id


def session_rows(entry: dict[str, Any]) -> list[tuple[str, str, str]]:
    rows = []
    zipped = zip(entry["haystack_session_ids"], entry["haystack_sessions"], entry["haystack_dates"])
    for session_id, session, timestamp in zipped:
        rows.append((official_session_id(session_id, session), session_text(session), str(timestamp)))
    return rows


def scoreable_reason(entry: dict[str, Any]) -> str:
    if "_abs" in str(entry["question_id"]):
        return "abstention"
    turns = (turn for session in entry["haystack_sessions"] for turn in session)
    if not any(turn.get("role") == "user" and turn.get("has_answer") is True for turn in turns):
        return "no_user_target"
    return ""


def index_rows(memory: MemoryOperations, rows: list[tuple[str, str, str]]) -> None:
    with owned_session(memory.db_path, memory.owner_agent_id) as conn:
        for session_id, body, timestamp in rows:
            source = SourceRef("benchmark", "longmemeval", "benchmark", {"session_id": session_id, "timestamp": timestamp})
            source_id = insert_source(conn, source)
            obs_id = new_id("obs")
            conn.execute(
                "INSERT INTO observations(id, source_id, content, normalized_json, created_at) VALUES (?, ?, ?, '{}', ?)",
                (obs_id, source_id, body, now_iso()),
            )
            upsert_fts(conn, "observation", obs_id, "Observation", body)
            audit_write(conn, "source", source_id, "record_source", "benchmark", REASON)
            audit_write(conn, "observation", obs_id, "record_observation", "benchmark", REASON, source_id)


def ranked_session_ids(memory: MemoryOperations, query: str, limit: int) -> list[str]:
    snippets = memory.search_context(query, limit=limit)
    ranked = []
    for snippet in snippets:
        source = snippet.provenance.get("source", {})
        refs = source.get("external_refs", {}) if isinstance(source, dict) else {}
        session_id = refs.get("session_id") if isinstance(refs, dict) else None
        if session_id:
            ranked.append(str(session_id))
    return ranked


def dcg(relevances: list[int], k: int) -> float:
    values = relevances[:k]
    if not values:
        return 0.0
    total = float(values[0])
    for index, value in enumerate(values[1:], start=2):
        total += float(value) / math.log2(index)
    return total


def retrieval_metrics(ranked: list[str], correct: set[str], k: int) -> dict[str, float]:
    recalled = set(ranked[:k])
    recall_any = float(any(item in recalled for item in correct))
    recall_all = float(all(item in recalled for item in correct))
    actual = dcg([1 if item in correct else 0 for item in ranked], k)
    ideal = dcg([1] * min(len(correct), k), k)
    return {f"recall_any@{k}": recall_any, f"recall_all@{k}": recall_all, f"ndcg_any@{k}": actual / ideal if ideal else 0.0}


def run_entry(entry: dict[str, Any], template: Path, work_db: Path, owner: str) -> dict[str, Any]:
    shutil.copy2(template, work_db)
    memory = MemoryOperations(work_db, owner)
    rows = session_rows(entry)
    start = perf_counter()
    index_rows(memory, rows)
    index_ms = (perf_counter() - start) * 1000.0
    correct = {session_id for session_id, _, _ in rows if "answer" in session_id}
    start = perf_counter()
    ranked = ranked_session_ids(memory, str(entry["question"]), max(KS))
    retrieval_ms = (perf_counter() - start) * 1000.0
    metrics = {}
    for k in KS:
        metrics.update(retrieval_metrics(ranked, correct, k))
    return {
        "question_id": entry["question_id"], "question_type": entry["question_type"],
        "question": entry["question"], "answer_session_ids": entry["answer_session_ids"],
        "ranked_session_ids": ranked, "metrics": metrics,
        "index_ms": round(index_ms, 3), "retrieval_ms": round(retrieval_ms, 3),
        "indexed_sessions": len(rows), "returned_sessions": len(ranked),
    }


def percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, math.ceil(fraction * len(ordered)) - 1)
    return float(ordered[index])


def mean_metrics(results: list[dict[str, Any]]) -> dict[str, float]:
    if not results:
        return {}
    return {
        name: statistics.mean(row["metrics"][name] for row in results)
        for name in results[0]["metrics"]
    }


def latency_summary(results: list[dict[str, Any]], field: str) -> dict[str, float]:
    values = [float(row[field]) for row in results]
    return {
        "p50": statistics.median(values) if values else 0.0,
        "p95": percentile(values, 0.95),
    }


def question_type_summary(results: list[dict[str, Any]]) -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in results:
        groups.setdefault(str(row["question_type"]), []).append(row)
    return {
        name: {
            "questions": len(rows),
            "metrics": mean_metrics(rows),
            "retrieval_latency_ms": latency_summary(rows, "retrieval_ms"),
        }
        for name, rows in sorted(groups.items())
    }


def aggregate(results: list[dict[str, Any]], dataset: Path, digest: str, skipped: dict[str, int]) -> dict[str, Any]:
    return {
        "benchmark": "LongMemEval-S cleaned / official session semantics", "dataset": str(dataset),
        "dataset_sha256": digest, "scored_questions": len(results), "skipped": skipped,
        "metrics": mean_metrics(results), "question_types": question_type_summary(results),
        "retrieval_latency_ms": latency_summary(results, "retrieval_ms"),
        "index_latency_ms": latency_summary(results, "index_ms"),
        "notes": ["retrieval-only benchmark", "sessions indexed as explicit benchmark observations", "no LLM or embedding model used"],
    }


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    args = parse_args()
    dataset = Path(args.dataset)
    entries = json.loads(dataset.read_text(encoding="utf-8"))
    if args.limit > 0:
        entries = entries[: args.limit]
    skipped = {"abstention": 0, "no_user_target": 0}
    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="ota-lme-") as temp_dir:
        template = Path(temp_dir) / "template.sqlite3"
        work_db = Path(temp_dir) / "work.sqlite3"
        MemoryOperations(template, args.owner_agent_id).init()
        with Path(args.output_jsonl).open("w", encoding="utf-8") as output:
            for entry in entries:
                reason = scoreable_reason(entry)
                if reason:
                    skipped[reason] += 1
                    continue
                result = run_entry(entry, template, work_db, args.owner_agent_id)
                results.append(result)
                output.write(json.dumps(result, sort_keys=True) + "\n")
    summary = aggregate(results, dataset, sha256(dataset), skipped)
    Path(args.summary_json).write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
