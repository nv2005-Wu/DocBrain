"""执行计划校验与下游推导用例。"""

from __future__ import annotations

import pytest

from app.runtime.plan import PlanNode, _validate, compile_task_plan, compile_workflow_plan


def test_cycle_rejected() -> None:
    nodes = [
        PlanNode("a", "parse", "a", depends_on=("b",)),
        PlanNode("b", "cost", "b", depends_on=("a",)),
    ]
    with pytest.raises(ValueError, match="循环"):
        _validate(nodes)


def test_downstream_keys() -> None:
    plan = compile_task_plan("full", has_template=True)
    assert plan.downstream_keys("parse") == {"ocr", "extract", "generate", "cost"}
    assert plan.downstream_keys("extract") == {"generate", "cost"}
    assert plan.downstream_keys("cost") == set()


def test_workflow_auto_insert_parse() -> None:
    plan = compile_workflow_plan([{"type": "extract"}])
    assert [node.step_type for node in plan.nodes] == ["parse", "extract", "cost"]