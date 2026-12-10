"""文件、回调与模板安全用例。"""

from __future__ import annotations

import io
import zipfile

import pytest

from app.core.security.fileguard import UnsafeFileError, inspect_archive
from app.core.security.net import UnsafeUrlError, validate_public_http_url
from app.engines.generation import RenderError, render_docx, safe_spreadsheet_text


def test_spreadsheet_formula_injection_is_neutralized():
    assert safe_spreadsheet_text("=HYPERLINK(\"http://evil\")").startswith("'=")
    assert safe_spreadsheet_text("+1+1").startswith("'+")
    assert safe_spreadsheet_text("-2") == "'-2"
    assert safe_spreadsheet_text("正常文本") == "正常文本"


def test_private_webhook_is_rejected():
    with pytest.raises(UnsafeUrlError):
        validate_public_http_url("http://127.0.0.1/internal")
    with pytest.raises(UnsafeUrlError):
        validate_public_http_url("file:///etc/passwd")


def test_zip_bomb_is_rejected():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", b"A" * (2 * 1024 * 1024))
    with pytest.raises(UnsafeFileError):
        inspect_archive(buffer.getvalue())


def test_word_template_cannot_escape_jinja_sandbox():
    from docx import Document

    document = Document()
    document.add_paragraph("{{ cycler.__init__.__globals__.os.system('echo pwned') }}")
    buffer = io.BytesIO()
    document.save(buffer)
    with pytest.raises(RenderError):
        render_docx(buffer.getvalue(), {})