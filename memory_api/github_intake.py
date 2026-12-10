"""Review-only GitHub repository intake for EARO proposals.

The intake boundary resolves an explicit repository revision through an injected
fetch adapter, verifies selected documents, and stages EARO operation proposals.
It never opens or writes the OTA-Memory SQLite runtime.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, Protocol

SUPPORTED_DOCUMENT_SUFFIXES = {".md", ".markdown", ".txt"}
CLAIM_SECTION_NAMES = {"claims", "source claims"}
PATTERN_SECTION_NAMES = {"design patterns", "patterns"}
COMPONENT_SECTION_NAMES = {"memory components"}


@dataclass(frozen=True)
class GitHubRepositoryRequest:
    owner: str
    repository: str
    revision: str
    document_paths: list[str]


@dataclass(frozen=True)
class GitHubRevision:
    commit_sha: str
    url: str = ""


@dataclass(frozen=True)
class GitHubDocument:
    path: str
    content: str
    blob_sha: str
    commit_sha: str
    url: str = ""


class GitHubRepositoryFetcher(Protocol):
    def resolve_revision(self, owner: str, repository: str, revision: str) -> GitHubRevision: ...

    def fetch_document(
        self,
        owner: str,
        repository: str,
        commit_sha: str,
        path: str,
    ) -> GitHubDocument | None: ...


@dataclass(frozen=True)
class RepositoryIntakeProposal:
    proposal_id: str
    concept_type: str
    operation: str
    source_path: str
    arguments: dict[str, Any]
    provenance: dict[str, str]


@dataclass(frozen=True)
class RepositoryIntakeResult:
    ok: bool
    repository: str
    requested_revision: str
    resolved_commit_sha: str = ""
    proposals: list[RepositoryIntakeProposal] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def stage_github_repository(
    request: GitHubRepositoryRequest,
    fetcher: GitHubRepositoryFetcher,
) -> RepositoryIntakeResult:
    """Stage verified repository documents as review-only EARO proposals."""
    errors, paths = validate_request(request)
    repository = f"{request.owner}/{request.repository}"
    if errors:
        return RepositoryIntakeResult(False, repository, request.revision, errors=errors)
    try:
        revision = fetcher.resolve_revision(request.owner, request.repository, request.revision)
    except Exception as exc:
        return RepositoryIntakeResult(False, repository, request.revision, errors=[f"revision resolution failed: {exc}"])
    if not revision.commit_sha:
        return RepositoryIntakeResult(False, repository, request.revision, errors=["resolved revision is missing commit SHA"])
    proposals, warnings = stage_documents(request, revision, paths, fetcher)
    return RepositoryIntakeResult(True, repository, request.revision, revision.commit_sha, proposals, sorted(set(warnings)))


def validate_request(request: GitHubRepositoryRequest) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    for label, value in (("owner", request.owner), ("repository", request.repository), ("revision", request.revision)):
        if not value.strip():
            errors.append(f"{label} is required")
    paths: list[str] = []
    for raw_path in request.document_paths:
        path = normalize_document_path(raw_path)
        if not path:
            errors.append(f"invalid document path: {raw_path}")
        elif path not in paths:
            paths.append(path)
    if not request.document_paths:
        errors.append("at least one document path is required")
    return errors, paths


def normalize_document_path(raw_path: str) -> str:
    if not isinstance(raw_path, str) or not raw_path or "\\" in raw_path:
        return ""
    path = PurePosixPath(raw_path)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        return ""
    return path.as_posix()


def stage_documents(
    request: GitHubRepositoryRequest,
    revision: GitHubRevision,
    paths: list[str],
    fetcher: GitHubRepositoryFetcher,
) -> tuple[list[RepositoryIntakeProposal], list[str]]:
    proposals: list[RepositoryIntakeProposal] = []
    warnings: list[str] = []
    for path in paths:
        if PurePosixPath(path).suffix.lower() not in SUPPORTED_DOCUMENT_SUFFIXES:
            warnings.append(f"unsupported document type skipped: {path}")
            continue
        document = fetch_selected_document(request, revision, path, fetcher, warnings)
        if document is None:
            continue
        staged, extraction_warnings = document_proposals(request, revision, document)
        proposals.extend(staged)
        warnings.extend(extraction_warnings)
    return proposals, warnings


def fetch_selected_document(
    request: GitHubRepositoryRequest,
    revision: GitHubRevision,
    path: str,
    fetcher: GitHubRepositoryFetcher,
    warnings: list[str],
) -> GitHubDocument | None:
    try:
        document = fetcher.fetch_document(request.owner, request.repository, revision.commit_sha, path)
    except Exception as exc:
        warnings.append(f"document fetch failed for {path}: {exc}")
        return None
    if document is None:
        warnings.append(f"selected document is missing: {path}")
        return None
    if normalize_document_path(document.path) != path:
        warnings.append(f"fetch adapter returned a different document and it was skipped: {path}")
        return None
    if document.commit_sha != revision.commit_sha:
        warnings.append(f"selected document changed revision and was skipped: {path}")
        return None
    if not document.blob_sha:
        warnings.append(f"selected document lacks blob provenance and was skipped: {path}")
        return None
    return document


def document_proposals(
    request: GitHubRepositoryRequest,
    revision: GitHubRevision,
    document: GitHubDocument,
) -> tuple[list[RepositoryIntakeProposal], list[str]]:
    provenance = document_provenance(request, revision, document)
    title = document_title(request, document)
    proposals = [external_reference_proposal(title, document, provenance)]
    claims = source_claims(document.content)
    proposals.extend(source_claim_proposal(title, claim, stance, document, provenance) for stance, claim in claims)
    patterns, warnings = design_patterns(document.content, document.path)
    proposals.extend(design_pattern_proposal(title, name, summary, document, provenance) for name, summary in patterns)
    components, component_warnings = memory_components(document.content, document.path)
    proposals.extend(memory_component_proposal(title, component, document, provenance) for component in components)
    return proposals, warnings + component_warnings


def document_provenance(
    request: GitHubRepositoryRequest,
    revision: GitHubRevision,
    document: GitHubDocument,
) -> dict[str, str]:
    return {
        "provider": "github",
        "owner": request.owner,
        "repository": request.repository,
        "requested_revision": request.revision,
        "commit_sha": revision.commit_sha,
        "blob_sha": document.blob_sha,
        "path": document.path,
        "url": document.url,
    }


def external_reference_proposal(
    title: str,
    document: GitHubDocument,
    provenance: dict[str, str],
) -> RepositoryIntakeProposal:
    arguments = {
        "title": title,
        "url": document.url,
        "summary": document_summary(document.content),
        "source_type": "github_repository_document",
        "authority": repository_authority(provenance),
        "tags": "github,repository-intake",
    }
    return proposal("ExternalReference", "memory.earo.record_external_reference", document.path, arguments, provenance)


def source_claim_proposal(
    reference_title: str,
    claim: str,
    stance: str,
    document: GitHubDocument,
    provenance: dict[str, str],
) -> RepositoryIntakeProposal:
    arguments = {
        "reference_title": reference_title,
        "claim": claim,
        "url": document.url,
        "stance": stance,
        "authority": repository_authority(provenance),
        "quote": claim,
        "tags": "github,repository-intake",
    }
    return proposal("SourceClaim", "memory.earo.record_source_claim", document.path, arguments, provenance)


def design_pattern_proposal(
    reference_title: str,
    name: str,
    summary: str,
    document: GitHubDocument,
    provenance: dict[str, str],
) -> RepositoryIntakeProposal:
    arguments = {
        "name": name,
        "summary": summary,
        "reference_title": reference_title,
        "url": document.url,
        "authority": repository_authority(provenance),
        "tags": "github,repository-intake",
    }
    return proposal("DesignPattern", "memory.earo.record_design_pattern", document.path, arguments, provenance)


def memory_component_proposal(
    reference_title: str,
    component: dict[str, str],
    document: GitHubDocument,
    provenance: dict[str, str],
) -> RepositoryIntakeProposal:
    arguments = {
        "reference_title": reference_title,
        "name": component["name"],
        "component_type": component["type"],
        "runtime_role": component.get("runtime", ""),
        "storage_role": component.get("storage", ""),
        "retrieval_role": component.get("retrieval", ""),
        "write_role": component.get("write", ""),
        "safety_role": component.get("safety", ""),
        "ota_tier_mapping": component.get("tiers", ""),
        "confidence": component.get("confidence", ""),
        "source_path": document.path,
        "url": document.url,
        "authority": repository_authority(provenance),
        "tags": "github,repository-intake",
    }
    return proposal("MemoryComponent", "memory.earo.record_memory_component", document.path, arguments, provenance)


def proposal(
    concept_type: str,
    operation: str,
    source_path: str,
    arguments: dict[str, Any],
    provenance: dict[str, str],
) -> RepositoryIntakeProposal:
    payload = {"concept_type": concept_type, "operation": operation, "arguments": arguments, "provenance": provenance}
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    return RepositoryIntakeProposal(f"earop_{digest[:24]}", concept_type, operation, source_path, arguments, provenance)


def repository_authority(provenance: dict[str, str]) -> str:
    return f"github:{provenance['owner']}/{provenance['repository']}"


def document_title(request: GitHubRepositoryRequest, document: GitHubDocument) -> str:
    for line in document.content.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return f"{request.owner}/{request.repository}:{document.path}"


def document_summary(content: str) -> str:
    for line in content.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith(("#", "- ")):
            return stripped[:500]
    return "Selected repository document staged for review."


def source_claims(content: str) -> list[tuple[str, str]]:
    claims: list[tuple[str, str]] = []
    for bullet in section_bullets(content, CLAIM_SECTION_NAMES):
        match = re.match(r"^\[(supports|challenges|neutral)\]\s+(.+)$", bullet, flags=re.IGNORECASE)
        if match:
            claims.append((match.group(1).lower(), match.group(2).strip()))
        else:
            claims.append(("supports", bullet))
    return claims


def design_patterns(content: str, path: str) -> tuple[list[tuple[str, str]], list[str]]:
    patterns: list[tuple[str, str]] = []
    warnings: list[str] = []
    for bullet in section_bullets(content, PATTERN_SECTION_NAMES):
        split = split_pattern(bullet)
        if split is None:
            warnings.append(f"malformed design pattern skipped in {path}: {bullet}")
        else:
            patterns.append(split)
    return patterns, warnings


def split_pattern(bullet: str) -> tuple[str, str] | None:
    for separator in (" :: ", " — ", ": "):
        if separator in bullet:
            name, summary = bullet.split(separator, 1)
            if name.strip() and summary.strip():
                return name.strip(), summary.strip()
    return None


def memory_components(content: str, path: str) -> tuple[list[dict[str, str]], list[str]]:
    components: list[dict[str, str]] = []
    warnings: list[str] = []
    for bullet in section_bullets(content, COMPONENT_SECTION_NAMES):
        component = split_memory_component(bullet)
        if component is None:
            warnings.append(f"malformed memory component skipped in {path}: {bullet}")
        else:
            components.append(component)
    return components, warnings


def split_memory_component(bullet: str) -> dict[str, str] | None:
    if " :: " not in bullet:
        return None
    name, raw_fields = bullet.split(" :: ", 1)
    fields: dict[str, str] = {"name": name.strip()}
    allowed = {"type", "runtime", "storage", "retrieval", "write", "safety", "tiers", "confidence"}
    for item in raw_fields.split(";"):
        if "=" not in item:
            return None
        key, value = item.split("=", 1)
        key, value = key.strip().lower(), value.strip()
        if key not in allowed or not value or key in fields:
            return None
        fields[key] = value
    if not fields["name"] or "type" not in fields:
        return None
    return fields


def section_bullets(content: str, names: set[str]) -> list[str]:
    active = False
    bullets: list[str] = []
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("## "):
            active = stripped[3:].strip().lower() in names
            continue
        if active and stripped.startswith("- "):
            value = stripped[2:].strip()
            if value:
                bullets.append(value)
    return bullets
