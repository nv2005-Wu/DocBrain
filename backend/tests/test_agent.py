"""Agent 编排层用例：路由、评审、计划结构、回退闭环。

约定：测试环境 LLM 关闭，所有"LLM 分支"通过 monkeypatch 注入，不依赖外部服务。
"""

from __future__ import annotations

import asyncio

import pytest

from app.agents import reviewer, router
from app.runtime.agent_policy import (
    AgentOptions,
    bump_review_round,
    review_rounds,
    should_rollback,
)
from app.runtime.context import PipelineContext
from app.runtime.plan import compile_task_plan
from tests.conftest import register

CONTRACT_TEXT = (
    "采购合同\n"
    "合同编号：HT-2025-0001\n"
    "甲方：重庆豆包科技有限公司\n"
    "乙方：北京示例供应链有限公司\n"
    "签订日期：2025-08-10\n"
    "合同金额：128000.00元\n"
    "第一条 甲方委托乙方提供服务器采购与部署服务。\n"
)


def _ctx(text: str, *, doc_class: str = "", filename: str = "采购合同.pdf") -> PipelineContext:
    return PipelineContext(filename=filename, kind="pdf", file_bytes=b"", text=text, doc_class=doc_class)


# ------------------------------------------------------------------ 计划结构


def test_plan_without_agent_is_unchanged() -> None:
    plan = compile_task_plan("full", has_template=True)
    assert [node.step_type for node in plan.nodes] == ["parse", "ocr", "extract", "generate", "cost"]


def test_plan_agent_mode_inserts_route_and_review() -> None:
    plan = compile_task_plan("extract", config={"agent": {"enabled": True}})
    assert [node.step_type for node in plan.nodes] == ["parse", "ocr", "route", "extract", "review", "cost"]
    assert plan.node("route").depends_on == ("ocr",)
    assert plan.node("extract").depends_on == ("route",)
    assert plan.node("review").depends_on == ("extract",)
    assert plan.downstream_keys("extract") == {"review", "cost"}


def test_plan_agent_can_disable_router_or_review() -> None:
    only_router = compile_task_plan("extract", config={"agent": {"enabled": True, "review": False}})
    assert [node.step_type for node in only_router.nodes] == ["parse", "ocr", "route", "extract", "cost"]

    only_review = compile_task_plan("extract", config={"agent": {"enabled": True, "router": False}})
    assert [node.step_type for node in only_review.nodes] == ["parse", "ocr", "extract", "review", "cost"]


def test_plan_agent_ignored_for_parse_only() -> None:
    plan = compile_task_plan("parse", config={"agent": {"enabled": True}})
    assert [node.step_type for node in plan.nodes] == ["parse", "cost"]


# ------------------------------------------------------------------ 路由


def test_router_falls_back_to_rule_when_llm_off(monkeypatch) -> None:
    monkeypatch.setattr(router, "_ask_llm", lambda observation: None)
    decision = router.route(_ctx(CONTRACT_TEXT))
    assert decision["source"] == "rule"
    assert decision["doc_class"] == "合同"
    assert decision["schema"] == "contract_v1"


def test_router_prefers_llm_when_available(monkeypatch) -> None:
    monkeypatch.setattr(
        router,
        "_ask_llm",
        lambda observation: {"doc_class": "发票", "confidence": 0.92, "reason": "价税合计", "alternatives": []},
    )
    decision = router.route(_ctx("本协议由甲乙双方签订，委托提供办公用品。"))
    assert decision["source"] == "llm"
    assert decision["doc_class"] == "发票"
    assert decision["schema"] == "invoice_v1"


def test_router_rejects_illegal_or_low_confidence(monkeypatch) -> None:
    for payload in (
        {"doc_class": "合同书", "confidence": 0.95},  # 不在白名单
        {"doc_class": "合同", "confidence": 0.3},  # 置信度不足
        {"doc_class": "合同"},  # 缺置信度
    ):
        monkeypatch.setattr(router, "_ask_llm", lambda observation, p=payload: p)
        decision = router.route(_ctx(CONTRACT_TEXT))
        assert decision["source"] == "rule", payload


# ------------------------------------------------------------------ 评审


def test_review_passes_with_most_fields_present() -> None:
    ctx = _ctx(CONTRACT_TEXT, doc_class="合同")
    ctx.fields = {
        "合同编号": "HT-2025-0001",
        "甲方": "重庆豆包科技有限公司",
        "乙方": "北京示例供应链有限公司",
        "签订日期": "2025-08-10",
        "合同金额": "128000.00元",
    }
    ctx.meta["class_confidence"] = 0.9
    result = reviewer.review(ctx)
    assert result["passed"] is True
    assert result["rollback_to"] is None
    assert result["coverage"] > 0.5


