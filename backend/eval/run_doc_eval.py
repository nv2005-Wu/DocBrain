"""解析 / OCR / 信息抽取评测：直接调用 DocBrain 引擎纯函数，结果落盘可复算。

用法（backend 目录）：
    .venv/Scripts/python -m eval.run_doc_eval --tasks ocr,table,kie,classify --workers 6 --tag full
    .venv/Scripts/python -m eval.run_doc_eval --tasks ocr --limit 300 --enhance --tag enh
"""

from __future__ import annotations

import argparse
import json
import re
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from statistics import mean

from app.engines.ie.classifier import classify
from app.engines.ie.extractor import extract_entities, extract_fields
from app.engines.ie.layout import LayoutAnalyzer
from app.engines.ie.layout_types import LayoutRegion
from app.engines.ie.tables import table_from_ocr_lines
from app.engines.ocr import get_ocr_provider
from app.engines.ocr.enhance import enhance_image
from eval.ie_gt import field_gold, field_scores, gold_entities, pred_entities
from eval.metrics import (
    classification_scores,
    micro_prf,
    summarize_cer,
    table_scores,
    value_recall,
)
from app.engines.ocr.reading_order import restore_reading_order
from eval.paths import CACHE_DIR, CORPUS_DIR, LABELS, MANIFEST, REPORT_DIR
from eval.textnorm import compact, html_grid, plain_text


def load_manifest() -> list[dict]:
    with MANIFEST.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def load_labels() -> dict[str, str]:
    if not LABELS.exists():
        return {}
    with LABELS.open(encoding="utf-8") as fh:
        return {row["doc_id"]: row["label"] for row in map(json.loads, fh) if row}


def gt_text(rec: dict) -> str:
    task = rec["tasks"].get("ocr_text")
    if task:
        return plain_text(task["text"], task.get("format", "plain"))
    table = rec["tasks"].get("table")
    if table:
        return re.sub(r"<[^>]+>", " ", table.get("html", ""))
    return ""


def ocr_text_of(payload: dict) -> str:
    # 与生产 provider 保持一致：双栏正文按栏优先重排。函数幂等，旧缓存也适用。
    lines = restore_reading_order(payload.get("lines", []))
    return "\n".join(line["text"] for line in lines if line["text"].strip())


def _cache_path(doc_id: str, enhance: bool):
    return CACHE_DIR / "ocr" / f"{doc_id}{'_enh' if enhance else ''}.json"


# ---------------------------------------------------------------- OCR 执行
_WORKER_PROVIDER = None


def _init_worker() -> None:
    global _WORKER_PROVIDER
    _WORKER_PROVIDER = get_ocr_provider()


def _run_single(rec: dict, provider, enhance: bool) -> dict:
    data = (CORPUS_DIR / rec["image"]).read_bytes()
    started = time.perf_counter()
    if enhance:
        data = enhance_image(data)
    result = provider.recognize(data)
    return {
        "engine": result.engine,
        "avg_conf": round(result.avg_confidence, 4),
        "ms": round((time.perf_counter() - started) * 1000, 1),
        "warnings": result.warnings,
        "lines": [line.to_dict() for line in result.lines],
    }


def _ocr_job(job: tuple[dict, bool]) -> dict:
    rec, enhance = job
    return {"doc_id": rec["doc_id"], "payload": _run_single(rec, _WORKER_PROVIDER, enhance)}


def ensure_payloads(records: list[dict], provider, enhance: bool, workers: int) -> dict[str, dict]:
    cache_dir = CACHE_DIR / "ocr"
    cache_dir.mkdir(parents=True, exist_ok=True)
    payloads: dict[str, dict] = {}
    todo: list[dict] = []
    for rec in records:
        path = _cache_path(rec["doc_id"], enhance)
        if path.exists():
            payloads[rec["doc_id"]] = json.loads(path.read_text(encoding="utf-8"))
        else:
            todo.append(rec)
    print(f"ocr: 缓存命中 {len(payloads)}，待识别 {len(todo)}，workers={workers}", flush=True)

    started = time.perf_counter()

    def store(doc_id: str, payload: dict, done: int) -> None:
        _cache_path(doc_id, enhance).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        payloads[doc_id] = payload
        if done % 20 == 0 or done == len(todo):
            elapsed = time.perf_counter() - started
            eta = elapsed / done * (len(todo) - done) if done else 0
            print(f"[ocr] {done}/{len(todo)} {elapsed/60:.1f}min 剩余约 {eta/60:.1f}min", flush=True)

    if workers <= 1:
        for index, rec in enumerate(todo, start=1):
            store(rec["doc_id"], _run_single(rec, provider, enhance), index)
    else:
        with ProcessPoolExecutor(max_workers=workers, initializer=_init_worker) as pool:
            jobs = ((rec, enhance) for rec in todo)
            for index, result in enumerate(pool.map(_ocr_job, jobs, chunksize=2), start=1):
                store(result["doc_id"], result["payload"], index)
    return payloads


