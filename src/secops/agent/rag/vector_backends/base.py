"""向量后端抽象：memory / pgvector / milvus 共用同一组方法。

为什么抽象：检索评测要求"同一批 query、不同后端"可对比；
业务代码只依赖 add/search/count，换后端只改环境变量。

约定：向量由调用方（embedder）算好再传入，后端不负责 embedding——
这样换向量模型（哈希/nomic/bge-m3）与换存储（memory/pgvector/milvus）互不影响。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, Sequence


class VectorBackendUnavailable(RuntimeError):
    """后端依赖/配置缺失（没装 pymilvus、没配 URL、服务不可达）。"""


@dataclass(frozen=True)
class VectorHit:
    doc_id: str
    score: float


class VectorBackend(Protocol):
    name: str
    dim: int

    def add(self, doc_id: str, vector: Sequence[float]) -> None: ...

    def search(self, vector: Sequence[float], top_k: int = 3) -> list[VectorHit]: ...

    def count(self) -> int: ...

    def clear(self) -> None: ...
