#!/usr/bin/env python3
"""Compare Mem0 explicit state mutation against the Memora oracle stream.

This is a component benchmark, not Memora FAMA or Mem0's normal automatic
extraction pipeline. Memora annotations provide the intended mutation. Mem0 is
run with ``infer=False`` so add/update/delete state semantics can be compared
without an LLM extraction confound. Retrieval and answer quality are not scored.
"""

from __future__ import annotations

import argparse
import copy
import importlib
import importlib.metadata
import json
import os
import sys
import tempfile
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(SCRIPT_DIR))

from benchmark_memora_oracle_state import (  # noqa: E402
    PERIODS,
    TASK_TYPES,
    compact_json,
    current_targets,
    event_date,
    git_commit,
    group_metrics,
    included_state_session,
    ingestion_metrics,
    load_sessions,
    session_old_key,
    session_snapshot,
    sha256_file,
    snapshot_body,
    snapshot_key,
    stale_targets,
    target_present,
)

MEM0_EMBEDDER_MODEL = "BAAI/bge-small-en-v1.5"
MEM0_EMBEDDING_DIMS = 384


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--memora-root", required=True, help="path to a pinned Memora checkout")
    parser.add_argument("--mem0-root", required=True, help="path to the pinned Mem0 checkout installed in this environment")
    parser.add_argument("--output-jsonl", required=True)
    parser.add_argument("--summary-json", required=True)
    parser.add_argument("--limit", type=int, default=0, help="optional question limit for smoke runs")
    parser.add_argument(
        "--case",
        action="append",
        default=[],
        metavar="PERIOD/PERSONA",
        help="run only an exact Memora persona-period case; repeat for a stratified subset",
    )
    return parser.parse_args()


def source_metadata(session: dict[str, Any], period: str, persona: str, key: str, synthetic: bool = False) -> dict[str, Any]:
    return {
        "benchmark": "Memora",
        "period": period,
        "persona": persona,
        "session_id": session.get("session_id"),
        "session_date": session.get("date"),
        "memora_key": key,
        "oracle_annotation": True,
        "synthetic_precondition": synthetic,
    }


def _memory_text(record: Any) -> str | None:
    if record is None:
        return None
    if isinstance(record, dict):
        value = record.get("memory")
        return str(value) if value is not None else None
    value = getattr(record, "memory", None)
    return str(value) if value is not None else None


def mem0_config(state_root: Path, period: str, persona: str) -> dict[str, Any]:
    return {
        "vector_store": {
            "provider": "qdrant",
            "config": {
                "collection_name": f"mem0_{period}_{persona}",
                "embedding_model_dims": MEM0_EMBEDDING_DIMS,
                "path": str(state_root / "qdrant"),
            },
        },
        "embedder": {
            "provider": "fastembed",
            "config": {"model": MEM0_EMBEDDER_MODEL, "embedding_dims": MEM0_EMBEDDING_DIMS},
        },
        # Mem0 constructs an LLM client even though infer=False never calls it.
        "llm": {
            "provider": "openai",
            "config": {"model": "gpt-4o-mini", "api_key": "unused-oracle-benchmark"},
        },
        "history_db_path": str(state_root / "history.db"),
    }