# ---------------------------------------------------------------- 版面分析执行
def _layout_cache_path(doc_id: str):
    return CACHE_DIR / "layout" / f"{doc_id}.json"


def ensure_layout_regions(records: list[dict], analyzer: LayoutAnalyzer) -> dict[str, list[dict]]:
    if not analyzer.available():
        print(f"layout: 不可用，回退纯几何算法（{analyzer.error}）", flush=True)
        return {}
    cache_dir = CACHE_DIR / "layout"
    cache_dir.mkdir(parents=True, exist_ok=True)
    regions_by_doc: dict[str, list[dict]] = {}
    todo: list[dict] = []
    for rec in records:
        path = _layout_cache_path(rec["doc_id"])
        if path.exists():
            payload = json.loads(path.read_text(encoding="utf-8"))
            regions_by_doc[rec["doc_id"]] = payload.get("regions", [])
        else:
            todo.append(rec)
    print(f"layout: 缓存命中 {len(regions_by_doc)}，待检测 {len(todo)}", flush=True)
    for index, rec in enumerate(todo, start=1):
        data = (CORPUS_DIR / rec["image"]).read_bytes()
        started = time.perf_counter()
        regions = analyzer.detect(data)
        payload = {
            "regions": [r.to_dict() for r in regions],
            "ms": round((time.perf_counter() - started) * 1000, 1),
        }
        _layout_cache_path(rec["doc_id"]).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        regions_by_doc[rec["doc_id"]] = payload["regions"]
        if index % 10 == 0 or index == len(todo):
            print(f"[layout] {index}/{len(todo)}", flush=True)
    return regions_by_doc


# ---------------------------------------------------------------- 指标
def run_ocr(records: list[dict], payloads: dict[str, dict]) -> dict:
    pairs, by_subset, by_lang = [], defaultdict(list), defaultdict(list)
    confidences, timings = [], []
    for rec in records:
        payload = payloads.get(rec["doc_id"])
        if payload is None:
            continue
        if payload.get("ms"):
            timings.append(payload["ms"])
        if payload.get("avg_conf"):
            confidences.append(payload["avg_conf"])
        reference = gt_text(rec)
        if len(compact(reference)) < 30:
            continue
        text = ocr_text_of(payload)
        subset = rec["tasks"]["ocr_text"].get("subset", rec["subsets"][0])
        pairs.append((reference, text))
        by_subset[subset].append((reference, text))
        by_lang[rec["lang"]].append((reference, text))
    timings.sort()
    return {
        "overall": summarize_cer(pairs),
        "by_lang": {lang: summarize_cer(items) for lang, items in sorted(by_lang.items())},
        "by_subset": {name: summarize_cer(items) for name, items in sorted(by_subset.items())},
        "avg_confidence": round(mean(confidences), 4) if confidences else None,
        "low_conf_rate": round(sum(1 for c in confidences if c < 0.85) / len(confidences), 4)
        if confidences else None,
        "avg_ms": round(mean(timings), 1) if timings else None,
        "p95_ms": round(timings[int(len(timings) * 0.95) - 1], 1) if timings else None,
    }


class _Line:
    __slots__ = ("text", "box", "page", "confidence")

    def __init__(self, text: str, box, page: int = 1, confidence: float = 0.0) -> None:
        self.text = text
        self.box = box
        self.page = page
        self.confidence = confidence


def _line(raw: dict) -> _Line:
    return _Line(raw.get("text", ""), raw.get("box") or [], raw.get("page", 1), raw.get("confidence", 0.0))


