"""生成合成样例样本（agent_cases.jsonl + 对应 docx），用于验证 A/B 评测链路能跑通。

注意：这些是程序化造的假文档，只验证脚本正确性，不能作为简历里的效果数据。
真实评测请替换成 20-40 份领域文档并重新标注。

用法（backend 目录）：.venv/Scripts/python -m eval.make_sample_cases
"""

from __future__ import annotations

import io
import json
from pathlib import Path

from docx import Document
from PIL import Image, ImageDraw

from eval.paths import CORPUS_DIR, RAW_DIR

SAMPLE_DIR = RAW_DIR / "_sample"


def _docx(name: str, lines: list[str]) -> str:
    SAMPLE_DIR.mkdir(parents=True, exist_ok=True)
    doc = Document()
    for line in lines:
        doc.add_paragraph(line)
    rel = f"_sample/{name}.docx"
    doc.save(RAW_DIR / rel)
    return rel


def main() -> None:
    cases: list[dict[str, object]] = []

    # 1) 标准合同
    rel = _docx(
        "contract_001_standard",
        [
            "技术服务合同",
            "合同编号：HT-2026-0012",
            "甲方：北京示例科技有限公司",
            "乙方：上海测试信息技术有限公司",
            "合同金额：人民币 120000.00 元",
            "签订日期：2026-03-05",
            "第一条 甲方委托乙方提供文档智能化处理服务。",
            "第二条 乙方应按期交付并承担违约责任。",
        ],
    )
    cases.append(
        {
            "case_id": "contract_001_standard",
            "file": rel,
            "expect": {
                "doc_class": "合同",
                "fields": {"甲方": "北京示例科技有限公司", "签订日期": "2026-03-05"},
                "absent_fields": [],
                "review_should_pass": True,
                "rollback_expected": None,
                "needs_human": False,
            },
            "notes": "标准合同，字段齐全",
        }
    )

    # 2) 简版发票：本身无校验码，验证"缺字段不误回退"
    rel = _docx(
        "invoice_002_no_code",
        [
            "增值税电子普通发票",
            "发票代码：011001900111",
            "发票号码：12345678",
            "开票日期：2026-03-05",
            "购买方：北京示例科技有限公司",
            "价税合计：1130.00 元",
        ],
    )
    cases.append(
        {
            "case_id": "invoice_002_no_code",
            "file": rel,
            "expect": {
                "doc_class": "发票",
                "fields": {"发票号码": "12345678", "价税合计": "1130.00 元"},
                "absent_fields": ["校验码"],
                "review_should_pass": True,
                "rollback_expected": None,
                "needs_human": False,
            },
            "notes": "简版发票，本身无校验码；不应因缺字段回退",
        }
    )

    # 3) 抽取易错：中文大写金额
    rel = _docx(
        "contract_003_amount_cn",
        [
            "采购合同",
            "合同编号：CG-2026-0088",
            "甲方：广州示例贸易有限公司",
            "乙方：深圳示例制造有限公司",
            "合同金额：人民币壹拾伍万元整（150000.00 元）",
            "签订日期：2026 年 4 月 1 日",
        ],
    )
    cases.append(
        {
            "case_id": "contract_003_amount_cn",
            "file": rel,
            "expect": {
                "doc_class": "合同",
                "fields": {"甲方": "广州示例贸易有限公司", "签订日期": "2026-04-01"},
                "absent_fields": [],
                "review_should_pass": True,
                "rollback_expected": None,
                "needs_human": False,
            },
            "notes": "金额中文大写、日期中文格式",
        }
    )

    # 4) 需人工：图片型 PDF（有真实图像页），配合 stub 模拟低置信度 OCR
    SAMPLE_DIR.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (1000, 1400), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle((60, 60, 940, 1340), outline=(200, 200, 200), width=4)
    for i in range(12):
        draw.line((80, 160 + i * 90, 920, 160 + i * 90), fill=(210, 210, 210), width=2)
    buf = io.BytesIO()
    img.save(buf, format="PDF")
    rel = "_sample/invoice_004_blurry.pdf"
    (RAW_DIR / rel).write_bytes(buf.getvalue())
    cases.append(
        {
            "case_id": "invoice_004_blurry",
            "file": rel,
            "force_ocr": True,
            "stub_lines": [("发票号码：87654321", (400, 160)), ("价税合计：99.00 元", (400, 400))],
            "stub_confidence": 0.62,
            "expect": {
                "doc_class": "发票",
                "fields": {"发票号码": "87654321"},
                "absent_fields": [],
                "review_should_pass": True,
                "rollback_expected": None,
                "needs_human": True,
            },
            "notes": "模拟低置信度扫描件，预期触发人工复核告警",
        }
    )

    CORPUS_DIR.mkdir(parents=True, exist_ok=True)
    out = CORPUS_DIR / "agent_cases.jsonl"
    out.write_text("\n".join(json.dumps(c, ensure_ascii=False) for c in cases) + "\n", encoding="utf-8")
    print(f"生成 {len(cases)} 份样例：{out}")
    print(f"文档目录：{SAMPLE_DIR}")


if __name__ == "__main__":
    main()
