"""External-reference architecture record helpers.

EARO records are append-only observations with structured source metadata.
They make external architecture knowledge queryable without promoting it into
canonical project/task/preference projections automatically.
"""

from __future__ import annotations

from dataclasses import dataclass

from .schemas import SourceRef


@dataclass(frozen=True)
class ExternalReference:
    title: str
    url: str = ""
    summary: str = ""
    source_type: str = "external_reference"
    authority: str = ""
    tags: str = ""


@dataclass(frozen=True)
class SourceClaim:
    reference_title: str
    claim: str
    url: str = ""
    stance: str = "supports"
    authority: str = ""
    quote: str = ""
    tags: str = ""


@dataclass(frozen=True)
class DesignPattern:
    name: str
    summary: str
    problem: str = ""
    solution: str = ""
    tradeoffs: str = ""
    reference_title: str = ""
    url: str = ""
    authority: str = ""
    tags: str = ""


@dataclass(frozen=True)
class MemoryComponent:
    reference_title: str
    name: str
    component_type: str
    runtime_role: str = ""
    storage_role: str = ""
    retrieval_role: str = ""
    write_role: str = ""
    safety_role: str = ""
    ota_tier_mapping: str = ""
    confidence: str = ""
    source_path: str = ""
    url: str = ""
    authority: str = ""
    tags: str = ""


def external_reference_source(reference: ExternalReference) -> SourceRef:
    return SourceRef(kind="external_reference", channel="earo", actor=reference.authority or "unknown", external_refs=external_reference_refs(reference))


def source_claim_source(claim: SourceClaim) -> SourceRef:
    return SourceRef(kind="source_claim", channel="earo", actor=claim.authority or "unknown", external_refs=source_claim_refs(claim))


def design_pattern_source(pattern: DesignPattern) -> SourceRef:
    return SourceRef(kind="design_pattern", channel="earo", actor=pattern.authority or "unknown", external_refs=design_pattern_refs(pattern))


def memory_component_source(component: MemoryComponent) -> SourceRef:
    return SourceRef(kind="memory_component", channel="earo", actor=component.authority or "unknown", external_refs=memory_component_refs(component))


def external_reference_content(reference: ExternalReference) -> str:
    lines = ["EARO ExternalReference", f"Title: {reference.title}"]
    lines.extend(optional_lines(("URL", reference.url), ("Type", reference.source_type), ("Authority", reference.authority), ("Tags", reference.tags), ("Summary", reference.summary)))
    return "\n".join(lines)


def source_claim_content(claim: SourceClaim) -> str:
    lines = ["EARO SourceClaim", f"Reference: {claim.reference_title}", f"Stance: {claim.stance}", f"Claim: {claim.claim}"]
    lines.extend(optional_lines(("URL", claim.url), ("Authority", claim.authority), ("Tags", claim.tags), ("Quote", claim.quote)))
    return "\n".join(lines)


def design_pattern_content(pattern: DesignPattern) -> str:
    lines = ["EARO DesignPattern", f"Name: {pattern.name}", f"Summary: {pattern.summary}"]
    lines.extend(optional_lines(("Problem", pattern.problem), ("Solution", pattern.solution), ("Tradeoffs", pattern.tradeoffs), ("Reference", pattern.reference_title), ("URL", pattern.url), ("Authority", pattern.authority), ("Tags", pattern.tags)))
    return "\n".join(lines)


def memory_component_content(component: MemoryComponent) -> str:
    lines = ["EARO MemoryComponent", f"Reference: {component.reference_title}", f"Name: {component.name}", f"Type: {component.component_type}"]
    lines.extend(optional_lines(("Runtime role", component.runtime_role), ("Storage role", component.storage_role), ("Retrieval role", component.retrieval_role), ("Write role", component.write_role), ("Safety role", component.safety_role), ("OTA tier mapping", component.ota_tier_mapping), ("Confidence", component.confidence), ("Source path", component.source_path), ("URL", component.url), ("Authority", component.authority), ("Tags", component.tags)))
    return "\n".join(lines)


def external_reference_refs(reference: ExternalReference) -> dict[str, str]:
    return compact_refs({"earo_type": "ExternalReference", "title": reference.title, "url": reference.url, "source_type": reference.source_type, "authority": reference.authority, "tags": reference.tags})


def source_claim_refs(claim: SourceClaim) -> dict[str, str]:
    return compact_refs({"earo_type": "SourceClaim", "reference_title": claim.reference_title, "url": claim.url, "stance": claim.stance, "authority": claim.authority, "tags": claim.tags})


def design_pattern_refs(pattern: DesignPattern) -> dict[str, str]:
    return compact_refs({"earo_type": "DesignPattern", "name": pattern.name, "reference_title": pattern.reference_title, "url": pattern.url, "authority": pattern.authority, "tags": pattern.tags})


def memory_component_refs(component: MemoryComponent) -> dict[str, str]:
    return compact_refs({"earo_type": "MemoryComponent", "reference_title": component.reference_title, "name": component.name, "component_type": component.component_type, "runtime_role": component.runtime_role, "storage_role": component.storage_role, "retrieval_role": component.retrieval_role, "write_role": component.write_role, "safety_role": component.safety_role, "ota_tier_mapping": component.ota_tier_mapping, "confidence": component.confidence, "source_path": component.source_path, "url": component.url, "authority": component.authority, "tags": component.tags})


def optional_lines(*pairs: tuple[str, str]) -> list[str]:
    return [f"{label}: {value}" for label, value in pairs if value]


def compact_refs(refs: dict[str, str]) -> dict[str, str]:
    return {key: value for key, value in refs.items() if value}
