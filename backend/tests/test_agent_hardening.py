"""Agent 编排加固用例：租约、上下文隔离、schema 校验与错误脱敏。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select

from app.core.errors import sanitize_error
from app.db.models import PipelineRun, RunStatus, UsageEvent, User
from app.db.session import SessionLocal
from app.engines.llm import provider
from app.runtime.budget import from_agent_options
from app.runtime.context import PipelineContext, fork_context, merge_context, restore_from_snapshot
from app.runtime.status import lease_active, try_acquire_lease
from app.services import result_service


# ---------------------------------------------------------------- 上下文隔离


def test_fork_context_isolates_mutable_state() -> None:
    ctx = PipelineContext(filename="a.pdf", kind="pdf", file_bytes=b"data", config={"k": 1})
    ctx.fields = {"甲方": "A"}
    ctx.meta["decisions"] = [{"kind": "route"}]

    work = fork_context(ctx)
    work.fields["甲方"] = "B"
    work.meta["decisions"].append({"kind": "review"})
    work.config["k"] = 2

    assert ctx.fields["甲方"] == "A"
    assert len(ctx.meta["decisions"]) == 1
    assert ctx.config["k"] == 1
    assert work.file_bytes is ctx.file_bytes  # 文件大对象共享引用

    merge_context(ctx, work)
    assert ctx.fields["甲方"] == "B"
    assert len(ctx.meta["decisions"]) == 2


def test_restore_from_snapshot_drops_dirty_state() -> None:
    ctx = PipelineContext(filename="a.pdf", kind="pdf", file_bytes=b"x", config={})
    ctx.fields = {"脏字段": "残留"}
    ctx.meta["decisions"] = [{"kind": "route"}]

    restored = restore_from_snapshot(
        {"fields": {"甲方": "干净"}, "meta": {}},
        filename="a.pdf",
        file_bytes=b"x",
        config={},
        pipeline_version="2.0",
    )
    assert restored.fields == {"甲方": "干净"}
    assert restored.meta.get("decisions") is None
    assert restored.meta["pipeline_version"] == "2.0"


# ---------------------------------------------------------------- 租约


@pytest.mark.asyncio
async def test_lease_acquire_is_exclusive_and_takeover_after_expiry() -> None:
    async with SessionLocal() as session:
        run = PipelineRun(
            id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            task_type="extract",
            status=RunStatus.PENDING.value,
            plan={"nodes": []},
            checkpoint={},
            config={},
        )
        session.add(run)
        await session.commit()

        owner_a, owner_b = "worker-a", "worker-b"
        assert await try_acquire_lease(session, run, owner_a) is True
        await session.commit()
        assert lease_active(run) is True

        # 租约有效期内第二个 worker 抢不到
        async with SessionLocal() as other:
            run_b = await other.get(PipelineRun, run.id)
            assert await try_acquire_lease(other, run_b, owner_b) is False

        # 手动让租约过期后接管成功（模拟僵尸任务）
        async with SessionLocal() as other:
            run_expired = await other.get(PipelineRun, run.id)
            run_expired.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
            await other.commit()
            assert await try_acquire_lease(other, run_expired, owner_b) is True
            assert run_expired.lease_owner == owner_b


# ---------------------------------------------------------------- LLM schema


def test_fallback_schema_validation() -> None:
    schema = {
        "type": "object",
        "properties": {
            "doc_class": {"type": "string", "enum": ["合同", "发票"]},
            "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        },
        "required": ["doc_class", "confidence"],
    }
    assert provider._matches_schema({"doc_class": "合同", "confidence": 0.9}, schema) is True
    assert provider._matches_schema({"doc_class": "合同书", "confidence": 0.9}, schema) is False
    assert provider._matches_schema({"doc_class": "合同", "confidence": 1.5}, schema) is False
    assert provider._matches_schema({"doc_class": "合同"}, schema) is False


# ---------------------------------------------------------------- 预算护栏


def test_budget_guard_charges_real_usage_and_blocks_when_exceeded(monkeypatch: pytest.MonkeyPatch) -> None:
    """预算内按真实 usage 结算；token 超限后拒绝发起新调用并标记超支。"""
    from app.runtime.budget import BudgetGuard, budget_context, reset_budget
    from app.engines.llm import provider

    calls: list[dict[str, Any]] = []

    def fake_post(payload: dict[str, Any]) -> dict[str, Any]:
        calls.append(payload)
        return {
            "choices": [{"message": {"content": "{}"}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 50},
        }

    monkeypatch.setattr(provider, "_post", fake_post)
    monkeypatch.setattr(provider, "available", lambda: True)
    guard = BudgetGuard(max_tokens=200, max_cost=10.0)
    token = budget_context(guard)
    try:
        messages = [{"role": "user", "content": "甲方乙方合同"}]
        assert provider.chat(messages, max_tokens=80) == "{}"
        assert len(calls) == 1
        assert guard.used_tokens == 150
        assert guard.calls == 1

        # 第二次报价 150 token，累计会到 300 > 200，应拒绝且不发起调用。
        # chat 抛错由 contract_risk_analysis 的 try/except 捕获降级。
        with pytest.raises(RuntimeError, match="预算"):
            provider.chat(messages, max_tokens=80)
        assert len(calls) == 1
        assert guard.blocked_calls == 1
        assert guard.exceeded is True
    finally:
        reset_budget(token)


def test_budget_guard_blocks_on_cost_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """金额上限独立于 token 生效，超限时 function call 返回 None 触发降级。"""
    from app.runtime.budget import BudgetGuard, budget_context, reset_budget
    from app.engines.llm import provider

    monkeypatch.setattr(provider, "available", lambda: True)
    guard = BudgetGuard(max_tokens=0, max_cost=0.000001)
    token = budget_context(guard)
    try:
        result = provider.chat_function_call(
            name="set_document_type",
            description="判类型",
            parameters={"type": "object", "properties": {}, "required": []},
            messages=[{"role": "user", "content": "一段很长的合同正文" * 20}],
        )
        assert result is None
        assert guard.calls == 0
        assert guard.exceeded is True
    finally:
        reset_budget(token)


def test_budget_restore_survives_checkpoint() -> None:
    """账本从 checkpoint 恢复：崩溃重跑不会把已花 token 清零。"""
    from app.runtime.budget import BudgetGuard

    guard = from_agent_options(1000, 1.0)
    guard.used_tokens = 600
    guard.used_cost = 0.3
    guard.calls = 4
    snapshot = guard.snapshot()

    revived = from_agent_options(1000, 1.0)
    revived.restore(snapshot)
    assert (revived.used_tokens, revived.calls) == (600, 4)
    assert revived.used_cost == 0.3
    # 上限以当前配置为准，而非旧快照
    revived.restore({"max_tokens": 100, "used_tokens": 600})
    assert revived.max_tokens == 1000


def test_agent_options_budget_config_priority() -> None:
    """任务级 budget 覆盖全局；非法值退回默认而非崩溃。"""
    from app.runtime.agent_policy import AgentOptions

    task = AgentOptions.from_config({"agent": {"budget": {"max_tokens": 500, "max_cost": 0.25}}})
    assert task.max_tokens == 500
    assert task.max_cost == 0.25

    invalid = AgentOptions.from_config({"agent": {"budget": {"max_tokens": "x", "max_cost": "y"}}})
    from app.core.config import settings

    assert invalid.max_tokens == settings.agent_max_tokens
    assert invalid.max_cost == settings.agent_max_cost


# ---------------------------------------------------------------- 错误脱敏


def test_sanitize_error_hides_sensitive_payload() -> None:
    err = RuntimeError("客户身份证 110101199001011234 合同金额 999999 上传失败\n堆栈...")
    safe = sanitize_error(err)
    assert "110101199001011234" not in safe
    assert "\n" not in safe
    assert safe == "RuntimeError"


def test_sanitize_error_keeps_short_structural_message() -> None:
    assert sanitize_error(ValueError("未知步骤类型：foo")) == "ValueError: 未知步骤类型：foo"


# ---------------------------------------------------------------- 计费幂等（失败不收费）


@pytest.mark.asyncio
async def test_failed_retries_are_free_and_success_is_billed_once() -> None:
    """失败重试不向用户收费；同一 run 的成功只记一笔费用。"""
    async with SessionLocal() as session:
        user = User(email=f"bill_{uuid.uuid4().hex[:8]}@example.com", password_hash="x", role="doc_engineer")
        session.add(user)
        await session.flush()
        run = PipelineRun(
            id=uuid.uuid4(),
            user_id=user.id,
            task_type="extract",
            status=RunStatus.FAILED.value,
            plan={"nodes": []},
            checkpoint={"page_count": 10, "meta": {"ocr_pages": 4}},
            config={},
        )
        session.add(run)
        await session.commit()

        # 第一次执行失败：只留审计记录，cost=0
        assert await result_service.record_usage_once(
            session, user=user, run=run, success=False, pages=0
        ) is True
        await session.commit()

        # resume 后再次失败、同一轮重复投递：幂等键固定，不再产生新记录
        for _ in range(2):
            assert await result_service.record_usage_once(
                session, user=user, run=run, success=False, pages=0
            ) is False
            await session.commit()

        # 最终成功交付：记一笔真实费用
        assert await result_service.record_usage_once(
            session, user=user, run=run, success=True, pages=10, cost=1.5
        ) is True
        await session.commit()

        # 成功后重复投递：不再二次扣费
        assert await result_service.record_usage_once(
            session, user=user, run=run, success=True, pages=10, cost=1.5
        ) is False
        await session.commit()

        rows = (
            (await session.execute(select(UsageEvent).where(UsageEvent.run_id == run.id)))
            .scalars()
            .all()
        )
        failed = [r for r in rows if r.kind == "failed"]
        succeeded = [r for r in rows if r.kind == "success"]
        assert len(failed) == 1 and float(failed[0].cost) == 0.0
        assert failed[0].event_key == f"run:{run.id}:failed"
        assert len(succeeded) == 1 and float(succeeded[0].cost) == 1.5
        assert succeeded[0].event_key == f"run:{run.id}:success"

        # 用户账单只累加成功费用，失败仅计审计计数
        from app.db.models import ProcessingUsage

        usage = (
            await session.execute(select(ProcessingUsage).where(ProcessingUsage.user_id == user.id))
        ).scalar_one()
        assert round(usage.cost, 4) == 1.5
        assert usage.failed_count == 1
        assert usage.success_count == 1
