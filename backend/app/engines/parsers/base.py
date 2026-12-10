"""解析器公共数据结构与接口（DP-01 ~ DP-06）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Block:
    """版面元素（DP-04）。type: title / paragraph / table / image / list"""

    type: str
    text: str = ""
    page: int = 1
    bbox: tuple[float, float, float, float] | None = None
    level: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "text": self.text,
            "page": self.page,
            "bbox": list(self.bbox) if self.bbox else None,
            "level": self.level,
        }


@dataclass
class TableData:
    page: int
    rows: list[list[str]] = field(default_factory=list)
    headers: list[str] = field(default_factory=list)
    source: str = "native"  # native | ocr

    @property
    def row_count(self) -> int:
        return len(self.rows)

    @property
    def col_count(self) -> int:
        return max((len(r) for r in self.rows), default=0)

    def to_dict(self) -> dict[str, Any]:
        return {
            "page": self.page,
            "headers": self.headers,
            "rows": self.rows,
            "source": self.source,
            "row_count": self.row_count,
            "col_count": self.col_count,
        }


@dataclass
class ParseResult:
    text: str = ""
    pages: int = 0
    blocks: list[Block] = field(default_factory=list)
    tables: list[TableData] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    needs_ocr: bool = False
    warnings: list[str] = field(default_factory=list)

    def add_warning(self, message: str) -> None:
        self.warnings.append(message)

    @property
    def char_count(self) -> int:
        return len(self.text.strip())


def detect_kind(filename: str, data: bytes) -> str:
    """DP-01 文档类型识别：扩展名 + magic number 双重判断，兼容错误扩展名。"""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""

    if data[:5] == b"%PDF-":
        return "pdf"
    if data[:2] == b"PK" and len(data) > 4:
        # OOXML 压缩包，进一步看内部目录
        if b"word/" in data[:8000]:
            return "docx"
        if b"xl/" in data[:8000]:
            return "xlsx"
        if b"ppt/" in data[:8000]:
            return "pptx"
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return "doc-legacy" if ext in {"doc", "xls", "ppt"} else "ole"
    if data[:6] in (b"GIF87a", b"GIF89a") or data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image"
    if ext in {"tif", "tiff"} and data[:2] in (b"II", b"MM"):
        return "image"

    mapping = {
        "pdf": "pdf",
        "docx": "docx",
        "doc": "doc-legacy",
        "xlsx": "xlsx",
        "xls": "doc-legacy",
        "jpg": "image",
        "jpeg": "image",
        "png": "image",
        "bmp": "image",
        "tif": "image",
        "tiff": "image",
    }
    return mapping.get(ext, "unknown")
