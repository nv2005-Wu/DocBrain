"""表格结构化提取（IE-02 / OC-02）：原生表格归一化 + OCR 坐标聚类重建。"""

from __future__ import annotations

import csv
import io
import re
from collections import defaultdict
from statistics import median
from typing import Any

from app.engines.ie.layout_types import LayoutRegion
from app.engines.ocr.base import OCRLine


def normalize_tables(raw_tables: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for index, table in enumerate(raw_tables, start=1):
        rows = [[str(cell).strip() for cell in row] for row in table.get("rows", [])]
        rows = [r for r in rows if any(c for c in r)]
        if not rows:
            continue
        headers = table.get("headers") or rows[0]
        normalized.append(
            {
                "index": index,
                "page": table.get("page", 1),
                "headers": headers,
                "rows": rows,
                "row_count": len(rows),
                "col_count": max(len(r) for r in rows),
                "source": table.get("source", "native"),
            }
        )
    return normalized


_CAPTION_RE = re.compile(r"^\s*(表|图|table|figure|fig\.)\s*[0-9一二三四五六七八九十]", re.IGNORECASE)
_RUNNING_HEADER_RE = re.compile(r"(accepted\s*manuscript|preprint|doi\s*:)", re.IGNORECASE)

# 版面模型明确判定为「非表格正文」的标签。只剔除这些行，不做硬表格区域裁剪：
# 实测硬裁剪会漏掉 GT 中边缘单元格，cell F1 反降；只剔噪声能同时提升 F1 与网格全中率。
LAYOUT_NOISE_LABELS = frozenset(
    {
        "abandon",
        "table_caption",
        "table_footnote",
        "title",
        "figure_caption",
        "formula_caption",
        "page-header",
        "page-footer",
    }
)


def _drop_page_noise(rows: list[list[str]]) -> list[list[str]]:
    """只清理表格上下方明显不属于表格的标题/页眉，保留表内稀疏行。"""
    dense = [index for index, row in enumerate(rows) if len(row) >= 2]
    if not dense:
        return rows
    first, last = dense[0], dense[-1]
    kept: list[list[str]] = []
    for index, row in enumerate(rows):
        if len(row) == 1 and (index < first or index > last):
            text = row[0]
            if _CAPTION_RE.match(text) or _RUNNING_HEADER_RE.search(text):
                continue
        kept.append(row)
    return kept


def _merge_split_singletons(
    bands: list[list[dict[str, Any]]], body_h: float
) -> list[list[dict[str, Any]]]:
    """把被 OCR 拆成独立行的短碎片并回上方多列行。

    典型场景：报关单「冻波纹龙虾（小青」与「龙）50-100」被拆成两行，
    单行占比过高会让整个表格被 0.5 阈值误判为伪表格而漏检。
    判据（避免误伤有效独立行）：
      - 仅短文本（<=24 字）且行高接近正文行高（<=1.5x）才候选合并；
      - 单行 x 必须落在上方最近多列行某一列的近邻（<=0.6 列距）内。
    """
    merged: list[list[dict[str, Any]]] = []
    for row in bands:
        if len(row) == 1:
            item = row[0]
            text = item["text"]
            if len(text) > 24 or item["h"] > body_h * 1.5:
                merged.append(row)
                continue
            target = next((cand for cand in reversed(merged) if len(cand) >= 2), None)
            did_merge = False
            if target is not None:
                nearest = min(target, key=lambda c: abs(c["cx"] - item["cx"]))
                col_span = max(c["cx"] for c in target) - min(c["cx"] for c in target)
                col_gap = col_span / max(1, len(target) - 1)
                if abs(nearest["cx"] - item["cx"]) <= col_gap * 0.6:
                    nearest["text"] = f"{nearest['text']} {text}".strip()
                    did_merge = True
            if did_merge:
                continue
            if text.isdigit() or _CAPTION_RE.match(text):
                continue
        merged.append(row)
    return merged


def _page_items(lines: list[OCRLine]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for line in lines:
        if not line.box or len(line.box) < 2 or not line.text.strip():
            continue
        items.append(
            {
                "text": line.text.strip(),
                "cx": sum(p[0] for p in line.box) / len(line.box),
                "cy": sum(p[1] for p in line.box) / len(line.box),
                "h": max(p[1] for p in line.box) - min(p[1] for p in line.box),
            }
        )
    return items


def _table_from_items(
    items: list[dict[str, Any]], page: int, min_cols: int, source: str = "ocr"
) -> dict[str, Any] | None:
    if len(items) < 4:
        return None

    tolerance = max(median([it["h"] for it in items]) * 0.65, 6.0)
    bands: list[list[dict[str, Any]]] = []
    for it in sorted(items, key=lambda x: x["cy"]):
        if bands and abs(it["cy"] - bands[-1][0]["cy"]) <= tolerance:
            bands[-1].append(it)
        else:
            bands.append([it])

    raw_bands = [sorted(b, key=lambda x: x["cx"]) for b in bands]
    body_h = median([it["h"] for row in raw_bands for it in row])
    merged_bands = _merge_split_singletons(raw_bands, body_h)

    rows = [[it["text"] for it in band] for band in merged_bands if band]
    rows = _drop_page_noise(rows)

    if len(rows) < 2:
        return None
    width = max(len(r) for r in rows)
    if width < min_cols:
        return None
    # 过滤掉"每行只有一个长文本"的伪表格（正常段落）
    if sum(1 for r in rows if len(r) >= 2) / len(rows) < 0.5:
        return None

    padded = [r + [""] * (width - len(r)) for r in rows]
    return {
        "index": 1,
        "page": page,
        "headers": padded[0],
        "rows": padded,
        "row_count": len(padded),
        "col_count": width,
        "source": source,
    }


def _line_in_noise(line: OCRLine, regions: list[LayoutRegion], exclude_labels: frozenset[str]) -> bool:
    cx = sum(p[0] for p in line.box) / len(line.box)
    cy = sum(p[1] for p in line.box) / len(line.box)
    for region in regions:
        if region.label not in exclude_labels:
            continue
        x1, y1, x2, y2 = region.box
        margin = max(2.0, min(x2 - x1, y2 - y1) * 0.02)
        if region.contains(cx, cy, margin):
            return True
    return False


def table_from_ocr_lines(
    lines: list[OCRLine],
    min_cols: int = 2,
    regions: list[LayoutRegion] | None = None,
    exclude_labels: frozenset[str] = LAYOUT_NOISE_LABELS,
) -> list[dict[str, Any]]:
    """把 OCR 文本行按页、按 bbox 聚类成表格。

    版面模型只用于剔除明确非表格区域（标题/表题/页眉页脚/废弃区）的行，不做硬区域裁剪。
    这样既去掉卷入表格的噪声，又不会漏掉模型 bbox 边缘的 GT 单元格；
    模型缺失、区域为空或过滤后行数不足时自动回退整页。
    """
    pages: dict[int, list[OCRLine]] = defaultdict(list)
    for line in lines:
        if line.box and len(line.box) >= 2 and line.text.strip():
            pages[int(line.page or 1)].append(line)

    tables: list[dict[str, Any]] = []
    for page in sorted(pages):
        page_lines = pages[page]
        page_regions = [r for r in (regions or []) if int(r.page) == page]
        filtered = [line for line in page_lines if not _line_in_noise(line, page_regions, exclude_labels)]
        source = "ocr+layout" if len(filtered) < len(page_lines) else "ocr"
        # 过滤过度（例如模型把正文误判为标题）时回退原始行，保证不因模型误检丢表。
        if len(filtered) < 4:
            filtered = page_lines
            source = "ocr"
        if len(filtered) < 4:
            continue
        table = _table_from_items(_page_items(filtered), page, min_cols, source=source)
        if table:
            table["index"] = len(tables) + 1
            tables.append(table)
    return tables


def tables_to_csv(tables: list[dict[str, Any]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    for table in tables:
        writer.writerow([f"# 表格 {table['index']} (第 {table.get('page', 1)} 页)"])
        for row in table["rows"]:
            writer.writerow(row)
        writer.writerow([])
    return buffer.getvalue()
