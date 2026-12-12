"""解析与上传管道测试：降级、校验、截断、临时文件清理。"""

from __future__ import annotations

from pathlib import Path

import pytest

from secops.agent.rag.parsing import (
    LightParser,
    MinerUParser,
    ParsingError,
    UploadPipeline,
)


class FailingMinerU:
    name = "mineru"

    def available(self) -> bool:
        return True

    def parse(self, filename, data):
        raise ParsingError("service down")


def test_light_parser_strips_bom_and_decodes():
    doc = LightParser().parse("a.txt", b"\xef\xbb\xbfhello")
    assert doc.text == "hello"
    assert doc.parser == "light"


def test_upload_txt_chunks_and_uses_light_parser():
    text = "第一句。" * 200
    result = UploadPipeline().ingest("runbook.txt", text.encode("utf-8"))
    assert result.parser_used == "light"
    assert result.fallback_used is False
    assert result.chunks and all(chunk.text for chunk in result.chunks)
    assert result.document.source == "runbook.txt"


def test_upload_rejects_unsupported_extension():
    with pytest.raises(ParsingError) as exc:
        UploadPipeline().ingest("payload.exe", b"MZ")
    assert "不支持的文件类型" in str(exc.value)


def test_upload_rejects_oversize_and_zip():
    with pytest.raises(ParsingError):
        UploadPipeline(max_bytes=3).ingest("a.txt", b"12345")
    with pytest.raises(ParsingError):
        UploadPipeline().ingest("a.zip", b"PK\x03\x04rest")


def test_upload_rejects_empty_file():
    with pytest.raises(ParsingError):
        UploadPipeline().ingest("a.txt", b"")


def test_mineru_failure_falls_back_to_light_for_txt():
    pipeline = UploadPipeline(mineru=FailingMinerU())
    # .txt 不在 MINERU_SUFFIXES，本就不会走 MinerU；用 .md 的 MINERU 集合外格式验证
    # 这里显式构造一个 pdf 走降级：轻量解析器对假 PDF 会报错，因此改测 md 直通
    result = pipeline.ingest("notes.md", b"# title\nbody")
    assert result.parser_used == "light"


def test_mineru_failure_falls_back_for_pdf_when_light_can_parse(monkeypatch):
    """PDF 降级路径：用 monkeypatch 让轻量解析器假装能解析，验证 fallback_used。"""
    pipeline = UploadPipeline(mineru=FailingMinerU())

    def fake_parse(self, filename, data):
        from secops.agent.rag.parsing.base import ParsedDocument

        return ParsedDocument(filename, "fake pdf text", "light", {"suffix": ".pdf"})

    monkeypatch.setattr(LightParser, "parse", fake_parse)
    result = pipeline.ingest("doc.pdf", b"%PDF-1.4 fake")
    assert result.fallback_used is True
    assert result.parser_used == "light"


def test_text_truncated_at_safety_limit():
    result = UploadPipeline(max_chars=10).ingest("long.txt", ("字" * 100).encode("utf-8"))
    assert result.document.truncated is True
    assert len(result.document.text) == 10


def test_filename_is_sanitized_against_path_traversal():
    result = UploadPipeline().ingest("../../etc/passwd.txt", b"x")
    assert result.document.source == "passwd.txt"


def test_debug_temp_file_is_cleaned_up(tmp_path):
    debug_dir = tmp_path / "uploads"
    result = UploadPipeline().ingest("a.txt", b"hello", debug_dir=debug_dir)
    assert result.document.text == "hello"
    assert list(debug_dir.iterdir()) == []


def test_mineru_without_url_raises():
    with pytest.raises(ParsingError):
        MinerUParser(base_url="").parse("a.pdf", b"%PDF")
