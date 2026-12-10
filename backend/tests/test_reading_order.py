"""OCR 阅读顺序恢复测试：只修双栏正文，不误伤单栏/表格/无坐标。"""

from __future__ import annotations

from app.engines.ocr.base import OCRLine
from app.engines.ocr.reading_order import restore_reading_order


def _line(text: str, x: float, y: float, w: float = 400) -> OCRLine:
    return OCRLine(text=text, box=[[x, y], [x + w, y], [x + w, y + 20], [x, y + 20]])


def _two_column_lines() -> list[OCRLine]:
    """交替输出：左1 右1 左2 右2 ...（PaddleOCR 常见顺序）。"""
    lines = []
    for i in range(12):
        y = i * 30
        lines.append(_line(f"左栏第{i}行是一段完整的正文句子内容", 100, y))
        lines.append(_line(f"右栏第{i}行也是一段完整的正文句子内容", 700, y))
    return lines


def test_two_column_reordered_column_first():
    lines = _two_column_lines()
    out = restore_reading_order(lines)
    texts = [line.text for line in out]
    assert texts[:12] == [f"左栏第{i}行是一段完整的正文句子内容" for i in range(12)]
    assert texts[12:] == [f"右栏第{i}行也是一段完整的正文句子内容" for i in range(12)]


def test_two_column_all_lines_preserved():
    lines = _two_column_lines()
    out = restore_reading_order(lines)
    assert len(out) == len(lines)
    assert set(id(x) for x in out) == set(id(x) for x in lines)


def test_single_column_unchanged():
    lines = [_line(f"单栏正文第{i}行是一段完整的句子内容", 100, i * 30) for i in range(12)]
    out = restore_reading_order(lines)
    assert [line.text for line in out] == [line.text for line in lines]


def test_table_columns_not_reordered():
    """表格两列：短单元格文本，即使 x 有空隙也不应被当成双栏正文。"""
    lines = []
    for i in range(15):
        y = i * 30
        lines.append(_line(f"项目{i}", 100, y, 60))
        lines.append(_line(f"{i * 5}%", 700, y, 40))
    out = restore_reading_order(lines)
    assert [line.text for line in out] == [line.text for line in lines]


def test_no_box_unchanged():
    lines = [OCRLine(text=f"无坐标文本{i}") for i in range(12)]
    out = restore_reading_order(lines)
    assert out is lines


def test_few_lines_unchanged():
    lines = [_line("短文本", 100, i * 30) for i in range(5)]
    out = restore_reading_order(lines)
    assert out is lines


def test_dict_input_supported():
    """评测缓存里的 dict 结构也能处理。"""
    lines = []
    for i in range(12):
        y = i * 30
        for x, prefix in ((100, "左"), (700, "右")):
            lines.append(
                {
                    "text": f"{prefix}栏第{i}行是一段完整的正文句子内容",
                    "box": [[x, y], [x + 400, y], [x + 400, y + 20], [x, y + 20]],
                }
            )
    out = restore_reading_order(lines)
    assert out[0]["text"].startswith("左栏")
    assert out[12]["text"].startswith("右栏")
