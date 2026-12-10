"""生成演示样例：合同 Word（含 ${变量}）与扫描件 PNG。

用法（在 backend 目录）：
    uv run python scripts/make_samples.py
"""

from __future__ import annotations

import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image, ImageDraw, ImageFont
from docx import Document


def build_contract(path: Path) -> None:
    doc = Document()
    doc.add_heading("技术咨询服务合同", level=1)
    doc.add_paragraph("合同编号：HT-2026-0001")
    doc.add_paragraph("甲方：${company}")
    doc.add_paragraph("乙方：重庆某某科技有限公司")
    doc.add_paragraph("签署日期：${date}")
    doc.add_paragraph(
        "第一条 服务内容：乙方为甲方提供企业文档智能处理平台的部署、培训与运维支持，"
        "包含 OCR 识别、信息抽取、模板生成与工作流编排。"
    )
    doc.add_paragraph("第二条 合同金额：人民币 128,000.00 元（含税），分两期支付。")
    doc.add_paragraph("第三条 交付周期：合同生效后 30 个工作日内完成初验。")
    table = doc.add_table(rows=3, cols=3)
    table.style = "Table Grid"
    rows = [
        ["阶段", "交付物", "时间"],
        ["一期", "平台部署与账号开通", "2026-12-10"],
        ["二期", "验收报告与培训材料", "2026-12-28"],
    ]
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            table.cell(r, c).text = value

    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)


def build_scan(path: Path) -> None:
    image = Image.new("RGB", (900, 260), "white")
    draw = ImageDraw.Draw(image)
    font = None
    for candidate in (r"C:\Windows\Fonts\msyh.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"):
        try:
            font = ImageFont.truetype(candidate, 34)
            break
        except OSError:
            continue
    if font is None:
        font = ImageFont.load_default()
    draw.text((40, 40), "DocBrain 扫描件识别测试", fill="black", font=font)
    draw.text((40, 110), "发票号码：INV-2026-0007", fill="black", font=font)
    draw.text((40, 180), "金额：￥56,800.00  日期：2026-11-28", fill="black", font=font)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(buffer.getvalue())


def main() -> None:
    root = Path(__file__).resolve().parents[1] / "samples"
    build_contract(root / "contract_template.docx")
    build_scan(root / "scan_invoice.png")
    print("samples written to", root)


if __name__ == "__main__":
    main()
