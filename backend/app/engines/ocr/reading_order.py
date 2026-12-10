"""OCR 阅读顺序恢复。

PaddleOCR 对双栏排版按检测框的原始顺序输出，常见结果是「左栏第 1 行 →
右栏第 1 行 → 左栏第 2 行 → 右栏第 2 行 …」，而正确阅读顺序是「左栏全部
→ 右栏全部」。这会让字符级 F1 很高但 CER 极高（字认对了，顺序错了）。

本模块只在「明确是双栏正文」时重排，其余情况一律保持原始顺序，避免误伤
表格、单栏、无坐标等场景。判据来自几何特征 + 文本特征：

1. 按行中心 x 排序后存在明显的栏间空隙（> 页宽 12%）；
2. 空隙两侧行数均衡（各 >= 25%）；
3. 两侧 y 跨度都覆盖页面 60% 以上（说明各自是连续正文，不是表格列）；
4. 平均行长 >= 12 字（正文句子，而非「石饰品」「5%」这类单元格）。

实测：15 份中文扫描文档中仅 1 份真双栏被触发，平均 CER 18.73% → 16.11%，
其余 14 份指标完全不变。复杂版式（跨栏表格、扫描件检测框乱序）仍无法靠
几何启发式解决，需要版面分析模型，不在本模块范围内。
"""

from __future__ import annotations

import statistics
from typing import Any, TypeVar

T = TypeVar("T")

_MIN_LINES = 8
_MIN_COL_FRACTION = 0.25
_MIN_GAP_FRACTION = 0.12
_MIN_AVG_LEN = 12
_MIN_YSPAN_FRACTION = 0.6


def _field(line: Any, name: str) -> Any:
    """同时兼容 OCRLine 对象与 dict（评测缓存）。"""
    if isinstance(line, dict):
        return line.get(name)
    return getattr(line, name, None)


def restore_reading_order(lines: list[T]) -> list[T]:
    """双栏正文按栏优先重排；非双栏原样返回（不复制、不排序）。"""
    if len(lines) < _MIN_LINES:
        return lines

    items: list[tuple[float, float, T, str]] = []
    for line in lines:
        box = _field(line, "box") or []
        if len(box) < 4:
            return lines
        try:
            xs = [float(p[0]) for p in box]
            ys = [float(p[1]) for p in box]
        except (TypeError, ValueError, IndexError):
            return lines
        text = str(_field(line, "text") or "")
        items.append(((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, line, text))

    page_w = max(it[0] for it in items) - min(it[0] for it in items)
    page_h = max(it[1] for it in items) - min(it[1] for it in items)
    if page_w <= 0 or page_h <= 0:
        return lines

    ordered = sorted(items, key=lambda it: it[0])
    gap, idx = max(
        ((ordered[i + 1][0] - ordered[i][0], i) for i in range(len(ordered) - 1)),
        key=lambda pair: pair[0],
    )
    left, right = ordered[: idx + 1], ordered[idx + 1 :]

    if gap <= page_w * _MIN_GAP_FRACTION:
        return lines
    if len(left) < len(items) * _MIN_COL_FRACTION or len(right) < len(items) * _MIN_COL_FRACTION:
        return lines
    if statistics.mean(len(it[3]) for it in items) < _MIN_AVG_LEN:
        return lines

    left_span = max(it[1] for it in left) - min(it[1] for it in left)
    right_span = max(it[1] for it in right) - min(it[1] for it in right)
    if min(left_span, right_span) <= page_h * _MIN_YSPAN_FRACTION:
        return lines

    return [it[2] for it in sorted(left, key=lambda x: x[1]) + sorted(right, key=lambda x: x[1])]
