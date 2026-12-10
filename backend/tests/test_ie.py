"""信息抽取与表格聚类单元测试。"""

from __future__ import annotations

from app.engines.ie import extract_all
from app.engines.ie.classifier import classify
from app.engines.ie.extractor import extract_entities, extract_fields
from app.engines.ie.layout_types import LayoutRegion
from app.engines.ie.tables import table_from_ocr_lines, tables_to_csv
from app.engines.ocr.base import OCRLine

CONTRACT_TEXT = """采购合同
合同编号：HT-2025-0001
甲方：重庆豆包科技有限公司
乙方：北京示例供应链有限公司
签订日期：2025-08-10
合同金额：128000.00元
第一条 乙方应于2025年09月30日前完成交付，逾期按日万分之五支付违约金。
联系人：张三  电话：13800001234  邮箱：zhangsan@example.com
统一社会信用代码：91500000MA5U123456
"""


def test_extract_entities():
    entities = extract_entities(CONTRACT_TEXT)
    kinds = {e["type"] for e in entities}
    assert {"金额", "日期", "公司", "电话", "邮箱", "人名"}.issubset(kinds)
    values = [e["value"] for e in entities]
    assert any("128000" in v for v in values)
    assert any("重庆豆包科技有限公司" in v for v in values)
    assert any(v == "张三" for v in values)


def test_extract_contract_fields():
    fields = extract_fields(CONTRACT_TEXT, "合同")
    assert fields["合同编号"] == "HT-2025-0001"
    assert "重庆豆包科技有限公司" in fields["甲方"]
    assert fields["签订日期"].startswith("2025")


def test_classify_contract():
    result = classify(CONTRACT_TEXT)
    assert result["label"] == "合同"
    assert result["confidence"] > 0.5


def test_extract_all_payload():
    result = extract_all(CONTRACT_TEXT)
    assert result["doc_class"] == "合同"
    assert result["summary"]
    assert result["keywords"]
    assert result["stats"]["char_count"] > 0


def test_ocr_table_clustering():
    lines = []
    rows = [["项目", "金额", "负责人"], ["云服务", "300000元", "王五"], ["运维", "120000元", "赵六"]]
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            x, y = 60 + c * 120, 100 + r * 30
            lines.append(
                OCRLine(text=text, confidence=0.95, box=[[x, y], [x + 100, y], [x + 100, y + 20], [x, y + 20]])
            )
    tables = table_from_ocr_lines(lines)
    assert tables and tables[0]["row_count"] == 3
    assert tables[0]["headers"][0] == "项目"
    assert tables[0]["source"] == "ocr"


def _table_lines(rows: list[list[str]], *, page: int = 1, y0: int = 100) -> list[OCRLine]:
    lines = []
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            x, y = 60 + c * 120, y0 + r * 30
            lines.append(
                OCRLine(
                    text=text,
                    confidence=0.95,
                    box=[[x, y], [x + 100, y], [x + 100, y + 20], [x, y + 20]],
                    page=page,
                )
            )
    return lines


def test_ocr_table_not_merged_across_pages():
    rows = [["项目", "金额"], ["云服务", "300000元"]]
    tables = table_from_ocr_lines(_table_lines(rows, page=1) + _table_lines(rows, page=2, y0=500))
    assert [table["page"] for table in tables] == [1, 2]
    assert all(table["row_count"] == 2 for table in tables)


def test_ocr_table_drops_caption():
    caption = OCRLine(text="表 1 报价明细", box=[[60, 60], [200, 60], [200, 80], [60, 80]])
    rows = [["项目", "金额"], ["云服务", "300000元"]]
    tables = table_from_ocr_lines([caption, *_table_lines(rows)])
    assert tables and tables[0]["rows"][0] == ["项目", "金额"]


def test_ocr_table_merges_split_singleton():
    """短碎片行（如被 OCR 拆开的分隔行）应并回上方多列行，避免整表被误判为伪表格。"""
    rows = [["序号", "货物品名", "品牌"], ["1", "冻波纹龙虾", "***"], ["2", "冻带鱼", "***"]]
    lines = _table_lines(rows)
    # 在每行下方插入一个被拆出来的短碎片（x 与第 2 列对齐）
    for r in range(1, 3):
        y = 100 + r * 30 + 12
        lines.append(
            OCRLine(
                text="（小青）", confidence=0.9,
                box=[[180, y], [260, y], [260, y + 18], [180, y + 18]],
            )
        )
    tables = table_from_ocr_lines(lines)
    assert tables and tables[0]["row_count"] >= 3
    joined = " ".join(c for row in tables[0]["rows"] for c in row)
    assert joined.count("（小青）") == 2


def test_ocr_table_keeps_long_singleton():
    """长文本独立行（如网址说明）不应被合并到上一行。"""
    rows = [["项目", "金额"], ["云服务", "300000元"]]
    lines = _table_lines(rows)
    lines.append(
        OCRLine(
            text="招生章程网址：https://zsb.example.edu.cn", confidence=0.9,
            box=[[60, 180], [420, 180], [420, 215], [60, 215]],
        )
    )
    tables = table_from_ocr_lines(lines)
    assert tables
    assert any("招生章程网址" in c for row in tables[0]["rows"] for c in row)


def test_ocr_table_drops_layout_noise_rows():
    """版面模型明确标成标题的行应从表格候选中剔除。"""
    rows = [["项目", "金额"], ["云服务", "300000元"]]
    lines = _table_lines(rows)
    lines.append(
        OCRLine(
            text="2025 年度报价明细表", confidence=0.9,
            box=[[60, 40], [260, 40], [260, 60], [60, 60]],
        )
    )
    regions = [LayoutRegion("title", 0.9, (50, 35, 270, 65))]
    tables = table_from_ocr_lines(lines, regions=regions)
    assert tables
    assert tables[0]["rows"][0] == ["项目", "金额"]
    assert tables[0]["source"] == "ocr+layout"
    assert all("报价明细表" not in cell for row in tables[0]["rows"] for cell in row)


def test_ocr_table_fallbacks_when_layout_overfilters():
    """模型误把整页标成标题时，必须回退原始 OCR 行，不能整表丢失。"""
    rows = [["项目", "金额"], ["云服务", "300000元"]]
    lines = _table_lines(rows)
    regions = [LayoutRegion("title", 0.99, (0, 0, 1000, 1000))]
    tables = table_from_ocr_lines(lines, regions=regions)
    assert tables
    assert tables[0]["source"] == "ocr"
    assert tables[0]["row_count"] == 2


def test_tables_to_csv():
    csv_text = tables_to_csv(
        [{"index": 1, "page": 1, "rows": [["a", "b"], ["1", "2"]]}]
    )
    assert "a,b" in csv_text
