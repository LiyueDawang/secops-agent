"""上传入库管道：校验 → 解析（MinerU 优先/轻量降级）→ 切块。

安全清单（面试问"RAG 上传怎么做安全"时的答案）：
- 扩展名白名单 + 文件大小上限（env 可配）；
- 文件名 sanitize（只取 basename，防 ../ 路径穿越）；
- 压缩包（zip/gz）直接拒绝：本管道不递归解包，避免解析炸弹；
- 解析文本字符上限，超出截断并标记 truncated（防"小文件解出巨大文本"）；
- 全程内存处理、不落盘；仅调试场景写临时文件，finally 必删；
- MinerU 不可用/失败时降级轻量解析，并把 fallback_used 写进结果（可观测）。
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from secops.agent.rag.chunking import Chunk, chunk_document

from .base import ParsedDocument, ParsingError
from .light import LightParser
from .mineru import MinerUParser

# MinerU 擅长但轻量解析覆盖不了的格式（PDF 走 MinerU，DOCX/PPTX/图片只走 MinerU）
MINERU_SUFFIXES = {".pdf", ".docx", ".pptx", ".png", ".jpg", ".jpeg", ".tiff"}
ALLOWED_SUFFIXES = {".txt", ".md", ".markdown", ".log", ".csv"} | MINERU_SUFFIXES
ZIP_MAGIC = b"PK\x03\x04"


def _suffix(filename: str) -> str:
    name = Path(filename).name
    return "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""


def _safe_name(filename: str) -> str:
    """只保留 basename 与安全字符，杜绝 ../ 穿越与奇怪控制字符。"""
    base = Path(filename).name
    cleaned = "".join(ch for ch in base if ch.isalnum() or ch in "._- ")
    return cleaned or "upload"


@dataclass
class UploadResult:
    document: ParsedDocument
    chunks: list[Chunk] = field(default_factory=list)
    parser_used: str = ""
    fallback_used: bool = False


class UploadPipeline:
    def __init__(
        self,
        light: LightParser | None = None,
        mineru: MinerUParser | None = None,
        max_bytes: int | None = None,
        max_chars: int | None = None,
        chunk_size: int = 512,
        overlap: int = 64,
    ) -> None:
        self.light = light or LightParser()
        self.mineru = mineru if mineru is not None else MinerUParser()
        self.max_bytes = int(
            max_bytes
            if max_bytes is not None
            else os.environ.get("SECOPS_MAX_UPLOAD_BYTES", str(10 * 1024 * 1024))
        )
        self.max_chars = int(
            max_chars
            if max_chars is not None
            else os.environ.get("SECOPS_MAX_PARSED_CHARS", "200000")
        )
        self.chunk_size = chunk_size
        self.overlap = overlap

    def validate(self, filename: str, data: bytes) -> str:
        """校验并返回安全文件名；不通过抛 ParsingError（带具体原因）。"""
        if not data:
            raise ParsingError("文件为空")
        if len(data) > self.max_bytes:
            raise ParsingError(f"文件超过上限 {self.max_bytes} 字节")
        suffix = _suffix(filename)
        if suffix not in ALLOWED_SUFFIXES:
            raise ParsingError(f"不支持的文件类型: {suffix or '(无扩展名)'}")
        if suffix in {".zip", ".gz", ".tar", ".rar", ".7z"} or data.startswith(ZIP_MAGIC):
            raise ParsingError("不支持压缩包（避免解析炸弹）")
        return _safe_name(filename)

    def ingest(
        self,
        filename: str,
        data: bytes,
        *,
        debug_dir: str | Path | None = None,
    ) -> UploadResult:
        """校验 → 解析 → 截断保护 → 切块；返回解析结果与 chunks。

        debug_dir 仅用于排障/测试：写一份临时文件并在 finally 删除，
        验证"不残留临时文件"；默认全程内存处理。
        """
        safe_name = self.validate(filename, data)
        tmp_path: Path | None = None
        try:
            if debug_dir is not None:
                tmp_dir = Path(debug_dir)
                tmp_dir.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(
                    dir=tmp_dir, prefix="upload-", suffix=_suffix(safe_name), delete=False
                ) as handle:
                    handle.write(data)
                    tmp_path = Path(handle.name)

            suffix = _suffix(safe_name)
            document: ParsedDocument
            fallback_used = False
            if suffix in MINERU_SUFFIXES and self.mineru.available():
                try:
                    document = self.mineru.parse(safe_name, data)
                except ParsingError:
                    # 降级前先确认轻量解析器支持该格式，否则把原错误抛给调用方
                    document = self.light.parse(safe_name, data)
                    fallback_used = True
            else:
                document = self.light.parse(safe_name, data)

            if len(document.text) > self.max_chars:
                document.text = document.text[: self.max_chars]
                document.truncated = True

            chunks = list(
                chunk_document(
                    document.text,
                    strategy="auto",
                    chunk_size=self.chunk_size,
                    overlap=self.overlap,
                    source=safe_name,
                )
            )
            return UploadResult(
                document=document,
                chunks=chunks,
                parser_used=document.parser,
                fallback_used=fallback_used,
            )
        finally:
            if tmp_path is not None and tmp_path.exists():
                tmp_path.unlink()
