"""评测指标：CER/WER、micro P/R/F1、表格单元格、分类宏平均。"""

from __future__ import annotations

import random
from collections import Counter
from collections.abc import Callable, Iterable
from statistics import mean
from typing import Any

from rapidfuzz.distance import Levenshtein

from eval.textnorm import compact, match_key, trim_grid


def cer(reference: str, hypothesis: str) -> float:
    ref = compact(reference)
    if not ref:
        return 0.0
    return Levenshtein.distance(ref, compact(hypothesis)) / len(ref)


def wer(reference: str, hypothesis: str) -> float:
    ref = (reference or "").split()
    if not ref:
        return 0.0
    return Levenshtein.distance(ref, (hypothesis or "").split()) / len(ref)


def char_f1(reference: str, hypothesis: str) -> float:
    """字符多重集 F1：不惩罚阅读顺序差异，反映“字有没有认出来”。"""
    ref = Counter(compact(reference))
    hyp = Counter(compact(hypothesis))
    tp = sum((ref & hyp).values())
    precision = tp / sum(hyp.values()) if hyp else 0.0
    recall = tp / sum(ref.values()) if ref else 0.0
    return 2 * precision * recall / (precision + recall) if precision + recall else 0.0


def token_recall(reference: str, hypothesis: str) -> float | None:
    import re

    tokens = [t for t in re.split(r"[\s,，。;；:：、()（）\[\]【】|]+", reference or "") if len(t) >= 2]
    if not tokens:
        return None
    haystack = compact(hypothesis)
    return sum(1 for t in tokens if compact(t) in haystack) / len(tokens)


def micro_prf(gold: Iterable[tuple[str, str]], pred: Iterable[tuple[str, str]]) -> dict[str, float]:
    gold_set, pred_set = set(gold), set(pred)
    tp = len(gold_set & pred_set)
    p = tp / len(pred_set) if pred_set else 0.0
    r = tp / len(gold_set) if gold_set else 0.0
    f1 = 2 * p * r / (p + r) if p + r else 0.0
    return {"precision": round(p, 4), "recall": round(r, 4), "f1": round(f1, 4), "tp": tp,
            "gold": len(gold_set), "pred": len(pred_set)}


def value_recall(gold_values: Iterable[str], text: str) -> tuple[int, int]:
    haystack = match_key(text)
    total = hit = 0
    for value in gold_values:
        needle = match_key(value)
        if len(needle) < 2:
            continue
        total += 1
        if needle in haystack:
            hit += 1
    return hit, total


def table_scores(gt_html_grid: list[list[str]], pred_rows: list[list[str]]) -> dict[str, float]:
    gt = trim_grid(gt_html_grid)
    pred = trim_grid(pred_rows)
    gt_cells = Counter(match_key(c) for row in gt for c in row if c.strip())
    pred_cells = Counter(match_key(c) for row in pred for c in row if c.strip())
    overlap = sum((gt_cells & pred_cells).values())
    p = overlap / sum(pred_cells.values()) if pred_cells else 0.0
    r = overlap / sum(gt_cells.values()) if gt_cells else 0.0
    f1 = 2 * p * r / (p + r) if p + r else 0.0

    exact = 0.0
    if gt and pred and len(gt) == len(pred) and all(len(a) == len(b) for a, b in zip(gt, pred, strict=False)):
        same = sum(
            1
            for row_a, row_b in zip(gt, pred, strict=False)
            for a, b in zip(row_a, row_b, strict=False)
            if match_key(a) == match_key(b)
        )
        total = sum(len(r) for r in gt)
        exact = same / total if total else 0.0
    return {
        "cell_precision": round(p, 4),
        "cell_recall": round(r, 4),
        "cell_f1": round(f1, 4),
        "grid_cell_accuracy": round(exact, 4),
        "gt_rows": len(gt),
        "gt_cells": sum(gt_cells.values()),
        "pred_rows": len(pred),
    }


def classification_scores(gold: list[str], pred: list[str], min_support: int = 0) -> dict[str, Any]:
    labels = sorted(set(gold) | set(pred))
    per_class: dict[str, dict[str, float]] = {}
    confusion: Counter[tuple[str, str]] = Counter(zip(gold, pred, strict=False))
    for label in labels:
        tp = sum(1 for g, p in zip(gold, pred, strict=False) if g == label and p == label)
        fp = sum(1 for g, p in zip(gold, pred, strict=False) if g != label and p == label)
        fn = sum(1 for g, p in zip(gold, pred, strict=False) if g == label and p != label)
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        per_class[label] = {
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(f1, 4),
            "support": sum(1 for g in gold if g == label),
        }
    supported = [v["f1"] for v in per_class.values() if v["support"] >= max(min_support, 1)]
    accuracy = sum(1 for g, p in zip(gold, pred, strict=False) if g == p) / len(gold) if gold else 0.0
    return {
        "accuracy": round(accuracy, 4),
        "macro_f1": round(mean(supported), 4) if supported else 0.0,
        "macro_classes": [k for k, v in per_class.items() if v["support"] >= max(min_support, 1)],
        "classes": per_class,
        "confusion": {f"{g}->{p}": n for (g, p), n in confusion.items()},
    }


def bootstrap_ci(values: list[float], stat: Callable[[list[float]], float] = mean,
                 iters: int = 1000, alpha: float = 0.05) -> tuple[float, float]:
    if not values:
        return 0.0, 0.0
    rng = random.Random(42)
    n = len(values)
    samples = sorted(stat([values[rng.randrange(n)] for _ in range(n)]) for _ in range(iters))
    lo = samples[int(iters * alpha / 2)]
    hi = samples[int(iters * (1 - alpha / 2)) - 1]
    return round(lo, 4), round(hi, 4)


def summarize_cer(pairs: list[tuple[str, str]]) -> dict[str, float]:
    values = [cer(ref, hyp) for ref, hyp in pairs]
    if not values:
        return {"docs": 0}
    lo, hi = bootstrap_ci(values)
    char_f1s = [char_f1(ref, hyp) for ref, hyp in pairs]
    token_recalls = [r for r in (token_recall(ref, hyp) for ref, hyp in pairs) if r is not None]
    return {
        "docs": len(values),
        "cer": round(mean(values), 4),
        "cer_ci95": [lo, hi],
        "char_accuracy": round(1 - mean(values), 4),
        "median_cer": round(sorted(values)[len(values) // 2], 4),
        "char_f1": round(mean(char_f1s), 4),
        "token_recall": round(mean(token_recalls), 4) if token_recalls else None,
    }