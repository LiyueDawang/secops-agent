"""向量后端注册表：按 SECOPS_VECTOR_STORE 选择 memory / pgvector / milvus。

优先级：显式参数 > 环境变量 > memory（离线保底）。
配置缺失时抛 VectorBackendUnavailable，不静默降级——
调用方（入库管道/评测）应显式选择 memory 或修配置，避免"以为在用 Milvus"。
"""

from __future__ import annotations

import os

from .base import VectorBackend, VectorBackendUnavailable
from .memory import MemoryVectorBackend
from .pgvector_backend import PgVectorBackend


def create_backend(
    name: str | None = None,
    dim: int | None = None,
) -> VectorBackend:
    selected = (name or os.environ.get("SECOPS_VECTOR_STORE", "memory")).lower()
    dimension = int(
        dim
        if dim is not None
        else os.environ.get("SECOPS_VECTOR_DIM", "512" if selected == "memory" else "1024")
    )

    if selected == "memory":
        return MemoryVectorBackend(dim=dimension)
    if selected == "pgvector":
        url = os.environ.get("SECOPS_VECTOR_DATABASE_URL") or os.environ.get(
            "SECOPS_DATABASE_URL", ""
        )
        if not url.startswith("postgresql"):
            raise VectorBackendUnavailable(
                "SECOPS_VECTOR_STORE=pgvector 需要 SECOPS_VECTOR_DATABASE_URL"
            )
        return PgVectorBackend(url, dim=dimension)
    if selected == "milvus":
        from .milvus import from_env

        return from_env(dim=dimension)
    raise VectorBackendUnavailable(
        f"未知向量后端: {selected}（可选 memory|pgvector|milvus）"
    )
