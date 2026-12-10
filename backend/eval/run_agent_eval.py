"""多 Agent 协作评测：Parser → OCR → IE → Generator 的上下文传递与路由。

通过生产链路 StageExecutor + 静态计划驱动，OCR 用桩实现，
隔离“识别质量”（另有 OCR 专项评测），只验证 Agent 编排。
用法（backend 目录）：.venv/Scripts/python -m eval.run_agent_eval
"""

from __future__ import annotations

import io
import json
from typing import Any

import app.runtime.stages as stages
from app.engines.ocr.base import OCRLine, OCRResult
from app.runtime.context import PipelineContext
from app.runtime.engine import _condition_met
from app.runtime.plan import compile_task_plan
from app.runtime.stages import StageExecutor
from eval.paths import REPORT_DIR


def _pipeline(
    *,
    filename: str,
    file_bytes: bytes,
    config: dict[str, Any] | None = None,
    template: dict[str, Any] | None = None,
    data: dict[str, Any] | None = None,
) -> PipelineContext:
    """按生产计划驱动各 Stage，返回最终上下文。"""
    config = dict(config or {})
    plan = compile_task_plan("full", has_template=bool(template), config=config)
    templates = {"generate": template} if template else {}
    executor = StageExecutor(template=template, templates=templates, data=data or {})
    ctx = PipelineContext(filename=filename, kind="", file_bytes=file_bytes, config=config)
    steps: list[str] = []
    for node in plan.nodes:
        if not _condition_met(node, ctx, templates):
            continue
        executor.run(node, ctx)
        if node.step_type != "cost":
            steps.append(node.key)
    ctx.meta["steps"] = steps
    return ctx


class StubOCR:
    name = "stub"

    def __init__(self, lines: list[tuple[str, tuple[float, float]]], confidence: float = 0.95) -> None:
        self._lines = lines
        self._confidence = confidence

    def available(self) -> bool:
        return True

    def recognize(self, image_bytes: bytes, page: int = 1, lang: str | None = None) -> OCRResult:
        lines = []
        for text, (cx, cy) in self._lines:
            box = [[cx - 60, cy - 10], [cx + 60, cy - 10], [cx + 60, cy + 10], [cx - 60, cy + 10]]
            lines.append(OCRLine(text=text, confidence=self._confidence, box=box, page=page))
        return OCRResult(lines=lines, engine=self.name)


INVOICE_LINES = [
    ("增值税电子普通发票", (500, 60)),
    ("发票代码：011001900111", (300, 140)),
    ("发票号码：12345678", (800, 140)),
    ("开票日期：2026-03-05", (300, 200)),
    ("购买方：北京示例科技有限公司", (300, 260)),
    ("价税合计：1130.00 元", (700, 400)),
]
TABLE_LINES = [("项目", (150, 100)), ("金额", (450, 100)), ("营业收入", (150, 160)), ("1200000", (450, 160))]


def _docx(texts: list[str]) -> bytes:
    from docx import Document

    doc = Document()
    for line in texts:
        doc.add_paragraph(line)
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def _pdf(texts: list[str]) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfgen import canvas

    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    pdf.setFont("STSong-Light", 12)
    for i, line in enumerate(texts):
        pdf.drawString(60, 780 - i * 26, line)
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def _xlsx() -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.append(["序号", "项目", "本月", "同比", "合计"])
    ws.append([1, "营业收入", 1200000, "12%", 1200000])
    ws.append([2, "利润", 300000, "8%", 300000])
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _scanned_pdf() -> bytes:
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (1000, 1400), "white")
    draw = ImageDraw.Draw(img)
    for i in range(20):
        draw.line((60, 100 + i * 50, 900, 100 + i * 50), fill=(180, 180, 180), width=2)
    buffer = io.BytesIO()
    img.save(buffer, format="PDF")
    return buffer.getvalue()


def _image() -> bytes:
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (1200, 1600), "white")
    ImageDraw.Draw(img).rectangle((80, 80, 1100, 1500), outline="black", width=3)
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    return buffer.getvalue()


def _docx_template() -> bytes:
    from docx import Document

    doc = Document()
    doc.add_paragraph("文档类型：{{ doc_class }}")
    doc.add_paragraph("摘要：{{ summary }}")
    doc.add_paragraph("甲方：{{ 甲方 }}")
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


