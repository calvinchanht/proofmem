"""Quarantined post-MVP multi-hop reasoning prototype.

Graph-assisted reasoning is intentionally deferred until retrieval quality gates
show graph-shaped failures. The maintained runtime should not import speculative
semantic/scoring/compression modules that are not present in the repository.
"""

from __future__ import annotations

from typing import Any


class UnsupportedReasoningFeature(RuntimeError):
    """Raised when the stale reasoning prototype is invoked."""


class MultiHopReasoner:
    """Deprecated placeholder for deferred graph-assisted reasoning."""

    def __init__(self, graph: Any, *_args: object, **_kwargs: object) -> None:
        self.graph = graph

    def traverse(self, *_args: object, **_kwargs: object) -> list[tuple[float, str]]:
        raise UnsupportedReasoningFeature(
            "memory_api.reasoning is quarantined until #13 has eval-proven "
            "graph-shaped retrieval failures. Use MemoryOperations recall "
            "and context-pack APIs for supported retrieval."
        )
