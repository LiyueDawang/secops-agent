"""文档切块（chunking）模块：固定窗口 / 段落 / Markdown 标题 / 父子块。

这是给"大文档入库"准备的管道模块：现在内置运行手册只有 16 条、每条
一两百字，不需要切块；等接 PDF/Word/知识库批量导入时，把解析产物交给
这里切块再建索引。

策略权衡（面试常问"chunk_size / overlap 怎么定"）：
- chunk_size 是"语义完整 vs 检索精度"的折中：太小丢上下文（召回后
  大模型看不出段落全貌），太大稀释向量/关键词信号；
- overlap 是"边界漏召回"的保险：查询的关键句跨在两条 chunk 边界上时，
  重叠区让它至少完整落在其中一条里；
- 对齐语义边界（句号/段落/标题）比一刀切 char 数更重要：本模块全部
  先按句子打包再装箱，宁可 chunk 略超/略欠 size，也不从句子中间切断。

偏移量（char_start/char_end）在装箱过程中跟踪，而不是事后 find：
重叠块的内容在原文里出现得更早，事后 find 会定位错。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Sequence

_SENTENCE_END = re.compile(r"(?<=[。！？!?；;])\s*|\n+")
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_BLANK = re.compile(r"\n\s*\n")


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    text: str
    parent_id: str | None = None
    headings: tuple[str, ...] = ()
    char_start: int = 0
    char_end: int = 0
    source: str = ""


def split_sentences(text: str) -> list[str]:
    """按句末标点/换行切句（保留标点）。"""
    return [part for part in _SENTENCE_END.split(text) if part and part.strip()]


def _sentence_items(text: str) -> list[tuple[str, int, int]]:
    """句子 + 其在原文中的真实偏移。"""
    items: list[tuple[str, int, int]] = []
    cursor = 0
    for part in _SENTENCE_END.split(text):
        if not part or not part.strip():
            continue
        start = text.find(part, cursor)
        if start < 0:
            start = cursor
        end = start + len(part)
        items.append((part, start, end))
        cursor = end
    return items


def _hard_split(
    sentence: str, start: int, chunk_size: int, overlap: int
) -> list[tuple[str, int, int]]:
    """超长单句兜底：按字符硬切 + 重叠。只在句子本身超过 chunk_size 时用。"""
    pieces: list[tuple[str, int, int]] = []
    offset = 0
    while offset < len(sentence):
        piece = sentence[offset : offset + chunk_size]
        pieces.append((piece, start + offset, start + offset + len(piece)))
        next_offset = offset + chunk_size - overlap
        if next_offset <= offset:
            break
        offset = next_offset
    return pieces


def _pack(
    items: Sequence[tuple[str, int, int]],
    chunk_size: int,
    overlap: int,
    prefix: str = "",
) -> list[list[tuple[str, int, int]]]:
    """句子 → 箱子：每箱不超过 chunk_size，overlap 由上一箱尾句回填。"""
    if not items:
        return []
    boxes: list[list[tuple[str, int, int]]] = [[]]
    lengths: list[int] = [len(prefix)]

    for sentence, start, end in items:
        if len(sentence) > chunk_size - len(prefix):
            # 超长句：先关箱，硬切后每片占一箱
            if boxes[-1]:
                boxes.append([])
                lengths.append(len(prefix))
            for piece, piece_start, piece_end in _hard_split(
                sentence, start, chunk_size - len(prefix), overlap
            ):
                boxes[-1].append((piece, piece_start, piece_end))
                lengths[-1] += len(piece)
                boxes.append([])
                lengths.append(len(prefix))
            if not boxes[-1]:
                boxes.pop()
                lengths.pop()
            continue

        if lengths[-1] + len(sentence) > chunk_size:
            # 开新箱，带 overlap：把上一箱尾部句子补进来（受 chunk_size 约束）
            carried: list[tuple[str, int, int]] = []
            carried_len = 0
            for previous in reversed(boxes[-1]):
                if carried_len + len(previous[0]) > overlap:
                    break
                if carried_len + len(previous[0]) + len(sentence) > chunk_size:
                    break
                carried.insert(0, previous)
                carried_len += len(previous[0])
            boxes.append(carried)
            lengths.append(len(prefix) + carried_len)
        boxes[-1].append((sentence, start, end))
        lengths[-1] += len(sentence)

    return [box for box in boxes if box]


def _boxes_to_chunks(
    boxes: Sequence[Sequence[tuple[str, int, int]]],
    prefix_id: str,
    source: str,
    headings: tuple[str, ...] = (),
) -> list[Chunk]:
    """装箱结果 → Chunk 列表。

    文本 = 箱内句子的直接拼接；偏移取箱内首句 start / 末句 end——因为
    装箱过程保留了每句的原文偏移，重叠块也能拿到真实位置（事后 find 会错）。
    """
    chunks: list[Chunk] = []
    for index, box in enumerate(boxes):
        chunks.append(
            Chunk(
                chunk_id=f"{prefix_id}{index}",
                text="".join(item[0] for item in box),
                headings=headings,
                char_start=box[0][1],
                char_end=box[-1][2],
                source=source,
            )
        )
    return chunks


def chunk_fixed(
    text: str,
    chunk_size: int = 512,
    overlap: int = 64,
    min_chunk: int = 64,
    source: str = "",
    id_prefix: str = "c",
) -> list[Chunk]:
    """固定窗口切块：先按句打包，超长句才硬切。

    末尾不足 min_chunk 的小尾巴合并进上一块（合并后仍不得超 chunk_size），
    避免碎片 chunk。
    """
    assert chunk_size > overlap >= 0
    boxes = _pack(_sentence_items(text), chunk_size, overlap)
    if (
        len(boxes) > 1
        and sum(len(item[0]) for item in boxes[-1]) < min_chunk
        and sum(len(item[0]) for item in boxes[-2]) + sum(len(item[0]) for item in boxes[-1])
        <= chunk_size
    ):
        boxes[-2].extend(boxes[-1])
        boxes.pop()
    return _boxes_to_chunks(boxes, id_prefix, source)


def chunk_paragraph(
    text: str,
    min_chunk: int = 64,
    max_chunk: int = 1024,
    source: str = "",
) -> list[Chunk]:
    """段落切块：按空行分段；过短的段落并入上一段（碎片不单独成块），
    过长段落退回固定窗口。"""
    paragraphs = [part.strip() for part in _BLANK.split(text) if part and part.strip()]
    merged: list[str] = []
    for paragraph in paragraphs:
        if (
            merged
            and len(paragraph) < min_chunk
            and len(merged[-1]) + 1 + len(paragraph) <= max_chunk
        ):
            merged[-1] = f"{merged[-1]}\n{paragraph}"
        else:
            merged.append(paragraph)

    chunks: list[Chunk] = []
    cursor = 0
    for index, body in enumerate(merged):
        start = text.find(body, cursor)
        if start < 0:
            start = cursor
        end = start + len(body)
        cursor = end
        if len(body) > max_chunk:
            for sub in chunk_fixed(body, chunk_size=max_chunk, overlap=64, source=source):
                chunks.append(
                    Chunk(
                        chunk_id=f"p{index}-{sub.chunk_id}",
                        text=sub.text,
                        char_start=start + sub.char_start,
                        char_end=start + sub.char_end,
                        source=source,
                    )
                )
            continue
        chunks.append(
            Chunk(
                chunk_id=f"p{index}",
                text=body,
                char_start=start,
                char_end=end,
                source=source,
            )
        )
    return chunks


def chunk_markdown(
    text: str,
    chunk_size: int = 512,
    overlap: int = 64,
    source: str = "",
) -> list[Chunk]:
    """Markdown 切块：按标题切节，节内按句装箱，标题路径写进 metadata。

    检索命中时把 headings 一起给大模型，能告诉它这段讲的是哪个
    章节——比裸文本多一层结构上下文。
    """
    sections: list[tuple[tuple[str, ...], str]] = []
    current_path: list[str] = []
    current_body: list[str] = []

    def flush() -> None:
        if current_body:
            sections.append((tuple(current_path), "\n".join(current_body)))
        current_body.clear()

    for line in text.splitlines():
        match = _HEADING.match(line.strip())
        if match:
            flush()
            level = len(match.group(1))
            title = match.group(2).strip()
            current_path = (
                current_path[: level - 1] + [title] if current_path else [title]
            )
            continue
        current_body.append(line)
    flush()

    chunks: list[Chunk] = []
    cursor = 0
    for index, (headings, body) in enumerate(sections):
        body_start = text.find(body, cursor)
        if body_start < 0:
            body_start = cursor
        cursor = body_start + len(body)
        boxes = _pack(_sentence_items(body), chunk_size, overlap)
        for box_index, box in enumerate(boxes):
            chunks.append(
                Chunk(
                    chunk_id=f"m{index}-{box_index}",
                    text="".join(item[0] for item in box),
                    headings=headings,
                    char_start=body_start + box[0][1],
                    char_end=body_start + box[-1][2],
                    source=source,
                )
            )
    return chunks


def build_parent_child(
    text: str,
    parent_size: int = 1024,
    child_size: int = 256,
    overlap: int = 32,
    source: str = "",
) -> dict[str, list[Chunk]]:
    """父子块：小块负责召回（信号集中），大块负责补上下文。

    关系维护：child 的中点落在哪个 parent 的 [char_start, char_end)
    区间内，parent_id 就指向它——不需要外键表，加载时 O(1) 挂回父块。
    """
    assert parent_size >= child_size > overlap >= 0
    parents = chunk_fixed(
        text, chunk_size=parent_size, overlap=0, source=source, id_prefix="parent"
    )
    children = chunk_fixed(
        text, chunk_size=child_size, overlap=overlap, source=source, id_prefix="child"
    )

    def find_parent(child: Chunk) -> str | None:
        midpoint = (child.char_start + child.char_end) // 2
        for parent in parents:
            if parent.char_start <= midpoint < parent.char_end:
                return parent.chunk_id
        return None

    linked = [
        Chunk(
            chunk_id=child.chunk_id,
            text=child.text,
            parent_id=find_parent(child),
            char_start=child.char_start,
            char_end=child.char_end,
            source=source,
        )
        for child in children
    ]
    return {"parents": parents, "children": linked}


def chunk_document(
    text: str,
    strategy: str = "auto",
    chunk_size: int = 512,
    overlap: int = 64,
    source: str = "",
) -> Iterable[Chunk]:
    """切块入口。auto：有 Markdown 标题走标题切，有空行分段走段落切，
    否则固定窗口。父子块单独用 build_parent_child（两层一起返回）。"""
    if strategy == "fixed":
        return chunk_fixed(text, chunk_size, overlap, source=source)
    if strategy == "paragraph":
        return chunk_paragraph(text, source=source)
    if strategy == "markdown":
        return chunk_markdown(text, chunk_size, overlap, source=source)
    if strategy == "auto":
        if any(_HEADING.match(line.strip()) for line in text.splitlines()):
            return chunk_markdown(text, chunk_size, overlap, source=source)
        if _BLANK.search(text):
            return chunk_paragraph(text, source=source)
        return chunk_fixed(text, chunk_size, overlap, source=source)
    raise ValueError(f"未知切块策略: {strategy}（fixed|paragraph|markdown|auto）")
