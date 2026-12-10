"""模板渲染（DG-01 ~ DG-04）：Word(docxtpl) / Excel(openpyxl) / PDF(reportlab)。"""

from __future__ import annotations

import io
import re
from typing import Any

from docxtpl import DocxTemplate
from jinja2.sandbox import SandboxedEnvironment
from openpyxl import load_workbook
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

VAR_PATTERN = re.compile(r"(?:\$\{\s*([A-Za-z_][A-Za-z0-9_.]*)\s*\}|{{\s*([A-Za-z_][A-Za-z0-9_.]*)\s*}})")
_DANGEROUS_CELL_PREFIX = ("=", "+", "-", "@", "\t", "\r")

_FONT = "STSong-Light"


def safe_spreadsheet_text(value: Any) -> Any:
    """阻止 CSV/Excel 公式注入；数字保持数字。"""
    if not isinstance(value, str):
        return value
    stripped = value.lstrip()
    if stripped.startswith(_DANGEROUS_CELL_PREFIX):
        return "'" + value
    return value


class RenderError(ValueError):
    pass


def _fmt(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (list, tuple)):
        return "、".join(_fmt(v) for v in value)
    if isinstance(value, dict):
        return "；".join(f"{k}:{_fmt(v)}" for k, v in value.items())
    return str(value)


def find_variables(content: bytes | dict | None, tpl_type: str) -> list[dict[str, Any]]:
    names: set[str] = set()
    if tpl_type in {"word", "excel"} and content:
        try:
            if tpl_type == "word":
                from docx import Document

                doc = Document(io.BytesIO(content))  # type: ignore[arg-type]
                texts = [p.text for p in doc.paragraphs]
                texts += [cell.text for t in doc.tables for row in t.rows for cell in row.cells]
                blob = "\n".join(texts)
            else:
                wb = load_workbook(io.BytesIO(content), read_only=True)  # type: ignore[arg-type]
                blob = "\n".join(
                    str(c.value)
                    for ws in wb.worksheets
                    for row in ws.iter_rows(values_only=True)
                    for c in row
                    if c
                )
                wb.close()
            names = {a or b for a, b in VAR_PATTERN.findall(blob)}
        except Exception:  # noqa: BLE001
            names = set()
    elif tpl_type == "pdf":
        blob = str(content or "")
        names = {a or b for a, b in VAR_PATTERN.findall(blob)}
    return [{"name": n, "label": n, "required": False} for n in sorted(names)]


# ------------------------------------------------------------------ Word
def render_docx(content: bytes, data: dict[str, Any]) -> bytes:
    try:
        tpl = DocxTemplate(io.BytesIO(content))
        context = {k: _fmt(v) for k, v in (data or {}).items()}
        tpl.render(context, jinja_env=SandboxedEnvironment(autoescape=False))
        out = io.BytesIO()
        tpl.save(out)
        return out.getvalue()
    except Exception as exc:
        raise RenderError(f"Word 模板渲染失败：{exc}") from exc


# ------------------------------------------------------------------ Excel
def render_excel(content: bytes, data: dict[str, Any]) -> bytes:
    try:
        wb = load_workbook(io.BytesIO(content))
    except Exception as exc:
        raise RenderError(f"Excel 模板读取失败：{exc}") from exc

    try:
        for ws in wb.worksheets:
            for row in ws.iter_rows():
                for cell in row:
                    if not isinstance(cell.value, str):
                        continue
                    original = cell.value
                    replaced = VAR_PATTERN.sub(lambda m: _fmt(data.get(m.group(1) or m.group(2), "")), original)
                    if replaced == original:
                        continue
                    stripped = replaced.strip()
                    if stripped and re.fullmatch(r"-?\d+(\.\d+)?", stripped):
                        cell.value = float(stripped) if "." in stripped else int(stripped)
                    else:
                        cell.value = safe_spreadsheet_text(replaced)
        out = io.BytesIO()
        wb.save(out)
        return out.getvalue()
    except Exception as exc:
        raise RenderError(f"Excel 模板渲染失败：{exc}") from exc


