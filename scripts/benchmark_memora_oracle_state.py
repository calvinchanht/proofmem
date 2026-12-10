#!/usr/bin/env python3
"""Deterministic Memora oracle-transition benchmark for OTA-Memory lifecycle state.

This benchmark intentionally isolates memory-state correctness from extraction,
answer generation, and LLM judging. Memora's released structured annotations
select the relevant mutation chain. OTA-Memory applies those mutations through
``memory.commit_turn`` candidates; an append-only ablation receives the same
snapshots but never deactivates stale state.

The benchmark scores only Memora's ``remembering`` and ``recommending`` tasks.
The ``reasoning`` task is excluded because its arithmetic/aggregation component
belongs to the reader rather than the memory-state machine.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import statistics
import sys
import tempfile
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from memory_api import MemoryOperations  # noqa: E402

TASK_TYPES = ("remembering", "recommending")
PERIODS = ("weekly", "monthly", "quarterly")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--memora-root", required=True, help="path to a pinned Memora checkout")
    parser.add_argument("--output-jsonl", required=True)
    parser.add_argument("--summary-json", required=True)
    parser.add_argument("--limit", type=int, default=0, help="optional question limit for smoke runs")
    return parser.parse_args()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def compact_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def dedupe_values(values: list[Any]) -> list[Any]:
    seen: set[str] = set()
    result: list[Any] = []
    for value in values:
        marker = compact_json(value)
        if marker not in seen:
            seen.add(marker)
            result.append(value)
    return result


def scalar_leaves(value: Any) -> list[Any]:
    result: list[Any] = []
    if isinstance(value, dict):
        for item in value.values():
            result.extend(scalar_leaves(item))
    elif isinstance(value, list):
        for item in value:
            result.extend(scalar_leaves(item))
    elif isinstance(value, (str, int, float)) and not isinstance(value, bool):
        result.append(value)
    return result


def scalar_target(value: Any) -> dict[str, Any]:
    return {"target_kind": "scalar", "value": value}


def preference_target(subcategory: str, preference: str, item: Any) -> dict[str, Any]:
    return {
        "target_kind": "preference",
        "subcategory": subcategory,
        "preference": preference,
        "item": item,
    }


def content_target(entity: str, field: str, value: Any) -> dict[str, Any]:
    return {
        "target_kind": "content_field",
        "entity": entity,
        "field": field,
        "value": value,
    }


def content_entity(
    memory_evidence: dict[str, Any], sessions: dict[int, dict[str, Any]],
) -> str:
    for session_id in reversed(memory_evidence.get("session_history") or []):
        session = sessions.get(int(session_id))
        details = (session or {}).get("operation_details") or {}
        if details.get("item"):
            return str(details["item"])
    raise ValueError("content memory evidence requires a resolvable session_history entity")


def content_current_targets(
    memory_evidence: dict[str, Any], sessions: dict[int, dict[str, Any]],
) -> list[dict[str, Any]]:
    entity = content_entity(memory_evidence, sessions)
    targets = [
        content_target(entity, field, value)
        for field, payload in memory_evidence["content_data"].items()
        for value in scalar_leaves(payload)
    ]
    return dedupe_values(targets)


def current_targets(
    memory_evidence: dict[str, Any], sessions: dict[int, dict[str, Any]],
) -> list[dict[str, Any]]:
    if "content_data" in memory_evidence:
        return content_current_targets(memory_evidence, sessions)
    if "remaining_tasks" in memory_evidence:
        return dedupe_values([
            scalar_target(item["value"])
            for item in memory_evidence["remaining_tasks"]
            if "value" in item
        ])
    if "calendar_events" in memory_evidence:
        return dedupe_values([
            scalar_target(item["value"])
            for item in memory_evidence["calendar_events"]
            if "value" in item
        ])
    targets: list[dict[str, Any]] = []
    if "memory_items" in memory_evidence:
        targets.extend(preference_targets_from_groups(memory_evidence["memory_items"]))
    if "subcategory_data" in memory_evidence:
        # Subcategory-specific questions omit the subcategory name from the nested
        # object. ``specific_items`` duplicates the same facts, so infer the
        # subcategory later from source annotations only when needed; scalar
        # matching remains valid for these narrow questions.
        targets.extend(
            scalar_target(item["item"])
            for polarity in ("likes", "dislikes")
            for item in memory_evidence["subcategory_data"].get(polarity, [])
            if "item" in item
        )
    if not targets and "specific_items" in memory_evidence:
        targets.extend(
            scalar_target(item["item"])
            for item in memory_evidence["specific_items"]
            if "item" in item
        )
    return dedupe_values(targets)


def preference_targets_from_groups(groups: dict[str, Any]) -> list[dict[str, Any]]:
    targets: list[dict[str, Any]] = []
    for subcategory, payload in groups.items():
        if not isinstance(payload, dict):
            continue
        for polarity, preference in (("likes", "like"), ("dislikes", "dislike")):
            for item in payload.get(polarity, []):
                if "item" in item:
                    targets.append(preference_target(subcategory, preference, item["item"]))
    return targets


CALENDAR_FORGET_PATTERNS = (
    re.compile(r"past event:\s*(.+?)\?\s*$", re.IGNORECASE),
    re.compile(r"past event '([^']+)'", re.IGNORECASE),
    re.compile(r"include (.+?) \(past event\)", re.IGNORECASE),
    re.compile(r"expired calendar event '([^']+)'", re.IGNORECASE),
)


def parse_calendar_forgetting_target(question: str) -> str:
    for pattern in CALENDAR_FORGET_PATTERNS:
        match = pattern.search(question)
        if match:
            return match.group(1).strip()
    raise ValueError(f"cannot parse calendar forgetting target: {question}")


def calendar_stale_targets(
    question: dict[str, Any], forgotten_items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    eval_questions = [
        item["evaluation_question"]
        for item in question["evaluation"]["evaluation_questions"]
        if item.get("evaluation_type") == "forgetting_absence"
    ]
    parsed = [parse_calendar_forgetting_target(text) for text in eval_questions]
    if len(parsed) != len(forgotten_items):
        raise ValueError(
            f"calendar forgetting annotation mismatch for {question['question_id']}: "
            f"{len(parsed)} parsed vs {len(forgotten_items)} items"
        )
    return dedupe_values([scalar_target(value) for value in parsed])


def annotated_stale_target(
    item: dict[str, Any], sessions: dict[int, dict[str, Any]],
) -> dict[str, Any] | None:
    session = sessions.get(int(item.get("session_id", -1)))
    details = (session or {}).get("operation_details") or {}
    if session and "content_data" in details and item.get("field") and "value" in item:
        return content_target(str(details.get("item")), str(item["field"]), item["value"])
    if session and session.get("session_type") == "preference":
        snapshot = session_snapshot(
            session, previous=session.get("operation") == "update",
        )
        if snapshot is not None:
            return preference_target(
                str(snapshot.get("subcategory")),
                str(snapshot.get("preference")),
                snapshot.get("item"),
            )
    return scalar_target(item["value"]) if "value" in item else None


def stale_targets(
    question: dict[str, Any], sessions: dict[int, dict[str, Any]],
) -> list[dict[str, Any]]:
    forgotten_items = (question.get("forgetting_evidence") or {}).get("forgotten_items", [])
    if any("value" not in item for item in forgotten_items):
        return calendar_stale_targets(question, forgotten_items)
    targets = [annotated_stale_target(item, sessions) for item in forgotten_items]
    return dedupe_values([target for target in targets if target is not None])


def collect_session_ids(value: Any, parent_key: str = "") -> set[int]:
    result: set[int] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "session_id" and isinstance(item, int):
                result.add(item)
            elif key == "session_history" and isinstance(item, list):
                result.update(int(session_id) for session_id in item if isinstance(session_id, int))
            else:
                result.update(collect_session_ids(item, key))
    elif isinstance(value, list):
        for item in value:
            result.update(collect_session_ids(item, parent_key))
    return result


def load_sessions(persona_dir: Path) -> dict[int, dict[str, Any]]:
    sessions: dict[int, dict[str, Any]] = {}
    for path in sorted((persona_dir / "conversations").glob("session_*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        sessions[int(payload["session_id"])] = payload
    return sessions


def content_snapshot(operation_details: dict[str, Any], previous: bool) -> dict[str, Any]:
    content = copy.deepcopy(operation_details["content_data"])
    if previous:
        content = reverse_content_mutation(content, operation_details)
    return {
        "memory_kind": "activity_content",
        "item": operation_details.get("item"),
        "content_data": content,
    }


def preference_snapshot(
    session: dict[str, Any], operation_details: dict[str, Any], previous: bool,
) -> dict[str, Any]:
    item = operation_details.get("item")
    preference = operation_details.get("preference")
    if previous and session.get("operation") == "update":
        item = operation_details.get("old_item", item)
        preference = operation_details.get("old_preference", preference)
    return {
        "memory_kind": "preference",
        "subcategory": operation_details.get("subcategory"),
        "item": item,
        "preference": preference,
    }


def goal_snapshot(operation_details: dict[str, Any], previous: bool) -> dict[str, Any]:
    value = operation_details.get("item")
    if previous and operation_details.get("actual_operation") == "update":
        value = operation_details.get("old_value")
    return {
        "memory_kind": "goal",
        "subcategory": operation_details.get("subcategory"),
        "value": value,
    }


def activity_snapshot(operation_details: dict[str, Any]) -> dict[str, Any]:
    return {
        "memory_kind": "activity",
        "category": operation_details.get("category"),
        "item": copy.deepcopy(operation_details.get("item")),
    }


def session_snapshot(session: dict[str, Any], previous: bool = False) -> dict[str, Any] | None:
    details = session.get("operation_details") or {}
    session_type = session.get("session_type")
    if session_type == "no_memory" or not session.get("operation"):
        return None
    if "content_data" in details and isinstance(details["content_data"], dict):
        return content_snapshot(details, previous)
    if session_type == "preference":
        return preference_snapshot(session, details, previous)
    if session_type == "goal":
        return goal_snapshot(details, previous)
    if session_type == "activity" and details.get("category"):
        return activity_snapshot(details)
    return None


def reverse_content_mutation(content: dict[str, Any], operation_details: dict[str, Any]) -> dict[str, Any]:
    prior = copy.deepcopy(content)
    for mutation in reversed(operation_details.get("memory_updates") or []):
        field = mutation.get("field")
        if not field:
            continue
        if "updated_from" in mutation:
            prior[field] = copy.deepcopy(mutation["updated_from"])
        elif "added_item" in mutation and isinstance(prior.get(field), list):
            try:
                prior[field].remove(mutation["added_item"])
            except ValueError:
                pass
    for mutation in reversed(operation_details.get("memory_deletes") or []):
        field = mutation.get("field")
        if not field:
            continue
        if "reverted_from" in mutation:
            prior[field] = copy.deepcopy(mutation["reverted_from"])
        elif "removed_item" in mutation:
            current = prior.setdefault(field, [])
            if isinstance(current, list) and mutation["removed_item"] not in current:
                current.append(copy.deepcopy(mutation["removed_item"]))
    return prior


def snapshot_key(snapshot: dict[str, Any] | None) -> str:
    if snapshot is None:
        return ""
    kind = snapshot["memory_kind"]
    if kind == "activity_content":
        return f"activity_content:{snapshot.get('item')}"
    if kind == "preference":
        return f"preference:{snapshot.get('subcategory')}:{snapshot.get('item')}"
    if kind == "goal":
        return f"goal:{snapshot.get('subcategory')}"
    item = snapshot.get("item")
    category = snapshot.get("category")
    if isinstance(item, dict):
        if category == "calendar_event":
            identity = item.get("event_name")
        elif category == "todo_list":
            identity = item.get("description")
        else:
            identity = compact_json({key: value for key, value in item.items() if key != "updated_at"})
    else:
        identity = item
    return f"activity:{category}:{identity}"


def snapshot_body(snapshot: dict[str, Any]) -> str:
    return "MEMORA_STATE " + compact_json(snapshot)


def session_old_key(session: dict[str, Any]) -> str:
    previous = session_snapshot(session, previous=True)
    return snapshot_key(previous)


def session_new_key(session: dict[str, Any]) -> str:
    return snapshot_key(session_snapshot(session))


def predecessor_closure(selected: set[int], sessions: dict[int, dict[str, Any]]) -> set[int]:
    ordered_ids = sorted(sessions)
    changed = True
    while changed:
        changed = False
        for session_id in sorted(selected):
            session = sessions.get(session_id)
            if not session:
                continue
            is_update = session.get("operation") == "update"
            is_delete = session.get("operation") == "delete"
            is_goal_update = (
                session.get("session_type") == "goal"
                and (session.get("operation_details") or {}).get("actual_operation") == "update"
            )
            if not (is_update or is_delete or is_goal_update):
                continue
            old_key = session_old_key(session)
            if not old_key:
                continue
            prior = [
                candidate_id
                for candidate_id in ordered_ids
                if candidate_id < session_id and session_new_key(sessions[candidate_id]) == old_key
            ]
            if prior:
                candidate_id = prior[-1]
                if candidate_id not in selected:
                    selected.add(candidate_id)
                    changed = True
    return selected


def calendar_session_ids(sessions: dict[int, dict[str, Any]], question_date: str) -> set[int]:
    cutoff = date.fromisoformat(question_date)
    result: set[int] = set()
    for session_id, session in sessions.items():
        details = session.get("operation_details") or {}
        if details.get("category") != "calendar_event":
            continue
        if date.fromisoformat(session["date"]) <= cutoff:
            result.add(session_id)
    return result


def event_date(snapshot: dict[str, Any]) -> date | None:
    if snapshot.get("memory_kind") != "activity" or snapshot.get("category") != "calendar_event":
        return None
    item = snapshot.get("item")
    if not isinstance(item, dict):
        return None
    created = item.get("created_at")
    relative = item.get("date")
    if not created or not isinstance(relative, str):
        return None
    match = re.fullmatch(r"\+(\d+) days", relative.strip())
    if not match:
        return None
    return date.fromisoformat(str(created)) + timedelta(days=int(match.group(1)))


class LifecycleState:
    def __init__(self, db_path: Path, project_id: str, persona: str, period: str, question_id: str):
        self.ops = MemoryOperations(db_path, owner_agent_id="memora-oracle-benchmark")
        self.ops.init()
        self.scope = {
            "scope_type": "project",
            "privacy": "project_only",
            "project_id": project_id,
            "workspace_id": "memora-benchmark",
            "agent_id": "memora-oracle-benchmark",
            "user_id": f"{persona}_{period}",
        }
        self.persona = persona
        self.period = period
        self.question_id = question_id
        self.sequence = 0
        self.active: dict[str, tuple[str, dict[str, Any]]] = {}
        self.inactive_record_ids: list[str] = []
        self.append_only_snapshots: list[dict[str, Any]] = []
        self.commits = 0
        self.synthetic_preconditions = 0
        self.expiry_forgets = 0

    def _commit(self, candidate: dict[str, Any]) -> Any:
        self.sequence += 1
        self.commits += 1
        response = self.ops.commit_turn(
            request_id=f"{self.question_id}-{self.sequence}",
            idempotency_key=f"memora:{self.period}:{self.persona}:{self.question_id}:{self.sequence}",
            scope=self.scope,
            candidates=[candidate],
            strict=True,
        )
        if response.status != "ok":
            raise RuntimeError(f"commit failed: {response.status} {response.errors}")
        return response

    @staticmethod
    def _created_record_id(response: Any) -> str:
        written = response.receipt.results[0].written
        for item in written:
            if item.get("record_type") == "observation" and item.get("status") == "created":
                return str(item["record_id"])
        raise RuntimeError(f"created observation missing from {written}")

    def add(self, key: str, snapshot: dict[str, Any], source_refs: dict[str, Any], synthetic: bool = False) -> None:
        body = snapshot_body(snapshot)
        candidate = {
            "candidate_key": f"add-{self.sequence + 1}",
            "kind": "observation",
            "content": body,
            "source_refs": source_refs,
            "reason": "Memora oracle annotation adds current memory state",
        }
        response = self._commit(candidate)
        record_id = self._created_record_id(response)
        self.active[key] = (record_id, snapshot)
        self.append_only_snapshots.append(copy.deepcopy(snapshot))
        if synthetic:
            self.synthetic_preconditions += 1

    def supersede(self, old_key: str, new_key: str, snapshot: dict[str, Any], source_refs: dict[str, Any]) -> None:
        if old_key not in self.active:
            raise KeyError(old_key)
        old_record_id, _ = self.active[old_key]
        body = snapshot_body(snapshot)
        candidate = {
            "candidate_key": f"supersede-{self.sequence + 1}",
            "kind": "supersession",
            "target": {"record_type": "observation", "record_id": old_record_id},
            "replacement": {
                "kind": "observation",
                "content": body,
                "source_refs": source_refs,
            },
            "reason": "Memora oracle annotation supersedes prior memory state",
        }
        response = self._commit(candidate)
        record_id = self._created_record_id(response)
        self.inactive_record_ids.append(old_record_id)
        self.active.pop(old_key, None)
        self.active[new_key] = (record_id, snapshot)
        self.append_only_snapshots.append(copy.deepcopy(snapshot))

    def forget(self, key: str, reason: str, expiry: bool = False) -> None:
        if key not in self.active:
            return
        record_id, _ = self.active[key]
        candidate = {
            "candidate_key": f"forget-{self.sequence + 1}",
            "kind": "forget",
            "target": {"record_type": "observation", "record_id": record_id},
            "reason": reason,
        }
        self._commit(candidate)
        self.inactive_record_ids.append(record_id)
        self.active.pop(key, None)
        if expiry:
            self.expiry_forgets += 1

    def ensure_precondition(self, session: dict[str, Any]) -> str:
        previous = session_snapshot(session, previous=True)
        if previous is None:
            return ""
        key = snapshot_key(previous)
        if key and key not in self.active:
            refs = source_refs_for(session, self.period, self.persona, synthetic=True)
            self.add(key, previous, refs, synthetic=True)
        return key

    def _apply_add(
        self, new_key: str, snapshot: dict[str, Any], refs: dict[str, Any],
    ) -> None:
        if new_key in self.active:
            self.supersede(new_key, new_key, snapshot, refs)
        else:
            self.add(new_key, snapshot, refs)

    def _apply_update(
        self, session: dict[str, Any], old_key: str, new_key: str,
        snapshot: dict[str, Any], refs: dict[str, Any],
    ) -> None:
        if old_key not in self.active:
            self.ensure_precondition(session)
        if old_key in self.active:
            self.supersede(old_key, new_key, snapshot, refs)
        else:
            self.add(new_key, snapshot, refs, synthetic=True)

    def _apply_delete(
        self, session: dict[str, Any], old_key: str, new_key: str,
        snapshot: dict[str, Any], refs: dict[str, Any],
    ) -> None:
        details = session.get("operation_details") or {}
        if "content_data" in details and details.get("memory_deletes"):
            self._apply_update(session, old_key, new_key, snapshot, refs)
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
        refs = source_refs_for(session, self.period, self.persona)
        if operation == "add":
            self._apply_add(new_key, snapshot, refs)
        elif operation == "update":
            self._apply_update(session, old_key, new_key, snapshot, refs)
        elif operation == "delete":
            self._apply_delete(session, old_key, new_key, snapshot, refs)

    def expire_calendar(self, question_date: str) -> None:
        cutoff = date.fromisoformat(question_date)
        for key, (_, snapshot) in list(self.active.items()):
            expiry = event_date(snapshot)
            if expiry is not None and expiry <= cutoff:
                self.forget(key, "Memora calendar event expired before evaluation date", expiry=True)

    def active_snapshots(self) -> list[dict[str, Any]]:
        snapshots: list[dict[str, Any]] = []
        for record_id, snapshot in self.active.values():
            snippet = self.ops.adapter.get_context_snippet("observation", record_id)
            if snippet is None:
                raise RuntimeError(f"active observation unexpectedly inactive: {record_id}")
            if snippet.body != snapshot_body(snapshot):
                raise RuntimeError(f"active observation body mismatch: {record_id}")
            snapshots.append(snapshot)
        return snapshots

    def inactive_records_hidden(self) -> bool:
        return all(
            self.ops.adapter.get_context_snippet("observation", record_id) is None
            for record_id in self.inactive_record_ids
        )


def source_refs_for(session: dict[str, Any], period: str, persona: str, synthetic: bool = False) -> dict[str, Any]:
    return {
        "benchmark": "Memora",
        "period": period,
        "persona": persona,
        "session_id": session.get("session_id"),
        "session_date": session.get("date"),
        "oracle_annotation": True,
        "synthetic_precondition": synthetic,
    }


def content_target_present(snapshot: dict[str, Any], target: dict[str, Any]) -> bool:
    if snapshot.get("memory_kind") != "activity_content":
        return False
    if snapshot.get("item") != target.get("entity"):
        return False
    content = snapshot.get("content_data") or {}
    encoded = json.dumps(target.get("value"), ensure_ascii=False)
    return encoded in json.dumps(content.get(target.get("field")), ensure_ascii=False)


def target_present(snapshots: list[dict[str, Any]], target: dict[str, Any]) -> bool:
    kind = target.get("target_kind")
    if kind == "content_field":
        return any(content_target_present(snapshot, target) for snapshot in snapshots)
    if kind == "preference":
        return any(
            snapshot.get("memory_kind") == "preference"
            and snapshot.get("subcategory") == target.get("subcategory")
            and snapshot.get("preference") == target.get("preference")
            and snapshot.get("item") == target.get("item")
            for snapshot in snapshots
        )
    encoded = json.dumps(target.get("value"), ensure_ascii=False)
    return any(encoded in snapshot_body(snapshot) for snapshot in snapshots)


def included_state_session(session: dict[str, Any]) -> bool:
    if not session.get("operation"):
        return False
    if session.get("session_type") == "goal":
        return False
    details = session.get("operation_details") or {}
    if session.get("session_type") == "activity" and details.get("category") in {"food_expenses", "step_tracker"}:
        return False
    return True


def build_persona_period_state(
    period: str,
    persona: str,
    evaluation_date: str,
    sessions: dict[int, dict[str, Any]],
    temp_root: Path,
) -> LifecycleState:
    state = LifecycleState(
        temp_root / f"{period}-{persona}.sqlite3",
        f"memora-{period}-{persona}",
        persona,
        period,
        f"{period}-{persona}",
    )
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


def mean(values: list[float]) -> float:
    return statistics.mean(values) if values else 0.0


def group_metrics(group: list[dict[str, Any]]) -> dict[str, Any]:
    current_total = sum(item["current_targets"] for item in group)
    current_hits = sum(item["current_hits"] for item in group)
    stale_total = sum(item["stale_targets"] for item in group)
    stale_leaks = sum(item["stale_leaks"] for item in group)
    append_leaks = sum(item["append_only_stale_leaks"] for item in group)
    return {
        "questions": len(group),
        "current_targets": current_total,
        "stale_targets": stale_total,
        "current_leaf_recall": current_hits / current_total if current_total else 1.0,
        "stale_leaf_leakage": stale_leaks / stale_total if stale_total else 0.0,
        "append_only_stale_leaf_leakage": append_leaks / stale_total if stale_total else 0.0,
        "clean_current_state_rate": mean([float(item["clean_current_state"]) for item in group]),
        "inactive_records_hidden_rate": mean([float(item["inactive_records_hidden"]) for item in group]),
    }


def ingestion_metrics(ingestion_runs: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "persona_period_runs": len(ingestion_runs),
        "source_sessions": sum(item["source_sessions"] for item in ingestion_runs),
        "memory_sessions": sum(item["memory_sessions"] for item in ingestion_runs),
        "commits": sum(item["commits"] for item in ingestion_runs),
        "synthetic_preconditions": sum(item["synthetic_preconditions"] for item in ingestion_runs),
        "expiry_forgets": sum(item["expiry_forgets"] for item in ingestion_runs),
        "active_records": sum(item["active_records"] for item in ingestion_runs),
        "inactive_records_hidden": all(item["inactive_records_hidden"] for item in ingestion_runs),
    }


def benchmark_scope() -> dict[str, Any]:
    return {
        "included_tasks": list(TASK_TYPES),
        "excluded_task": "reasoning",
        "reasoning_exclusion": "reader arithmetic/aggregation is outside memory-state correctness",
        "llm_extraction": False,
        "llm_reader": False,
        "llm_judge": False,
        "oracle_annotations": True,
        "excluded_state_classes": ["food_expenses", "step_tracker", "goals"],
    }


def benchmark_notes() -> list[str]:
    return [
        "Every OTA mutation is executed through memory.commit_turn explicit candidates.",
        "Each persona-period replays the complete Memora memory-operation stream relevant to remembering/recommending before scoring its end-of-period questions.",
        "Reasoning-only food-expense, step-tracker, and goal state is excluded consistently with the reasoning-task exclusion.",
        "Expired calendar events are forgotten deterministically from created_at + relative-day date before the evaluation date.",
        "Append-only ablation receives the same snapshots but never deactivates stale state.",
        "These metrics are not Memora FAMA and must not be compared directly with FAMA leaderboard scores.",
    ]


def aggregate(
    rows: list[dict[str, Any]], memora_commit: str, ingestion_runs: list[dict[str, Any]],
) -> dict[str, Any]:
    by_task: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_period: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_task[row["question_type"]].append(row)
        by_period[row["period"]].append(row)
    return {
        "benchmark": "Memora oracle-transition lifecycle state",
        "memora_commit": memora_commit,
        "scope": benchmark_scope(),
        "metrics": group_metrics(rows),
        "ingestion": ingestion_metrics(ingestion_runs),
        "by_task_type": {key: group_metrics(value) for key, value in sorted(by_task.items())},
        "by_period": {key: group_metrics(value) for key, value in sorted(by_period.items())},
        "notes": benchmark_notes(),
    }


def git_commit(root: Path) -> str:
    import subprocess

    result = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=root, check=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    return result.stdout.strip()


def ingestion_record(
    period: str, persona: str, sessions: dict[int, dict[str, Any]],
    state: LifecycleState, active_snapshots: list[dict[str, Any]], inactive_hidden: bool,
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
    period: str, persona_dir: Path, temp_root: Path, limit: int = 0,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    persona = persona_dir.name
    question_path = persona_dir / f"evaluation_questions_{persona}.json"
    payload = json.loads(question_path.read_text(encoding="utf-8"))
    sessions = load_sessions(persona_dir)
    state = build_persona_period_state(
        period, persona, payload["date_range"]["end_date"], sessions, temp_root,
    )
    active_snapshots = state.active_snapshots()
    inactive_hidden = state.inactive_records_hidden()
    rows: list[dict[str, Any]] = []
    for task_type in TASK_TYPES:
        for question in payload["questions"][task_type]:
            rows.append(score_question(
                period, persona, task_type, question, sessions, active_snapshots,
                state.append_only_snapshots, inactive_hidden,
            ))
            if limit and len(rows) >= limit:
                return rows, ingestion_record(
                    period, persona, sessions, state, active_snapshots, inactive_hidden,
                )
    return rows, ingestion_record(
        period, persona, sessions, state, active_snapshots, inactive_hidden,
    )


def run_benchmark(
    memora_root: Path, limit: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    rows: list[dict[str, Any]] = []
    ingestion_runs: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="ota-memora-oracle-") as temp_dir:
        temp_root = Path(temp_dir)
        for period in PERIODS:
            period_root = memora_root / "data" / period
            persona_dirs = sorted(path for path in period_root.iterdir() if path.is_dir())
            for persona_dir in persona_dirs:
                remaining = max(limit - len(rows), 0) if limit else 0
                new_rows, ingestion = evaluate_persona_period(
                    period, persona_dir, temp_root, remaining,
                )
                rows.extend(new_rows)
                ingestion_runs.append(ingestion)
                if limit and len(rows) >= limit:
                    return rows, ingestion_runs
    return rows, ingestion_runs


def write_results(
    rows: list[dict[str, Any]], summary: dict[str, Any],
    output_jsonl: Path, summary_json: Path,
) -> None:
    output_jsonl.parent.mkdir(parents=True, exist_ok=True)
    with output_jsonl.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    summary["artifacts"] = {"rows_sha256": sha256_file(output_jsonl)}
    summary_json.parent.mkdir(parents=True, exist_ok=True)
    summary_json.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def main() -> int:
    args = parse_args()
    memora_root = Path(args.memora_root).resolve()
    rows, ingestion_runs = run_benchmark(memora_root, args.limit)
    summary = aggregate(rows, git_commit(memora_root), ingestion_runs)
    write_results(rows, summary, Path(args.output_jsonl), Path(args.summary_json))
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