def test_review_ignores_fields_absent_from_source_document() -> None:
    """原文没有的字段（如简版发票无校验码）不应拉低覆盖率，否则回退重抽也补不回来。"""
    invoice_text = (
        "增值税普通发票\n"
        "发票代码：144002022110\n"
        "发票号码：12345678\n"
        "开票日期：2025-08-10\n"
        "购买方：重庆豆包科技有限公司\n"
        "价税合计：¥1060.00\n"
        "税额：¥60.00\n"
    )
    ctx = _ctx(invoice_text, doc_class="发票")
    ctx.fields = {
        "发票代码": "144002022110",
        "发票号码": "12345678",
        "开票日期": "2025-08-10",
        "购买方": "重庆豆包科技有限公司",
        "价税合计": "¥1060.00",
        "税额": "¥60.00",
    }
    ctx.meta["class_confidence"] = 0.9
    result = reviewer.review(ctx)
    assert result["passed"] is True
    assert result["coverage"] == 1.0
    assert result["rollback_to"] is None
    assert any("校验码" in w and "非抽取遗漏" in w for w in ctx.warnings)


def test_review_fails_when_present_field_is_not_extracted() -> None:
    """原文有标签但没抽到值，才算抽取遗漏，必须计入覆盖率。"""
    invoice_text = "发票代码：144002022110\n发票号码：12345678\n价税合计：¥1060.00\n"
    ctx = _ctx(invoice_text, doc_class="发票")
    ctx.fields = {"发票号码": "12345678"}
    ctx.meta["class_confidence"] = 0.9
    result = reviewer.review(ctx)
    assert result["passed"] is False
    assert result["coverage"] < 0.5


def test_review_blocks_when_fields_empty_and_type_uncertain() -> None:
    ctx = _ctx(CONTRACT_TEXT, doc_class="合同")
    ctx.fields = {}
    ctx.meta["class_confidence"] = 0.3
    result = reviewer.review(ctx)
    assert result["passed"] is False
    # 覆盖率低 + 类型置信度低 → 怀疑类型判错，回退到路由重判
    assert result["rollback_to"] == "route"


def test_review_blocks_on_missing_evidence() -> None:
    ctx = _ctx(CONTRACT_TEXT, doc_class="合同")
    ctx.fields = {"甲方": "杭州某某科技有限公司"}  # 原文中不存在
    ctx.meta["class_confidence"] = 0.9
    result = reviewer.review(ctx)
    assert result["passed"] is False
    assert any("找不到依据" in item["message"] for item in result["issues"])


def test_review_accepts_llm_verdict_only_when_available(monkeypatch) -> None:
    """确定性校验通过后才调用 LLM 复核：确定性已失败的样本不再额外花钱。"""
    ctx = _ctx(CONTRACT_TEXT, doc_class="合同")
    ctx.fields = {
        "合同编号": "HT-2025-0001",
        "甲方": "重庆豆包科技有限公司",
        "乙方": "北京示例供应链有限公司",
        "签订日期": "2025-08-10",
        "合同金额": "128000.00元",
    }
    ctx.meta["class_confidence"] = 0.9

    monkeypatch.setattr(
        reviewer,
        "_ask_llm",
        lambda ctx_, issues: {
            "passed": False,
            "issues": [{"field": "有效期", "severity": "high", "message": "关键条款缺失"}],
            "reason": "关键字段缺失",
        },
    )
    result = reviewer.review(ctx)
    assert result["passed"] is False
    assert result["source"] == "rule+llm"
    assert result["rollback_to"] == "extract"


def test_review_skips_llm_when_deterministic_check_fails(monkeypatch) -> None:
    called = {"count": 0}

    def _fake(ctx_, issues):
        called["count"] += 1
        return {"passed": True, "issues": [], "reason": ""}

    monkeypatch.setattr(reviewer, "_ask_llm", _fake)
    ctx = _ctx(CONTRACT_TEXT, doc_class="合同")
    ctx.fields = {}
    ctx.meta["class_confidence"] = 0.3
    result = reviewer.review(ctx)
    assert result["passed"] is False
    assert called["count"] == 0


# ------------------------------------------------------------------ 回退策略


def test_should_rollback_respects_round_limit() -> None:
    options = AgentOptions(enabled=True, max_review_rounds=2)
    failed = {"passed": False, "rollback_to": "extract"}
    assert should_rollback(failed, 0, options) == "extract"
    assert should_rollback(failed, 1, options) == "extract"
    assert should_rollback(failed, 2, options) is None
    assert should_rollback({"passed": True}, 0, options) is None


def test_review_round_is_persisted_in_config() -> None:
    assert review_rounds({}) == 0
    config = bump_review_round({})
    assert review_rounds(config) == 1
    assert review_rounds(bump_review_round(config)) == 2


def test_rollback_target_falls_back_to_extract() -> None:
    options = AgentOptions(enabled=True, max_review_rounds=3)
    assert should_rollback({"passed": False, "rollback_to": "cost"}, 0, options) == "extract"
    assert should_rollback({"passed": False}, 0, options) == "extract"


