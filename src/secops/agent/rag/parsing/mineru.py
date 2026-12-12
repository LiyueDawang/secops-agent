"""MinerU 解析适配器：通过 HTTP 调用独立的解析服务。

契约（我们这一侧定义，服务端实现这个最小接口）：
    POST {base_url}/parse
    {"filename": "...", "content_base64": "..."}
    -> 200 {"text": "...", "metadata": {...}}

为什么不用 MinerU 的原始 API：MinerU 的 CLI/SDK 形态随版本变化，
在服务侧做一层薄封装可以让"解析器"与"项目"解耦；本项目只依赖上面的契约。

边界：不做 OCR 模型管理、不传大文件（由 upload 管道限制大小）；
网络错误/非 200/坏 JSON 一律抛 ParsingError，由上传管道决定是否降级。
"""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request

from .base import ParsedDocument, ParsingError


class MinerUParser:
    name = "mineru"

    def __init__(
        self,
        base_url: str | None = None,
        timeout: float | None = None,
    ) -> None:
        self.base_url = (base_url or os.environ.get("SECOPS_MINERU_URL", "")).rstrip("/")
        self.timeout = float(
            timeout if timeout is not None else os.environ.get("SECOPS_MINERU_TIMEOUT", "60")
        )

    def available(self) -> bool:
        """是否配置了服务地址；没配置时上传管道会直接走降级路径。"""
        return bool(self.base_url)

    def parse(self, filename: str, data: bytes) -> ParsedDocument:
        if not self.base_url:
            raise ParsingError("未配置 SECOPS_MINERU_URL")
        payload = {
            "filename": filename,
            "content_base64": base64.b64encode(data).decode("ascii"),
        }
        request = urllib.request.Request(
            self.base_url + "/parse",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise ParsingError(f"MinerU HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ParsingError(f"MinerU 不可用: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise ParsingError("MinerU 返回非 JSON") from exc

        text = body.get("text") or body.get("markdown") or ""
        if not text:
            raise ParsingError("MinerU 返回空文本")
        metadata = body.get("metadata") or {}
        metadata.setdefault("parser_endpoint", self.base_url)
        return ParsedDocument(filename, str(text), self.name, metadata)
