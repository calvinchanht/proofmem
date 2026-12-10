"""Command-line interface for local OTA-Memory development."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, is_dataclass
from typing import Any, Callable

from .admin import upgrade_migration_ledger
from .migration_repair import repair_windows_checkout_migration_ledger
from .operations import MemoryOperations
from .projection_provenance import coerce_boundary, coerce_source
from .schemas import MemoryBoundary, SourceRef

DEFAULT_DB = ".data/proofmem.sqlite3"
Handler = Callable[[argparse.Namespace], object]


def add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--db", default=DEFAULT_DB)
    parser.add_argument("--reason", default="")
    parser.add_argument("--owner-agent-id", default="")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="memory_api")
    sub = parser.add_subparsers(dest="command", required=True)
    add_common(sub.add_parser("init"))
    add_source(sub)
    add_record_commands(sub)
    add_procedure_commands(sub)
    add_projection_commands(sub)
    add_read_commands(sub)
    add_self_use_commands(sub)
    add_maintenance_commands(sub)
    add_admin_commands(sub)
    return parser


def add_source(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    parser = sub.add_parser("record-source")
    add_source_args(parser)


def add_source_args(parser: argparse.ArgumentParser) -> None:
    add_common(parser)
    parser.add_argument("--kind", default="manual")
    parser.add_argument("--channel", default="local")
    parser.add_argument("--actor", default="local-agent")
    parser.add_argument("--external-refs-json", default="{}")


def add_record_commands(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    observation = sub.add_parser("record-observation")
    add_common(observation)
    observation.add_argument("--content", required=True)
    observation.add_argument("--source-id")
    event = sub.add_parser("record-event")
    add_common(event)
    event.add_argument("--event-type", required=True)
    event.add_argument("--summary", required=True)
    event.add_argument("--source-id")
    add_source_record_commands(sub)
    add_usage_command(sub)


def add_procedure_commands(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    parser = sub.add_parser("record-procedure-candidate")
    add_common(parser)
    parser.add_argument("--name", required=True)
    parser.add_argument("--summary", required=True)
    parser.add_argument("--steps", required=True)
    parser.add_argument("--applicability", default="")
    parser.add_argument("--constraints", default="")
    parser.add_argument("--scope-type", default="project")
    parser.add_argument("--scope-id", default="default")
    parser.add_argument("--authority", default="")
    parser.add_argument("--confidence", default="")
    parser.add_argument("--source-ref", default="")
    parser.add_argument("--tags", default="")
    parser.add_argument("--actor", default="local-agent")
    review = sub.add_parser("review-procedure-candidate")
    review.add_argument("--db", default=DEFAULT_DB)
    review.add_argument("--candidate-id", required=True)
    approve = sub.add_parser("approve-procedure-candidate")
    approve.add_argument("--db", default=DEFAULT_DB)
    approve.add_argument("--candidate-id", required=True)
    approve.add_argument("--reviewed-candidate-digest", required=True)
    approve.add_argument("--actor", required=True)
    approve.add_argument("--reason", required=True)
    approve.add_argument("--procedure-version", required=True)
    add_procedure_lifecycle_commands(sub)


def add_procedure_lifecycle_commands(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    activate = sub.add_parser("activate-approved-procedure")
    activate.add_argument("--db", default=DEFAULT_DB)
    activate.add_argument("--approval-json", required=True)
    lifecycle = sub.add_parser("transition-approved-procedure")
    lifecycle.add_argument("--db", default=DEFAULT_DB)
    lifecycle.add_argument("--procedure-id", required=True)
    lifecycle.add_argument("--expected-approval-digest", required=True)
    lifecycle.add_argument("--target-status", required=True, choices=["retired", "superseded"])
    lifecycle.add_argument("--actor", required=True)
    lifecycle.add_argument("--reason", required=True)
    lifecycle.add_argument("--replacement-procedure-id", default="")
    listed = sub.add_parser("list-approved-procedures")
    listed.add_argument("--db", default=DEFAULT_DB)
    listed.add_argument("--scope-type", default="")
    listed.add_argument("--scope-id", default="")
    listed.add_argument("--limit", type=int, default=50)
    listed.add_argument("--status", choices=["approved", "retired", "superseded", "all"], default="approved")
    get_one = sub.add_parser("get-approved-procedure")
    get_one.add_argument("--db", default=DEFAULT_DB)
    get_one.add_argument("--procedure-id", required=True)


def add_source_record_commands(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    event_source = sub.add_parser("record-event-source")
    add_source_args(event_source)
    event_source.add_argument("--event-type", required=True)
    event_source.add_argument("--summary", required=True)
    obs_source = sub.add_parser("record-observation-source")
    add_source_args(obs_source)
    obs_source.add_argument("--content", required=True)


def add_usage_command(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    usage = sub.add_parser("log-usage")
    add_common(usage)
    usage.add_argument("--result", required=True, choices=["success", "failure", "partial"])
    usage.add_argument("--summary", required=True)
    usage.add_argument("--version", default="")
    usage.add_argument("--job-id", default="")
    usage.add_argument("--feature", default="")
    usage.add_argument("--details-json", default="{}")
    release = sub.add_parser("log-release")
    add_common(release)
    release.add_argument("--version", required=True)
    release.add_argument("--commit", required=True)
    release.add_argument("--status", default="deployed")
    release.add_argument("--summary", required=True)
    release.add_argument("--job-id", default="")
    release.add_argument("--details-json", default="{}")


def add_projection_commands(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    project = sub.add_parser("upsert-project")
    add_common(project)
    project.add_argument("--name", required=True)
    project.add_argument("--summary", default="")
    project.add_argument("--status", default="active")
    task = sub.add_parser("upsert-task")
    add_common(task)
    task.add_argument("--title", required=True)
    task.add_argument("--summary", default="")
    task.add_argument("--status", default="open")
    add_projection_provenance_args(task)
    pref = sub.add_parser("upsert-preference")
    add_common(pref)
    pref.add_argument("--actor", required=True)
    pref.add_argument("--key", required=True)
    pref.add_argument("--value", required=True)
    add_projection_provenance_args(pref)


def add_projection_provenance_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--boundary-json", default="")
    parser.add_argument("--source-json", default="")


def add_read_commands(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    add_search(sub)
    add_usage_report(sub)
    add_link_read_commands(sub)
    for name in ("list-projects", "list-tasks", "list-preferences"):
        parser = sub.add_parser(name)
        add_common(parser)
        if name == "list-preferences":
            parser.add_argument("--actor")
        if name in {"list-tasks", "list-preferences"}:
            parser.add_argument("--boundary-json", default="")
    for name, arg in (("get-project", "--name-or-id"), ("get-task", "--task-id")):
        parser = sub.add_parser(name)
        add_common(parser)
        parser.add_argument(arg, required=True)
        if name == "get-task":
            parser.add_argument("--boundary-json", default="")
    pref = sub.add_parser("get-preference")
    add_common(pref)
    pref.add_argument("--actor", required=True)
    pref.add_argument("--key", required=True)
    pref.add_argument("--boundary-json", default="")


def add_link_read_commands(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    links = sub.add_parser("list-links")
    add_common(links)
    links.add_argument("--record-type", default="")
    links.add_argument("--record-id", default="")
    links.add_argument("--limit", type=int, default=50)
    get = sub.add_parser("get-link")
    add_common(get)
    get.add_argument("--link-id", required=True)
    trace = sub.add_parser("trace-record")
    add_common(trace)
    trace.add_argument("--record-type", required=True)
    trace.add_argument("--record-id", required=True)
    trace.add_argument("--limit", type=int, default=25)
    trace.add_argument("--depth", type=int, default=1)
    trace.add_argument("--format", choices=["json", "markdown"], default="json")
    latest = sub.add_parser("latest-conflict")
    add_common(latest)
    latest.add_argument("--record-type", required=True)
    latest.add_argument("--record-id", required=True)
    queue = sub.add_parser("review-queue")
    add_common(queue)
    queue.add_argument("--status", default="unreviewed")
    queue.add_argument("--limit", type=int, default=50)
    queue.add_argument("--record-type", default="")
    queue.add_argument("--format", choices=["json", "markdown"], default="json")


def add_search(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    search = sub.add_parser("search")
    add_common(search)
    search.add_argument("--query", required=True)
    search.add_argument("--limit", type=int, default=5)
    relevant = sub.add_parser("get-relevant-context")
    add_common(relevant)
    relevant.add_argument("--text", required=True)
    relevant.add_argument("--limit", type=int, default=5)
    pack = sub.add_parser("pack-context")
    add_common(pack)
    pack.add_argument("--text", required=True)
    pack.add_argument("--limit", type=int, default=5)
    pack.add_argument("--max-chars", type=int, default=2000)
    related = sub.add_parser("pack-relationship-context")
    add_common(related)
    related.add_argument("--text", required=True)
    related.add_argument("--seed-limit", type=int, default=3)
    related.add_argument("--limit", type=int, default=10)
    related.add_argument("--max-chars", type=int, default=3000)


def add_usage_report(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    report = sub.add_parser("usage-report")
    add_common(report)
    report.add_argument("--limit", type=int, default=20)
    report.add_argument("--version", default="")
    report.add_argument("--feature", default="")
    report.add_argument("--result", default="")
    report.add_argument("--format", choices=["json", "markdown"], default="json")
    report.add_argument("--since", default="")
    report.add_argument("--until", default="")
    report.add_argument("--latest", action="store_true")


def add_self_use_commands(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    add_begin_turn_command(sub)
    add_commit_turn_command(sub)
    add_flush_session_command(sub)
    recall = sub.add_parser("self-use-recall")
    add_common(recall)
    recall.add_argument("--query", required=True)
    recall.add_argument("--limit", type=int, default=5)
    recall.add_argument("--mode", default="summary")
    store = sub.add_parser("self-use-store")
    add_common(store)
    store.add_argument("--content", required=True)
    store.add_argument("--context", default="")
    store.add_argument("--external-refs-json", default="{}")
    summary = sub.add_parser("self-use-summarize")
    add_common(summary)
    summary.add_argument("--scope", required=True)
    summary.add_argument("--text", required=True)
    summary.add_argument("--max-chars", type=int, default=500)
    decide = sub.add_parser("self-use-decide")
    add_common(decide)
    decide.add_argument("--task-slice", required=True)
    decide.add_argument("--candidates-json", required=True)
    flush = sub.add_parser("flush-thread-context")
    add_common(flush)
    flush.add_argument("--agent-id", default="local-agent")
    flush.add_argument("--thread-id", default="")
    flush.add_argument("--job-id", default="")
    flush.add_argument("--flush-reason", default="manual")
    flush.add_argument("--active-task", default="")
    flush.add_argument("--transcript-summary", default="")
    flush.add_argument("--decisions-json", default="[]")
    flush.add_argument("--open-questions-json", default="[]")
    flush.add_argument("--artifacts-json", default="[]")
    flush.add_argument("--risks-json", default="[]")
    flush.add_argument("--next-actions-json", default="[]")
    flush.add_argument("--max-chars", type=int, default=2000)
    add_l15_commands(sub)


def add_begin_turn_command(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    begin = sub.add_parser("begin-turn")
    begin.add_argument("--db", default=DEFAULT_DB)
    begin.add_argument("--intent", required=True)
    begin.add_argument("--request-id", required=True)
    begin.add_argument("--scope-json", required=True)
    begin.add_argument("--contract-version", default="lifecycle-v1")
    begin.add_argument("--session-json", default="{}")
    begin.add_argument("--resume-seed", default="")
    begin.add_argument("--relationship-mode", choices=["none", "one_hop"], default="none")
    begin.add_argument("--budget-json", default="{}")
    begin.add_argument("--strict", action="store_true")


def add_commit_turn_command(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    commit = sub.add_parser("commit-turn")
    commit.add_argument("--db", default=DEFAULT_DB)
    commit.add_argument("--request-id", required=True)
    commit.add_argument("--idempotency-key", required=True)
    commit.add_argument("--scope-json", required=True)
    commit.add_argument("--candidates-json", required=True)
    commit.add_argument("--contract-version", default="lifecycle-v1")
    commit.add_argument("--session-json", default="{}")
    commit.add_argument("--selection-policy", default="explicit_candidates")
    commit.add_argument("--strict", action="store_true")


def add_flush_session_command(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    flush = sub.add_parser("flush-session")
    flush.add_argument("--db", default=DEFAULT_DB)
    flush.add_argument("--request-id", required=True)
    flush.add_argument("--idempotency-key", required=True)
    flush.add_argument("--scope-json", required=True)
    flush.add_argument("--reason", default="manual")
    flush.add_argument("--active-task", default="")
    flush.add_argument("--transcript-summary", default="")
    flush.add_argument("--decisions-json", default="[]")
    flush.add_argument("--open-questions-json", default="[]")
    flush.add_argument("--artifacts-json", default="[]")
    flush.add_argument("--risks-json", default="[]")
    flush.add_argument("--next-actions-json", default="[]")
    flush.add_argument("--source-record-refs-json", default="[]")
    flush.add_argument("--budget-json", default="{}")
    flush.add_argument("--contract-version", default="lifecycle-v1")
    flush.add_argument("--session-json", default="{}")
    flush.add_argument("--strict", action="store_true")


def add_l15_commands(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    l15 = sub.add_parser("create-l15-snapshot")
    add_common(l15)
    l15.add_argument("--agent-id", default="local-agent")
    l15.add_argument("--thread-id", default="")
    l15.add_argument("--job-id", default="")
    l15.add_argument("--snapshot-reason", default="manual")
    l15.add_argument("--active-task", default="")
    l15.add_argument("--transcript-summary", default="")
    l15.add_argument("--decisions-json", default="[]")
    l15.add_argument("--open-questions-json", default="[]")
    l15.add_argument("--artifacts-json", default="[]")
    l15.add_argument("--risks-json", default="[]")
    l15.add_argument("--next-actions-json", default="[]")
    l15.add_argument("--source-record-refs-json", default="[]")
    l15.add_argument("--max-chars", type=int, default=2000)
    recall = sub.add_parser("recall-l15-snapshots")
    add_common(recall)
    recall.add_argument("--query", required=True)
    recall.add_argument("--limit", type=int, default=3)


def add_maintenance_commands(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    add_promotion_commands(sub)
    review = sub.add_parser("set-review-status")
    add_common(review)
    review.add_argument("--record-type", required=True)
    review.add_argument("--record-id", required=True)
    review.add_argument("--status", required=True)
    resolve = sub.add_parser("resolve-conflict")
    add_common(resolve)
    resolve.add_argument("--link-id", required=True)
    resolve.add_argument("--resolution", required=True, choices=["accept-new", "keep-existing", "supersede-existing", "needs-review"])
    resolve.add_argument("--restore-value", default="")
    for command in ("correct", "forget"):
        parser = sub.add_parser(command)
        add_common(parser)
        parser.add_argument("--record-type", required=True)
        parser.add_argument("--record-id", required=True)
    for name in ("link-memory", "conflict-memory", "supersede-memory"):
        parser = sub.add_parser(name)
        add_common(parser)
        add_link_args(parser, name)


def add_promotion_commands(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    project = sub.add_parser("promote-observation-project")
    add_common(project)
    project.add_argument("--observation-id", required=True)
    project.add_argument("--name", required=True)
    project.add_argument("--status", default="active")
    pref = sub.add_parser("promote-observation-preference")
    add_common(pref)
    pref.add_argument("--observation-id", required=True)
    pref.add_argument("--actor", required=True)
    pref.add_argument("--key", required=True)


def add_link_args(parser: argparse.ArgumentParser, name: str) -> None:
    if name == "supersede-memory":
        parser.add_argument("--old-type", required=True)
        parser.add_argument("--old-id", required=True)
        parser.add_argument("--new-type", required=True)
        parser.add_argument("--new-id", required=True)
        return
    parser.add_argument("--source-type", required=True)
    parser.add_argument("--source-id", required=True)
    parser.add_argument("--target-type", required=True)
    parser.add_argument("--target-id", required=True)
    if name == "link-memory":
        parser.add_argument("--link-type", required=True)


def add_admin_commands(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    okf_export = sub.add_parser("export-okf-bundle")
    add_common(okf_export)
    okf_export.add_argument("--output", required=True)
    okf_validate = sub.add_parser("validate-okf-bundle")
    add_common(okf_validate)
    okf_validate.add_argument("--bundle", required=True)
    for name in ("export-json", "backup"):
        parser = sub.add_parser(name)
        add_common(parser)
        parser.add_argument("--output", required=True)
    import_cmd = sub.add_parser("import-json")
    add_common(import_cmd)
    import_cmd.add_argument("--input", required=True)
    add_common(sub.add_parser("doctor"))
    upgrade = sub.add_parser("upgrade-migration-ledger")
    add_common(upgrade)
    upgrade.add_argument("--backup", required=True)
    windows_repair = sub.add_parser("repair-windows-migration-ledger")
    windows_repair.add_argument("--db", default=DEFAULT_DB)
    windows_repair.add_argument("--owner-agent-id", required=True)
    windows_repair.add_argument("--backup", required=True)
    add_common(sub.add_parser("repair-search-index"))


def emit(value: object) -> None:
    if isinstance(value, str):
        print(value)
        return
    print(json.dumps(to_jsonable(value), indent=2, sort_keys=True))


def main() -> None:
    args = build_parser().parse_args()
    owner_agent_id = getattr(args, "owner_agent_id", "") or None
    memory = MemoryOperations(args.db, owner_agent_id)
    emit(command_handlers(memory)[args.command](args))


def command_handlers(memory: MemoryOperations) -> dict[str, Handler]:
    handlers: dict[str, Handler] = base_handlers(memory)
    handlers.update(read_handlers(memory))
    handlers.update(self_use_handlers(memory))
    handlers.update(admin_handlers(memory))
    return handlers


def base_handlers(memory: MemoryOperations) -> dict[str, Handler]:
    return {
        "init": lambda args: handle_init(memory, args),
        "record-source": lambda args: memory.record_source(source_from_args(args), args.reason),
        "record-observation": lambda args: memory.record_observation(args.content, args.source_id, args.reason),
        "record-event": lambda args: memory.record_event(args.event_type, args.summary, args.source_id, args.reason),
        "record-event-source": lambda args: memory.record_event_with_source(source_from_args(args), args.event_type, args.summary, args.reason),
        "record-observation-source": lambda args: memory.record_observation_with_source(source_from_args(args), args.content, args.reason),
        "record-procedure-candidate": lambda args: memory.record_procedure_candidate(
            args.name, args.summary, args.steps, args.applicability, args.constraints,
            args.scope_type, args.scope_id, args.authority, args.confidence,
            args.source_ref, args.tags, args.actor, args.reason,
        ),
        "transition-approved-procedure": lambda args: memory.transition_approved_procedure(
            args.procedure_id, args.expected_approval_digest, args.target_status,
            args.actor, args.reason, args.replacement_procedure_id,
        ),
        "log-usage": lambda args: memory.log_usage_result(args.result, args.summary, args.version, args.job_id, args.feature, args.details_json),
        "log-release": lambda args: memory.log_release(args.version, args.commit, args.status, args.summary, args.job_id, args.details_json),
        "upsert-project": lambda args: memory.upsert_project(args.name, args.summary, args.status, args.reason),
        "upsert-task": lambda args: memory.upsert_task(
            args.title, args.summary, args.status, projection_boundary(args),
            projection_source(args), args.reason,
        ),
        "upsert-preference": lambda args: memory.upsert_preference(
            args.actor, args.key, args.value, projection_boundary(args),
            projection_source(args), args.reason,
        ),
        "correct": lambda args: memory.correct(args.record_type, args.record_id, args.reason),
        "forget": lambda args: memory.forget(args.record_type, args.record_id, args.reason),
        "resolve-conflict": lambda args: memory.resolve_conflict(args.link_id, args.resolution, args.reason, args.restore_value),
        "set-review-status": lambda args: memory.set_review_status(args.record_type, args.record_id, args.status, args.reason),
        "promote-observation-project": lambda args: memory.promote_observation_to_project(args.observation_id, args.name, args.status, args.reason),
        "promote-observation-preference": lambda args: memory.promote_observation_to_preference(args.observation_id, args.actor, args.key, args.reason),
        "link-memory": lambda args: memory.link_memory(args.source_type, args.source_id, args.link_type, args.target_type, args.target_id, args.reason),
        "conflict-memory": lambda args: memory.conflict_memory(args.source_type, args.source_id, args.target_type, args.target_id, args.reason),
        "supersede-memory": lambda args: memory.supersede_memory(args.old_type, args.old_id, args.new_type, args.new_id, args.reason),
    }


def read_handlers(memory: MemoryOperations) -> dict[str, Handler]:
    return {
        "search": lambda args: memory.search_context(args.query, args.limit),
        "get-relevant-context": lambda args: memory.get_relevant_context(args.text, args.limit),
        "review-procedure-candidate": lambda args: memory.review_procedure_candidate(args.candidate_id),
        "approve-procedure-candidate": lambda args: memory.approve_procedure_candidate(
            args.candidate_id, args.reviewed_candidate_digest, args.actor,
            args.reason, args.procedure_version,
        ),
        "activate-approved-procedure": lambda args: memory.activate_approved_procedure(args.approval_json),
        "list-approved-procedures": lambda args: memory.list_approved_procedures(args.scope_type, args.scope_id, args.limit, args.status),
        "get-approved-procedure": lambda args: memory.get_approved_procedure(args.procedure_id),
        "pack-context": lambda args: memory.get_relevant_context_pack(args.text, args.limit, args.max_chars),
        "pack-relationship-context": lambda args: memory.get_relationship_context_pack(
            args.text, args.seed_limit, args.limit, args.max_chars,
        ),
        "list-links": lambda args: memory.list_memory_links(args.record_type, args.record_id, args.limit),
        "get-link": lambda args: memory.get_memory_link(args.link_id),
        "trace-record": lambda args: trace_output(memory, args),
        "latest-conflict": lambda args: memory.latest_conflict_link(args.record_type, args.record_id),
        "review-queue": lambda args: review_queue_output(memory, args),
        "usage-report": lambda args: usage_report_output(memory, args),
        "list-projects": lambda args: memory.list_projects(),
        "get-project": lambda args: memory.get_project(args.name_or_id),
        "list-tasks": lambda args: memory.list_tasks(projection_boundary(args)),
        "get-task": lambda args: memory.get_task(args.task_id, projection_boundary(args)),
        "list-preferences": lambda args: memory.list_preferences(args.actor, projection_boundary(args)),
        "get-preference": lambda args: memory.get_preference(args.actor, args.key, projection_boundary(args)),
    }


def self_use_handlers(memory: MemoryOperations) -> dict[str, Handler]:
    return {
        "begin-turn": lambda args: handle_begin_turn(memory, args),
        "commit-turn": lambda args: handle_commit_turn(memory, args),
        "flush-session": lambda args: handle_flush_session(memory, args),
        "self-use-recall": lambda args: memory.self_use_recall(args.query, args.limit, args.mode),
        "self-use-store": lambda args: memory.self_use_store(args.content, args.context, **json.loads(args.external_refs_json)),
        "self-use-summarize": lambda args: memory.self_use_summarize(args.scope, args.text, args.max_chars),
        "self-use-decide": lambda args: memory.self_use_decide(args.task_slice, json.loads(args.candidates_json)),
        "flush-thread-context": lambda args: memory.flush_thread_context(
            args.agent_id,
            args.thread_id,
            args.job_id,
            args.flush_reason,
            args.transcript_summary,
            args.active_task,
            json.loads(args.decisions_json),
            json.loads(args.open_questions_json),
            json.loads(args.artifacts_json),
            json.loads(args.risks_json),
            json.loads(args.next_actions_json),
            args.max_chars,
        ),
        "create-l15-snapshot": lambda args: memory.create_l15_snapshot(
            args.agent_id,
            args.thread_id,
            args.job_id,
            args.snapshot_reason,
            args.transcript_summary,
            args.active_task,
            json.loads(args.decisions_json),
            json.loads(args.open_questions_json),
            json.loads(args.artifacts_json),
            json.loads(args.risks_json),
            json.loads(args.next_actions_json),
            json.loads(args.source_record_refs_json),
            args.max_chars,
        ),
        "recall-l15-snapshots": lambda args: memory.recall_l15_snapshots(args.query, args.limit),
    }


def handle_begin_turn(memory: MemoryOperations, args: argparse.Namespace) -> object:
    return memory.begin_turn(
        args.intent,
        args.request_id,
        json.loads(args.scope_json),
        args.contract_version,
        json.loads(args.session_json),
        args.resume_seed,
        args.relationship_mode,
        json.loads(args.budget_json),
        args.strict,
    )


def handle_commit_turn(memory: MemoryOperations, args: argparse.Namespace) -> object:
    return memory.commit_turn(
        args.request_id,
        args.idempotency_key,
        json.loads(args.scope_json),
        json.loads(args.candidates_json),
        args.contract_version,
        json.loads(args.session_json),
        args.selection_policy,
        args.strict,
    )


def handle_flush_session(memory: MemoryOperations, args: argparse.Namespace) -> object:
    return memory.flush_session(
        args.request_id,
        args.idempotency_key,
        json.loads(args.scope_json),
        args.reason,
        args.active_task,
        args.transcript_summary,
        json.loads(args.decisions_json),
        json.loads(args.open_questions_json),
        json.loads(args.artifacts_json),
        json.loads(args.risks_json),
        json.loads(args.next_actions_json),
        json.loads(args.source_record_refs_json),
        json.loads(args.budget_json),
        args.contract_version,
        json.loads(args.session_json),
        args.strict,
    )


def admin_handlers(memory: MemoryOperations) -> dict[str, Handler]:
    return {
        "export-json": lambda args: memory.export_json(args.output),
        "export-okf-bundle": lambda args: memory.export_okf_bundle(args.output),
        "validate-okf-bundle": lambda args: memory.validate_okf_bundle(args.bundle),
        "import-json": lambda args: memory.import_json(args.input),
        "backup": lambda args: memory.backup(args.output),
        "doctor": lambda args: memory.doctor(),
        "upgrade-migration-ledger": lambda args: upgrade_migration_ledger(
            args.db, args.backup
        ),
        "repair-windows-migration-ledger": lambda args: repair_windows_checkout_migration_ledger(
            args.db, args.backup, args.owner_agent_id,
        ),
        "repair-search-index": lambda args: memory.repair_search_index(),
    }


def trace_output(memory: MemoryOperations, args: argparse.Namespace) -> object:
    if args.format == "markdown":
        return memory.trace_record_markdown(args.record_type, args.record_id, args.limit, args.depth)
    return memory.trace_record(args.record_type, args.record_id, args.limit, args.depth)


def review_queue_output(memory: MemoryOperations, args: argparse.Namespace) -> object:
    if args.format == "markdown":
        return memory.review_queue_markdown(args.status, args.limit, args.record_type)
    return memory.review_queue(args.status, args.limit, args.record_type)


def usage_report_output(memory: MemoryOperations, args: argparse.Namespace) -> object:
    if args.format == "markdown":
        return memory.usage_report_markdown(args.limit, args.version, args.feature, args.result, args.since, args.until, args.latest)
    return memory.usage_report(args.limit, args.version, args.feature, args.result, args.since, args.until, args.latest)


def handle_init(memory: MemoryOperations, args: argparse.Namespace) -> dict[str, str]:
    memory.init()
    return {"status": "ok", "db": args.db}


def projection_boundary(args: argparse.Namespace) -> MemoryBoundary | None:
    value = getattr(args, "boundary_json", "")
    return coerce_boundary(json.loads(value)) if value else None


def projection_source(args: argparse.Namespace) -> SourceRef | None:
    value = getattr(args, "source_json", "")
    return coerce_source(json.loads(value)) if value else None


def source_from_args(args: argparse.Namespace) -> SourceRef:
    refs = json.loads(args.external_refs_json)
    return SourceRef(args.kind, args.channel, args.actor, refs)


def to_jsonable(value: Any) -> Any:
    if is_dataclass(value):
        return asdict(value)
    if isinstance(value, list):
        return [to_jsonable(item) for item in value]
    return value


if __name__ == "__main__":
    main()
