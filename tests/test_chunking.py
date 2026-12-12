"""文档切块模块测试：固定窗口 / 段落 / 标题 / 父子块。"""

from __future__ import annotations

from secops.agent.rag.chunking import (
    build_parent_child,
    chunk_document,
    chunk_fixed,
    chunk_markdown,
    chunk_paragraph,
    split_sentences,
)


def _sentences(count: int, tail: str = "这是第{}句话。") -> str:
    return "".join(tail.format(index) for index in range(count))


def test_split_sentences_keeps_punctuation():
    parts = split_sentences("第一句。第二句！第三句？\n第四句；")
    assert parts == ["第一句。", "第二句！", "第三句？", "第四句；"]


def test_fixed_chunk_respects_size_and_overlap():
    text = _sentences(60)
    chunks = chunk_fixed(text, chunk_size=200, overlap=40)

    assert len(chunks) > 1
    assert all(len(chunk.text) <= 200 for chunk in chunks)
    # overlap：相邻两块之间有句子重叠
    for left, right in zip(chunks, chunks[1:]):
        assert left.char_end > right.char_start
    # 覆盖全文、偏移单调
    assert chunks[0].char_start == 0
    assert chunks[-1].char_end == len(text)


def test_long_sentence_is_hard_split():
    text = "长" * 1500
    chunks = chunk_fixed(text, chunk_size=512, overlap=32)
    assert len(chunks) >= 3
    assert all(len(chunk.text) <= 512 for chunk in chunks)


def test_paragraph_merges_short_paragraphs():
    text = "第一段。\n\n第二段。\n\n" + "第三段。" * 40
    chunks = chunk_paragraph(text)
    assert len(chunks) == 2
    assert chunks[0].text.startswith("第一段。")
    assert "第二段。" in chunks[0].text


def test_markdown_tracks_heading_path():
    text = (
        "# 处置手册\n"
        "总则内容。\n"
        "## SSH 暴破\n"
        + _sentences(20)
        + "\n## FIM 篡改\n"
        + _sentences(20)
    )
    chunks = chunk_markdown(text, chunk_size=150, overlap=20)
    ssh = [chunk for chunk in chunks if chunk.headings == ("处置手册", "SSH 暴破")]
    fim = [chunk for chunk in chunks if chunk.headings == ("处置手册", "FIM 篡改")]
    assert ssh and fim
    assert all("SSH" not in chunk.text for chunk in fim)


def test_parent_child_links_by_midpoint():
    text = _sentences(200)
    result = build_parent_child(text, parent_size=512, child_size=128, overlap=16)

    assert result["parents"]
    assert result["children"]
    assert all(len(parent.text) <= 512 for parent in result["parents"])
    assert all(len(child.text) <= 128 for child in result["children"])
    assert all(child.parent_id is not None for child in result["children"])
    parent_ids = {parent.chunk_id for parent in result["parents"]}
    assert all(child.parent_id in parent_ids for child in result["children"])
    # 父块拼起来覆盖全文（顺序一致）
    assert "".join(parent.text for parent in result["parents"]) == text


def test_auto_strategy_picks_markdown_and_paragraph():
    markdown = "# 标题\n正文。" + _sentences(30)
    assert chunk_document(markdown, strategy="auto")[0].headings == ("标题",)

    plain = "段落一。\n\n段落二。"
    assert len(list(chunk_document(plain, strategy="auto"))) == 1
