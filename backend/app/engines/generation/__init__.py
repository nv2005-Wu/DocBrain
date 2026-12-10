"""模板渲染门面：Word(docxtpl) / Excel(openpyxl) / PDF(reportlab)。

实现全部在 renderers.py，这里只做对外导出，调用方继续
`from app.engines.generation import render` 即可。
"""

from app.engines.generation.renderers import (
    VAR_PATTERN,
    RenderError,
    find_variables,
    render,
    render_docx,
    render_excel,
    render_pdf,
    safe_spreadsheet_text,
)

__all__ = [
    "VAR_PATTERN",
    "RenderError",
    "find_variables",
    "render",
    "render_docx",
    "render_excel",
    "render_pdf",
    "safe_spreadsheet_text",
]
