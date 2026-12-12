"""文档解析包：MinerU 适配 + 轻量降级 + 上传安全管道。"""

from .base import ParsedDocument, Parser, ParsingError
from .light import LightParser
from .mineru import MinerUParser
from .upload import ALLOWED_SUFFIXES, UploadPipeline, UploadResult

__all__ = [
    "ALLOWED_SUFFIXES",
    "LightParser",
    "MinerUParser",
    "ParsedDocument",
    "Parser",
    "ParsingError",
    "UploadPipeline",
    "UploadResult",
]
