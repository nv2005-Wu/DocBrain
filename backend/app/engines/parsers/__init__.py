"""解析路由（DP-01 类型识别 / DP-02 智能解析路由 / DP-06 错误诊断）。"""

from __future__ import annotations

from app.core.logging import get_logger
from app.engines.parsers.base import ParseResult, detect_kind
from app.engines.parsers.office_parser import docx_parser, image_parser, legacy_parser, xlsx_parser
from app.engines.parsers.pdf_parser import pdf_parser, render_pages

logger = get_logger(__name__)

_PARSERS = {
    "pdf": pdf_parser,
    "docx": docx_parser,
    "xlsx": xlsx_parser,
    "image": image_parser,
    "doc-legacy": legacy_parser,
}


class ParseError(RuntimeError):
    def __init__(self, message: str, kind: str = "unknown") -> None:
        super().__init__(message)
        self.kind = kind


def parse_document(data: bytes, filename: str) -> tuple[ParseResult, str]:
    """返回 (解析结果, 文档种类)。任何失败都给出可读的格式诊断信息。"""
    if not data:
        raise ParseError("文件内容为空", "empty")

    kind = detect_kind(filename, data)
    parser = _PARSERS.get(kind)
    if not parser:
        raise ParseError(
            f"无法识别的文件格式（{filename}）。支持 PDF / DOCX / XLSX / JPG / PNG / BMP / TIFF。",
            kind,
        )

    try:
        result = parser.parse(data, filename)
    except ValueError as exc:
        raise ParseError(str(exc), kind) from exc
    except Exception as exc:
        logger.exception("parse failed kind=%s file=%s", kind, filename)
        raise ParseError(f"解析失败（{kind}）：{exc}", kind) from exc

    logger.info(
        "parsed file=%s kind=%s pages=%s chars=%s tables=%s needs_ocr=%s",
        filename,
        kind,
        result.pages,
        result.char_count,
        len(result.tables),
        result.needs_ocr,
    )
    return result, kind


__all__ = ["ParseError", "ParseResult", "parse_document", "render_pages"]
