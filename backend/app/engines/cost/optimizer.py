"""Cost Optimizer：单文档成本核算与优化建议（6.9 / PO-02 缓存命中估算）。"""

from __future__ import annotations

from typing import Any

from app.core.config import settings


class CostOptimizer:
    name = "cost_optimizer"

    def compute(
        self,
        *,
        pages: int,
        ocr_pages: int,
        duration_ms: int,
        cached: bool = False,
        engine: str = "",
    ) -> dict[str, Any]:
        pages = max(pages, 1)
        unit = settings.cost_per_page
        ocr_unit = unit * 0.6  # OCR 推理成本系数
        base_cost = pages * unit
        ocr_cost = ocr_pages * ocr_unit

        if cached:
            total = 0.0
            saved = base_cost + ocr_cost
            suggestion = "命中处理缓存，本次几乎零成本（PO-02）"
        else:
            total = round(base_cost + ocr_cost, 4)
            saved = 0.0
            suggestion = ""
            if ocr_pages > 0 and ocr_pages == pages:
                suggestion = "全页 OCR，建议先做文本层探测以跳过矢量 PDF 的 OCR（可省约 60% 成本）"
            elif ocr_pages == 0:
                suggestion = "纯文本解析，成本已处于最低档"

        return {
            "pages": pages,
            "ocr_pages": ocr_pages,
            "duration_ms": duration_ms,
            "unit_price": unit,
            "text_cost": round(base_cost, 4),
            "ocr_cost": round(ocr_cost, 4),
            "total_cost": total,
            "saved_cost": round(saved, 4),
            "cached": cached,
            "engine": engine,
            "suggestion": suggestion,
            "throughput_pages_per_min": round(pages / max(duration_ms / 60000, 1 / 60000), 2),
        }
