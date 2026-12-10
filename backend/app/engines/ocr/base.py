"""OCR Provider 抽象（OC-01 印刷体 / OC-02 表格与文字）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class OCRLine:
    text: str
    confidence: float = 0.0
    box: list[list[float]] = field(default_factory=list)
    page: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "confidence": round(self.confidence, 4),
            "box": self.box,
            "page": self.page,
        }


@dataclass
class OCRResult:
    lines: list[OCRLine] = field(default_factory=list)
    engine: str = ""
    warnings: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(line.text for line in self.lines if line.text.strip())

    @property
    def avg_confidence(self) -> float:
        if not self.lines:
            return 0.0
        return sum(line.confidence for line in self.lines) / len(self.lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "engine": self.engine,
            "avg_confidence": round(self.avg_confidence, 4),
            "line_count": len(self.lines),
            "warnings": self.warnings,
        }


class OCRProvider(Protocol):
    name: str

    def available(self) -> bool: ...

    def recognize(self, image_bytes: bytes, page: int = 1, lang: str | None = None) -> OCRResult: ...
