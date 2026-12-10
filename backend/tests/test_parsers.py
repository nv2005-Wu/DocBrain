"""解析器与 OCR 前处理单元测试。"""

from __future__ import annotations

import pytest

from app.engines.ocr.enhance import enhance_image
from app.engines.parsers import ParseError, parse_document
from app.engines.parsers.base import detect_kind


def test_detect_kind(sample_pdf, sample_docx, sample_xlsx):
    assert detect_kind("a.pdf", sample_pdf) == "pdf"
    assert detect_kind("a.docx", sample_docx) == "docx"
    assert detect_kind("a.xlsx", sample_xlsx) == "xlsx"
    # 扩展名伪装：内容是 PDF 但叫 .txt
    assert detect_kind("fake.txt", sample_pdf) == "pdf"


def test_parse_pdf(sample_pdf):
    result, kind = parse_document(sample_pdf, "采购合同.pdf")
    assert kind == "pdf"
    assert result.pages >= 1
    assert "采购合同" in result.text
    assert "HT-2025-0001" in result.text
    assert not result.needs_ocr
    assert result.char_count > 100
    assert any(block.type == "title" for block in result.blocks)


def test_parse_docx(sample_docx):
    result, kind = parse_document(sample_docx, "报告.docx")
    assert kind == "docx"
    assert "季度工作报告" in result.text
    assert len(result.tables) == 1
    assert result.tables[0].headers[0] == "项目"


def test_parse_xlsx(sample_xlsx):
    result, kind = parse_document(sample_xlsx, "报表.xlsx")
    assert kind == "xlsx"
    assert result.pages == 1
    assert result.tables[0].row_count == 3
    assert any("营业收入" in str(cell) for cell in result.tables[0].rows[0])


def test_legacy_office_rejected():
    fake = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"0" * 100
    with pytest.raises(ParseError):
        parse_document(fake, "old.doc")


def test_unknown_format_rejected():
    with pytest.raises(ParseError):
        parse_document(b"just plain text", "note.exe")


def test_image_needs_ocr(tmp_path):
    from PIL import Image

    path = tmp_path / "scan.png"
    Image.new("RGB", (600, 800), "white").save(path)
    result, kind = parse_document(path.read_bytes(), "scan.png")
    assert kind == "image"
    assert result.needs_ocr is True


def test_enhance_image_returns_png():
    import io

    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (400, 300), "white").save(buffer, format="JPEG")
    enhanced = enhance_image(buffer.getvalue())
    assert enhanced[:8] == b"\x89PNG\r\n\x1a\n"
