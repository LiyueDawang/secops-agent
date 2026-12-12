"""离线向量召回 + 混合重排（rerank）。

向量是 char/word 特征哈希 + TF-IDF，不是神经 embedding：
- 不依赖网络、模型文件或向量库；
- 16 条手册规模下足够做召回对比，接口可替换成远程 embedding；
- rerank 融合 BM25、cosine、精确 tag 命中，分数可解释。
"""

from __future__ import annotations

import hashlib
import math
import os
from collections import Counter
from typing import Any

from secops.agent.rag import Document, KnowledgeBase, tokenize
from secops.agent.rag.query_expansion import expand_enabled, expand_query
from secops.agent.rag.rrf import DEFAULT_K, rrf_fuse

DIM = 512
BM25_WEIGHT = 0.70
VECTOR_WEIGHT = 0.20
EXACT_WEIGHT = 0.10

# 多路召回的三条路径名：词法（BM25）、语义（向量）、精确 tag。
_PATHS = ("bm25", "vector", "exact")


class VectorIndex:
    def __init__(self, documents: list[Document], dim: int = DIM) -> None:
        self.documents = documents
        self.dim = dim
        df: Counter[str] = Counter()
        tokenized: list[list[str]] = []
        for doc in documents:
            tokens = tokenize(f"{doc.title} {' '.join(doc.tags)} {doc.content}")
            tokenized.append(tokens)
            df.update(set(tokens))
        total = max(1, len(documents))
        self._idf = {
            token: math.log((total + 1) / (count + 1)) + 1.0
            for token, count in df.items()
        }
        self._vectors = [self._encode(tokens) for tokens in tokenized]

    def _encode(self, tokens: list[str]) -> list[float]:
        counts = Counter(tokens)
        vector = [0.0] * self.dim
        for token, count in counts.items():
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "little") % self.dim
            sign = 1.0 if digest[4] & 1 else -1.0
            vector[index] += sign * (1.0 + math.log(count)) * self._idf.get(token, 1.0)
        norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        return [value / norm for value in vector]

    def encode(self, text: str) -> list[float]:
        return self._encode(tokenize(text))

    def search(self, query: str, top_k: int = 3) -> list[dict[str, Any]]:
        if not query.strip() or not self.documents:
            return []
        query_vector = self.encode(query)
        scored: list[tuple[float, int]] = []
        for index, vector in enumerate(self._vectors):
            cosine = sum(a * b for a, b in zip(query_vector, vector))
            if cosine > 0:
                scored.append((cosine, index))
        scored.sort(reverse=True)
        results = []
        for score, index in scored[:top_k]:
            doc = self.documents[index]
            results.append(
                {
                    "doc_id": doc.doc_id,
                    "title": doc.title,
                    "content": doc.content,
                    "tags": list(doc.tags),
                    "source": doc.source,
                    "score": round(score, 4),
                }
            )
        return results


def _document_text(doc: Document) -> str:
    return f"{doc.title} {' '.join(doc.tags)} {doc.content}"


class NeuralVectorIndex:
    """真实神经 embedding 召回；embedder 只需实现 embed(texts)。"""

    def __init__(self, documents: list[Document], embedder) -> None:
        self.documents = documents
        self._embedder = embedder
        vectors = embedder.embed([_document_text(doc) for doc in documents])
        self._vectors = [self._normalize(vector) for vector in vectors]

    @staticmethod
    def _normalize(vector: list[float]) -> list[float]:
        norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        return [value / norm for value in vector]

    def search(self, query: str, top_k: int = 3) -> list[dict[str, Any]]:
        if not query.strip() or not self.documents:
            return []
        query_vector = self._normalize(self._embedder.embed_one(query))
        scored: list[tuple[float, int]] = []
        for index, vector in enumerate(self._vectors):
            cosine = sum(a * b for a, b in zip(query_vector, vector))
            scored.append((cosine, index))
        scored.sort(reverse=True)
        results = []
        for score, index in scored[:top_k]:
            doc = self.documents[index]
            results.append(
                {
                    "doc_id": doc.doc_id,
                    "title": doc.title,
                    "content": doc.content,
                    "tags": list(doc.tags),
                    "source": doc.source,
                    "score": round(score, 4),
                }
            )
        return results