class Mem0State:
    def __init__(
        self,
        state_root: Path,
        persona: str,
        period: str,
        memory_factory: Callable[[dict[str, Any]], Any] | None = None,
    ) -> None:
        self.persona = persona
        self.period = period
        self.user_id = f"memora-{period}-{persona}"
        self.active: dict[str, tuple[str, dict[str, Any]]] = {}
        self.deleted_ids: list[str] = []
        self.append_only_snapshots: list[dict[str, Any]] = []
        self.commits = 0
        self.synthetic_preconditions = 0
        self.expiry_forgets = 0
        config = mem0_config(state_root, period, persona)
        if memory_factory is None:
            from mem0 import Memory

            memory_factory = Memory.from_config
        self.memory = memory_factory(config)

    def _metadata(self, session: dict[str, Any], key: str, synthetic: bool = False) -> dict[str, Any]:
        return source_metadata(session, self.period, self.persona, key, synthetic)

    def add(self, key: str, snapshot: dict[str, Any], session: dict[str, Any], synthetic: bool = False) -> None:
        result = self.memory.add(
            snapshot_body(snapshot),
            user_id=self.user_id,
            metadata=self._metadata(session, key, synthetic),
            infer=False,
        )
        written = result.get("results") or []
        if len(written) != 1 or not written[0].get("id"):
            raise RuntimeError(f"Mem0 add did not return one memory id: {result}")
        self.active[key] = (str(written[0]["id"]), snapshot)
        self.append_only_snapshots.append(copy.deepcopy(snapshot))
        self.commits += 1
        if synthetic:
            self.synthetic_preconditions += 1

    def supersede(self, old_key: str, new_key: str, snapshot: dict[str, Any], session: dict[str, Any]) -> None:
        if old_key not in self.active:
            raise KeyError(old_key)
        memory_id, _ = self.active[old_key]
        new_body = snapshot_body(snapshot)
        self.memory.update(memory_id, new_body, metadata=self._metadata(session, new_key))
        self.active.pop(old_key, None)
        self.active[new_key] = (memory_id, snapshot)
        self.append_only_snapshots.append(copy.deepcopy(snapshot))
        self.commits += 1

    def forget(self, key: str, reason: str, expiry: bool = False) -> None:
        if key not in self.active:
            return
        memory_id, _ = self.active.pop(key)
        self.memory.delete(memory_id)
        self.deleted_ids.append(memory_id)
        self.commits += 1
        if expiry:
            self.expiry_forgets += 1

    def ensure_precondition(self, session: dict[str, Any]) -> str:
        previous = session_snapshot(session, previous=True)
        if previous is None:
            return ""
        key = snapshot_key(previous)
        if key and key not in self.active:
            self.add(key, previous, session, synthetic=True)
        return key

    def _apply_add(self, session: dict[str, Any], new_key: str, snapshot: dict[str, Any]) -> None:
        if new_key in self.active:
            self.supersede(new_key, new_key, snapshot, session)
        else:
            self.add(new_key, snapshot, session)

    def _apply_update(self, session: dict[str, Any], old_key: str, new_key: str, snapshot: dict[str, Any]) -> None:
        if old_key not in self.active:
            self.ensure_precondition(session)
        if old_key in self.active:
            self.supersede(old_key, new_key, snapshot, session)
        else:
            self.add(new_key, snapshot, session, synthetic=True)

    def _apply_delete(self, session: dict[str, Any], old_key: str, new_key: str, snapshot: dict[str, Any]) -> None:
        details = session.get("operation_details") or {}
        if "content_data" in details and details.get("memory_deletes"):
            self._apply_update(session, old_key, new_key, snapshot)
            return
        if old_key not in self.active:
            self.ensure_precondition(session)
        self.forget(old_key, "Memora oracle annotation deletes memory state")

    def apply_session(self, session: dict[str, Any]) -> None:
        snapshot = session_snapshot(session)
        if snapshot is None:
            return
        details = session.get("operation_details") or {}
        operation = session.get("operation")
        if session.get("session_type") == "goal" and details.get("actual_operation") == "update":
            operation = "update"
        new_key = snapshot_key(snapshot)
        old_key = session_old_key(session)
        if operation == "add":
            self._apply_add(session, new_key, snapshot)
        elif operation == "update":
            self._apply_update(session, old_key, new_key, snapshot)
        elif operation == "delete":
            self._apply_delete(session, old_key, new_key, snapshot)

    def expire_calendar(self, question_date: str) -> None:
        cutoff = date.fromisoformat(question_date)
        for key, (_, snapshot) in list(self.active.items()):
            expiry = event_date(snapshot)
            if expiry is not None and expiry <= cutoff:
                self.forget(key, "Memora calendar event expired before evaluation date", expiry=True)

    def active_snapshots(self) -> list[dict[str, Any]]:
        snapshots: list[dict[str, Any]] = []
        for memory_id, snapshot in self.active.values():
            current = self.memory.get(memory_id)
            if _memory_text(current) != snapshot_body(snapshot):
                raise RuntimeError(f"active Mem0 memory mismatch: {memory_id}")
            snapshots.append(snapshot)
        return snapshots

    def inactive_records_hidden(self) -> bool:
        return all(self.memory.get(memory_id) is None for memory_id in self.deleted_ids)


def build_persona_period_state(
    period: str,
    persona: str,
    evaluation_date: str,
    sessions: dict[int, dict[str, Any]],
    temp_root: Path,
    memory_factory: Callable[[dict[str, Any]], Any] | None = None,
) -> Mem0State:
    state = Mem0State(temp_root / f"{period}-{persona}", persona, period, memory_factory)
    cutoff = date.fromisoformat(evaluation_date)
    for session_id in sorted(sessions):
        session = sessions[session_id]
        if date.fromisoformat(session["date"]) <= cutoff and included_state_session(session):
            state.apply_session(session)
    state.expire_calendar(evaluation_date)
    return state


