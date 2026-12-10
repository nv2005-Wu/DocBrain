"""从 v2 评测语料自动生成 Agent 编排评测样本 agent_cases.jsonl。

设计原则（v2，2026-12-04）：
- doc_class / fields 来自新 manifest 的人工标注真值（UniKIE / CC-OCR）；
- absent_fields = schema 字段集 - 真值字段集，用于验证"文档缺字段不误回退"；
- 已移除 needs_human 与图像质量标注：公开语料多为干净扫描件，不做人在回路指标；
- 图片用相对 CORPUS_DIR 的路径引用（manifest 里的 ../raw/...）。

用法（backend 目录）：
    uv run python -m eval.make_cases_from_corpus --tag v2
    # 生成 eval_data/corpus/agent_cases_v2.jsonl
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from eval.ie_gt import FIELD_SCHEMAS
from eval.paths import CORPUS_DIR, MANIFEST, REPORT_DIR


def load_manifest() -> list[dict[str, Any]]:
    return [json.loads(line) for line in MANIFEST.read_text(encoding="utf-8").splitlines() if line.strip()]


def build_cases(records: list[dict[str, Any]], per_class: int) -> list[dict[str, Any]]:
    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rec in records:
        kie = rec.get("tasks", {}).get("kie")
        label = rec.get("tasks", {}).get("class_label", {}).get("label")
        if not kie or not label:
            continue
        buckets[label].append(rec)

    cases: list[dict[str, Any]] = []
    for doc_class, items in sorted(buckets.items()):
        picked = sorted(items, key=lambda r: r["doc_id"])[:per_class] if per_class else items
        schema = FIELD_SCHEMAS.get(doc_class, set())
        for rec in picked:
            fields = {k: str(v) for k, v in (rec["tasks"]["kie"].get("json") or {}).items() if str(v).strip()}
            if not fields:
                continue
            cases.append({
                "case_id": rec["doc_id"],
                "file": rec["image"],
                "expect": {
                    "doc_class": doc_class,
                    "fields": fields,
                    "absent_fields": sorted(schema - set(fields)),
                    "review_should_pass": True,
                    "rollback_expected": None,
                    "max_rounds": 2,
                },
                "notes": f"来自 {rec['source']} 人工标注真值",
            })
    return cases


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--per-class", type=int, default=30)
    parser.add_argument("--tag", default="v2")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    cases = build_cases(load_manifest(), args.per_class)
    if args.dry_run:
        for c in cases[:3]:
            print(json.dumps(c, ensure_ascii=False))
        print(f"[dry-run] {len(cases)} 条")
        return

    out = CORPUS_DIR / f"agent_cases_{args.tag}.jsonl"
    out.write_text("\n".join(json.dumps(c, ensure_ascii=False) for c in cases), encoding="utf-8")
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    (REPORT_DIR / f"case_annotation_{args.tag}.json").write_text(
        json.dumps({
            "cases": len(cases),
            "by_class": {c: sum(1 for x in cases if x["expect"]["doc_class"] == c)
                         for c in sorted({x["expect"]["doc_class"] for x in cases})},
            "source": "v2 高可信公开语料人工真值（UniKIE / CC-OCR）",
            "caveat": "字段真值来自公开数据集人工标注；字段按 ie_gt.FIELD_SCHEMAS 映射，仅覆盖可映射样本。",
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"{len(cases)} 条 -> {out}")


if __name__ == "__main__":
    main()
