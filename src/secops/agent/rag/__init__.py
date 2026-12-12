"""离线检索：运行手册 BM25。

不依赖向量库/网络：中文按字 + 二元组切，英文按词切，BM25 排序。
数据量小（几十条）时这比 embeddings 更可解释、启动零成本；
接口留成 search(query, top_k)，以后换 pgvector 只改这一层。
"""

from __future__ import annotations

import json
import math
import os
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_ASCII = re.compile(r"[a-z0-9_]+")
_CJK = re.compile(r"[\u4e00-\u9fff]")


def tokenize(text: str) -> list[str]:
    lower = text.lower()
    tokens = _ASCII.findall(lower)
    cjk = "".join(_CJK.findall(lower))
    tokens.extend(cjk)
    tokens.extend(cjk[index : index + 2] for index in range(len(cjk) - 1))
    return tokens


@dataclass(frozen=True)
class Document:
    doc_id: str
    title: str
    content: str
    tags: tuple[str, ...]
    source: str

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Document":
        tags = raw.get("tags") or []
        if isinstance(tags, str):
            tags = [tags]
        return cls(
            doc_id=str(raw["doc_id"]),
            title=str(raw["title"]),
            content=str(raw.get("content", "")),
            tags=tuple(str(tag) for tag in tags),
            source=str(raw.get("source", "内部运行手册（示例）")),
        )


class KnowledgeBase:
    def __init__(self, documents: list[Document]) -> None:
        self.documents = documents
        self._tokens = [
            tokenize(f"{doc.title} {' '.join(doc.tags)} {doc.content}")
            for doc in documents
        ]
        self._df: Counter[str] = Counter()
        for tokens in self._tokens:
            self._df.update(set(tokens))
        self._avgdl = (
            sum(len(tokens) for tokens in self._tokens) / len(self._tokens)
            if self._tokens
            else 0.0
        )

    @classmethod
    def from_jsonl(cls, path: str | Path) -> "KnowledgeBase":
        return cls(load_documents(path))

    def search(
        self, query: str, top_k: int = 3, min_score: float = 0.0
    ) -> list[dict[str, Any]]:
        query_tokens = tokenize(query)
        if not query_tokens or not self.documents:
            return []

        k1, b = 1.5, 0.75
        total = len(self.documents)
        scored: list[tuple[float, Document]] = []
        for doc, tokens in zip(self.documents, self._tokens):
            counts = Counter(tokens)
            length = len(tokens)
            score = 0.0
            for token in query_tokens:
                frequency = counts.get(token, 0)
                if not frequency:
                    continue
                df = self._df.get(token, 0)
                idf = math.log((total - df + 0.5) / (df + 0.5) + 1)
                denominator = frequency + k1 * (
                    1 - b + b * (length / (self._avgdl or 1.0))
                )
                score += idf * frequency * (k1 + 1) / denominator
            if score > min_score:
                scored.append((score, doc))

        scored.sort(key=lambda item: item[0], reverse=True)
        return [
            {
                "doc_id": doc.doc_id,
                "title": doc.title,
                "content": doc.content,
                "tags": list(doc.tags),
                "source": doc.source,
                "score": round(score, 4),
            }
            for score, doc in scored[:top_k]
        ]


def load_documents(path: str | Path) -> list[Document]:
    documents = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                documents.append(Document.from_dict(json.loads(line)))
    return documents


def _build_vector_index(documents: list[Document]):
    mode = os.environ.get("SECOPS_EMBEDDING", "hash").lower()
    if mode not in ("ollama", "neural"):
        return None

    from secops.agent.rag.embeddings import OllamaEmbedder

    embedder = OllamaEmbedder()
    if os.environ.get("SECOPS_VECTOR_STORE", "memory").lower() == "pgvector":
        from secops.agent.rag.pgvector import PgVectorIndex

        try:
            return PgVectorIndex.from_env(documents, embedder)
        except Exception:
            # pgvector 不可用时退回进程内神经向量，保证检索不中断
            pass
    return NeuralVectorIndex(documents, embedder)


def load_default(path: str | Path | None = None) -> "HybridKnowledgeBase":
    target = (
        path
        or os.environ.get("SECOPS_KNOWLEDGE")
        or Path(__file__).with_name("runbooks.jsonl")
    )
    documents = load_documents(target)
    return HybridKnowledgeBase(
        documents, vector_index=_build_vector_index(documents)
    )


from secops.agent.rag.vector import HybridKnowledgeBase, NeuralVectorIndex  # noqa: E402

__all__ = [
    "Document",
    "HybridKnowledgeBase",
    "KnowledgeBase",
    "NeuralVectorIndex",
    "load_default",
    "load_documents",
    "tokenize",
]
