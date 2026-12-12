"""pgvector 后端：在 Postgres 里存 vector(dim) 列，用 `<=>` cosine 距离检索。

与现有 `agent/rag/pgvector.py` 的区别：那是"加载文档即建索引"的便捷类，
本类是可复用的后端抽象（add/search/count/clear），供入库管道逐步写入。
表名按维度分（knowledge_vectors_768/1024），与既有实现兼容。
"""

from __future__ import annotations

import re
from typing import Sequence

from .base import VectorBackendUnavailable, VectorHit

_TABLE = re.compile(r"^[a-z_][a-z0-9_]*$")


def _dsn(url: str) -> str:
    return (
        url.replace("postgresql+psycopg2://", "postgresql://")
        .replace("postgresql+psycopg://", "postgresql://")
    )


def _literal(vector: Sequence[float]) -> str:
    return "[" + ",".join(f"{value:.7f}" for value in vector) + "]"


class PgVectorBackend:
    name = "pgvector"

    def __init__(self, database_url: str, dim: int = 1024, table: str | None = None) -> None:
        if not database_url.startswith(("postgresql://", "postgresql+")):
            raise VectorBackendUnavailable("pgvector 需要 PostgreSQL URL")
        try:
            import psycopg2  # noqa: F401 - 仅探测依赖
        except ImportError as exc:  # pragma: no cover - 依赖缺失
            raise VectorBackendUnavailable("缺少 psycopg2") from exc
        self.dim = dim
        self._dsn = _dsn(database_url)
        self._table = table or f"knowledge_vectors_{dim}"
        if not _TABLE.match(self._table):
            raise VectorBackendUnavailable(f"非法表名: {self._table}")

    def _connect(self):
        import psycopg2

        return psycopg2.connect(self._dsn, connect_timeout=5)

    def _ensure(self, conn) -> None:
        with conn.cursor() as cursor:
            cursor.execute("CREATE EXTENSION IF NOT EXISTS vector")
            cursor.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {self._table} (
                    doc_id TEXT PRIMARY KEY,
                    embedding vector({self.dim}) NOT NULL
                )
                """
            )

    def add(self, doc_id: str, vector: Sequence[float]) -> None:
        if len(vector) != self.dim:
            raise ValueError(f"向量维度不匹配: 期望 {self.dim}，实际 {len(vector)}")
        with self._connect() as conn, conn.cursor() as cursor:
            self._ensure(conn)
            cursor.execute(
                f"""
                INSERT INTO {self._table} (doc_id, embedding) VALUES (%s, %s::vector)
                ON CONFLICT (doc_id) DO UPDATE SET embedding = EXCLUDED.embedding
                """,
                (doc_id, _literal(vector)),
            )

    def search(self, vector: Sequence[float], top_k: int = 3) -> list[VectorHit]:
        with self._connect() as conn, conn.cursor() as cursor:
            self._ensure(conn)
            cursor.execute(
                f"""
                SELECT doc_id, 1 - (embedding <=> %s::vector) AS score
                FROM {self._table}
                ORDER BY embedding <=> %s::vector
                LIMIT %s
                """,
                (_literal(vector), _literal(vector), top_k),
            )
            return [VectorHit(row[0], float(row[1])) for row in cursor.fetchall()]

    def count(self) -> int:
        with self._connect() as conn, conn.cursor() as cursor:
            self._ensure(conn)
            cursor.execute(f"SELECT count(*) FROM {self._table}")
            return int(cursor.fetchone()[0])

    def clear(self) -> None:
        with self._connect() as conn, conn.cursor() as cursor:
            cursor.execute(f"DROP TABLE IF EXISTS {self._table}")
