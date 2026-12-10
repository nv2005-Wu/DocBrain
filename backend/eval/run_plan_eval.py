"""执行计划编译评测：静态 DAG 结构、条件路由、哈希稳定性。

用法（backend 目录）：.venv/Scripts/python -m eval.run_plan_eval
"""

from __future__ import annotations

import json
from typing import Any

from app.runtime.engine import _condition_met
from app.runtime.plan import (
    ExecutionPlan,
    PlanNode,
    _validate,
    compile_task_plan,
    compile_workflow_plan,
    config_hash,
)
from eval.paths import REPORT_DIR


def signature(plan: ExecutionPlan) -> list[tuple]:
    return [
        (n.key, n.step_type, n.depends_on, tuple(sorted(n.condition.items())), n.timeout_seconds, n.max_attempts)
        for n in plan.nodes
    ]


def main() -> None:
    passed: list[str] = []
    failed: list[dict[str, Any]] = []

    def case(name: str, fn, *, error: str | None = None) -> None:
        try:
            fn()
        except Exception as exc:  # noqa: BLE001
            if error and error in str(exc):
                passed.append(name)
                return
            failed.append({"case": name, "error": f"{exc.__class__.__name__}: {exc}"})
            return
        if error:
            failed.append({"case": name, "error": f"期望异常包含 {error!r}，实际通过"})
        else:
            passed.append(name)

    # ---- 任务计划结构 ----
    expected = {
        "parse": [("parse", "parse", (), (), 300, 3), ("cost", "cost", ("parse",), (), 30, 1)],
        "ocr": [("parse", "parse", (), (), 300, 3), ("ocr", "ocr", ("parse",), (), 900, 3),
                ("cost", "cost", ("ocr",), (), 30, 1)],
        "extract": [("parse", "parse", (), (), 300, 3),
                    ("ocr", "ocr", ("parse",), (("kind", "ocr_required"),), 900, 3),
                    ("extract", "extract", ("ocr",), (), 300, 3),
                    ("cost", "cost", ("extract",), (), 30, 1)],
        "full": [("parse", "parse", (), (), 300, 3),
                 ("ocr", "ocr", ("parse",), (("kind", "ocr_required"),), 900, 3),
                 ("extract", "extract", ("ocr",), (), 300, 3),
                 ("generate", "generate", ("extract",), (("kind", "template_available"),), 180, 3),
                 ("cost", "cost", ("generate",), (), 30, 1)],
        "generate": [("parse", "parse", (), (), 300, 3),
                     ("ocr", "ocr", ("parse",), (("kind", "ocr_required"),), 900, 3),
                     ("extract", "extract", ("ocr",), (), 300, 3),
                     ("generate", "generate", ("extract",), (), 180, 3),
                     ("cost", "cost", ("generate",), (), 30, 1)],
    }

    for task_type, sig in expected.items():
        n = len(sig)
        for max_attempts in (1, 3, 5):
            def run(task_type=task_type, sig=sig, max_attempts=max_attempts, n=n):
                plan = compile_task_plan(
                    task_type, has_template=task_type in {"generate", "full"}, max_attempts=max_attempts
                )
                got = signature(plan)
                want = [tuple(list(item)) for item in sig]
                want = [
                    (k, st, d, c, t, 1 if st == "cost" else max_attempts)
                    for k, st, d, c, t, _ in want
                ]
                want[n - 1] = (want[n - 1][0], "cost", want[n - 1][2], (), 30, 1)
                assert got == want, f"{task_type} max_attempts={max_attempts}\n got={got}\nwant={want}"
            case(f"task:{task_type}:attempts{max_attempts}", run)

    def force_ocr():
        plan = compile_task_plan("extract", config={"force_ocr": True})
        ocr = plan.node("ocr")
        assert ocr.condition == {}, ocr.condition
    case("task:force_ocr_condition_empty", force_ocr)

    case("task:generate_without_template_rejected",
         lambda: compile_task_plan("generate", has_template=False), error="模板")

    # ---- 工作流计划 ----
    def wf_linear():
        plan = compile_workflow_plan([{"type": "parse"}, {"type": "extract"}])
        assert [n.key for n in plan.nodes] == ["s1", "s2", "cost"], [n.key for n in plan.nodes]
        assert plan.node("s2").depends_on == ("s1",)
    case("workflow:linear", wf_linear)

    def wf_auto_parse():
        plan = compile_workflow_plan([{"type": "extract"}])
        assert [n.step_type for n in plan.nodes] == ["parse", "extract", "cost"], signature(plan)
    case("workflow:auto_insert_parse", wf_auto_parse)

    def wf_duplicate_ids():
        plan = compile_workflow_plan([{"type": "parse", "id": "a"}, {"type": "extract", "id": "a"}])
        keys = [n.key for n in plan.nodes]
        assert keys == ["a", "a_2", "cost"], keys
    case("workflow:duplicate_id_renamed", wf_duplicate_ids)

    case("workflow:empty_rejected", lambda: compile_workflow_plan([]), error="至少")
    case("workflow:unknown_type_rejected", lambda: compile_workflow_plan([{"type": "foo"}]), error="不支持")

    # ---- 校验器 ----
    def dup_keys():
        _validate([PlanNode("a", "parse", "x"), PlanNode("a", "cost", "y")])
    case("validate:duplicate_key", dup_keys, error="重复")

    def missing_dep():
        _validate([PlanNode("a", "parse", "x", depends_on=("ghost",))])
    case("validate:missing_dependency", missing_dep, error="不存在")

    def cycle_detected():
        _validate([PlanNode("a", "parse", "x", depends_on=("b",)), PlanNode("b", "cost", "y", depends_on=("a",))])
    case("validate:cycle_detected", cycle_detected, error="循环")

    # ---- DAG 下游推导 ----
    plan = compile_task_plan("full", has_template=True)
    downstream_cases = {
        "parse": {"ocr", "extract", "generate", "cost"},
        "ocr": {"extract", "generate", "cost"},
        "extract": {"generate", "cost"},
        "generate": {"cost"},
    }
    for key, want in downstream_cases.items():
        def run(key=key, want=want):
            assert plan.downstream_keys(key) == want, plan.downstream_keys(key)
        case(f"downstream:{key}", run)

    # ---- 条件路由 ----
    def cond(kind: str | None, meta: dict, templates: dict, want: bool):
        node = PlanNode("n", "x", "x", condition={"kind": kind} if kind else {})
        got = _condition_met(node, type("Ctx", (), {"meta": meta})(), templates)
        assert got is want, f"{kind} meta={meta} -> {got}, want {want}"
        return node

    case("condition:no_condition", lambda: cond(None, {}, {}, True))
    case("condition:ocr_required_true", lambda: cond("ocr_required", {"ocr_required": True}, {}, True))
    case("condition:ocr_required_false", lambda: cond("ocr_required", {"ocr_required": False}, {}, False))
    case("condition:template_present", lambda: cond("template_available", {}, {"generate": {}}, True))
    case("condition:template_absent", lambda: cond("template_available", {}, {}, False))
    case("condition:unknown_kind", lambda: cond("bogus", {}, {}, True), error="未知")

    # ---- 配置哈希 ----
    def hash_cases():
        plan_a = compile_task_plan("full", has_template=True)
        plan_b = compile_task_plan("full", has_template=True)
        h1 = config_hash(plan=plan_a, config={"b": 2, "a": 1}, template_id="t1")
        h2 = config_hash(plan=plan_b, config={"a": 1, "b": 2}, template_id="t1")
        h3 = config_hash(plan=plan_a, config={"a": 1, "b": 3}, template_id="t1")
        assert h1 == h2 and h1 != h3 and len(h1) == 64
    case("hash:deterministic_and_sensitive", hash_cases)

    total = len(passed) + len(failed)
    report = {
        "total": total,
        "passed": len(passed),
        "failed": failed,
        "pass_rate": round(len(passed) / total, 4) if total else 0.0,
        "groups": {
            "task_plan": sum(1 for p in passed if p.startswith("task:")),
            "workflow_plan": sum(1 for p in passed if p.startswith("workflow:")),
            "validation": sum(1 for p in passed if p.startswith("validate:")),
            "dag": sum(1 for p in passed if p.startswith("downstream:")),
            "condition": sum(1 for p in passed if p.startswith("condition:")),
            "hash": sum(1 for p in passed if p.startswith("hash:")),
        },
    }
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    (REPORT_DIR / "plan_eval.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()