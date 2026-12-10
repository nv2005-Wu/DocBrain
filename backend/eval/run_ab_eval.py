"""Agent A/B 对照评测：同一批标注样本，关 Agent / 开 Agent 各跑一遍，产出可写进简历的效果指标。

与 run_agent_eval.py（内置合成用例，只验证功能）的区别：
- 本脚本读取 eval_data/corpus/agent_cases.jsonl 的真值标注；
- 产出分类准确率、字段完整率、误回退率、平均轮次、成本（v2 已移除需人工复核率）；
- 用 StubOCR 隔离识别质量，只评 Agent 编排决策本身。

用法（backend 目录）：
  .venv/Scripts/python -m eval.run_ab_eval --tag base --agent-off
  .venv/Scripts/python -m eval.run_ab_eval --tag agent --agent-on
  .venv/Scripts/python -m eval.run_ab_eval --compare        # 汇总 base/agent 报告算 delta
"""

from __future__ import annotations

import argparse
import io
import json
import sys
from pathlib import Path
from typing import Any

import app.runtime.stages as stages
from app.engines.ocr.base import OCRLine, OCRResult
from app.runtime.context import PipelineContext
from app.runtime.engine import _condition_met
from app.runtime.plan import compile_task_plan
from app.runtime.stages import StageExecutor
from eval.paths import CORPUS_DIR, RAW_DIR, REPORT_DIR
from eval.textnorm import match_key

_AMOUNT_FIELDS = ("金额", "合计", "价税", "总额", "票价")
_DATE_FIELDS = ("日期", "日", "期")


class StubOCR:
    """隔离识别质量：从样本的可选 stub_lines 提供文本，否则返回空。"""

    name = "stub"

    def __init__(self, lines: list[tuple[str, tuple[float, float]]] | None = None, confidence: float = 0.95) -> None:
        self._lines = lines or []
        self._confidence = confidence

    def available(self) -> bool:
        return True

    def recognize(self, image_bytes: bytes, page: int = 1, lang: str | None = None) -> OCRResult:
        out = []
        for text, (cx, cy) in self._lines:
            box = [[cx - 60, cy - 10], [cx + 60, cy - 10], [cx + 60, cy + 10], [cx - 60, cy + 10]]
            out.append(OCRLine(text=text, confidence=self._confidence, box=box, page=page))
        return OCRResult(lines=out, engine=self.name)


def _equal_value(field: str, expected: Any, actual: Any) -> bool:
    """字段值比较：金额/日期做归一化，其余用 match_key。"""
    if expected is None or actual is None:
        return expected == actual
    exp, act = str(expected), str(actual)
    if any(k in field for k in _AMOUNT_FIELDS):
        from eval.textnorm import normalize_amount

        e, a = normalize_amount(exp), normalize_amount(act)
        if e and a:
            return e == a
    if any(k in field for k in _DATE_FIELDS):
        from eval.textnorm import normalize_date

        e, a = normalize_date(exp), normalize_date(act)
        if e and a:
            return e == a
    return match_key(exp) == match_key(act)


def _load_cases(name: str) -> list[dict[str, Any]]:
    path = CORPUS_DIR / f"{name}.jsonl"
    if not path.exists():
        raise SystemExit(f"样本文件不存在：{path}\n请先按 docs/评测集搭建指南.md 第 3 节生成标注。")
    cases = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            cases.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise SystemExit(f"{path}:{lineno} JSON 解析失败：{exc}") from exc
    if not cases:
        raise SystemExit(f"样本文件为空：{path}")
    return cases


def _build_doc(case: dict[str, Any]) -> bytes:
    """按 case 的 file 字段读取真实文档；支持 .txt 直接生成 docx 便于样例验证。"""
    rel = case.get("file", "")
    if not rel:
        raise ValueError(f"{case.get('case_id')}: 缺少 file 字段")
    path = (RAW_DIR / rel).resolve() if not Path(rel).is_absolute() else Path(rel)
    if not path.exists():
        raise FileNotFoundError(f"{case.get('case_id')}: 找不到文档 {path}")
    return path.read_bytes()


