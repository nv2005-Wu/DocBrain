"""基于公开语料的中文业务文档类型标注（仅用于评测）。

按标题/首屏关键词标注 DocBrain 的五类，规则独立于分类器正文关键词；
标注结果人工抽查过，可通过 eval_data/corpus/class_overrides.json 覆盖。
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter

from eval.paths import CORPUS_DIR, LABELS, MANIFEST
from eval.textnorm import cjk_ratio, plain_text

_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("发票", re.compile(r"(发票).{0,80}(价税合计|发票代码|发票号码|增值税|税率)")),
    ("合同", re.compile(r"(协议|合同|合伙协议|抵押合同|采购合同)")),
    ("报告", re.compile(r"(年度报告|年报|可行性报告|测试报告|研究报告|调查报告|工作报告|分析报告|审计报告)")),
    ("报表", re.compile(r"(资产负债表|利润表|现金流量表|财务报表|销售报表|明细表|汇总表|入库单|出库单|公开表|决算表)")),
]


def load_manifest() -> list[dict]:
    with MANIFEST.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def _doc_text(rec: dict) -> str:
    task = rec["tasks"].get("ocr_text")
    if task:
        return plain_text(task["text"], task.get("format", "plain"))
    table = rec["tasks"].get("table")
    if table:
        return re.sub(r"<[^>]+>", " ", table.get("html", ""))
    return ""


def label_doc(rec: dict) -> tuple[str, str] | None:
    if rec.get("lang") != "zh" or any(s.startswith("xfund") for s in rec["subsets"]):
        return None
    text = _doc_text(rec)
    if len(text.strip()) < 30:
        return None
    head = re.sub(r"\s+", " ", text)[:400]
    for label, pattern in _RULES:
        if pattern.search(head[:160]):
            return label, f"title:{pattern.pattern}"
    if "甲方" in head and "乙方" in head:
        return "合同", "head:甲方+乙方"
    for label, pattern in _RULES[2:]:
        if pattern.search(head):
            return label, f"head:{pattern.pattern}"
    if "table" in rec["tasks"]:
        return "报表", "subset:table"
    return "其他", "no-title-keyword"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--min-cjk", type=float, default=0.05)
    args = parser.parse_args()

    overrides_path = CORPUS_DIR / "class_overrides.json"
    overrides: dict[str, str] = {}
    if overrides_path.exists():
        overrides = json.loads(overrides_path.read_text(encoding="utf-8"))

    records = load_manifest()
    rows = []
    for rec in records:
        text = _doc_text(rec)
        if not text or cjk_ratio(text) < args.min_cjk:
            continue
        result = label_doc(rec)
        if not result:
            continue
        label, evidence = result
        if rec["doc_id"] in overrides:
            label, evidence = overrides[rec["doc_id"]], "manual"
        rows.append({"doc_id": rec["doc_id"], "label": label, "evidence": evidence,
                     "subsets": rec["subsets"], "image": rec["image"]})

    LABELS.parent.mkdir(parents=True, exist_ok=True)
    with LABELS.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    counts = Counter(r["label"] for r in rows)
    print("labeled", len(rows), dict(counts))
    for label in counts:
        samples = [r for r in rows if r["label"] == label][:3]
        print(label, [(s["subsets"][0], s["evidence"]) for s in samples])


if __name__ == "__main__":
    main()