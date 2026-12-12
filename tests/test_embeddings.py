"""真实 embedding 与 pgvector 集成测试（外部服务按需 skip）。"""

from __future__ import annotations

import os
import uuid

import pytest

from secops.agent.rag import Document
from secops.agent.rag.embeddings import OllamaEmbedder
from secops.agent.rag.pgvector import PgVectorIndex
from secops.agent.rag.vector import NeuralVectorIndex

DOCS = [
    Document("ssh", "SSH brute force", "block attacker ip", ("ssh_bruteforce",), "test"),
    Document("fim", "FIM tamper", "check file integrity", ("fim_tamper",), "test"),
    Document("audit", "Audit chain", "verify hash chain", ("audit",), "test"),
]


class FakeEmbedder:
    def embed(self, texts):
        vectors = []
        for text in texts:
            low = text.lower()
            if "ssh" in low:
                vectors.append([1.0, 0.0, 0.0, 0.0])
            elif "fim" in low:
                vectors.append([0.0, 1.0, 0.0, 0.0])
            elif "audit" in low:
                vectors.append([0.0, 0.0, 1.0, 0.0])
            else:
                vectors.append([0.0, 0.0, 0.0, 1.0])
        return vectors

    def embed_one(self, text):
        return self.embed([text])[0]


def test_neural_vector_index_with_fake_embedder():
    index = NeuralVectorIndex(DOCS, FakeEmbedder())
    hits = index.search("ssh brute", top_k=1)
    assert hits[0]["doc_id"] == "ssh"
    assert hits[0]["score"] == 1.0


@pytest.mark.skipif(
    not os.environ.get("SECOPS_TEST_OLLAMA"),
    reason="设置 SECOPS_TEST_OLLAMA=1 才跑本机 Ollama",
)
def test_ollama_embedding_live():
    vector = OllamaEmbedder().embed_one("SSH brute force")
    assert len(vector) == 768


@pytest.mark.skipif(
    not os.environ.get("SECOPS_TEST_BGE"),
    reason="设置 SECOPS_TEST_BGE=1 才跑 bge-m3",
)
def test_bge_m3_live():
    vector = OllamaEmbedder(model="bge-m3").embed_one("审计链 哈希 校验")
    assert len(vector) == 1024


@pytest.mark.skipif(
    not os.environ.get("SECOPS_TEST_PGVECTOR"),
    reason="设置 SECOPS_TEST_PGVECTOR=Postgres URL 才跑 pgvector",
)
def test_pgvector_live():
    table = f"knowledge_vectors_test_{uuid.uuid4().hex[:8]}"
    index = PgVectorIndex(
        os.environ["SECOPS_TEST_PGVECTOR"],
        FakeEmbedder(),
        DOCS,
        dim=4,
        table=table,
    )
    try:
        hits = index.search("audit chain", top_k=2)
        assert hits and hits[0]["doc_id"] == "audit"
        assert hits[0]["score"] == 1.0
    finally:
        index.clear()