def _run_case(case: dict[str, Any], *, agent_on: bool, original_provider: Any) -> dict[str, Any]:
    expect = case.get("expect") or {}
    stub_lines = case.get("stub_lines")
    if stub_lines:
        stages.get_ocr_provider = lambda: StubOCR(
            [(t, tuple(xy)) for t, xy in stub_lines],
            confidence=float(case.get("stub_confidence", 0.95)),
        )
    else:
        stages.get_ocr_provider = original_provider

    try:
        file_bytes = _build_doc(case)
        config: dict[str, Any] = {"agent": agent_on}
        if case.get("force_ocr"):
            config["force_ocr"] = True
        plan = compile_task_plan("full", has_template=False, config=config)
        executor = StageExecutor(template=None, templates={}, data={})
        ctx = PipelineContext(
            filename=Path(case.get("file", "")).name,
            kind="",
            file_bytes=file_bytes,
            config=config,
        )
        decisions: list[dict[str, Any]] = []
        for node in plan.nodes:
            if not _condition_met(node, ctx, {}):
                continue
            executor.run(node, ctx)
            if node.step_type != "cost":
                decisions.append(node.key)

        expect_class = str(expect.get("doc_class") or "").strip()
        fields_gt = expect.get("fields") or {}
        absent = set(expect.get("absent_fields") or [])
        matched = 0
        for key, val in fields_gt.items():
            if key in absent:
                continue
            if _equal_value(key, val, ctx.fields.get(key)):
                matched += 1
        denom = max(1, len(fields_gt) - len(absent & set(fields_gt)))

        warnings = ctx.warnings or []
        review_decisions = [d for d in (ctx.meta.get("decisions") or []) if d.get("kind") == "review"]
        rollback_decisions = [d for d in (ctx.meta.get("decisions") or []) if d.get("rollback_to")]

        return {
            "case_id": case.get("case_id", ""),
            "class_correct": ctx.doc_class == expect_class,
            "doc_class": ctx.doc_class,
            "expect_class": expect_class,
            "field_matched": matched,
            "field_total": denom,
            "warnings": warnings,
            "review_rounds": len(review_decisions),
            "rolled_back": bool(rollback_decisions),
            "expect_rollback": expect.get("rollback_expected"),
            "cost": float((ctx.cost or {}).get("total_cost") or 0.0),
            "steps": decisions,
        }
    finally:
        stages.get_ocr_provider = original_provider


def _aggregate(results: list[dict[str, Any]], *, tag: str, cases_name: str, agent_on: bool) -> dict[str, Any]:
    n = len(results)
    if not n:
        raise SystemExit("没有可统计的样本结果")
    class_ok = sum(1 for r in results if r["class_correct"])
    field_matched = sum(r["field_matched"] for r in results)
    field_total = sum(r["field_total"] for r in results)
    mis_rollback = sum(
        1 for r in results if r["rolled_back"] and not r.get("expect_rollback")
    )
    total_cost = sum(r["cost"] for r in results)
    return {
        "tag": tag,
        "agent_on": agent_on,
        "cases_name": cases_name,
        "cases": n,
        "metrics": {
            "class_accuracy": round(class_ok / n, 4),
            "field_completeness": round(field_matched / field_total, 4) if field_total else 0.0,
            "mis_rollback_rate": round(mis_rollback / n, 4),
            "avg_review_rounds": round(sum(r["review_rounds"] for r in results) / n, 3),
            "avg_cost": round(total_cost / n, 4),
        },
        "results": results,
    }


def _compare() -> None:
    base_path = REPORT_DIR / "ab_eval_base.json"
    agent_path = REPORT_DIR / "ab_eval_agent.json"
    for p in (base_path, agent_path):
        if not p.exists():
            raise SystemExit(f"缺少对照报告：{p}\n请先分别跑 --tag base --agent-off 与 --tag agent --agent-on")
    base = json.loads(base_path.read_text(encoding="utf-8"))
    agent = json.loads(agent_path.read_text(encoding="utf-8"))
    if base["cases"] != agent["cases"]:
        raise SystemExit("两次对照的样本数不一致，结果不可比")
    delta = {
        key: round(agent["metrics"][key] - base["metrics"][key], 4)
        for key in base["metrics"]
    }
    # 误回退率与成本、轮次是"越低越好"，单独标注方向
    lower_better = {"mis_rollback_rate", "avg_cost", "avg_review_rounds"}
    verdict = {}
    for key, d in delta.items():
        improved = d < 0 if key in lower_better else d > 0
        verdict[key] = "改善" if improved else ("持平" if d == 0 else "退化")
    summary = {
        "cases": base["cases"],
        "base": base["metrics"],
        "agent": agent["metrics"],
        "delta": delta,
        "verdict": verdict,
        "effective":
            verdict.get("class_accuracy") == "改善"
            or verdict.get("field_completeness") == "改善",
    }
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    (REPORT_DIR / "ab_eval_compare.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", default="base", help="报告标签，如 base / agent")
    parser.add_argument("--cases", default="agent_cases", help="样本文件名（不含 .jsonl）")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--agent-on", action="store_true", help="开启 Agent 模式")
    mode.add_argument("--agent-off", action="store_true", help="关闭 Agent 模式（默认）")
    parser.add_argument("--compare", action="store_true", help="汇总 base/agent 报告算 delta")
    args = parser.parse_args()

    if args.compare:
        _compare()
        return

    cases = _load_cases(args.cases)
    original_provider = stages.get_ocr_provider
    results = []
    for case in cases:
        try:
            results.append(_run_case(case, agent_on=args.agent_on, original_provider=original_provider))
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] {case.get('case_id')}: {exc}", file=sys.stderr)
    report = _aggregate(results, tag=args.tag, cases_name=args.cases, agent_on=args.agent_on)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    (REPORT_DIR / f"ab_eval_{args.tag}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report["metrics"], ensure_ascii=False, indent=2))
    print(f"报告：{REPORT_DIR / f'ab_eval_{args.tag}.json'}")


if __name__ == "__main__":
    main()