def score_question(
    period: str,
    persona: str,
    task_type: str,
    question: dict[str, Any],
    sessions: dict[int, dict[str, Any]],
    active_snapshots: list[dict[str, Any]],
    append_only_snapshots: list[dict[str, Any]],
    inactive_records_hidden: bool,
) -> dict[str, Any]:
    current = current_targets(question.get("memory_evidence") or {}, sessions)
    stale = stale_targets(question, sessions)
    current_hits = [target_present(active_snapshots, target) for target in current]
    stale_leaks = [target_present(active_snapshots, target) for target in stale]
    append_stale_leaks = [target_present(append_only_snapshots, target) for target in stale]
    return {
        "period": period,
        "persona": persona,
        "question_id": question["question_id"],
        "question_type": task_type,
        "current_targets": len(current),
        "current_hits": sum(current_hits),
        "stale_targets": len(stale),
        "stale_leaks": sum(stale_leaks),
        "append_only_stale_leaks": sum(append_stale_leaks),
        "current_leaf_recall": sum(current_hits) / len(current_hits) if current_hits else 1.0,
        "stale_leaf_leakage": sum(stale_leaks) / len(stale_leaks) if stale_leaks else 0.0,
        "append_only_stale_leaf_leakage": (
            sum(append_stale_leaks) / len(append_stale_leaks) if append_stale_leaks else 0.0
        ),
        "clean_current_state": bool(all(current_hits) and not any(stale_leaks)),
        "inactive_records_hidden": inactive_records_hidden,
    }


def ingestion_record(
    period: str,
    persona: str,
    sessions: dict[int, dict[str, Any]],
    state: Mem0State,
    active_snapshots: list[dict[str, Any]],
    inactive_hidden: bool,
) -> dict[str, Any]:
    return {
        "period": period,
        "persona": persona,
        "source_sessions": len(sessions),
        "memory_sessions": sum(1 for session in sessions.values() if included_state_session(session)),
        "commits": state.commits,
        "synthetic_preconditions": state.synthetic_preconditions,
        "expiry_forgets": state.expiry_forgets,
        "active_records": len(active_snapshots),
        "inactive_records_hidden": inactive_hidden,
    }


