# Hybrid Semantic + Symbolic Ranking (v0.5 adaptive)

from typing import Any, Dict, List
import time


class HybridRanker:
    def __init__(self, semantic_weight: float = 0.65, raw_weight: float = 0.35, decay_half_life: float = 3600.0):
        self.semantic_weight = semantic_weight
        self.raw_weight = raw_weight
        self.decay_half_life = decay_half_life
        self.last_feedback_ts = time.time()
        self.feedback_bias = 0.0

    def update_feedback(self, score: float):
        """Adjust bias based on downstream usefulness feedback."""
        self.feedback_bias = max(-0.3, min(0.3, self.feedback_bias + (score - 0.5) * 0.1))
        self.last_feedback_ts = time.time()

    def _decay_factor(self) -> float:
        age = time.time() - self.last_feedback_ts
        return 0.5 ** (age / self.decay_half_life)

    def _flatten_raw(self, raw: Any) -> List[str]:
        if raw is None:
            return []
        if isinstance(raw, list):
            return [str(x) for x in raw]
        if isinstance(raw, dict):
            return [f"{k}:{v}" for k, v in raw.items()]
        return [str(raw)]

    def score_raw(self, query: str, raw_items: List[str]) -> List[tuple]:
        q = set(query.lower().split())
        scored = []
        for item in raw_items:
            tokens = set(item.lower().split())
            overlap = len(q & tokens)
            scored.append((overlap, item))
        return scored

    def fuse(self, query: str, semantic_hits: List, raw_result: Any) -> Dict:
        decay = self._decay_factor()
        semantic_weight, raw_weight = self._normalized_weights(decay)
        fused = self._semantic_rows(semantic_hits, semantic_weight)
        fused.extend(self._raw_rows(query, raw_result, raw_weight))
        fused.sort(key=lambda x: x["score"], reverse=True)
        return self._fuse_result(fused, semantic_weight, raw_weight, decay)

    def _normalized_weights(self, decay: float) -> tuple[float, float]:
        semantic = self.semantic_weight * (1.0 + self.feedback_bias) * decay
        raw = self.raw_weight * (1.0 - self.feedback_bias) * decay
        total = semantic + raw if (semantic + raw) != 0 else 1.0
        return semantic / total, raw / total

    def _semantic_rows(self, semantic_hits: List, weight: float) -> list[dict[str, Any]]:
        return [{"text": text, "score": float(score) * weight, "source": "semantic"} for score, text in semantic_hits]

    def _raw_rows(self, query: str, raw_result: Any, weight: float) -> list[dict[str, Any]]:
        raw_items = self._flatten_raw(raw_result)
        return [{"text": text, "score": float(score) * weight, "source": "raw"} for score, text in self.score_raw(query, raw_items)]

    def _fuse_result(self, fused: list[dict[str, Any]], semantic_weight: float, raw_weight: float, decay: float) -> Dict:
        return {
            "fused": fused[:5],
            "semantic_weight": semantic_weight,
            "raw_weight": raw_weight,
            "decay": decay,
            "feedback_bias": self.feedback_bias,
        }