class HybridKnowledgeBase:
    """混合检索：多路召回（bm25 / 向量 / exact-tag）+ 可切换融合。

    两条融合路线：
    - linear（默认）：0.70*bm25 + 0.20*vector + 0.10*exact，与历史评测基线一致；
      exact 只是权重加成，不额外扩召回；
    - rrf：三路各出一个名次表，Σ 1/(60+rank)，免归一化、免调权重；
      exact-tag 升级为第三条独立召回路径。

    外部通过 `search(query, top_k, mode, fusion, expand)` 使用；默认行为
    （hybrid + linear + 不扩展）与升级前完全一致，保证既有评测可复现。
    """

    def __init__(self, documents: list[Document], vector_index=None) -> None:
        self.documents = documents
        self._bm25 = KnowledgeBase(documents)
        self._vector = vector_index or VectorIndex(documents)
        self._by_id = {doc.doc_id: doc for doc in documents}

    def _doc_payload(self, doc: Document) -> dict[str, Any]:
        """doc → 与 search 返回结构一致的载荷（仅 tag 路命中、无分数时用）。"""
        return {
            "doc_id": doc.doc_id,
            "title": doc.title,
            "content": doc.content,
            "tags": list(doc.tags),
            "source": doc.source,
            "score": 0.0,
        }

    def _recall_paths(
        self,
        queries: list[str],
        depth: int,
    ) -> tuple[dict[str, float], dict[str, float], dict[str, Any]]:
        """多路召回：对每个 query 变体各召回一遍，同一 doc 取路内最高分。

        返回 (bm25 原始分, vector 原始分, doc 载荷)。
        """
        bm25_scores: dict[str, float] = {}
        vector_scores: dict[str, float] = {}
        payloads: dict[str, dict[str, Any]] = {}
        for variant in queries:
            for item in self._bm25.search(variant, top_k=depth):
                doc_id = item["doc_id"]
                payloads.setdefault(doc_id, item)
                bm25_scores[doc_id] = max(
                    bm25_scores.get(doc_id, 0.0), item["score"]
                )
            for item in self._vector.search(variant, top_k=depth):
                doc_id = item["doc_id"]
                payloads.setdefault(doc_id, item)
                vector_scores[doc_id] = max(
                    vector_scores.get(doc_id, 0.0), item["score"]
                )
        return bm25_scores, vector_scores, payloads

    def _tag_hits(self, queries: list[str]) -> dict[str, float]:
        """精确 tag 路：query 文本里出现 doc 的 tag 即命中（分数恒 1）。"""
        hits: dict[str, float] = {}
        for variant in queries:
            lower = variant.lower()
            for doc in self.documents:
                if any(str(tag).lower() in lower for tag in doc.tags):
                    hits.setdefault(doc.doc_id, 1.0)
        return hits

    @staticmethod
    def _ranking(scores: dict[str, float], tiebreak: dict[str, float]) -> list[str]:
        """分数表 → 名次表（doc_id 有序列表，名次从 1 开始，供 RRF 使用）。

        tiebreak 用于同分稳定排序：exact 路所有命中分数恒为 1，用 BM25
        分做次序，保证输出可复现（同样输入永远同样名次）。
        """
        return sorted(scores, key=lambda doc_id: (-scores[doc_id], -tiebreak.get(doc_id, 0.0)))

    def search(
        self,
        query: str,
        top_k: int = 3,
        mode: str | None = None,
        fusion: str | None = None,
        expand: bool | None = None,
    ) -> list[dict[str, Any]]:
        """检索入口，返回 top_k 个 {doc_id,title,content,tags,source,score[,score_parts]}。

        - mode: bm25 | vector | hybrid（默认；无 → 读环境变量 SECOPS_RETRIEVAL）；
          bm25/vector 单路模式忽略 fusion/expand；
        - fusion: linear（默认）| rrf（无 → 读 SECOPS_RETRIEVAL_FUSION），只对 hybrid 生效；
        - expand: True 时先做规则版 query 扩展（见 query_expansion.py），
          每个变体各召回一遍、路内取最高分再融合；默认读 SECOPS_QUERY_EXPANSION。
        - 未知 fusion 抛 ValueError（fail-fast，避免拼错环境变量静默降级）。
        """
        selected = (mode or os.environ.get("SECOPS_RETRIEVAL", "hybrid")).lower()
        if selected == "bm25":
            return self._bm25.search(query, top_k=top_k)
        if selected == "vector":
            return self._vector.search(query, top_k=top_k)

        fusion_mode = (
            fusion or os.environ.get("SECOPS_RETRIEVAL_FUSION", "linear")
        ).lower()
        use_expansion = expand if expand is not None else expand_enabled()
        queries = expand_query(query) if use_expansion else [query]

        depth = max(top_k, 8)
        bm25_scores, vector_scores, payloads = self._recall_paths(queries, depth)
        tag_scores = self._tag_hits(queries)

        if fusion_mode == "rrf":
            return self._fuse_rrf(
                bm25_scores, vector_scores, tag_scores, payloads, top_k
            )
        if fusion_mode == "linear":
            return self._fuse_linear(
                bm25_scores, vector_scores, tag_scores, payloads, top_k
            )
        raise ValueError(f"未知的 fusion 模式: {fusion_mode}（可选 linear|rrf）")

    def _fuse_linear(
        self,
        bm25_scores: dict[str, float],
        vector_scores: dict[str, float],
        tag_scores: dict[str, float],
        payloads: dict[str, dict[str, Any]],
        top_k: int,
    ) -> list[dict[str, Any]]:
        """线性加权：0.70*bm25 + 0.20*vector + 0.10*exact。

        exact 只作为权重加成，不单独扩召回（与既有评测基线一致）；
        需要把 tag 当第三条召回路径时用 rrf 模式。
        """
        if not payloads:
            return []
        max_bm25 = max(bm25_scores.values(), default=0.0) or 1.0
        max_vector = max(vector_scores.values(), default=0.0) or 1.0
        results = []
        for doc_id, item in payloads.items():
            bm25_norm = bm25_scores.get(doc_id, 0.0) / max_bm25
            vector_norm = max(0.0, vector_scores.get(doc_id, 0.0)) / max_vector
            exact = 1.0 if doc_id in tag_scores else 0.0
            fused = (
                BM25_WEIGHT * bm25_norm
                + VECTOR_WEIGHT * vector_norm
                + EXACT_WEIGHT * exact
            )
            results.append(
                {
                    **item,
                    "score": round(fused, 4),
                    "score_parts": {
                        "bm25": round(bm25_norm, 4),
                        "vector": round(vector_norm, 4),
                        "exact": exact,
                    },
                }
            )
        results.sort(key=lambda item: item["score"], reverse=True)
        return results[:top_k]

    def _fuse_rrf(
        self,
        bm25_scores: dict[str, float],
        vector_scores: dict[str, float],
        tag_scores: dict[str, float],
        payloads: dict[str, dict[str, Any]],
        top_k: int,
    ) -> list[dict[str, Any]]:
        """RRF：bm25 / vector / exact-tag 三条路径各出一个名次表再融合。

        名次按路内分数排；exact 路所有命中分数都是 1，用 BM25 分做
        稳定 tiebreak。RRF 只吃名次，各路量纲不同也不用归一化。
        """
        rankings = [
            self._ranking(bm25_scores, bm25_scores),
            self._ranking(vector_scores, vector_scores),
            self._ranking(tag_scores, bm25_scores),
        ]
        fused = rrf_fuse(rankings)
        if not fused:
            return []
        parts = {}
        for path, ranking in zip(_PATHS, rankings):
            path_scores: dict[str, float] = {}
            for rank, doc_id in enumerate(ranking, start=1):
                path_scores[doc_id] = 1.0 / (DEFAULT_K + rank)
            parts[path] = path_scores

        results = []
        for doc_id, score in fused.items():
            # 仅 tag 路命中的 doc 没有 bm25/vector 载荷，从 _by_id 现造一份
            item = payloads.get(doc_id) or self._doc_payload(self._by_id[doc_id])
            results.append(
                {
                    **item,
                    "score": round(score, 4),
                    "score_parts": {
                        path: round(parts[path].get(doc_id, 0.0), 4)
                        for path in _PATHS
                    },
                }
            )
        results.sort(key=lambda item: item["score"], reverse=True)
        return results[:top_k]