def evaluate_persona_period(
    period: str,
    persona_dir: Path,
    temp_root: Path,
    limit: int = 0,
    memory_factory: Callable[[dict[str, Any]], Any] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    persona = persona_dir.name
    question_path = persona_dir / f"evaluation_questions_{persona}.json"
    payload = json.loads(question_path.read_text(encoding="utf-8"))
    sessions = load_sessions(persona_dir)
    state = build_persona_period_state(
        period, persona, payload["date_range"]["end_date"], sessions, temp_root, memory_factory,
    )
    active_snapshots = state.active_snapshots()
    inactive_hidden = state.inactive_records_hidden()
    rows: list[dict[str, Any]] = []
    for task_type in TASK_TYPES:
        for question in payload["questions"][task_type]:
            rows.append(score_question(
                period,
                persona,
                task_type,
                question,
                sessions,
                active_snapshots,
                state.append_only_snapshots,
                inactive_hidden,
            ))
            if limit and len(rows) >= limit:
                return rows, ingestion_record(period, persona, sessions, state, active_snapshots, inactive_hidden)
    return rows, ingestion_record(period, persona, sessions, state, active_snapshots, inactive_hidden)


def selected_case_dirs(memora_root: Path, cases: list[str]) -> list[tuple[str, Path]]:
    if not cases:
        return [
            (period, persona_dir)
            for period in PERIODS
            for persona_dir in sorted(
                path for path in (memora_root / "data" / period).iterdir() if path.is_dir()
            )
        ]
    selected: list[tuple[str, Path]] = []
    seen: set[str] = set()
    for case in cases:
        try:
            period, persona = case.split("/", 1)
        except ValueError as exc:
            raise ValueError(f"invalid --case {case!r}; expected PERIOD/PERSONA") from exc
        if period not in PERIODS or not persona:
            raise ValueError(f"invalid --case {case!r}; expected PERIOD/PERSONA")
        normalized = f"{period}/{persona}"
        if normalized in seen:
            continue
        persona_dir = memora_root / "data" / period / persona
        if not persona_dir.is_dir():
            raise ValueError(f"Memora case does not exist: {normalized}")
        seen.add(normalized)
        selected.append((period, persona_dir))
    return selected


def normalized_case_names(memora_root: Path, cases: list[str]) -> list[str]:
    return [f"{period}/{persona_dir.name}" for period, persona_dir in selected_case_dirs(memora_root, cases)]


def run_benchmark(
    memora_root: Path,
    limit: int,
    cases: list[str] | None = None,
    memory_factory: Callable[[dict[str, Any]], Any] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    rows: list[dict[str, Any]] = []
    ingestion_runs: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="mem0-memora-oracle-") as temp_dir:
        temp_root = Path(temp_dir)
        os.environ["MEM0_TELEMETRY"] = "False"
        for period, persona_dir in selected_case_dirs(memora_root, cases or []):
            remaining = max(limit - len(rows), 0) if limit else 0
            new_rows, ingestion = evaluate_persona_period(
                period, persona_dir, temp_root, remaining, memory_factory,
            )
            rows.extend(new_rows)
            ingestion_runs.append(ingestion)
            if limit and len(rows) >= limit:
                return rows, ingestion_runs
    return rows, ingestion_runs



def benchmark_scope() -> dict[str, Any]:
    return {
        "included_tasks": list(TASK_TYPES),
        "excluded_task": "reasoning",
        "memory_inference": False,
        "llm_extraction": False,
        "llm_reader": False,
        "llm_judge": False,
        "oracle_annotations": True,
        "vector_store": "qdrant local path",
        "embedder": "fastembed",
        "embedder_model": MEM0_EMBEDDER_MODEL,
        "embedding_dims": MEM0_EMBEDDING_DIMS,
        "telemetry": False,
    }


def benchmark_notes() -> list[str]:
    return [
        "Memora annotations provide the intended mutation; this does not test Mem0 automatic extraction.",
        "Mem0 add uses infer=False; updates and deletes use the released explicit Memory API.",
        "Local Qdrant and FastEmbed avoid Docker, Ollama, managed vector stores, and LLM calls.",
        "Embedding choice is operational only because scoring inspects current state by record id, not retrieval ranking.",
        "These metrics are not Memora FAMA and must not be compared directly with end-to-end leaderboard scores.",
    ]


def aggregate(
    rows: list[dict[str, Any]],
    memora_commit: str,
    mem0_commit: str,
    mem0_version: str,
    ingestion_runs: list[dict[str, Any]],
    selected_cases: list[str] | None = None,
) -> dict[str, Any]:
    by_task: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_period: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_task[row["question_type"]].append(row)
        by_period[row["period"]].append(row)
    return {
        "benchmark": "Mem0 explicit oracle-transition lifecycle state on Memora",
        "memora_commit": memora_commit,
        "mem0_commit": mem0_commit,
        "mem0_version": mem0_version,
        "selected_cases": selected_cases or ["all"],
        "scope": benchmark_scope(),
        "metrics": group_metrics(rows),
        "ingestion": ingestion_metrics(ingestion_runs),
        "by_task_type": {key: group_metrics(value) for key, value in sorted(by_task.items())},
        "by_period": {key: group_metrics(value) for key, value in sorted(by_period.items())},
        "notes": benchmark_notes(),
    }


def verify_mem0_import(mem0_root: Path) -> str:
    module = importlib.import_module("mem0")
    module_path = Path(module.__file__).resolve()
    if mem0_root.resolve() not in module_path.parents:
        raise RuntimeError(f"imported mem0 from {module_path}, expected under {mem0_root.resolve()}")
    return importlib.metadata.version("mem0ai")


def write_results(rows: list[dict[str, Any]], summary: dict[str, Any], output_jsonl: Path, summary_json: Path) -> None:
    output_jsonl.parent.mkdir(parents=True, exist_ok=True)
    with output_jsonl.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    summary["artifacts"] = {"rows_sha256": sha256_file(output_jsonl)}
    summary_json.parent.mkdir(parents=True, exist_ok=True)
    summary_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> int:
    args = parse_args()
    memora_root = Path(args.memora_root).resolve()
    mem0_root = Path(args.mem0_root).resolve()
    with tempfile.TemporaryDirectory(prefix="mem0-memora-home-") as mem0_home:
        os.environ["MEM0_TELEMETRY"] = "False"
        os.environ["MEM0_DIR"] = mem0_home
        mem0_version = verify_mem0_import(mem0_root)
        selected_cases = normalized_case_names(memora_root, args.case) if args.case else []
        rows, ingestion_runs = run_benchmark(memora_root, args.limit, selected_cases)
    summary = aggregate(
        rows,
        git_commit(memora_root),
        git_commit(mem0_root),
        mem0_version,
        ingestion_runs,
        selected_cases,
    )
    write_results(rows, summary, Path(args.output_jsonl), Path(args.summary_json))
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
