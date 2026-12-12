"""Ollama embedding provider（真实神经向量，nomic-embed-text 768 维）。

不依赖云 API：本机 Ollama 即可。也可换成任意 OpenAI 兼容 embedding 服务，
只要实现 embed(texts) -> list[list[float]]。
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request


class EmbeddingError(RuntimeError):
    pass


class OllamaEmbedder:
    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        timeout: float = 30.0,
    ) -> None:
        raw = base_url or os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11434"
        if not raw.startswith(("http://", "https://")):
            raw = "http://" + raw
        self.base_url = raw.rstrip("/")
        self.model = model or os.environ.get(
            "SECOPS_EMBEDDING_MODEL", "nomic-embed-text"
        )
        self.timeout = timeout

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        body = {"model": self.model, "input": texts}
        request = urllib.request.Request(
            self.base_url + "/api/embed",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            raise EmbeddingError(f"Ollama HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise EmbeddingError(f"Ollama 不可用: {exc.reason}") from exc

        embeddings = data.get("embeddings")
        if not isinstance(embeddings, list) or len(embeddings) != len(texts):
            raise EmbeddingError("Ollama 返回的 embeddings 数量不匹配")
        return [[float(value) for value in vector] for vector in embeddings]

    def embed_one(self, text: str) -> list[float]:
        return self.embed([text])[0]
