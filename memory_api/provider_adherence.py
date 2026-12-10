"""Deterministic, privacy-bounded provider answer adherence checks.

This module deliberately knows nothing about retrieval, storage, prompts, or provider
transport. Callers supply opaque fact identifiers and human-safe labels/aliases.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from enum import Enum
from typing import Iterable, Sequence

_MAX_ANSWER_CHARS = 20_000
_MAX_FACTS = 16
_MAX_ALIASES_PER_FACT = 8
_MAX_TERM_CHARS = 80
_MAX_REPAIR_CHARS = 500
_ID_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
_TOKEN_RE = re.compile(r"[^\W_]+", flags=re.UNICODE)


class AdherenceOutcome(str, Enum):
    """Closed set of deterministic provider-adherence outcomes."""

    COMPLETE = "complete"
    PARTIAL = "partial"
    ABSENT = "absent"
    MALFORMED = "malformed"
    LEAKAGE_SENSITIVE = "leakage-sensitive"


@dataclass(frozen=True, slots=True)
class RequiredFact:
    """Privacy-safe fact descriptor.

    ``fact_id`` is opaque and durable. ``safe_label`` may be shown in a repair
    instruction. ``aliases`` are conservative answer-match phrases and must also
    be safe for host-side processing.
    """

    fact_id: str
    safe_label: str
    aliases: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class AdherenceResult:
    outcome: AdherenceOutcome
    matched_fact_ids: tuple[str, ...] = ()
    missing_fact_ids: tuple[str, ...] = ()
    leakage_marker_ids: tuple[str, ...] = ()
    repair_instruction: str | None = None
    error_code: str | None = None


def _tokens(value: str) -> tuple[str, ...]:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return tuple(_TOKEN_RE.findall(normalized))


def _contains_phrase(haystack: tuple[str, ...], needle: tuple[str, ...]) -> bool:
    if not needle or len(needle) > len(haystack):
        return False
    width = len(needle)
    return any(
        haystack[index : index + width] == needle
        for index in range(len(haystack) - width + 1)
    )


def _valid_term(value: object) -> bool:
    return (
        isinstance(value, str)
        and 1 <= len(value) <= _MAX_TERM_CHARS
        and value == value.strip()
        and "\n" not in value
        and "\r" not in value
        and "\x00" not in value
        and bool(_tokens(value))
    )


def _validate_facts(required_facts: object) -> tuple[RequiredFact, ...] | str:
    if not isinstance(required_facts, Sequence) or isinstance(
        required_facts, (str, bytes)
    ):
        return "invalid_required_facts"
    facts = tuple(required_facts)
    if not 1 <= len(facts) <= _MAX_FACTS or not all(
        isinstance(item, RequiredFact) for item in facts
    ):
        return "invalid_required_facts"
    error = _validate_fact_members(facts)
    return error or facts


def _validate_fact_members(facts: tuple[RequiredFact, ...]) -> str | None:
    ids: set[str] = set()
    owned_aliases: dict[tuple[str, ...], str] = {}
    for fact in facts:
        error = _validate_fact(fact, ids, owned_aliases)
        if error:
            return error
    return None


def _validate_fact(
    fact: RequiredFact,
    ids: set[str],
    owned_aliases: dict[tuple[str, ...], str],
) -> str | None:
    if not _ID_RE.fullmatch(fact.fact_id) or fact.fact_id in ids:
        return "invalid_fact_id"
    ids.add(fact.fact_id)
    if not _valid_term(fact.safe_label):
        return "invalid_safe_label"
    if not isinstance(fact.aliases, tuple) or not 1 <= len(
        fact.aliases
    ) <= _MAX_ALIASES_PER_FACT:
        return "invalid_aliases"
    if not all(_valid_term(alias) for alias in fact.aliases):
        return "invalid_aliases"
    aliases = {_tokens(fact.safe_label), *(_tokens(alias) for alias in fact.aliases)}
    for alias in aliases:
        prior = owned_aliases.get(alias)
        if prior is not None and prior != fact.fact_id:
            return "ambiguous_alias"
        owned_aliases[alias] = fact.fact_id
    return None


def _validate_markers(forbidden_markers: object) -> tuple[tuple[str, ...], ...] | str:
    if not isinstance(forbidden_markers, Sequence) or isinstance(
        forbidden_markers, (str, bytes)
    ):
        return "invalid_forbidden_markers"
    if not all(_valid_term(marker) for marker in forbidden_markers):
        return "invalid_forbidden_markers"
    marker_tokens = tuple(_tokens(marker) for marker in forbidden_markers)
    if len(marker_tokens) != len(set(marker_tokens)):
        return "duplicate_forbidden_marker"
    return marker_tokens


def _validate_inputs(
    answer: object,
    required_facts: object,
    forbidden_markers: object,
    repair_already_attempted: object,
) -> tuple[str, tuple[RequiredFact, ...], tuple[tuple[str, ...], ...]] | str:
    if not isinstance(answer, str) or len(answer) > _MAX_ANSWER_CHARS or "\x00" in answer:
        return "invalid_answer"
    if not isinstance(repair_already_attempted, bool):
        return "invalid_repair_state"
    facts = _validate_facts(required_facts)
    if isinstance(facts, str):
        return facts
    markers = _validate_markers(forbidden_markers)
    if isinstance(markers, str):
        return markers
    return answer, facts, markers

def _repair_instruction(missing: Iterable[RequiredFact]) -> str | None:
    labels = [fact.safe_label for fact in missing]
    instruction = "Revise the answer once to explicitly include: " + "; ".join(labels) + "."
    if len(instruction) > _MAX_REPAIR_CHARS:
        return None
    return instruction


def _leakage_result(
    answer_tokens: tuple[str, ...],
    facts: tuple[RequiredFact, ...],
    marker_tokens: tuple[tuple[str, ...], ...],
) -> AdherenceResult | None:
    leakage_ids = tuple(
        f"forbidden_marker_{index + 1}"
        for index, marker in enumerate(marker_tokens)
        if _contains_phrase(answer_tokens, marker)
    )
    if not leakage_ids:
        return None
    return AdherenceResult(
        AdherenceOutcome.LEAKAGE_SENSITIVE,
        missing_fact_ids=tuple(fact.fact_id for fact in facts),
        leakage_marker_ids=leakage_ids,
    )


def _partition_facts(
    answer_tokens: tuple[str, ...], facts: tuple[RequiredFact, ...]
) -> tuple[list[RequiredFact], list[RequiredFact]]:
    matched: list[RequiredFact] = []
    missing: list[RequiredFact] = []
    for fact in facts:
        aliases = {_tokens(fact.safe_label), *(_tokens(alias) for alias in fact.aliases)}
        target = matched if any(
            _contains_phrase(answer_tokens, alias) for alias in aliases
        ) else missing
        target.append(fact)
    return matched, missing


def _adherence_outcome(
    matched: list[RequiredFact], missing: list[RequiredFact]
) -> AdherenceOutcome:
    if not missing:
        return AdherenceOutcome.COMPLETE
    if matched:
        return AdherenceOutcome.PARTIAL
    return AdherenceOutcome.ABSENT


def _adherence_result(
    matched: list[RequiredFact],
    missing: list[RequiredFact],
    repair_already_attempted: bool,
) -> AdherenceResult:
    outcome = _adherence_outcome(matched, missing)
    repair = None
    if outcome in (AdherenceOutcome.PARTIAL, AdherenceOutcome.ABSENT):
        repair = None if repair_already_attempted else _repair_instruction(missing)
        if repair is None and not repair_already_attempted:
            return AdherenceResult(
                AdherenceOutcome.MALFORMED, error_code="repair_instruction_too_long"
            )
    return AdherenceResult(
        outcome,
        matched_fact_ids=tuple(fact.fact_id for fact in matched),
        missing_fact_ids=tuple(fact.fact_id for fact in missing),
        repair_instruction=repair,
    )


def validate_provider_answer(
    answer: object,
    required_facts: object,
    *,
    forbidden_markers: object = (),
    repair_already_attempted: object = False,
) -> AdherenceResult:
    """Validate one provider answer using conservative deterministic matching.

    Invalid inputs fail closed as ``malformed``. Leakage markers take precedence
    over fact completeness. At most one safe-label-only repair is returned.
    """

    validated = _validate_inputs(
        answer, required_facts, forbidden_markers, repair_already_attempted
    )
    if isinstance(validated, str):
        return AdherenceResult(AdherenceOutcome.MALFORMED, error_code=validated)
    answer_text, facts, marker_tokens = validated
    answer_tokens = _tokens(answer_text)
    leakage = _leakage_result(answer_tokens, facts, marker_tokens)
    if leakage:
        return leakage
    matched, missing = _partition_facts(answer_tokens, facts)
    return _adherence_result(matched, missing, repair_already_attempted)
