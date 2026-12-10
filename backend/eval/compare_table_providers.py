"""对比手写表格算法与 PP-StructureV3 的单元格 F1（同一批样本、同一套口径）。

在主环境运行：
    .venv/Scripts/python -m eval.compare_table_providers

依赖：eval_data/reports/ppv3_tables.json（由 ppv3_table_batch.py 生成）
"""

from __future__ import annotations

import json
import statistics
from pathlib import Path

from app.engines.ie.tables import table_from_ocr_lines
from app.engines.ocr.base import OCRLine
from eval.metrics import table_scores
from eval.textnorm import html_grid

ROOT = Path(__file__).resolve().parents[2] / "eval_data"
MANIFEST = ROOT / "corpus" / "manifest.jsonl"
PPV3 = ROOT / "reports" / "ppv3_tables.json"
PPV3_SINGLE = ROOT / "reports" / "ppv3_single"
OUT = ROOT / "reports" / "table_provider_compare.json"


def main() -> None:
    records = [json.loads(line) for line in MANIFEST.read_text(encoding="utf-8").splitlines() if line.strip()]
    targets = [r for r in records if "table" in r["tasks"]]
    ppv3 = json.loads(PPV3.read_text(encoding="utf-8")) if PPV3.exists() else {}
    if PPV3_SINGLE.exists():
        for path in PPV3_SINGLE.glob("*.json"):
            ppv3[path.stem] = json.loads(path.read_text(encoding="utf-8"))

    rows: list[dict] = []
    for rec in targets:
        doc_id = rec["doc_id"]
        gt = html_grid(rec["tasks"]["table"]["html"])

        # 手写算法：从 PaddleOCR 2.x 缓存行重建
        cache = ROOT / "cache" / "ocr" / f"{doc_id}.json"
        pred_local: list[list[str]] = []
        if cache.exists():
            payload = json.loads(cache.read_text(encoding="utf-8"))
            lines = [
                OCRLine(
                    text=ln.get("text", ""),
                    box=ln.get("box") or [],
                    confidence=ln.get("confidence", 0.0),
                    page=ln.get("page", 1),
                )
                for ln in payload.get("lines", [])
            ]
            tables = table_from_ocr_lines(lines)
            if tables:
                pred_local = tables[0].get("rows") or []

        # PP-StructureV3：合并所有检出表格的 HTML 网格
        pred_ppv3: list[list[str]] = []
        info = ppv3.get(doc_id, {})
        for html in info.get("htmls") or []:
            grid = html_grid(html)
            if grid:
                # 多个表格时纵向拼接（评测口径是内容多重集，拼接不影响 cell_f1）
                if pred_ppv3:
                    width = max(len(pred_ppv3[0]), len(grid))
                    pred_ppv3 = [r + [""] * (width - len(r)) for r in pred_ppv3]
                    grid = [r + [""] * (width - len(r)) for r in grid]
                pred_ppv3.extend(grid)

        s_local = table_scores(gt, pred_local)
        s_ppv3 = table_scores(gt, pred_ppv3)
        rows.append(
            {
                "doc_id": doc_id,
                "gt_rows": s_local["gt_rows"],
                "gt_cells": s_local["gt_cells"],
                "local": s_local,
                "ppv3": s_ppv3,
                "ppv3_tables": len(info.get("htmls") or []),
                "error": info.get("error"),
            }
        )

    def agg(key: str, metric: str) -> float:
        vals = [r[key][metric] for r in rows]
        return round(statistics.mean(vals), 4) if vals else 0.0

    summary = {
        "samples": len(rows),
        "local": {m: agg("local", m) for m in ("cell_precision", "cell_recall", "cell_f1", "grid_cell_accuracy")},
        "ppv3": {m: agg("ppv3", m) for m in ("cell_precision", "cell_recall", "cell_f1", "grid_cell_accuracy")},
        "ppv3_detected": sum(1 for r in rows if r["ppv3_tables"] > 0),
        "ppv3_errors": sum(1 for r in rows if r["error"]),
    }
    report = {"summary": summary, "rows": rows}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"样本 {len(rows)}，PP-StructureV3 检出表格 {summary['ppv3_detected']}，错误 {summary['ppv3_errors']}")
    print(f"{'doc_id':<24} {'GT cells':>8} {'手写F1':>8} {'PPv3F1':>8} {'PPv3网格':>8} {'PP表数':>6}")
    for r in rows:
        print(f"{r['doc_id']:<24} {r['gt_cells']:8d} {r['local']['cell_f1']:8.4f} "
              f"{r['ppv3']['cell_f1']:8.4f} {r['ppv3']['grid_cell_accuracy']:8.4f} {r['ppv3_tables']:6d}")
    print("\n=== 汇总 ===")
    print("手写算法:", summary["local"])
    print("PP-StructureV3:", summary["ppv3"])
    print(f"saved -> {OUT}")


if __name__ == "__main__":
    main()