def test_round_limit_always_allows_one_final_pass() -> None:
    """轮次用满时策略返回 None（强制放行），必须比可回退次数多一次循环。"""
    options = AgentOptions(enabled=True, max_review_rounds=1)
    failed = {"passed": False, "rollback_to": "extract"}
    assert should_rollback(failed, 0, options) == "extract"  # 第 1 轮可回退
    assert should_rollback(failed, 1, options) is None  # 第 2 轮必须放行
    passes_left = max(1, options.max_review_rounds + 1)
    assert passes_left == 2  # 引擎据此保证放行轮次能被执行到


# ------------------------------------------------------------------ 端到端


async def _wait_run(client, run_id: str, headers: dict, timeout: float = 30.0) -> dict:
    deadline = asyncio.get_event_loop().time() + timeout
    last: dict = {}
    while asyncio.get_event_loop().time() < deadline:
        resp = await client.get(f"/api/v1/runs/{run_id}", headers=headers)
        assert resp.status_code == 200, resp.text
        last = resp.json()
        if last["status"] in {"success", "failed", "cancelled"}:
            return last
        await asyncio.sleep(0.25)
    return last


@pytest.mark.asyncio
async def test_agent_mode_run_has_route_and_review_steps(client, sample_pdf):
    info = await register(client, role="user")
    uploaded = await client.post(
        "/api/v1/documents/upload",
        headers=info["headers"],
        files={"file": ("采购合同.pdf", sample_pdf, "application/pdf")},
        data={"auto_process": "false"},
    )
    assert uploaded.status_code == 200, uploaded.text
    doc_id = uploaded.json()["items"][0]["document_id"]

    task = await client.post(
        "/api/v1/tasks",
        headers=info["headers"],
        json={"document_id": doc_id, "task_type": "extract", "config": {"agent": {"enabled": True}}},
    )
    assert task.status_code == 200, task.text
    run_id = task.json()["run_id"]
    assert run_id

    run = await _wait_run(client, run_id, info["headers"])
    assert run["status"] == "success", run

    steps = (await client.get(f"/api/v1/runs/{run_id}/steps", headers=info["headers"])).json()
    types = [step["step_type"] for step in steps]
    assert "route" in types and "review" in types

    route_step = next(step for step in steps if step["step_type"] == "route")
    assert route_step["status"] == "success"
    assert route_step["output_data"]["summary"]["doc_class"] == "合同"
    # LLM 未启用 → 走规则降级，且必须能说清来源
    assert route_step["output_data"]["summary"]["source"] == "rule"

    review_step = next(step for step in steps if step["step_type"] == "review")
    assert review_step["status"] == "success"
    assert review_step["output_data"]["summary"]["passed"] is True


@pytest.mark.asyncio
async def test_engine_rolls_back_and_reruns_on_review_failure(client, sample_pdf, monkeypatch):
    """评审第一次不通过 → 引擎重置 extract 及下游 → 第二次通过 → 收尾成功。"""
    import app.runtime.stages as stages_module

    real_review = stages_module.review
    calls = {"count": 0}

    def flaky_review(ctx, *, min_field_coverage=0.5):
        calls["count"] += 1
        if calls["count"] == 1:
            return {
                "passed": False,
                "issues": [{"field": "乙方", "severity": "high", "message": "首次评审认为缺失"}],
                "rollback_to": "extract",
                "coverage": 0.2,
                "class_confidence": 0.9,
                "source": "rule",
                "reason": "首次评审未通过",
            }
        return real_review(ctx, min_field_coverage=min_field_coverage)

    monkeypatch.setattr(stages_module, "review", flaky_review)

    info = await register(client, role="user")
    uploaded = await client.post(
        "/api/v1/documents/upload",
        headers=info["headers"],
        files={"file": ("采购合同.pdf", sample_pdf, "application/pdf")},
        data={"auto_process": "false"},
    )
    doc_id = uploaded.json()["items"][0]["document_id"]
    task = await client.post(
        "/api/v1/tasks",
        headers=info["headers"],
        json={"document_id": doc_id, "task_type": "extract", "config": {"agent": {"enabled": True}}},
    )
    run_id = task.json()["run_id"]

    run = await _wait_run(client, run_id, info["headers"])
    assert run["status"] == "success", run
    assert calls["count"] >= 2, "评审应至少执行两次（失败 + 重跑后复核）"

    steps = (await client.get(f"/api/v1/runs/{run_id}/steps", headers=info["headers"])).json()
    extract_step = next(step for step in steps if step["step_type"] == "extract")
    assert extract_step["attempts"] >= 1
    assert extract_step["status"] == "success"

    events = (await client.get(f"/api/v1/runs/{run_id}/events/history", headers=info["headers"])).json()
    event_types = [event["event_type"] for event in events]
    assert "review.rollback" in event_types
    rollback = next(event for event in events if event["event_type"] == "review.rollback")
    assert rollback["payload"]["to"] == "extract"
    assert rollback["payload"]["round"] == 1
