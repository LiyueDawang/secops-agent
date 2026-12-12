"""pgvector 向量存储。

需要 PostgreSQL 安装 pgvector 扩展；索引 16 条手册时顺序扫描足够，
不强制建 HNSW（老版本 pgvector 可能不支持）。
"""

from __future__ import annotations

import os
import re
from typing import Any

import psycopg2

from secops.agent.rag import Document

_TABLE = re.compile(r"^[a-z_][a-z0-9_]*$")


class PgVectorError(RuntimeError):
    pass


def _dsn(url: str) -> str:
    return (
        url.replace("postgresql+psycopg2://", "postgresql://")
        .replace("postgresql+psycopg://", "postgresql://")
    )


def _literal(vector: list[float]) -> str:
    return "[" + ",".join(f"{value:.7f}" for value in vector) + "]"


class PgVectorIndex:
    def __init__(
        self,
        database_url: str,
        embedder,
        documents: list[Document],
        dim: int | None = None,
        table: str | None = None,
    ) -> None:
        self._dsn = _dsn(database_url)
        self._embedder = embedder
        self.documents = documents
        vectors = embedder.embed(
            [f"{doc.title} {' '.join(doc.tags)} {doc.content}" for doc in documents]
        )
        self.dim = dim or (len(vectors[0]) if vectors else 768)
        self._table = table or f"knowledge_vectors_{self.dim}"
        if not _TABLE.match(self._table):
            raise PgVectorError(f"非法表名: {self._table}")
        self._ensure_schema()
        self._index(documents, vectors)

    def _connect(self):
        return psycopg2.connect(self._dsn, connect_timeout=5)

    def _ensure_schema(self) -> None:
        try:
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute("CREATE EXTENSION IF NOT EXISTS vector")
                    cursor.execute(
                        f"""
                        CREATE TABLE IF NOT EXISTS {self._table} (
                            doc_id TEXT PRIMARY KEY,
                            title TEXT NOT NULL,
                            content TEXT NOT NULL,
                            tags TEXT[] NOT NULL DEFAULT '{{}}',
                            source TEXT NOT NULL DEFAULT '',
                            embedding vector({self.dim}) NOT NULL
                        )
                        """
                    )
        except psycopg2.Error as exc:
            raise PgVectorError(f"pgvector 初始化失败: {exc}") from exc

    def _index(self, documents: list[Document], vectors: list[list[float]]) -> None:
        try:
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    for doc, vector in zip(documents, vectors):
                        cursor.execute(
                            """
                            INSERT INTO knowledge_vectors
                                (doc_id, title, content, tags, source, embedding)
                            VALUES (%s, %s, %s, %s, %s, %s::vector)
                            ON CONFLICT (doc_id) DO UPDATE SET
                                title = EXCLUDED.title,
                                content = EXCLUDED.content,
                                tags = EXCLUDED.tags,
                                source = EXCLUDED.source,
                                embedding = EXCLUDED.embedding
                            """.replace("knowledge_vectors", self._table),
                            (
                                doc.doc_id,
                                doc.title,
                                doc.content,
                                list(doc.tags),
                                doc.source,
                                _literal(vector),
                            ),
                        )
        except psycopg2.Error as exc:
            raise PgVectorError(f"pgvector 写入失败: {exc}") from exc

    def search(self, query: str, top_k: int = 3) -> list[dict[str, Any]]:
        if not query.strip():
            return []
        vector = _literal(self._embedder.embed_one(query))
        try:
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        f"""
                        SELECT doc_id, title, content, tags, source,
                               1 - (embedding <=> %s::vector) AS score
                        FROM {self._table}
                        ORDER BY embedding <=> %s::vector
                        LIMIT %s
                        """,
                        (vector, vector, top_k),
                    )
                    rows = cursor.fetchall()
        except psycopg2.Error as exc:
            raise PgVectorError(f"pgvector 查询失败: {exc}") from exc

        return [
            {
                "doc_id": row[0],
                "title": row[1],
                "content": row[2],
                "tags": list(row[3] or []),
                "source": row[4],
                "score": round(float(row[5]), 4),
            }
            for row in rows
        ]

    @classmethod
    def from_env(
        cls,
        documents: list[Document],
        embedder,
        table: str | None = None,
    ) -> "PgVectorIndex":
        url = os.environ.get("SECOPS_VECTOR_DATABASE_URL") or os.environ.get(
            "SECOPS_DATABASE_URL", ""
        )
        if not url.startswith("postgresql"):
            raise PgVectorError("SECOPS_VECTOR_DATABASE_URL 不是 PostgreSQL URL")
        return cls(url, embedder, documents, table=table)

    def clear(self) -> None:
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(f"DROP TABLE IF EXISTS {self._table}")
