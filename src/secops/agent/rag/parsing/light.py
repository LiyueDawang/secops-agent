"""轻量解析器：txt/md 直接解码；pdf 依赖可选 pypdf，缺依赖时明确报错。

这是 MinerU 不可用时的**降级路径**：不保证版面/表格，但保证文本可入库。
"""

from __future__ import annotations

from .base import ParsedDocument, ParsingError

TEXT_SUFFIXES = {".txt", ".md", ".markdown", ".log", ".csv"}


class LightParser:
    name = "light"

    def parse(self, filename: str, data: bytes) -> ParsedDocument:
        suffix = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        if suffix in TEXT_SUFFIXES:
            # utf-8-sig 顺带吃掉 BOM；坏字节用 replace，不让一个坏字符毁掉整篇
            text = data.decode("utf-8-sig", errors="replace")
            return ParsedDocument(filename, text, self.name, {"suffix": suffix})
        if suffix == ".pdf":
            return self._parse_pdf(filename, data)
        raise ParsingError(f"轻量解析器不支持: {suffix or '(无扩展名)'}")

    def _parse_pdf(self, filename: str, data: bytes) -> ParsedDocument:
        """PDF 走 pypdf（可选依赖）；未安装时给出明确提示而不是伪装成功。"""
        try:
            from pypdf import PdfReader  # type: ignore[import-not-found]
        except ImportError as exc:  # pragma: no cover - 取决于环境
            raise ParsingError("PDF 解析需要可选依赖 pypdf，或配置 MinerU 服务") from exc

        import io

        try:
            reader = PdfReader(io.BytesIO(data))
            pages = [page.extract_text() or "" for page in reader.pages]
        except Exception as exc:  # noqa: BLE001 - 损坏 PDF 统一转解析错误
            raise ParsingError(f"PDF 解析失败: {exc}") from exc
        text = "\n".join(pages)
        return ParsedDocument(
            filename, text, self.name, {"suffix": ".pdf", "pages": len(pages)}
        )
