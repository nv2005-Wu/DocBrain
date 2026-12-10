"""Word(.docx) / Excel(.xlsx) / 图片 解析器。

旧版二进制 .doc/.xls 需要 LibreOffice 转换，Phase 1 给出明确格式诊断提示（R4）。
"""

from __future__ import annotations

import io

from docx import Document as DocxDocument
from docx.table import Table as DocxTable
from openpyxl import load_workbook
from PIL import Image

from app.engines.parsers.base import Block, ParseResult, TableData


class DocxParser:
    name = "python-docx"

    def supports(self, filename: str, data: bytes) -> bool:
        return data[:2] == b"PK" and b"word/" in data[:8000]

    def parse(self, data: bytes, filename: str) -> ParseResult:
        doc = DocxDocument(io.BytesIO(data))
        result = ParseResult(pages=1)
        paragraphs: list[str] = []

        for para in doc.paragraphs:
            text = para.text.strip()
            if not text:
                continue
            style = (para.style.name or "").lower() if para.style else ""
            if style.startswith("heading") or style.startswith("标题"):
                digits = "".join(ch for ch in style if ch.isdigit())
                level = int(digits) if digits else 1
                block = Block(type="title", text=text, level=level)
            elif style.startswith("list") or text.startswith(("•", "-", "·")):
                block = Block(type="list", text=text)
            else:
                block = Block(type="paragraph", text=text)
            result.blocks.append(block)
            paragraphs.append(text)

        for table in doc.tables:
            rows = self._table_rows(table)
            if len(rows) < 2:
                continue
            result.tables.append(TableData(page=1, rows=rows, headers=rows[0], source="native"))
            result.blocks.append(Block(type="table", text=f"[表格 {len(rows)}x{len(rows[0])}]"))

        result.text = "\n".join(paragraphs).strip()
        # Word 无真实页码，按 1500 字符/页估算（仅用于吞吐与配额统计）
        result.pages = max(1, round(result.char_count / 1500) or 1)
        result.metadata["paragraphs"] = len(doc.paragraphs)
        result.metadata["tables"] = len(doc.tables)

        if result.char_count == 0 and not result.tables:
            result.needs_ocr = True
            result.add_warning("Word 未提取到文本，可能为纯图片文档")
        return result

    @staticmethod
    def _table_rows(table: DocxTable) -> list[list[str]]:
        rows: list[list[str]] = []
        for row in table.rows:
            cells: list[str] = []
            for cell in row.cells:
                cells.append(cell.text.replace("\n", " ").strip())
            if any(cells):
                rows.append(cells)
        return rows


class XlsxParser:
    name = "openpyxl"

    def supports(self, filename: str, data: bytes) -> bool:
        return data[:2] == b"PK" and b"xl/" in data[:8000]

    def parse(self, data: bytes, filename: str) -> ParseResult:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        try:
            result = ParseResult(pages=0)
            chunks: list[str] = []
            for sheet in wb.worksheets:
                result.pages += 1
                rows: list[list[str]] = []
                for row in sheet.iter_rows(values_only=True):
                    cells = ["" if v is None else str(v).strip() for v in row]
                    if any(cells):
                        rows.append(cells)
                if not rows:
                    continue
                header = rows[0]
                result.tables.append(TableData(page=result.pages, rows=rows, headers=header, source="native"))
                chunks.append(f"【工作表 {sheet.title}】\n" + "\n".join(" | ".join(r) for r in rows))
                result.blocks.append(
                    Block(type="title", text=f"工作表 {sheet.title}", page=result.pages, level=1)
                )
                result.blocks.append(
                    Block(
                        type="table",
                        text=f"[表格 {len(rows)}x{max(len(r) for r in rows)}]",
                        page=result.pages,
                    )
                )
            result.text = "\n\n".join(chunks).strip()
            result.pages = max(result.pages, 1)
            result.metadata["sheets"] = [s.title for s in wb.worksheets]
            return result
        finally:
            wb.close()


class ImageParser:
    name = "pillow"

    def supports(self, filename: str, data: bytes) -> bool:
        return True

    def parse(self, data: bytes, filename: str) -> ParseResult:
        result = ParseResult(pages=1, needs_ocr=True)
        try:
            with Image.open(io.BytesIO(data)) as img:
                result.metadata.update(
                    {"width": img.width, "height": img.height, "mode": img.mode, "format": img.format}
                )
                if img.width < 200 or img.height < 200:
                    result.add_warning("图片分辨率偏低，OCR 准确率可能下降")
        except Exception as exc:
            raise ValueError(f"图片解析失败：{exc}") from exc
        result.add_warning("图片文档需经 OCR 提取文字（DP-02 路由至 OCR Agent）")
        return result


class LegacyOfficeParser:
    """旧版二进制格式降级策略（R4：格式诊断 + 明确提示）。"""

    name = "legacy-office"

    def supports(self, filename: str, data: bytes) -> bool:
        return data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

    def parse(self, data: bytes, filename: str) -> ParseResult:
        raise ValueError(
            f"检测到旧版二进制 Office 格式（{filename}）。Phase 1 不支持 .doc/.xls，"
            "请在 Office/WPS 中另存为 .docx / .xlsx 后重新上传。"
        )


docx_parser = DocxParser()
xlsx_parser = XlsxParser()
image_parser = ImageParser()
legacy_parser = LegacyOfficeParser()