# ------------------------------------------------------------------ PDF
def _styles() -> dict[str, ParagraphStyle]:
    pdfmetrics.registerFont(UnicodeCIDFont(_FONT))
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "CJKTitle", parent=base["Title"], fontName=_FONT, fontSize=20, leading=28, alignment=TA_CENTER,
            spaceAfter=10 * mm,
        ),
        "h2": ParagraphStyle("CJKH2", parent=base["Heading2"], fontName=_FONT, fontSize=14, leading=20, spaceBefore=6 * mm),
        "body": ParagraphStyle("CJKBody", parent=base["BodyText"], fontName=_FONT, fontSize=10.5, leading=17),
        "small": ParagraphStyle("CJKSmall", parent=base["BodyText"], fontName=_FONT, fontSize=8.5, leading=12),
    }


def _substitute(text: str, data: dict[str, Any]) -> str:
    return VAR_PATTERN.sub(lambda m: _fmt(data.get(m.group(1) or m.group(2), "")), text or "")


def render_pdf(structure: dict[str, Any], data: dict[str, Any], title: str = "") -> bytes:
    """structure: {title, blocks:[{type: paragraph|h2|table|spacer, text|headers|rows}], footer}"""
    styles = _styles()
    out = io.BytesIO()
    doc = SimpleDocTemplate(
        out, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=22 * mm, bottomMargin=18 * mm,
        title=_substitute(str(structure.get("title") or title or "DocBrain 文档"), data),
    )
    story: list[Any] = []
    heading = structure.get("title") or title
    if heading:
        story.append(Paragraph(_substitute(str(heading), data), styles["title"]))

    for block in structure.get("blocks", []) or []:
        btype = block.get("type", "paragraph")
        if btype == "h2":
            story.append(Paragraph(_substitute(str(block.get("text", "")), data), styles["h2"]))
        elif btype == "table":
            headers = [str(h) for h in block.get("headers", [])]
            rows = [[_substitute(str(c), data) for c in row] for row in block.get("rows", [])]
            if headers:
                rows = [headers] + rows
            if rows:
                table = Table(rows, repeatRows=1 if headers else 0, hAlign="LEFT")
                table.setStyle(
                    TableStyle(
                        [
                            ("FONT", (0, 0), (-1, -1), _FONT, 8.5),
                            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#9aa4b2")),
                            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef2f7")),
                            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                            ("LEFTPADDING", (0, 0), (-1, -1), 4),
                        ]
                    )
                )
                story.append(Spacer(1, 3 * mm))
                story.append(table)
        elif btype == "spacer":
            story.append(Spacer(1, 6 * mm))
        else:
            text = _substitute(str(block.get("text", "")), data)
            if text:
                story.append(Paragraph(text.replace("\n", "<br/>"), styles["body"]))
                story.append(Spacer(1, 2 * mm))

    footer = structure.get("footer")
    if footer:
        story.append(Spacer(1, 8 * mm))
        story.append(Paragraph(_substitute(str(footer), data), styles["small"]))

    if not story:
        story.append(Paragraph("（空文档）", styles["body"]))

    try:
        doc.build(story)
    except Exception as exc:
        raise RenderError(f"PDF 渲染失败：{exc}") from exc
    return out.getvalue()


def render(tpl_type: str, content: bytes, structure: dict[str, Any], data: dict[str, Any], title: str = "") -> tuple[bytes, str, str]:
    """返回 (文件字节, 扩展名, MIME)。"""
    if tpl_type == "word":
        return render_docx(content, data), "docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    if tpl_type == "excel":
        return render_excel(content, data), "xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    if tpl_type == "pdf":
        return render_pdf(structure, data, title), "pdf", "application/pdf"
    raise RenderError(f"不支持的模板类型：{tpl_type}")
