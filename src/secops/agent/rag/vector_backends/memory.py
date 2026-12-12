"""进程内向量后端：余弦相似度，零依赖，用于测试/离线默认。

小语料（十几~几百条）下线性扫描足够快，且完全确定性，
是 CI 与"没有 Docker"环境下的保底后端。
"""

from __future__ import annotations

import math
from typing import Sequence

from .base import VectorHit


class MemoryVectorBackend:
    name = "memory"

    def __init__(self, dim: int = 512) -> None:
        self.dim = dim
        self._vectors: dict[str, list[float]] = {}

    @staticmethod
    def _normalize(vector: Sequence[float]) -> list[float]:
        norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        return [value / norm for value in vector]

    def add(self, doc_id: str, vector: Sequence[float]) -> None:
        if len(vector) != self.dim:
            raise ValueError(f"向量维度不匹配: 期望 {self.dim}，实际 {len(vector)}")
        self._vectors[doc_id] = self._normalize(vector)

    def search(self, vector: Sequence[float], top_k: int = 3) -> list[VectorHit]:
        query = self._normalize(vector)
        scored = [
            VectorHit(doc_id, sum(a * b for a, b in zip(query, stored)))
            for doc_id, stored in self._vectors.items()
        ]
        scored.sort(key=lambda hit: hit.score, reverse=True)
        return scored[:top_k]

    def count(self) -> int:
        return len(self._vectors)

    def clear(self) -> None:
        self._vectors.clear()
