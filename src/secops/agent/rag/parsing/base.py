"""文档解析抽象：原始字节 → 文本 + 元数据。

为什么单独一层：解析（PDF/OCR/版面）与切块/索引是两件事，
MinerU 这类解析器可以整体替换，而 chunking/embedding/检索不变。

边界：解析结果只保证"文本可用"；版面/表格结构放在 metadata 里，
由上层决定是否使用（当前 chunking 只用 text）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


class ParsingError(ValueError):
    """解析失败（格式不支持、依赖缺失、远端服务不可用、文本超限）。"""


@dataclass
class ParsedDocument:
    """一次解析的产物。truncated=True 表示文本被安全上限截断。"""

    source: str
    text: str
    parser: str
    metadata: dict[str, Any] = field(default_factory=dict)
    truncated: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "parser": self.parser,
            "chars": len(self.text),
            "truncated": self.truncated,
            "metadata": self.metadata,
        }


class Parser(Protocol):
    name: str

    def parse(self, filename: str, data: bytes) -> ParsedDocument: ...
