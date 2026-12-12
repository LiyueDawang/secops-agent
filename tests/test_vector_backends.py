"""向量后端测试：memory 真实读写、注册表切换、外部后端缺失时的明确失败。"""

from __future__ import annotations

import os

import pytest

from secops.agent.rag.vector_backends import create_backend
from secops.agent.rag.vector_backends.base import VectorBackendUnavailable
from secops.agent.rag.vector_backends.memory import MemoryVectorBackend


def test_memory_backend_add_search_count_clear():
    backend = MemoryVectorBackend(dim=4)
    backend.add("a", [1, 0, 0, 0])
    backend.add("b", [0, 1, 0, 0])
    hits = backend.search([0.9, 0.1, 0, 0], top_k=2)
    assert [hit.doc_id for hit in hits] == ["a", "b"]
    assert backend.count() == 2
    backend.clear()
    assert backend.count() == 0


def test_memory_backend_rejects_dimension_mismatch():
    backend = MemoryVectorBackend(dim=4)
    with pytest.raises(ValueError):
        backend.add("a", [1, 0])


def test_registry_defaults_to_memory(monkeypatch):
    monkeypatch.delenv("SECOPS_VECTOR_STORE", raising=False)
    backend = create_backend()
    assert backend.name == "memory"
    assert backend.dim == 512


def test_registry_explicit_memory_dimension():
    backend = create_backend("memory", dim=8)
    assert backend.dim == 8


def test_registry_unknown_backend_raises():
    with pytest.raises(VectorBackendUnavailable):
        create_backend("faiss")


def test_pgvector_requires_postgres_url(monkeypatch):
    monkeypatch.delenv("SECOPS_VECTOR_DATABASE_URL", raising=False)
    monkeypatch.delenv("SECOPS_DATABASE_URL", raising=False)
    with pytest.raises(VectorBackendUnavailable):
        create_backend("pgvector")


def test_milvus_requires_uri(monkeypatch):
    monkeypatch.delenv("SECOPS_MILVUS_URI", raising=False)
    with pytest.raises(VectorBackendUnavailable):
        create_backend("milvus")


def test_milvus_without_client_dependency_is_unavailable(monkeypatch):
    try:
        import pymilvus  # noqa: F401
    except ImportError:
        monkeypatch.setenv("SECOPS_MILVUS_URI", "http://127.0.0.1:19530")
        with pytest.raises(VectorBackendUnavailable):
            create_backend("milvus")
    else:  # pragma: no cover - 若环境装了 pymilvus，走真实连接测试
        pytest.skip("已安装 pymilvus，跳过缺依赖用例")


@pytest.mark.skipif(
    not os.environ.get("SECOPS_TEST_PGVECTOR"),
    reason="未设置 SECOPS_TEST_PGVECTOR，跳过真实 pgvector 集成",
)
def test_pgvector_backend_roundtrip():  # pragma: no cover - 需要真实库
    backend = create_backend("pgvector", dim=4)
    backend.clear()
    backend.add("a", [1, 0, 0, 0])
    backend.add("b", [0, 1, 0, 0])
    assert backend.count() == 2
    hits = backend.search([0.9, 0.1, 0, 0], top_k=1)
    assert hits[0].doc_id == "a"
    backend.clear()
