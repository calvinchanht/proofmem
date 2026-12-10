"""Write policy classification for OTA-Memory operations."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PolicyDecision:
    """Decision metadata stored with write audits."""

    write_class: str
    policy_result: str
    reason: str


APPEND_ACTIONS = {"record_source", "record_observation", "record_event", "log_usage_result", "log_release"}
PROJECTION_ACTIONS = {"upsert_project", "upsert_task", "upsert_preference", "promote_observation_to_project", "promote_observation_to_preference", "activate_approved_procedure"}
LINK_ACTIONS = {"link_memory", "conflict_memory", "supersede_memory", "correct", "forget", "resolve_conflict", "link_procedure_candidate", "link_procedure_lifecycle"}
REVIEW_ACTIONS = {"set_review_status", "promote_procedure_candidate", "retire_approved_procedure", "supersede_approved_procedure"}
ADMIN_ACTIONS = {"export_json", "import_json", "backup", "doctor"}
READ_ACTIONS = {"usage_report", "search_context", "get_relevant_context", "get_relevant_context_pack", "list_memory_links", "get_memory_link", "trace_record", "review_queue"}


def classify_action(action: str) -> PolicyDecision:
    """Classify an operation for audit/eval visibility."""
    if action in APPEND_ACTIONS:
        return PolicyDecision("append", "allowed", "append-only memory write")
    if action in PROJECTION_ACTIONS:
        return PolicyDecision("projection", "allowed", "canonical projection update")
    if action in LINK_ACTIONS:
        return PolicyDecision("link", "allowed", "memory relationship write")
    if action in REVIEW_ACTIONS:
        return PolicyDecision("review", "allowed", "review status transition")
    if action in ADMIN_ACTIONS:
        return PolicyDecision("admin", "local_only", "local admin operation")
    if action in READ_ACTIONS:
        return PolicyDecision("read", "allowed", "read-only memory operation")
    return PolicyDecision("unknown", "review", "unclassified write operation")


def requires_review(action: str) -> bool:
    """Return True when an operation should not silently become canonical."""
    return classify_action(action).policy_result == "review"