def run_table(
    records: list[dict],
    payloads: dict[str, dict],
    regions_by_doc: dict[str, list[dict]] | None = None,
) -> dict:
    rows, by_subset = [], defaultdict(list)
    for rec in records:
        payload = payloads.get(rec["doc_id"])
        if payload is None:
            continue
        grid = html_grid(rec["tasks"]["table"]["html"])
        lines = [_line(line) for line in payload.get("lines", [])]
        regions = [LayoutRegion.from_dict(r) for r in (regions_by_doc or {}).get(rec["doc_id"], [])]
        tables = table_from_ocr_lines(lines, regions=regions or None)
        best = max(tables, key=lambda t: sum(1 for r in t["rows"] for c in r if c), default=None)
        scores = table_scores(grid, best["rows"] if best else [])
        scores["detected"] = 1 if best else 0
        rows.append(scores)
        by_subset[rec["tasks"]["table"].get("subset", "")].append(scores)

    def agg(items: list[dict]) -> dict:
        return {
            "docs": len(items),
            "cell_f1": round(mean(s["cell_f1"] for s in items), 4),
            "cell_precision": round(mean(s["cell_precision"] for s in items), 4),
            "cell_recall": round(mean(s["cell_recall"] for s in items), 4),
            "grid_cell_accuracy": round(mean(s["grid_cell_accuracy"] for s in items), 4),
            "detected_rate": round(mean(s["detected"] for s in items), 4),
        }

    return {"overall": agg(rows), "by_subset": {k: agg(v) for k, v in sorted(by_subset.items())}}


def run_kie(records: list[dict], payloads: dict[str, dict]) -> dict:
    gold_all, pred_all = [], []
    by_type_gold, by_type_pred = defaultdict(list), defaultdict(list)
    recall_hit = recall_total = 0
    field_tp = field_gold_n = field_pred_n = 0
    field_docs = 0
    field_by_class: dict[str, list[list[int]]] = defaultdict(list)
    for rec in records:
        payload = payloads.get(rec["doc_id"])
        if payload is None:
            continue
        text = ocr_text_of(payload)
        pairs = rec["tasks"]["kie"].get("pairs") or []
        gold = gold_entities(pairs)
        pred = pred_entities(extract_entities(text))
        gold_all.extend(gold)
        pred_all.extend(pred)
        for kind, value in gold:
            by_type_gold[kind].append((kind, value))
        for kind, value in pred:
            by_type_pred[kind].append((kind, value))
        values = [v for _, v in pairs if len(v) >= 2][:40]
        hit, total = value_recall(values, text)
        recall_hit += hit
        recall_total += total
        mapped = field_gold(pairs)
        if mapped:
            doc_class, gold_map = mapped
            tp, gold_n, pred_n = field_scores(gold_map, extract_fields(text, doc_class))
            field_tp += tp
            field_gold_n += gold_n
            field_pred_n += pred_n
            field_docs += 1
            field_by_class[doc_class].append([tp, gold_n, pred_n])

    def prf(tp: int, gold_n: int, pred_n: int) -> dict:
        precision = tp / pred_n if pred_n else 0.0
        recall = tp / gold_n if gold_n else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        return {"precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4),
                "tp": tp, "gold": gold_n, "pred": pred_n}

    return {
        "docs": sum(1 for rec in records if rec["doc_id"] in payloads),
        "entity_micro": micro_prf(gold_all, pred_all),
        "entity_by_type": {
            kind: micro_prf(by_type_gold[kind], by_type_pred.get(kind, [])) for kind in sorted(by_type_gold)
        },
        "value_recall": round(recall_hit / recall_total, 4) if recall_total else None,
        "value_total": recall_total,
        "fields": {"docs": field_docs, **prf(field_tp, field_gold_n, field_pred_n),
                   "by_class": {cls: {"docs": len(items), **prf(*[sum(i[k] for i in items) for k in range(3)])}
                                for cls, items in field_by_class.items()}},
    }


