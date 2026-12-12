"""Milvus 向量后端：HNSW 索引、cosine 度量，可选部署（compose profile）。

为什么用 Milvus：数据量上来后需要独立的向量库（存算分离、索引类型可调），
本项目保留 pgvector/memory 作为轻量后端，由 SECOPS_VECTOR_STORE 切换。

依赖：`pymilvus`（可选）。未安装或未配置 SECOPS_MILVUS_URI 时，
构造本类会抛 VectorBackendUnavailable；测试默认跳过真实连接。

部署：docker compose --profile milvus up -d（etcd + minio + milvus standalone），
详见 docs/adr/0007-vector-backend-milvus.md。
"""

from __future__ import annotations

import os
from typing import Sequence

from .base import VectorBackendUnavailable, VectorHit


class MilvusVectorBackend:
    name = "milvus"

    def __init__(
        self,
        uri: str,
        token: str | None = None,
        collection: str = "secops_knowledge",
        dim: int = 1024,
        index_type: str = "HNSW",
        metric_type: str = "COSINE",
    ) -> None:
        if not uri:
            raise VectorBackendUnavailable("未配置 SECOPS_MILVUS_URI")
        try:
            import pymilvus  # type: ignore[import-not-found]
        except ImportError as exc:  # pragma: no cover - 取决于环境
            raise VectorBackendUnavailable("缺少 pymilvus（可选依赖）") from exc
        self._pymilvus = pymilvus
        self.uri = uri
        self.token = token
        self.collection = collection
        self.dim = dim
        self.index_type = index_type
        self.metric_type = metric_type
        self._client = None

    # -- 连接与建表 -------------------------------------------------------
    def _get_client(self):
        if self._client is None:
            self._client = self._pymilvus.MilvusClient(uri=self.uri, token=self.token)
            self._ensure_collection()
        return self._client

    def _ensure_collection(self) -> None:
        """不存在则建集合 + HNSW 索引；不同 pymilvus 版本 API 略有差异，兜底重试。"""
        client = self._client
        assert client is not None
        if client.has_collection(self.collection):
            return
        client.create_collection(
            collection_name=self.collection,
            dimension=self.dim,
            metric_type=self.metric_type,
            primary_field_name="id",
            vector_field_name="vector",
            id_type="string",
            max_length=256,
            auto_id=False,
        )
        try:
            client.create_index(
                collection_name=self.collection,
                field_name="vector",
                index_type=self.index_type,
                metric_type=self.metric_type,
                params={"M": 16, "efConstruction": 200},
            )
        except Exception:  # noqa: BLE001 - 部分版本建集合时已带索引
            pass

    # -- 后端接口 ---------------------------------------------------------
    def add(self, doc_id: str, vector: Sequence[float]) -> None:
        if len(vector) != self.dim:
            raise ValueError(f"向量维度不匹配: 期望 {self.dim}，实际 {len(vector)}")
        client = self._get_client()
        client.upsert(
            collection_name=self.collection,
            data=[{"id": doc_id, "vector": list(vector)}],
        )

    def search(self, vector: Sequence[float], top_k: int = 3) -> list[VectorHit]:
        client = self._get_client()
        results = client.search(
            collection_name=self.collection,
            data=[list(vector)],
            limit=top_k,
            output_fields=["id"],
        )
        hits: list[VectorHit] = []
        for row in (results[0] if results else []):
            # pymilvus 返回 dict 或对象，统一取 id/distance
            if isinstance(row, dict):
                doc_id = row.get("id")
                score = row.get("distance", 0.0)
            else:  # pragma: no cover - 旧版本对象形态
                doc_id = getattr(row, "id", None)
                score = getattr(row, "distance", 0.0)
            if doc_id is not None:
                hits.append(VectorHit(str(doc_id), float(score)))
        return hits

    def count(self) -> int:
        client = self._get_client()
        stats = client.get_collection_stats(self.collection)
        return int(stats.get("row_count", 0))

    def clear(self) -> None:
        if self._client is not None and self._client.has_collection(self.collection):
            self._client.drop_collection(self.collection)


def from_env(dim: int = 1024) -> "MilvusVectorBackend":
    """按环境变量构造；未配置 URI 时抛 VectorBackendUnavailable。"""
    return MilvusVectorBackend(
        uri=os.environ.get("SECOPS_MILVUS_URI", ""),
        token=os.environ.get("SECOPS_MILVUS_TOKEN") or None,
        collection=os.environ.get("SECOPS_MILVUS_COLLECTION", "secops_knowledge"),
        dim=dim,
        index_type=os.environ.get("SECOPS_MILVUS_INDEX", "HNSW"),
    )
