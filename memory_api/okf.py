"""OKF-compatible curated memory bundle export helpers."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .db import session
from .earo import DesignPattern as EaroDesignPattern, ExternalReference as EaroExternalReference, SourceClaim as EaroSourceClaim, design_pattern_content, design_pattern_refs, external_reference_content, external_reference_refs, source_claim_content, source_claim_refs
from .operation_registry import load_operation_registry, matches_argument_type
from .schemas import MemorySnippet, ProjectionRecord

REQUIRED_FIELDS = ("type",)
DEFAULT_STATUS = "active"
PROMOTION_OPERATIONS = {
    "DesignPattern": "memory.earo.record_design_pattern",
    "ExternalReference": "memory.earo.record_external_reference",
    "Preference": "memory.upsert_preference",
    "ProjectState": "memory.upsert_project",
    "SourceClaim": "memory.earo.record_source_claim",
    "TaskState": "memory.upsert_task",
}
INACTIVE_IMPORT_STATUSES = {"deprecated", "forgotten", "superseded"}
APPROVABLE_PREFLIGHT_CLASSIFICATIONS = {"create", "no-op", "update"}
SUPPORTED_CONCEPT_TYPES = {
    "ContextHandoff",
    "DesignDecision",
    "DesignPattern",
    "ExternalReference",
    "Preference",
    "Procedure",
    "ProjectState",
    "SourceClaim",
    "TaskState",
}


@dataclass(frozen=True)
class OkfConcept:
    """One markdown concept with YAML frontmatter."""

    path: str
    frontmatter: dict[str, Any]
    body: str


@dataclass(frozen=True)
class BundleValidation:
    """Validation result for a generated or imported OKF-like bundle."""

    ok: bool
    concept_count: int
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class BundleIntake:
    """Review-only staged concepts parsed from an OKF-like bundle."""

    ok: bool
    concepts: list[OkfConcept] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class PromotionProposal:
    """One zero-write proposal for promoting a staged concept."""

    source_path: str
    concept_type: str
    operation: str
    arguments: dict[str, Any]
    provenance: dict[str, Any]
    review_requirement: str = "explicit_approval_required"
    blockers: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return bool(self.operation) and not self.blockers

    @property
    def proposal_id(self) -> str:
        return proposal_identifier(self)


@dataclass(frozen=True)
class BundlePromotionPlan:
    """Dry-run promotion proposals generated without runtime writes."""

    ok: bool
    proposals: list[PromotionProposal] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    digest: str = ""


@dataclass(frozen=True)
class PromotionPreflightEntry:
    """Read-only comparison of one proposal with current runtime state."""

    proposal_id: str
    source_path: str
    operation: str
    classification: str
    reason: str
    current_records: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class BundlePromotionPreflight:
    """Read-only runtime preflight bound to an exact promotion plan."""

    ok: bool
    plan_digest: str
    entries: list[PromotionPreflightEntry] = field(default_factory=list)
    ready_for_approval: bool = False
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class PromotionApprovalSelection:
    """One approved proposal snapshot bound to preflight state."""

    proposal_id: str
    source_path: str
    operation: str
    classification: str
    classification_reason: str
    arguments: dict[str, Any]
    provenance: dict[str, Any]


@dataclass(frozen=True)
class PromotionApprovalReceipt:
    """Zero-write approval artifact for an exact promotion plan."""

    ok: bool
    actor: str
    reason: str
    plan_digest: str
    approval_digest: str = ""
    selections: list[PromotionApprovalSelection] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class PromotionExecutionReceipt:
    """Receipt for one approval-bound promotion execution or skip."""

    ok: bool
    status: str
    approval_digest: str
    plan_digest: str
    proposal_id: str = ""
    operation: str = ""
    classification: str = ""
    preflight: PromotionPreflightEntry | None = None
    shim_result: dict[str, Any] = field(default_factory=dict)
    record_ref: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def export_okf_bundle(operations: Any, output_dir: str | Path) -> dict[str, Any]:
    """Export reviewed curated memory projections to markdown concepts."""
    out = Path(output_dir)
    concepts = bundle_concepts(operations)
    for concept in concepts:
        write_concept(out / concept.path, concept.frontmatter, concept.body)
    write_index(out, concepts)
    validation = validate_bundle(out)
    return {"status": "ok" if validation.ok else "invalid", "output": str(out), "concepts": len(concepts), "validation": validation_result(validation)}


def bundle_concepts(operations: Any) -> list[OkfConcept]:
    """Build exportable project/task/preference concepts from operations."""
    concepts: list[OkfConcept] = []
    concepts.extend(project_concepts(operations.list_projects()))
    concepts.extend(task_concepts(operations.list_tasks()))
    concepts.extend(preference_concepts(operations.list_preferences()))
    concepts.extend(earo_concepts(operations))
    return concepts


def project_concepts(records: list[ProjectionRecord]) -> list[OkfConcept]:
    return [projection_concept("projects", "ProjectState", record) for record in records]


def task_concepts(records: list[ProjectionRecord]) -> list[OkfConcept]:
    return [projection_concept("tasks", "TaskState", record) for record in records]


def preference_concepts(records: list[ProjectionRecord]) -> list[OkfConcept]:
    return [projection_concept("preferences", "Preference", record) for record in records]


def earo_concepts(operations: Any) -> list[OkfConcept]:
    return [earo_concept(snippet) for snippet in earo_snippets(operations)]


def earo_snippets(operations: Any) -> list[MemorySnippet]:
    if not hasattr(operations, "db_path"):
        return []
    sql = earo_query()
    with session(operations.db_path) as conn:
        rows = conn.execute(sql).fetchall()
    return [earo_snippet(row) for row in rows]


def earo_query() -> str:
    return """
    SELECT observations.id, observations.content, sources.external_refs_json
    FROM observations
    JOIN sources ON observations.source_id = sources.id
    WHERE sources.external_refs_json LIKE '%earo_type%'
    ORDER BY observations.created_at DESC
    """


def earo_snippet(row: Any) -> MemorySnippet:
    refs = parse_refs(row["external_refs_json"])
    title = str(refs.get("title") or refs.get("name") or refs.get("reference_title") or row["id"])
    return MemorySnippet("observation", row["id"], title, row["content"], 0.0, {"source": {"external_refs": refs}})


def parse_refs(raw: str) -> dict[str, Any]:
    try:
        refs = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return refs if isinstance(refs, dict) else {}


def earo_concept(snippet: MemorySnippet) -> OkfConcept:
    refs = earo_refs(snippet)
    concept_type = str(refs.get("earo_type", "ExternalReference"))
    title = earo_title(snippet, refs)
    frontmatter = base_frontmatter(concept_type, title)
    frontmatter.update({"record_type": snippet.record_type, "record_id": snippet.record_id, "source_refs": earo_source_refs(snippet, refs)})
    if refs:
        frontmatter["metadata"] = refs
    return OkfConcept(f"external/{slug(concept_type)}/{slug(title)}.md", frontmatter, earo_body(snippet, title))


def earo_type(snippet: MemorySnippet) -> str:
    return str(earo_refs(snippet).get("earo_type", ""))


def earo_refs(snippet: MemorySnippet) -> dict[str, Any]:
    source = snippet.provenance.get("source", {}) if snippet.provenance else {}
    refs = source.get("external_refs", {}) if isinstance(source, dict) else {}
    return refs if isinstance(refs, dict) else {}


def earo_title(snippet: MemorySnippet, refs: dict[str, Any]) -> str:
    for key in ("title", "name", "claim", "reference_title"):
        if refs.get(key):
            return str(refs[key])
    return snippet.title or snippet.record_id


def earo_source_refs(snippet: MemorySnippet, refs: dict[str, Any]) -> list[str]:
    source_refs = [f"ota-memory:{snippet.record_type}:{snippet.record_id}"]
    for key in ("url", "reference_title", "authority", "stance"):
        if refs.get(key):
            source_refs.append(f"{key}:{refs[key]}")
    return source_refs


def earo_body(snippet: MemorySnippet, title: str) -> str:
    lines = [f"# {title}", "", snippet.body.strip(), "", "# Citations", f"- OTA-Memory `{snippet.record_type}:{snippet.record_id}`"]
    return "\n".join(lines).rstrip() + "\n"


def projection_concept(folder: str, concept_type: str, record: ProjectionRecord) -> OkfConcept:
    """Convert one projection into a human-readable OKF concept."""
    title = str(record.title or record.record_id)
    body = projection_body(record)
    frontmatter = base_frontmatter(concept_type, title, record.status)
    frontmatter.update({"record_type": record.record_type, "record_id": record.record_id, "source_refs": source_refs(record)})
    if record.metadata:
        frontmatter["metadata"] = record.metadata
    return OkfConcept(f"{folder}/{slug(title)}.md", frontmatter, body)


def base_frontmatter(concept_type: str, title: str, status: str = DEFAULT_STATUS) -> dict[str, Any]:
    return {"type": concept_type, "title": title, "status": status or DEFAULT_STATUS, "timestamp": now_iso(), "source_refs": []}


def source_refs(record: ProjectionRecord) -> list[str]:
    refs: list[str] = [f"ota-memory:{record.record_type}:{record.record_id}"]
    for key, value in record.metadata.items():
        if value and key.endswith("id"):
            refs.append(f"{key}:{value}")
    return refs


def projection_body(record: ProjectionRecord) -> str:
    lines = [f"# {record.title}", "", f"Status: `{record.status}`", ""]
    lines.extend([record.summary or "No summary recorded.", "", "# Citations", f"- OTA-Memory `{record.record_type}:{record.record_id}`"])
    return "\n".join(lines).rstrip() + "\n"


def write_concept(path: str | Path, frontmatter: dict[str, Any], body: str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render_concept(frontmatter, body), encoding="utf-8")


def render_concept(frontmatter: dict[str, Any], body: str) -> str:
    return "---\n" + render_yaml(frontmatter) + "---\n\n" + body.strip() + "\n"


def render_yaml(data: dict[str, Any]) -> str:
    lines: list[str] = []
    for key in sorted(data.keys()):
        lines.extend(render_yaml_item(key, data[key]))
    return "\n".join(lines) + "\n"


def render_yaml_item(key: str, value: Any) -> list[str]:
    if isinstance(value, list):
        return [f"{key}:"] + [f"  - {yaml_scalar(item)}" for item in value]
    if isinstance(value, dict):
        return [f"{key}:"] + [f"  {sub_key}: {yaml_scalar(sub_value)}" for sub_key, sub_value in sorted(value.items())]
    return [f"{key}: {yaml_scalar(value)}"]


def yaml_scalar(value: Any) -> str:
    text = str(value).replace("\\", "\\\\").replace('"', '\\"')
    if text == "" or any(ch in text for ch in ":#[]{}\n"):
        return f'"{text}"'
    return text


def write_index(output_dir: Path, concepts: list[OkfConcept]) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    lines = ["# OTA-Memory OKF Bundle", "", "Curated memory-as-code export. Runtime indexes remain derived artifacts.", ""]
    for concept in sorted(concepts, key=lambda item: item.path):
        lines.append(f"- [{concept.frontmatter.get('title', concept.path)}]({concept.path})")
    (output_dir / "index.md").write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def validate_bundle(bundle_dir: str | Path) -> BundleValidation:
    root = Path(bundle_dir)
    warnings: list[str] = []
    errors: list[str] = []
    files = sorted(path for path in root.rglob("*.md") if path.name != "index.md") if root.exists() else []
    if not root.exists():
        errors.append(f"bundle directory does not exist: {root}")
    for path in files:
        validate_concept(path, errors, warnings)
    return BundleValidation(not errors, len(files), warnings, errors)


def validate_concept(path: Path, errors: list[str], warnings: list[str]) -> None:
    frontmatter, _, parse_error = parse_concept_text(path.read_text(encoding="utf-8"))
    if parse_error:
        errors.append(f"{path}: {parse_error}")
        return
    for field in REQUIRED_FIELDS:
        if not frontmatter.get(field):
            errors.append(f"{path}: missing required field {field}")
    if "title" not in frontmatter:
        warnings.append(f"{path}: missing recommended field title")


def intake_bundle(bundle_dir: str | Path) -> BundleIntake:
    """Parse concepts for review without writing to the runtime database."""
    root = Path(bundle_dir)
    if not root.exists():
        return BundleIntake(False, errors=[f"bundle directory does not exist: {root}"])
    concepts: list[OkfConcept] = []
    warnings: list[str] = []
    errors: list[str] = []
    for path in sorted(item for item in root.rglob("*.md") if item.name != "index.md"):
        stage_concept(root, path, concepts, warnings, errors)
    return BundleIntake(not errors, concepts, warnings, errors)


def stage_concept(root: Path, path: Path, concepts: list[OkfConcept], warnings: list[str], errors: list[str]) -> None:
    frontmatter, body, parse_error = parse_concept_text(path.read_text(encoding="utf-8"))
    relative = path.relative_to(root).as_posix()
    if parse_error:
        errors.append(f"{relative}: {parse_error}")
        return
    missing = [field for field in REQUIRED_FIELDS if not frontmatter.get(field)]
    if missing:
        errors.extend(f"{relative}: missing required field {field}" for field in missing)
        return
    concept_type = str(frontmatter["type"])
    if concept_type not in SUPPORTED_CONCEPT_TYPES:
        warnings.append(f"{relative}: unsupported concept type {concept_type}")
    warnings.extend(link_warnings(root, path, body))
    concepts.append(OkfConcept(relative, frontmatter, body))


def plan_bundle_promotions(bundle_dir: str | Path) -> BundlePromotionPlan:
    """Build review proposals from staged concepts without database writes."""
    intake = intake_bundle(bundle_dir)
    proposals = [plan_concept_promotion(concept) for concept in intake.concepts]
    ready = intake.ok and all(proposal.ready for proposal in proposals)
    digest = promotion_plan_digest(proposals)
    return BundlePromotionPlan(ready, proposals, list(intake.warnings), list(intake.errors), digest)


def proposal_identifier(proposal: PromotionProposal) -> str:
    digest = hashlib.sha256(canonical_json(proposal_payload(proposal)).encode("utf-8")).hexdigest()
    return f"okfp_{digest[:16]}"


def promotion_plan_digest(proposals: list[PromotionProposal]) -> str:
    payload = [proposal_payload(proposal) for proposal in proposals]
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def proposal_payload(proposal: PromotionProposal) -> dict[str, Any]:
    return {
        "source_path": proposal.source_path,
        "concept_type": proposal.concept_type,
        "operation": proposal.operation,
        "arguments": proposal.arguments,
        "provenance": proposal.provenance,
        "review_requirement": proposal.review_requirement,
        "blockers": proposal.blockers,
        "warnings": proposal.warnings,
    }


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def plan_concept_promotion(concept: OkfConcept) -> PromotionProposal:
    concept_type = str(concept.frontmatter.get("type", ""))
    operation = PROMOTION_OPERATIONS.get(concept_type, "")
    provenance = concept_provenance(concept)
    warnings = duplicate_source_warnings(concept)
    blockers = promotion_policy_blockers(concept)
    if not operation:
        blockers.append(f"no direct portable mapping for {concept_type or 'unknown concept type'}")
        return PromotionProposal(concept.path, concept_type, "", {}, provenance, blockers=blockers, warnings=warnings)
    arguments = promotion_arguments(concept)
    blockers.extend(operation_contract_blockers(operation, arguments))
    return PromotionProposal(concept.path, concept_type, operation, arguments, provenance, blockers=blockers, warnings=warnings)


def promotion_arguments(concept: OkfConcept) -> dict[str, Any]:
    concept_type = str(concept.frontmatter.get("type", ""))
    builders = {
        "ProjectState": project_promotion_arguments,
        "TaskState": task_promotion_arguments,
        "Preference": preference_promotion_arguments,
        "ExternalReference": external_reference_arguments,
        "SourceClaim": source_claim_arguments,
        "DesignPattern": design_pattern_arguments,
    }
    return compact_arguments(builders[concept_type](concept))


def project_promotion_arguments(concept: OkfConcept) -> dict[str, Any]:
    return {
        "name": concept_title(concept),
        "summary": concept_description(concept),
        "status": concept.frontmatter.get("status", DEFAULT_STATUS),
        "reason": promotion_reason(concept),
    }


def task_promotion_arguments(concept: OkfConcept) -> dict[str, Any]:
    return {
        "title": concept_title(concept),
        "summary": concept_description(concept),
        "status": concept.frontmatter.get("status", "open"),
    }


def preference_promotion_arguments(concept: OkfConcept) -> dict[str, Any]:
    metadata = concept_metadata(concept)
    return {
        "actor": metadata.get("actor") or concept.frontmatter.get("actor"),
        "key": concept.frontmatter.get("key") or concept_title(concept),
        "value": metadata.get("value") or concept.frontmatter.get("value") or concept_description(concept),
    }


def external_reference_arguments(concept: OkfConcept) -> dict[str, Any]:
    metadata = concept_metadata(concept)
    return {
        "title": metadata.get("title") or concept_title(concept),
        "url": metadata.get("url") or source_ref_value(concept, "url"),
        "summary": metadata.get("summary") or concept_description(concept),
        "source_type": metadata.get("source_type"),
        "authority": metadata.get("authority") or source_ref_value(concept, "authority"),
        "tags": metadata.get("tags"),
        "reason": promotion_reason(concept),
    }


def source_claim_arguments(concept: OkfConcept) -> dict[str, Any]:
    metadata = concept_metadata(concept)
    return {
        "reference_title": metadata.get("reference_title") or source_ref_value(concept, "reference_title"),
        "claim": metadata.get("claim") or concept.frontmatter.get("claim") or concept_description(concept),
        "url": metadata.get("url") or source_ref_value(concept, "url"),
        "stance": metadata.get("stance") or source_ref_value(concept, "stance"),
        "authority": metadata.get("authority") or source_ref_value(concept, "authority"),
        "quote": metadata.get("quote"),
        "tags": metadata.get("tags"),
        "reason": promotion_reason(concept),
    }


def design_pattern_arguments(concept: OkfConcept) -> dict[str, Any]:
    metadata = concept_metadata(concept)
    return {
        "name": metadata.get("name") or concept_title(concept),
        "summary": metadata.get("summary") or concept_description(concept),
        "problem": metadata.get("problem"),
        "solution": metadata.get("solution"),
        "tradeoffs": metadata.get("tradeoffs"),
        "reference_title": metadata.get("reference_title") or source_ref_value(concept, "reference_title"),
        "url": metadata.get("url") or source_ref_value(concept, "url"),
        "authority": metadata.get("authority") or source_ref_value(concept, "authority"),
        "tags": metadata.get("tags"),
        "reason": promotion_reason(concept),
    }


def operation_contract_blockers(operation: str, arguments: dict[str, Any]) -> list[str]:
    spec = load_operation_registry().require(operation)
    required = set(spec.args.get("required", []))
    optional_types = dict(spec.args.get("optional", {}))
    missing = sorted(key for key in required if arguments.get(key) in (None, ""))
    blockers = [f"missing mapped argument {key}" for key in missing]
    expected_types = {key: "string" for key in required}
    expected_types.update(optional_types)
    for key, value in arguments.items():
        if key in expected_types and not matches_argument_type(value, expected_types[key]):
            blockers.append(f"mapped argument {key} must be {expected_types[key]}")
    return blockers


def promotion_policy_blockers(concept: OkfConcept) -> list[str]:
    status = str(concept.frontmatter.get("status", DEFAULT_STATUS)).lower()
    if status in INACTIVE_IMPORT_STATUSES:
        return [f"concept status {status} is not eligible for promotion"]
    return []


def duplicate_source_warnings(concept: OkfConcept) -> list[str]:
    refs = concept_source_refs(concept)
    if any(ref.startswith("ota-memory:") for ref in refs):
        return ["source references an existing OTA-Memory record; duplicate/conflict review required"]
    return []


def concept_provenance(concept: OkfConcept) -> dict[str, Any]:
    external_refs = {
        "okf_path": concept.path,
        "concept_type": concept.frontmatter.get("type", ""),
        "source_refs": concept_source_refs(concept),
    }
    if concept.frontmatter.get("timestamp"):
        external_refs["timestamp"] = concept.frontmatter["timestamp"]
    return {"kind": "file", "channel": "filesystem", "external_refs": external_refs}


def concept_metadata(concept: OkfConcept) -> dict[str, Any]:
    metadata = concept.frontmatter.get("metadata", {})
    return metadata if isinstance(metadata, dict) else {}


def concept_source_refs(concept: OkfConcept) -> list[str]:
    refs = concept.frontmatter.get("source_refs", [])
    if isinstance(refs, list):
        return [str(ref) for ref in refs]
    return [str(refs)] if refs else []


def source_ref_value(concept: OkfConcept, key: str) -> str:
    prefix = f"{key}:"
    return next((ref[len(prefix):] for ref in concept_source_refs(concept) if ref.startswith(prefix)), "")


def concept_title(concept: OkfConcept) -> str:
    return str(concept.frontmatter.get("title", "")).strip()


def concept_description(concept: OkfConcept) -> str:
    direct = concept.frontmatter.get("description") or concept.frontmatter.get("summary")
    if direct:
        return str(direct).strip()
    lines: list[str] = []
    for line in concept.body.splitlines():
        stripped = line.strip()
        if stripped == "# Citations":
            break
        if not stripped or stripped.startswith("# ") or stripped.startswith("Status: `"):
            continue
        lines.append(stripped)
    return " ".join(lines).strip()


def compact_arguments(arguments: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in arguments.items() if value not in (None, "")}


def promotion_reason(concept: OkfConcept) -> str:
    return f"Reviewed OKF promotion from {concept.path}"


def preflight_bundle_promotions(operations: Any, bundle_dir: str | Path) -> BundlePromotionPreflight:
    """Compare a promotion plan with current runtime state using a read-only DB."""
    plan = plan_bundle_promotions(bundle_dir)
    db_path = Path(getattr(operations, "db_path", ""))
    if not db_path.is_file():
        errors = list(plan.errors) + [f"runtime database does not exist: {db_path}"]
        return BundlePromotionPreflight(False, plan.digest, errors=errors, warnings=list(plan.warnings))
    try:
        conn = open_read_only_database(db_path)
        entries = [preflight_proposal(conn, proposal) for proposal in plan.proposals]
    except sqlite3.Error as exc:
        errors = list(plan.errors) + [f"runtime preflight failed: {exc}"]
        return BundlePromotionPreflight(False, plan.digest, errors=errors, warnings=list(plan.warnings))
    finally:
        if "conn" in locals():
            conn.close()
    safe = {"create", "no-op", "update"}
    ready = plan.ok and all(entry.classification in safe for entry in entries)
    return BundlePromotionPreflight(True, plan.digest, entries, ready, list(plan.warnings), list(plan.errors))


def build_promotion_approval(
    operations: Any,
    bundle_dir: str | Path,
    reviewed_plan_digest: str,
    selected_proposal_ids: list[str],
    actor: str,
    reason: str,
) -> PromotionApprovalReceipt:
    """Build an approval receipt without dispatching or writing runtime state."""
    plan = plan_bundle_promotions(bundle_dir)
    preflight = preflight_bundle_promotions(operations, bundle_dir)
    errors = approval_input_errors(actor, reason, selected_proposal_ids)
    if reviewed_plan_digest != preflight.plan_digest:
        errors.append("reviewed plan digest does not match current preflight")
    errors.extend(preflight.errors)
    selections, selection_errors = approval_selections(plan, preflight, selected_proposal_ids)
    errors.extend(selection_errors)
    actor_value = actor.strip()
    reason_value = reason.strip()
    digest = approval_receipt_digest(actor_value, reason_value, preflight.plan_digest, selections) if not errors else ""
    warnings = approval_warnings(preflight, plan, selections)
    return PromotionApprovalReceipt(not errors, actor_value, reason_value, preflight.plan_digest, digest, selections if not errors else [], warnings, errors)


def execute_approved_promotion(
    operations: Any,
    bundle_dir: str | Path,
    approval: PromotionApprovalReceipt,
    audit: dict[str, str] | None = None,
) -> PromotionExecutionReceipt:
    """Execute exactly one fresh, approval-bound proposal through the OTA shim."""
    initial_errors = execution_receipt_errors(approval)
    if initial_errors:
        return rejected_execution(approval, initial_errors)
    plan = plan_bundle_promotions(bundle_dir)
    preflight = preflight_bundle_promotions(operations, bundle_dir)
    proposal_id = approval.selections[0].proposal_id
    selections, errors = validate_execution_approval(plan, preflight, approval, proposal_id)
    if errors:
        return rejected_execution(approval, errors, proposal_id)
    selection = selections[0]
    entry = next(item for item in preflight.entries if item.proposal_id == proposal_id)
    if selection.classification == "no-op":
        return skipped_execution(approval, selection, entry)
    return invoke_approved_selection(operations, approval, selection, entry, audit)


def validate_execution_approval(
    plan: BundlePromotionPlan,
    preflight: BundlePromotionPreflight,
    approval: PromotionApprovalReceipt,
    proposal_id: str,
) -> tuple[list[PromotionApprovalSelection], list[str]]:
    errors = list(preflight.errors)
    if plan.digest != approval.plan_digest or preflight.plan_digest != approval.plan_digest:
        errors.append("approved plan digest does not match current preflight")
    stored_digest = approval_receipt_digest(approval.actor, approval.reason, approval.plan_digest, approval.selections)
    if stored_digest != approval.approval_digest:
        errors.append("approval receipt digest is invalid")
    selections, selection_errors = approval_selections(plan, preflight, [proposal_id])
    errors.extend(selection_errors)
    if not selection_errors:
        current_digest = approval_receipt_digest(approval.actor, approval.reason, preflight.plan_digest, selections)
        if current_digest != approval.approval_digest:
            errors.append("approved proposal snapshot no longer matches current plan or preflight")
    return selections, errors


def skipped_execution(
    approval: PromotionApprovalReceipt,
    selection: PromotionApprovalSelection,
    entry: PromotionPreflightEntry,
) -> PromotionExecutionReceipt:
    return PromotionExecutionReceipt(
        True,
        "skipped",
        approval.approval_digest,
        approval.plan_digest,
        selection.proposal_id,
        selection.operation,
        selection.classification,
        entry,
        record_ref=no_op_record_ref(selection.operation, entry),
        warnings=list(approval.warnings),
    )


def invoke_approved_selection(
    operations: Any,
    approval: PromotionApprovalReceipt,
    selection: PromotionApprovalSelection,
    entry: PromotionPreflightEntry,
    audit: dict[str, str] | None,
) -> PromotionExecutionReceipt:
    from .ota_shim import LocalOtaMemoryShim

    audit_context = approved_audit_context(approval, audit)
    shim_result = LocalOtaMemoryShim(getattr(operations, "db_path"), getattr(operations, "owner_agent_id", None)).call(
        selection.operation,
        dict(selection.arguments),
        audit=audit_context,
    )
    return PromotionExecutionReceipt(
        True,
        "executed",
        approval.approval_digest,
        approval.plan_digest,
        selection.proposal_id,
        selection.operation,
        selection.classification,
        entry,
        shim_result,
        write_record_ref(shim_result),
        list(approval.warnings),
    )


def approved_audit_context(
    approval: PromotionApprovalReceipt,
    audit: dict[str, str] | None,
) -> dict[str, str]:
    context = dict(audit or {})
    context.setdefault("version", "okf-approved-promotion")
    context.setdefault("job_id", approval.approval_digest[:24])
    return context


def execution_receipt_errors(approval: PromotionApprovalReceipt) -> list[str]:
    errors: list[str] = []
    if not approval.ok:
        errors.append("approval receipt is not valid")
    if not approval.approval_digest:
        errors.append("approval digest is required")
    if len(approval.selections) != 1:
        errors.append("approved execution requires exactly one selected proposal")
    return errors


def rejected_execution(
    approval: PromotionApprovalReceipt,
    errors: list[str],
    proposal_id: str = "",
) -> PromotionExecutionReceipt:
    return PromotionExecutionReceipt(
        False,
        "rejected",
        approval.approval_digest,
        approval.plan_digest,
        proposal_id,
        warnings=list(approval.warnings),
        errors=errors,
    )


def write_record_ref(shim_result: dict[str, Any]) -> dict[str, str]:
    result = shim_result.get("result", {})
    if not isinstance(result, dict):
        return {}
    return {
        key: str(result[key])
        for key in ("record_type", "record_id", "status")
        if result.get(key) not in (None, "")
    }


def no_op_record_ref(operation: str, entry: PromotionPreflightEntry) -> dict[str, str]:
    if not entry.current_records:
        return {}
    current = entry.current_records[0]
    record_types = {
        "memory.upsert_project": "project",
        "memory.upsert_task": "task",
        "memory.upsert_preference": "preference",
        "memory.earo.record_external_reference": "observation",
        "memory.earo.record_source_claim": "observation",
        "memory.earo.record_design_pattern": "observation",
    }
    record_ref = {"record_type": record_types.get(operation, "")}
    if current.get("id"):
        record_ref["record_id"] = str(current["id"])
    return {key: value for key, value in record_ref.items() if value}


def approval_input_errors(actor: str, reason: str, selected_ids: list[str]) -> list[str]:
    errors: list[str] = []
    if not actor.strip():
        errors.append("approval actor is required")
    if not reason.strip():
        errors.append("approval reason is required")
    if not selected_ids:
        errors.append("at least one proposal must be selected")
    if len(selected_ids) != len(set(selected_ids)):
        errors.append("selected proposal IDs must be unique")
    return errors


def approval_selections(
    plan: BundlePromotionPlan,
    preflight: BundlePromotionPreflight,
    selected_ids: list[str],
) -> tuple[list[PromotionApprovalSelection], list[str]]:
    proposals = {proposal.proposal_id: proposal for proposal in plan.proposals}
    entries = {entry.proposal_id: entry for entry in preflight.entries}
    selections: list[PromotionApprovalSelection] = []
    errors: list[str] = []
    for proposal_id in sorted(selected_ids):
        proposal = proposals.get(proposal_id)
        entry = entries.get(proposal_id)
        if proposal is None or entry is None:
            errors.append(f"unknown proposal ID {proposal_id}")
            continue
        if entry.classification not in APPROVABLE_PREFLIGHT_CLASSIFICATIONS:
            errors.append(f"proposal {proposal_id} classification {entry.classification} is not approvable")
            continue
        selections.append(approval_selection(proposal, entry))
    return selections, errors


def approval_selection(proposal: PromotionProposal, entry: PromotionPreflightEntry) -> PromotionApprovalSelection:
    return PromotionApprovalSelection(
        proposal.proposal_id,
        proposal.source_path,
        proposal.operation,
        entry.classification,
        entry.reason,
        dict(proposal.arguments),
        dict(proposal.provenance),
    )


def approval_receipt_digest(
    actor: str,
    reason: str,
    plan_digest: str,
    selections: list[PromotionApprovalSelection],
) -> str:
    payload = {
        "actor": actor,
        "reason": reason,
        "plan_digest": plan_digest,
        "selections": [approval_selection_payload(selection) for selection in selections],
    }
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def approval_selection_payload(selection: PromotionApprovalSelection) -> dict[str, Any]:
    return {
        "proposal_id": selection.proposal_id,
        "source_path": selection.source_path,
        "operation": selection.operation,
        "classification": selection.classification,
        "classification_reason": selection.classification_reason,
        "arguments": selection.arguments,
        "provenance": selection.provenance,
    }


def approval_warnings(
    preflight: BundlePromotionPreflight,
    plan: BundlePromotionPlan,
    selections: list[PromotionApprovalSelection],
) -> list[str]:
    selected_ids = {selection.proposal_id for selection in selections}
    warnings = list(preflight.warnings)
    for proposal in plan.proposals:
        if proposal.proposal_id in selected_ids:
            warnings.extend(proposal.warnings)
    return sorted(set(warnings))


def open_read_only_database(db_path: Path) -> sqlite3.Connection:
    uri = f"file:{db_path.resolve().as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    return conn


def preflight_proposal(conn: sqlite3.Connection, proposal: PromotionProposal) -> PromotionPreflightEntry:
    if not proposal.ready:
        reason = "; ".join(proposal.blockers) or "proposal is unsupported"
        return preflight_entry(proposal, "unsupported", reason)
    classifiers = {
        "memory.upsert_project": preflight_project,
        "memory.upsert_task": preflight_task,
        "memory.upsert_preference": preflight_preference,
        "memory.earo.record_external_reference": preflight_earo,
        "memory.earo.record_source_claim": preflight_earo,
        "memory.earo.record_design_pattern": preflight_earo,
    }
    classifier = classifiers.get(proposal.operation)
    if classifier is None:
        return preflight_entry(proposal, "unsupported", "no runtime preflight classifier")
    return classifier(conn, proposal)


def preflight_project(conn: sqlite3.Connection, proposal: PromotionProposal) -> PromotionPreflightEntry:
    row = conn.execute("SELECT id, name, status, summary FROM projects WHERE name = ?", (proposal.arguments["name"],)).fetchone()
    if row is None:
        return preflight_entry(proposal, "create", "project name is not present")
    current = row_dict(row)
    same = current["status"] == proposal.arguments.get("status", "active") and current["summary"] == proposal.arguments.get("summary", "")
    classification = "no-op" if same else "update"
    reason = "project already matches" if same else "project upsert would change current fields"
    return preflight_entry(proposal, classification, reason, [current])


def preflight_task(conn: sqlite3.Connection, proposal: PromotionProposal) -> PromotionPreflightEntry:
    rows = conn.execute("SELECT id, title, status, summary FROM tasks WHERE title = ? ORDER BY created_at", (proposal.arguments["title"],)).fetchall()
    current = [row_dict(row) for row in rows]
    if not current:
        return preflight_entry(proposal, "create", "task title is not present")
    exact = [row for row in current if task_matches(row, proposal.arguments)]
    if len(current) == 1 and len(exact) == 1:
        return preflight_entry(proposal, "no-op", "one task already matches", current)
    return preflight_entry(proposal, "duplicate", "task titles are append-only or ambiguous", current)


def task_matches(current: dict[str, Any], arguments: dict[str, Any]) -> bool:
    return current["status"] == arguments.get("status", "open") and current["summary"] == arguments.get("summary", "")


def preflight_preference(conn: sqlite3.Connection, proposal: PromotionProposal) -> PromotionPreflightEntry:
    args = proposal.arguments
    row = conn.execute("SELECT id, actor, key, value, belief_status FROM preferences WHERE actor = ? AND key = ?", (args["actor"], args["key"])).fetchone()
    if row is None:
        return preflight_entry(proposal, "create", "preference key is not present")
    current = row_dict(row)
    if current["value"] == args["value"]:
        return preflight_entry(proposal, "no-op", "preference already matches", [current])
    return preflight_entry(proposal, "conflict", "preference value differs from current belief", [current])


def preflight_earo(conn: sqlite3.Connection, proposal: PromotionProposal) -> PromotionPreflightEntry:
    rows = existing_earo_rows(conn, proposal)
    exact = [row for row in rows if earo_row_matches(row, proposal)]
    if len(exact) > 1:
        return preflight_entry(proposal, "duplicate", "multiple identical EARO records exist", exact)
    if len(exact) == 1:
        return preflight_entry(proposal, "no-op", "one EARO record already matches", exact)
    if rows and proposal.concept_type != "SourceClaim":
        return preflight_entry(proposal, "conflict", "EARO identity exists with different content", rows)
    return preflight_entry(proposal, "create", "no matching EARO record exists", rows)


def existing_earo_rows(conn: sqlite3.Connection, proposal: PromotionProposal) -> list[dict[str, Any]]:
    sql = """
    SELECT observations.id, observations.content, sources.external_refs_json
    FROM observations JOIN sources ON observations.source_id = sources.id
    WHERE sources.channel = 'earo' ORDER BY observations.created_at
    """
    rows = [earo_row_dict(row) for row in conn.execute(sql).fetchall()]
    expected_type, identity_key, identity_value = earo_identity(proposal)
    return [row for row in rows if row["external_refs"].get("earo_type") == expected_type and row["external_refs"].get(identity_key) == identity_value]


def earo_identity(proposal: PromotionProposal) -> tuple[str, str, str]:
    args = proposal.arguments
    if proposal.concept_type == "ExternalReference":
        return "ExternalReference", "title", str(args["title"])
    if proposal.concept_type == "DesignPattern":
        return "DesignPattern", "name", str(args["name"])
    return "SourceClaim", "reference_title", str(args["reference_title"])


def earo_row_matches(current: dict[str, Any], proposal: PromotionProposal) -> bool:
    refs, content = expected_earo_record(proposal)
    return current["external_refs"] == refs and current["content"] == content


def expected_earo_record(proposal: PromotionProposal) -> tuple[dict[str, str], str]:
    args = proposal.arguments
    if proposal.concept_type == "ExternalReference":
        record = EaroExternalReference(args["title"], args.get("url", ""), args.get("summary", ""), args.get("source_type", "external_reference"), args.get("authority", ""), args.get("tags", ""))
        return external_reference_refs(record), external_reference_content(record)
    if proposal.concept_type == "DesignPattern":
        record = EaroDesignPattern(args["name"], args["summary"], args.get("problem", ""), args.get("solution", ""), args.get("tradeoffs", ""), args.get("reference_title", ""), args.get("url", ""), args.get("authority", ""), args.get("tags", ""))
        return design_pattern_refs(record), design_pattern_content(record)
    record = EaroSourceClaim(args["reference_title"], args["claim"], args.get("url", ""), args.get("stance", "supports"), args.get("authority", ""), args.get("quote", ""), args.get("tags", ""))
    return source_claim_refs(record), source_claim_content(record)


def earo_row_dict(row: sqlite3.Row) -> dict[str, Any]:
    try:
        refs = json.loads(row["external_refs_json"] or "{}")
    except json.JSONDecodeError:
        refs = {}
    return {"id": row["id"], "content": row["content"], "external_refs": refs if isinstance(refs, dict) else {}}


def row_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {key: row[key] for key in row.keys()}


def preflight_entry(proposal: PromotionProposal, classification: str, reason: str, current: list[dict[str, Any]] | None = None) -> PromotionPreflightEntry:
    return PromotionPreflightEntry(proposal.proposal_id, proposal.source_path, proposal.operation, classification, reason, current or [])


def parse_concept_text(text: str) -> tuple[dict[str, Any], str, str]:
    if not text.startswith("---\n"):
        return {}, text, "missing YAML frontmatter"
    end = text.find("\n---", 4)
    if end == -1:
        return {}, text, "unterminated YAML frontmatter"
    body_start = end + 4
    body = text[body_start:].lstrip("\n")
    return parse_yaml_block(text[4:end]), body, ""


def parse_frontmatter(text: str) -> dict[str, Any]:
    frontmatter, _, _ = parse_concept_text(text)
    return frontmatter


def parse_yaml_block(block: str) -> dict[str, Any]:
    data: dict[str, Any] = {}
    active_key = ""
    for raw in block.splitlines():
        if not raw.strip():
            continue
        if not raw.startswith(" ") and ":" in raw:
            active_key = parse_top_level_yaml_line(data, raw)
        elif active_key and raw.startswith("  - "):
            if data.get(active_key) is None:
                data[active_key] = []
            data[active_key].append(parse_yaml_scalar(raw[4:]))
        elif active_key and raw.startswith("  ") and ":" in raw:
            if data.get(active_key) is None:
                data[active_key] = {}
            key, value = raw.strip().split(":", 1)
            data[active_key][key.strip()] = parse_yaml_scalar(value)
    return {key: ([] if value is None else value) for key, value in data.items()}


def parse_top_level_yaml_line(data: dict[str, Any], raw: str) -> str:
    key, value = raw.split(":", 1)
    key = key.strip()
    value = value.strip()
    data[key] = parse_yaml_scalar(value) if value else None
    return key


def parse_yaml_scalar(value: str) -> Any:
    text = value.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {'"', "'"}:
        text = text[1:-1]
    return text.replace('\\"', '"').replace('\\\\', '\\')


def link_warnings(root: Path, source_path: Path, body: str) -> list[str]:
    warnings: list[str] = []
    for target in markdown_link_targets(body):
        if is_external_link(target):
            continue
        clean_target = target.split("#", 1)[0]
        if clean_target and not (source_path.parent / clean_target).resolve().is_file():
            relative = source_path.relative_to(root).as_posix()
            warnings.append(f"{relative}: broken link {target}")
    return warnings


def markdown_link_targets(body: str) -> list[str]:
    targets: list[str] = []
    cursor = 0
    while True:
        start = body.find("](", cursor)
        if start == -1:
            return targets
        end = body.find(")", start + 2)
        if end == -1:
            return targets
        targets.append(body[start + 2:end].strip())
        cursor = end + 1


def is_external_link(target: str) -> bool:
    lowered = target.lower()
    return lowered.startswith(("http://", "https://", "mailto:", "#"))


def validation_result(result: BundleValidation) -> dict[str, Any]:
    return {"ok": result.ok, "concept_count": result.concept_count, "warnings": result.warnings, "errors": result.errors}


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def slug(value: str) -> str:
    chars = [char.lower() if char.isalnum() else "-" for char in value.strip()]
    compact = "-".join(part for part in "".join(chars).split("-") if part)
    return compact or "untitled"