CONTRACT = [
    "技术服务合同",
    "合同编号：HT-2026-0012",
    "甲方：北京示例科技有限公司",
    "乙方：上海测试信息技术有限公司",
    "合同金额：人民币 120000.00 元",
    "签订日期：2026-03-05",
    "第一条 甲方委托乙方提供文档智能化处理服务。",
    "第二条 乙方应按期交付并承担违约责任。",
    "第三条 有效期：2026-03-05 至 2027-03-04。",
]


def run_case(fn) -> tuple[bool, dict]:
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001
        return False, {"error": f"{exc.__class__.__name__}: {exc}"}


def main() -> None:
    original_provider = stages.get_ocr_provider
    results: list[dict[str, Any]] = []

    def case(name: str, fn) -> None:
        ok, detail = run_case(fn)
        results.append({"case": name, "passed": ok, **detail})

    def use_stub(lines, confidence=0.95):
        stub = StubOCR(lines, confidence)
        stages.get_ocr_provider = lambda: stub

    def use_real():
        stages.get_ocr_provider = original_provider

    # 1) DOCX 文本层完整 → 跳过 OCR，直接抽取
    def docx_text_layer():
        use_real()
        ctx = _pipeline(filename="合同.docx", file_bytes=_docx(CONTRACT))
        assert ctx.kind == "docx", ctx.kind
        assert ctx.meta.get("steps") == ["parse", "extract"], ctx.meta.get("steps")
        assert ctx.doc_class == "合同", ctx.doc_class
        assert ctx.fields.get("甲方", "").startswith("北京示例"), ctx.fields
        types = {e["type"] for e in ctx.entities}
        assert {"公司", "日期"} <= types, types
        assert ctx.summary and ctx.keywords
        assert ctx.cost.get("total_cost", 0) > 0, ctx.cost
        return True, {"steps": ctx.meta.get("steps"), "fields": list(ctx.fields), "types": sorted(types)}
    case("docx_text_layer_skip_ocr", docx_text_layer)

    # 2) 文本型 PDF 同样跳过 OCR
    def pdf_text_layer():
        use_real()
        ctx = _pipeline(filename="合同.pdf", file_bytes=_pdf(CONTRACT))
        assert ctx.kind == "pdf", ctx.kind
        assert ctx.meta.get("steps") == ["parse", "extract"]
        assert ctx.doc_class == "合同"
        return True, {"kind": ctx.kind, "steps": ctx.meta.get("steps")}
    case("pdf_text_layer_skip_ocr", pdf_text_layer)

    # 3) XLSX → 原生表格进入 IE
    def xlsx_tables():
        use_real()
        ctx = _pipeline(filename="报表.xlsx", file_bytes=_xlsx())
        assert ctx.kind == "xlsx", ctx.kind
        assert ctx.tables, "未解析到表格"
        assert ctx.tables[0]["rows"], ctx.tables[0]
        assert ctx.doc_class == "报表", ctx.doc_class
        assert ctx.meta.get("steps") == ["parse", "extract"]
        return True, {"tables": len(ctx.tables), "rows": len(ctx.tables[0]["rows"]), "class": ctx.doc_class}
    case("xlsx_native_tables", xlsx_tables)

    # 4) 扫描 PDF → 条件路由触发 OCR，发票字段回填
    def scanned_pdf():
        use_stub(INVOICE_LINES)
        ctx = _pipeline(filename="发票.pdf", file_bytes=_scanned_pdf(), config={"enhance": False})
        assert "ocr" in ctx.meta.get("steps", []), ctx.meta.get("steps")
        assert ctx.meta.get("ocr_engine") == "stub"
        assert ctx.meta.get("ocr_pages") == 1
        assert ctx.doc_class == "发票", ctx.doc_class
        assert "价税合计" in ctx.fields, ctx.fields
        return True, {"steps": ctx.meta.get("steps"), "class": ctx.doc_class, "fields": ctx.fields}
    case("scanned_pdf_ocr_route", scanned_pdf)

    # 5) 图片 → 强制 OCR 路径
    def image_ocr():
        use_stub(INVOICE_LINES)
        ctx = _pipeline(filename="发票.png", file_bytes=_image(), config={"enhance": False})
        assert ctx.kind == "image"
        assert "ocr" in ctx.meta.get("steps")
        assert "发票代码" in ctx.text
        return True, {"steps": ctx.meta.get("steps"), "text_len": len(ctx.text)}
    case("image_ocr_route", image_ocr)

    # 6) force_ocr：DOCX 无可渲染页，应优雅跳过并告警；文本型 PDF 则合并补充文本
    def force_ocr_docx():
        use_stub(INVOICE_LINES)
        ctx = _pipeline(
            filename="合同.docx", file_bytes=_docx(CONTRACT), config={"force_ocr": True, "enhance": False}
        )
        assert "ocr" in ctx.meta.get("steps")
        assert any("没有可识别的图像页" in w for w in ctx.warnings), ctx.warnings
        assert "合同编号" in ctx.text and "发票代码" not in ctx.text
        return True, {"steps": ctx.meta.get("steps"), "warnings": ctx.warnings}
    case("force_ocr_docx_no_pages", force_ocr_docx)

    def force_ocr_pdf_merge():
        use_stub(INVOICE_LINES)
        ctx = _pipeline(
            filename="合同.pdf", file_bytes=_pdf(CONTRACT), config={"force_ocr": True, "enhance": False}
        )
        assert "ocr" in ctx.meta.get("steps")
        assert "合同编号" in ctx.text and "发票代码" in ctx.text
        return True, {"text_len": len(ctx.text)}
    case("force_ocr_pdf_merge", force_ocr_pdf_merge)

    # 7) OCR 行 → 表格重建 → IE 表格归一化
    def ocr_table():
        use_stub(TABLE_LINES)
        ctx = _pipeline(filename="表.png", file_bytes=_image(), config={"enhance": False})
        assert ctx.tables, "OCR 重建表格失败"
        assert ctx.tables[0].get("source") == "ocr", ctx.tables[0].get("source")
        assert len(ctx.tables[0]["rows"]) >= 2
        return True, {"tables": len(ctx.tables), "source": ctx.tables[0]["source"]}
    case("ocr_table_rebuild", ocr_table)

    # 8) 低置信度告警传递
    def low_conf():
        use_stub(INVOICE_LINES, confidence=0.5)
        ctx = _pipeline(filename="发票.png", file_bytes=_image(), config={"enhance": False})
        assert any("置信度" in w for w in ctx.warnings), ctx.warnings
        return True, {"warnings": ctx.warnings}
    case("low_confidence_warning", low_conf)

    # 9) 损坏文件 → ParseError 冒泡为 RuntimeError
    def corrupt():
        use_real()
        try:
            _pipeline(filename="bad.docx", file_bytes=b"this is not a docx")
        except RuntimeError as exc:
            return True, {"error": str(exc)[:80]}
        return False, {"error": "未抛出 RuntimeError"}
    case("corrupt_file_raises", corrupt)

    # 10) 模板生成：生成 Agent 使用 IE 上下文变量
    def generate():
        use_real()
        ctx = _pipeline(
            filename="合同.docx",
            file_bytes=_docx(CONTRACT),
            template={"type": "word", "content": _docx_template(), "structure": {}, "name": "合同摘要"},
        )
        assert ctx.generated, "未生成文件"
        assert ctx.generated["ext"] == "docx", ctx.generated.get("ext")
        assert "合同" in ctx.generated["filename"] or ctx.generated["filename"].endswith(".docx")
        from docx import Document

        rendered = "\n".join(p.text for p in Document(io.BytesIO(ctx.generated["bytes"])).paragraphs)
        assert "合同" in rendered and "北京示例" in rendered, rendered[:200]
        return True, {"filename": ctx.generated["filename"], "bytes": len(ctx.generated["bytes"])}
    case("template_generation", generate)

    # 11) 多次运行上下文隔离
    def isolation():
        use_real()
        a = _pipeline(filename="a.docx", file_bytes=_docx(CONTRACT))
        b = _pipeline(filename="b.xlsx", file_bytes=_xlsx())
        assert a.text != b.text and a.doc_class != b.doc_class
        assert a.fields and not b.fields or b.doc_class == "报表"
        return True, {"a_class": a.doc_class, "b_class": b.doc_class}
    case("context_isolation", isolation)

    use_real()
    total = len(results)
    passed = sum(1 for r in results if r["passed"])
    report = {
        "cases": total,
        "passed": passed,
        "pass_rate": round(passed / total, 4) if total else 0.0,
        "results": results,
    }
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    (REPORT_DIR / "agent_eval.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2)[:5000])


if __name__ == "__main__":
    main()