def run_classify(records: list[dict], payloads: dict[str, dict], labels: dict[str, str]) -> dict:
    clean_gold, clean_pred = [], []
    e2e_gold, e2e_pred = [], []
    english_total = english_other = 0
    for rec in records:
        text = gt_text(rec)
        if not text.strip():
            continue
        label = labels.get(rec["doc_id"])
        if label:
            clean_gold.append(label)
            clean_pred.append(classify(text)["label"])
            payload = payloads.get(rec["doc_id"])
            if payload is not None:
                e2e_gold.append(label)
                e2e_pred.append(classify(ocr_text_of(payload))["label"])
        elif rec["lang"] == "en":
            english_total += 1
            if classify(text)["label"] == "其他":
                english_other += 1
    return {
        "clean": classification_scores(clean_gold, clean_pred, min_support=20),
        "end_to_end": classification_scores(e2e_gold, e2e_pred, min_support=20) if e2e_gold else None,
        "english_other_rate": round(english_other / english_total, 4) if english_total else None,
        "english_docs": english_total,
    }


def _subset_of(rec: dict, task_key: str) -> str:
    return (rec["tasks"].get(task_key) or {}).get("subset") or rec["subsets"][0]


def stratified(records: list[dict], task_key: str, cap: int) -> list[dict]:
    """按子集分层取样，保证每个子集都有固定样本量（cap=0 表示全量）。"""
    if not cap:
        return records
    buckets: dict[str, list[dict]] = defaultdict(list)
    for rec in records:
        buckets[_subset_of(rec, task_key)].append(rec)
    picked: list[dict] = []
    for subset in sorted(buckets):
        picked.extend(sorted(buckets[subset], key=lambda r: r["doc_id"])[:cap])
    return picked


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tasks", default="ocr,table,kie,classify")
    parser.add_argument("--subsets", default="")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--per-subset", default="", help="分层取样，如 ocr:20,kie:40,table:0（0=全量）")
    parser.add_argument("--enhance", action="store_true")
    parser.add_argument("--layout", action="store_true", help="启用 DocLayout-YOLO 版面分析过滤表格区域")
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--tag", default="run")
    args = parser.parse_args()

    tasks = {t.strip() for t in args.tasks.split(",") if t.strip()}
    subset_filter = {s.strip() for s in args.subsets.split(",") if s.strip()}
    caps: dict[str, int] = {}
    for pair in args.per_subset.split(","):
        if ":" in pair:
            name, value = pair.split(":", 1)
            caps[name.strip()] = int(value)
    records = load_manifest()
    if subset_filter:
        records = [r for r in records if subset_filter & set(r["subsets"])]

    selections: dict[str, list[dict]] = {}
    for task, key in (("ocr", "ocr_text"), ("table", "table"), ("kie", "kie")):
        if task in tasks:
            items = [r for r in records if key in r["tasks"]]
            if task in caps:
                items = stratified(items, key, caps[task])
            selections[task] = items[: args.limit] if args.limit else items

    needed = {rec["doc_id"]: rec for items in selections.values() for rec in items}
    provider = get_ocr_provider()
    if provider.name == "mock":
        raise SystemExit("OCR provider 为 mock，无法评测；请确认 paddleocr 可用")
    print(
        f"provider={provider.name} docs={len(needed)} enhance={args.enhance} tasks={sorted(tasks)} "
        f"selection={ {k: len(v) for k, v in selections.items()} }"
    )

    started = time.perf_counter()
    payloads = ensure_payloads(list(needed.values()), provider, args.enhance, args.workers)
    regions_by_doc: dict[str, list[dict]] = {}
    if args.layout and "table" in tasks:
        regions_by_doc = ensure_layout_regions(selections.get("table", []), LayoutAnalyzer())
    report: dict = {
        "config": {"tasks": sorted(tasks), "limit": args.limit, "enhance": args.enhance,
                   "layout": args.layout, "workers": args.workers, "provider": provider.name,
                   "docs": len(needed)},
    }
    if "ocr" in tasks:
        report["ocr"] = run_ocr(selections["ocr"], payloads)
    if "table" in tasks:
        report["table"] = run_table(selections["table"], payloads, regions_by_doc)
    if "kie" in tasks:
        report["kie"] = run_kie(selections["kie"], payloads)
    if "classify" in tasks:
        report["classify"] = run_classify(records, payloads, load_labels())
    report["elapsed_min"] = round((time.perf_counter() - started) / 60, 2)

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    out = REPORT_DIR / f"doc_eval_{args.tag}.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2)[:5000])
    print(f"\nreport -> {out}")


if __name__ == "__main__":
    main()