"""持久化执行引擎：静态计划、条件路由、步骤重试、checkpoint 与恢复。"""

from __future__ import annotations

import asyncio
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import sanitize_error
from app.core.infra.storage import StorageError, storage
from app.core.logging import get_logger, trace_context
from app.db.models import (
    Document,
    DocumentStatus,
    PipelineRun,
    PipelineStep,
    ProcessingTask,
    RunStatus,
    StepStatus,
    TaskStatus,
    User,
    WorkflowRun,
)
from app.db.session import SessionLocal
from app.runtime.agent_policy import (
    AgentOptions,
    bump_review_round,
    review_rounds,
    should_rollback,
)
from app.runtime.budget import (
    BudgetGuard,
    budget_context,
    current_budget,
    from_agent_options,
    reset_budget,
)
from app.runtime.context import (
    PipelineContext,
    fork_context,
    merge_context,
    restore_from_snapshot,
    serialize_context,
)
from app.runtime.events import append_event
from app.runtime.plan import ExecutionPlan, PlanNode
from app.runtime.stages import StageExecutor
from app.runtime.status import (
    TERMINAL_RUN_STATUSES,
    TERMINAL_STEP_STATUSES,
    lease_heartbeat,
    new_owner,
    release_lease,
    try_acquire_lease,
)
from app.services import result_service, run_service

logger = get_logger(__name__)


class PipelineEngine:
    async def execute(self, run_id: uuid.UUID) -> None:
        """租约生命周期：抢占 → 心跳 → 执行 → 释放。

        并发安全的关键：抢占是带 WHERE 的原子 UPDATE，心跳证明执行者存活。
        只有租约过期（僵尸）时其他 worker 才能接管，杜绝双执行者同时双写。
        """
        owner = new_owner()
        heartbeat: asyncio.Task[None] | None = None
        budget_token = None
        try:
            async with SessionLocal() as session:
                with trace_context(run_id=str(run_id)):
                    try:
                        run = await session.get(PipelineRun, run_id)
                        if not run or run.status in TERMINAL_RUN_STATUSES:
                            return
                        if not await try_acquire_lease(session, run, owner):
                            logger.info("pipeline run %s lease held by another worker, skip", run_id)
                            return
                        await session.commit()
                        heartbeat = asyncio.create_task(lease_heartbeat(run_id, owner))
                        options = AgentOptions.from_config(run.config)
                        guard = from_agent_options(options.max_tokens, options.max_cost)
                        budget_token = budget_context(guard)
                        await self._execute(session, run_id, owner)
                    except Exception as exc:  # noqa: BLE001
                        logger.exception("pipeline run %s crashed", run_id)
                        await session.rollback()
                        run = await session.get(PipelineRun, run_id)
                        if run and run.status not in TERMINAL_RUN_STATUSES and run.lease_owner == owner:
                            await self._fail_run(session, run, f"执行器异常：{type(exc).__name__}", retryable=True)
        finally:
            if budget_token is not None:
                reset_budget(budget_token)
            if heartbeat and not heartbeat.done():
                heartbeat.cancel()
                try:
                    await heartbeat
                except asyncio.CancelledError:
                    pass
            # 用独立事务释放，避免复用可能已回滚的 session 状态
            try:
                async with SessionLocal() as release_session:
                    await release_lease(release_session, run_id, owner)
            except Exception as exc:  # noqa: BLE001
                logger.warning("release lease failed for run %s: %s", run_id, exc)

    async def _execute(self, session: AsyncSession, run_id: uuid.UUID, owner: str) -> None:
        run = await session.get(PipelineRun, run_id)
        if not run or run.status in TERMINAL_RUN_STATUSES:
            return
        # 每个步骤边界校验租约归属：若心跳期间被接管，立即让出，
        # 防止旧执行者继续写 checkpoint / 生成重复版本。
        if run.lease_owner != owner:
            logger.info("pipeline run %s lease no longer owned by %s, yield", run_id, owner)
            return
        deadline = time.monotonic() + settings.pipeline_max_seconds
        if not run.document_id:
            await self._fail_run(session, run, "执行记录缺少文档", retryable=False)
            return

        document = await session.get(Document, run.document_id)
        task = await session.get(ProcessingTask, run.task_id) if run.task_id else None
        user = await session.get(User, run.user_id)
        workflow_run = await session.get(WorkflowRun, run.workflow_run_id) if run.workflow_run_id else None
        if not document or not user:
            await self._fail_run(session, run, "文档或用户不存在", retryable=False)
            return

        plan = ExecutionPlan.from_dict(run.plan)
        if not plan.nodes:
            await self._fail_run(session, run, "执行计划为空", retryable=False)
            return

        step_map = await _ensure_steps(session, run, plan)
        templates = await _load_templates(session, run, plan)

        run.status = RunStatus.RUNNING.value
        run.started_at = run.started_at or datetime.now(UTC)
        run.finished_at = None
        run.error_message = ""
        document.status = DocumentStatus.PROCESSING.value
        if task:
            task.status = TaskStatus.RUNNING.value
            task.started_at = task.started_at or datetime.now(UTC)
        if workflow_run:
            workflow_run.status = RunStatus.RUNNING.value
            workflow_run.started_at = workflow_run.started_at or datetime.now(UTC)
        await append_event(session, run.id, "run.started", {"task_type": run.task_type})
        await session.commit()

        try:
            raw = await asyncio.to_thread(storage.get_bytes, document.file_path)
        except StorageError as exc:
            await self._fail_run(session, run, f"读取文档失败：{exc}", retryable=False)
            return

        ctx: PipelineContext = restore_from_snapshot(
            run.checkpoint,
            filename=document.filename,
            file_bytes=raw,
            config=run.config,
            pipeline_version=run.pipeline_version,
        )
        # 预算账本随 checkpoint 持久化：崩溃恢复/回退重跑时接着计数，
        # 不能因为换了一次执行就把已花的 token 清零（否则护栏可被绕过）。
        guard = current_budget()
        if guard is not None:
            guard.restore((ctx.meta or {}).get("llm_budget"))
        data = (run.config or {}).get("data") if isinstance(run.config, dict) else None
        executor = StageExecutor(
            template=templates.get("generate"),
            templates=templates,
            data=data if isinstance(data, dict) else {},
            rules=list((run.config or {}).get("rules") or []),
            started_monotonic=time.monotonic(),
        )

        # Agent 闭环：评审不通过时回退重跑（最多 max_review_rounds 轮）。
        # 用 while 包住 for，是因为回退需要把游标退回到已执行过的步骤；
        # passes_left 与 max_review_rounds 派生，兜底上限与策略层保持单一来源。
        options = AgentOptions.from_config(run.config)
        # +1：最后一次循环用于让 should_rollback 达到 rounds==max 后强制放行，
        # 而不是被这里提前截断成"超出安全上限"的失败。
        passes_left = max(1, options.max_review_rounds + 1)
        while passes_left > 0:
            passes_left -= 1
            rollback_target: str | None = None

            for index, node in enumerate(plan.nodes):
                await session.refresh(run)
                if run.status == RunStatus.CANCELLED.value:
                    await _sync_workflow_steps(session, run, plan, step_map, workflow_run)
                    await session.commit()
                    return
                if run.lease_owner != owner:
                    logger.info("run %s lease lost mid-flight, yield before step %s", run.id, node.key)
                    return
                if time.monotonic() > deadline:
                    await self._fail_run(
                        session, run, f"执行超出全局时限（>{settings.pipeline_max_seconds}s）", retryable=False
                    )
                    return

                step = step_map[node.key]
                if step.status in TERMINAL_STEP_STATUSES:
                    continue
                if step.status == StepStatus.RUNNING.value:
                    step.status = StepStatus.PENDING.value
                    step.started_at = None
                if not _dependencies_done(node, step_map):
                    await self._fail_run(session, run, f"步骤 {node.key} 的前置步骤未完成", retryable=False)
                    return
                if not _condition_met(node, ctx, templates):
                    step.status = StepStatus.SKIPPED.value
                    step.finished_at = datetime.now(UTC)
                    step.output_data = {"skipped": True, "reason": node.condition.get("kind", "condition")}
                    run.progress = _progress(index + 1, len(plan.nodes))
                    await append_event(
                        session,
                        run.id,
                        "step.skipped",
                        {"step": node.key, "name": node.name, "progress": run.progress},
                    )
                    await _sync_workflow_steps(session, run, plan, step_map, workflow_run)
                    await session.commit()
                    continue

                ok = await _run_step(
                    session,
                    run=run,
                    document=document,
                    task=task,
                    workflow_run=workflow_run,
                    plan=plan,
                    node=node,
                    index=index,
                    step=step,
                    ctx=ctx,
                    executor=executor,
                    owner=owner,
                )
                if not ok:
                    return

                if node.step_type == "review":
                    rollback_target = await _maybe_rollback(session, run, plan, step_map, step, ctx)
                    if rollback_target:
                        await _sync_workflow_steps(session, run, plan, step_map, workflow_run)
                        await session.commit()
                        logger.info("run %s review 未通过，回退到步骤 %s", run.id, rollback_target)
                        break

            if rollback_target:
                # 关键：回退只改 run.checkpoint 还不够——同一进程内的 ctx 仍是
                # 第一轮被判不合格的脏状态。必须用新 checkpoint 重建 ctx，
                # 使"进程内回退"与"崩溃后恢复"两条路径语义完全一致。
                ctx = restore_from_snapshot(
                    run.checkpoint,
                    filename=document.filename,
                    file_bytes=raw,
                    config=run.config,
                    pipeline_version=run.pipeline_version,
                )
                continue

            await _finalize(
                session,
                run=run,
                document=document,
                task=task,
                workflow_run=workflow_run,
                plan=plan,
                step_map=step_map,
                ctx=ctx,
            )
            return

        await self._fail_run(session, run, "评审回退轮次超出安全上限", retryable=False)

    async def _fail_run(
        self,
        session: AsyncSession,
        run: PipelineRun,
        message: str,
        *,
        retryable: bool,
    ) -> None:
        run.status = RunStatus.FAILED.value
        run.error_message = message[:2000]
        run.current_step = ""
        run.finished_at = datetime.now(UTC)
        document = await session.get(Document, run.document_id) if run.document_id else None
        task = await session.get(ProcessingTask, run.task_id) if run.task_id else None
        user = await session.get(User, run.user_id)
        workflow_run = await session.get(WorkflowRun, run.workflow_run_id) if run.workflow_run_id else None
        if document:
            document.status = DocumentStatus.FAILED.value
            document.meta = {**(document.meta or {}), "error": message[:500]}
        if task:
            task.status = TaskStatus.FAILED.value
            task.error_message = message[:2000]
            task.finished_at = run.finished_at
            task.retry_count = max(task.retry_count, _max_attempts(run))
        if workflow_run:
            workflow_run.status = RunStatus.FAILED.value
            workflow_run.error_message = message[:1000]
            workflow_run.finished_at = run.finished_at
        if user:
            # 失败不向用户收费：失败前的重试/解析/OCR 消耗属于平台侧问题。
            # 固定 event_key=run:{id}:failed 保证多次失败重试只留一条审计记录，
            # 且 cost=0；用户只为最终成功交付的结果付一次费（success 事件）。
            await result_service.record_usage_once(
                session, user=user, run=run, success=False, pages=0, ip=""
            )
        await append_event(
            session,
            run.id,
            "run.failed",
            {"error": message[:500], "retryable": retryable},
        )
        await session.commit()
        await _notify_failure(run, message)
        logger.warning("pipeline run %s failed: %s", run.id, message)


async def _maybe_rollback(
    session: AsyncSession,
    run: PipelineRun,
    plan: ExecutionPlan,
    step_map: dict[str, PipelineStep],
    step: PipelineStep,
    ctx: PipelineContext,
) -> str | None:
    """评审步骤执行完后调用：不通过则重置目标步骤及下游，返回回退目标。

    设计约束：
    - 只在 review 步骤上触发，业务节点不会被"评审"干扰；
    - 回退轮次记在 run.config.agent_state.review_rounds，随 run 持久化，跨进程恢复也生效；
    - 达到上限后不再回退，标记 forced=True 放行，避免拖死整条任务。
    """
    summary = (step.output_data or {}).get("summary")
    if not isinstance(summary, dict) or summary.get("passed") is not False:
        return None

    options = AgentOptions.from_config(run.config)
    rounds = review_rounds(run.config)
    target = should_rollback(summary, rounds, options)

    if not target:
        forced = {
            **summary,
            "passed": True,
            "forced": True,
            "reason": (
                f"评审未通过，但已达回退上限（{rounds}/{options.max_review_rounds}），强制放行"
            ),
        }
        step.output_data = {**step.output_data, "summary": forced}
        # 降级交付必须让用户看见：ctx.warnings 会随 checkpoint 落库，并写进
        # document.meta / task.output_data.warnings，前端可提示"建议人工复核"。
        ctx.warn(forced["reason"] + "，结果为降级交付，建议人工复核")
        await append_event(session, run.id, "review.forced", {"step": step.step_key, "rounds": rounds})
        return None

    # 顺序很重要：先取回退点之前最近的成功快照，再重置（重置会清空下游 checkpoint）
    run.checkpoint = run_service.checkpoint_before(plan, step_map, target)
    _reset_steps(plan, step_map, target)
    run.config = bump_review_round(run.config)
    run.result_file_path = ""
    await append_event(
        session,
        run.id,
        "review.rollback",
        {
            "from": step.step_key,
            "to": target,
            "round": rounds + 1,
            "max_rounds": options.max_review_rounds,
            "reason": str(summary.get("reason") or "")[:200],
        },
    )
    return target


def _reset_steps(plan: ExecutionPlan, step_map: dict[str, PipelineStep], key: str) -> None:
    """重置目标步骤及其传递下游为 pending，等待重新执行。"""
    for step_key in {key} | plan.downstream_keys(key):
        step = step_map.get(step_key)
        if not step:
            continue
        step.status = StepStatus.PENDING.value
        step.attempts = 0
        step.error_message = ""
        step.output_data = {}
        step.checkpoint = {}
        step.started_at = None
        step.finished_at = None


async def _run_step(
    session: AsyncSession,
    *,
    run: PipelineRun,
    document: Document,
    task: ProcessingTask | None,
    workflow_run: WorkflowRun | None,
    plan: ExecutionPlan,
    node: PlanNode,
    index: int,
    step: PipelineStep,
    ctx: PipelineContext,
    executor: StageExecutor,
    owner: str,
) -> bool:
    trace = trace_context(step=node.key)
    trace.__enter__()
    try:
        return await _run_step_inner(
            session,
            run=run,
            document=document,
            task=task,
            workflow_run=workflow_run,
            plan=plan,
            node=node,
            index=index,
            step=step,
            ctx=ctx,
            executor=executor,
            owner=owner,
        )
    finally:
        trace.__exit__(None, None, None)


async def _run_step_inner(
    session: AsyncSession,
    *,
    run: PipelineRun,
    document: Document,
    task: ProcessingTask | None,
    workflow_run: WorkflowRun | None,
    plan: ExecutionPlan,
    node: PlanNode,
    index: int,
    step: PipelineStep,
    ctx: PipelineContext,
    executor: StageExecutor,
    owner: str,
) -> bool:
    run.current_step = node.name
    run.progress = _progress(index, len(plan.nodes))
    step.status = StepStatus.RUNNING.value
    step.started_at = datetime.now(UTC)
    step.error_message = ""
    await append_event(
        session,
        run.id,
        "step.started",
        {"step": node.key, "name": node.name, "attempt": step.attempts + 1, "progress": run.progress},
    )
    await session.commit()

    attempt = step.attempts
    while attempt < step.max_attempts:
        attempt += 1
        step.attempts = attempt
        started = time.monotonic()
        # 每次 attempt 在独立的 ctx 副本上执行：asyncio.to_thread 启动的线程
        # 无法被 wait_for 取消，超时后仍会写它手里的 ctx。若传主 ctx，
        # 后台线程会与下一次重试并发写同一对象，污染状态并放大副作用。
        work_ctx = fork_context(ctx)
        try:
            outcome = await asyncio.wait_for(
                asyncio.to_thread(executor.run, node, work_ctx),
                timeout=node.timeout_seconds,
            )
        except TimeoutError:
            # 丢弃 work_ctx：后台线程后续写入不影响主 ctx
            error = f"步骤超时（>{node.timeout_seconds}s）"
        except Exception as exc:  # noqa: BLE001
            logger.exception("step %s failed", node.key)
            error = sanitize_error(exc, limit=2000)
        else:
            # 只在成功时把副本状态提交回主 ctx
            merge_context(ctx, work_ctx)
            if node.step_type == "generate" and ctx.generated:
                result_path = await asyncio.to_thread(
                    result_service.store_generated, document.user_id, run.id, ctx
                )
                run.result_file_path = result_path
                ctx.meta["generated_file"] = result_path
                outcome.message = f"生成文件：{ctx.generated.get('filename', '')}"
            step.status = StepStatus.SUCCESS.value
            step.output_data = outcome.output
            step.duration_ms = int((time.monotonic() - started) * 1000)
            step.finished_at = datetime.now(UTC)
            step.error_message = ""
            # 预算账本写入快照：与步骤状态在同一事务落盘，恢复时接着计数。
            # 这里可能运行在与 _execute 不同的函数作用域，统一从 contextvar 取。
            step_guard = current_budget()
            if step_guard is not None:
                ctx.meta["llm_budget"] = step_guard.snapshot()
                if step_guard.exceeded and not ctx.meta.get("llm_budget_warned"):
                    ctx.warn("LLM 预算已达上限，后续决策降级为规则判定，结果可能不完整")
                    ctx.meta["llm_budget_warned"] = True
                    await append_event(
                        session,
                        run.id,
                        "agent.budget_exceeded",
                        step_guard.snapshot(),
                    )
            snapshot = serialize_context(ctx)
            step.checkpoint = snapshot
            run.checkpoint = snapshot
            run.progress = _progress(index + 1, len(plan.nodes))
            await append_event(
                session,
                run.id,
                "step.succeeded",
                {
                    "step": node.key,
                    "name": node.name,
                    "progress": run.progress,
                    "message": outcome.message,
                    "skipped": outcome.skipped,
                },
            )
            await _sync_workflow_steps(session, run, plan, {s.step_key: s for s in run.steps}, workflow_run)
            await session.commit()
            return True

        step.error_message = error[:2000]
        if task:
            task.retry_count = max(task.retry_count, attempt - 1)
        await append_event(
            session,
            run.id,
            "step.failed",
            {"step": node.key, "attempt": attempt, "error": error[:500], "will_retry": attempt < step.max_attempts},
        )
        if attempt < step.max_attempts:
            step.status = StepStatus.PENDING.value
            await session.commit()
            # 指数退避期间执行者可能已被接管或被取消，醒来后重新校验
            await asyncio.sleep(min(2**attempt, 10))
            await session.refresh(run)
            if run.status == RunStatus.CANCELLED.value or run.lease_owner != owner:
                return False
            step.status = StepStatus.RUNNING.value
            continue

        step.status = StepStatus.FAILED.value
        step.finished_at = datetime.now(UTC)
        await PipelineEngine()._fail_run(session, run, f"步骤 {node.name} 失败：{error}", retryable=True)
        return False
    return False


async def _finalize(
    session: AsyncSession,
    *,
    run: PipelineRun,
    document: Document,
    task: ProcessingTask | None,
    workflow_run: WorkflowRun | None,
    plan: ExecutionPlan,
    step_map: dict[str, PipelineStep],
    ctx: PipelineContext,
) -> None:
    result_service.apply_ctx_to_document(document, ctx, run_id=str(run.id))
    if run.result_file_path:
        ctx.meta["generated_file"] = run.result_file_path
    await result_service.create_document_version(
        session,
        document=document,
        run=run,
        ctx=ctx,
        result_file_path=run.result_file_path,
    )
    run.status = RunStatus.SUCCESS.value
    run.progress = 100
    run.current_step = ""
    run.error_message = ""
    run.finished_at = datetime.now(UTC)
    if task:
        task.status = TaskStatus.SUCCESS.value
        task.progress = 100
        task.result_file_path = run.result_file_path
        task.duration_ms = _duration_ms(run.started_at, run.finished_at)
        task.finished_at = run.finished_at
        task.output_data = {
            "doc_class": ctx.doc_class,
            "summary": ctx.summary,
            "keywords": ctx.keywords,
            "entity_count": len(ctx.entities),
            "table_count": len(ctx.tables),
            "page_count": ctx.page_count,
            "ocr_engine": ctx.meta.get("ocr_engine", ""),
            "ocr_confidence": ctx.meta.get("ocr_confidence"),
            "cost": ctx.cost,
            "warnings": ctx.warnings,
            "steps": [node.key for node in plan.nodes],
            "generated": "yes" if run.result_file_path else "",
            "version": "",
        }
    if workflow_run:
        workflow_run.status = RunStatus.SUCCESS.value
        workflow_run.current_step = ""
        workflow_run.finished_at = run.finished_at
    await _sync_workflow_steps(session, run, plan, step_map, workflow_run)
    user = await session.get(User, run.user_id)
    if user:
        total_cost = ctx.cost.get("total_cost", 0) if isinstance(ctx.cost, dict) else 0
        await result_service.record_usage_once(
            session,
            user=user,
            run=run,
            success=True,
            pages=ctx.page_count,
            cost=total_cost,
            ip="",
        )
    await append_event(
        session,
        run.id,
        "run.succeeded",
        {
            "progress": 100,
            "doc_class": ctx.doc_class,
            "cost": ctx.cost,
            "result_file_path": run.result_file_path,
        },
    )
    await session.commit()
    logger.info("pipeline run %s succeeded", run.id)


async def _ensure_steps(
    session: AsyncSession,
    run: PipelineRun,
    plan: ExecutionPlan,
) -> dict[str, PipelineStep]:
    existing = {step.step_key: step for step in run.steps}
    for index, node in enumerate(plan.nodes):
        if node.key in existing:
            continue
        step = PipelineStep(
            run_id=run.id,
            step_key=node.key,
            step_type=node.step_type,
            name=node.name,
            sequence=index,
            status=StepStatus.PENDING.value,
            max_attempts=node.max_attempts,
            condition=node.condition,
            config=node.config,
            input_data={"depends_on": list(node.depends_on)},
        )
        session.add(step)
        existing[node.key] = step
    await session.flush()
    return existing


async def _load_templates(
    session: AsyncSession,
    run: PipelineRun,
    plan: ExecutionPlan,
) -> dict[str, dict[str, Any]]:
    templates: dict[str, dict[str, Any]] = {}
    for node in plan.nodes:
        if node.step_type != "generate":
            continue
        template_id = run.template_id or node.config.get("template_id")
        payload = await run_service.load_template_payload(session, template_id)
        if payload:
            templates[node.key] = payload
    if templates and "generate" not in templates:
        templates["generate"] = next(iter(templates.values()))
    return templates


def _dependencies_done(node: PlanNode, step_map: dict[str, PipelineStep]) -> bool:
    return all(
        step_map[dep].status in TERMINAL_STEP_STATUSES
        for dep in node.depends_on
        if dep in step_map
    )


def _condition_met(
    node: PlanNode,
    ctx: PipelineContext,
    templates: dict[str, dict[str, Any]],
) -> bool:
    kind = (node.condition or {}).get("kind")
    if not kind:
        return True
    if kind == "ocr_required":
        return bool(ctx.meta.get("ocr_required"))
    if kind == "template_available":
        return bool(templates)
    raise ValueError(f"未知执行条件：{kind}")


def _progress(completed: int, total: int) -> int:
    if total <= 0:
        return 0
    return min(99, max(0, int(completed / total * 100)))


def _max_attempts(run: PipelineRun) -> int:
    return max((step.attempts for step in run.steps), default=0)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _duration_ms(started: datetime | None, finished: datetime | None) -> int:
    started = _as_utc(started)
    finished = _as_utc(finished)
    if not started or not finished:
        return 0
    return max(0, int((finished - started).total_seconds() * 1000))


async def _sync_workflow_steps(
    session: AsyncSession,
    run: PipelineRun,
    plan: ExecutionPlan,
    step_map: dict[str, PipelineStep],
    workflow_run: WorkflowRun | None,
) -> None:
    if not workflow_run:
        return
    state = []
    for node in plan.nodes:
        step = step_map.get(node.key)
        message = ""
        if step:
            message = step.error_message or str(step.output_data.get("message") or "")
        state.append(
            {
                "id": node.key,
                "type": node.step_type,
                "name": node.name,
                "status": step.status if step else StepStatus.PENDING.value,
                "message": message,
            }
        )
    workflow_run.steps_state = state
    workflow_run.current_step = run.current_step


async def _notify_failure(run: PipelineRun, message: str) -> None:
    from app.core.config import settings

    if not settings.alert_webhook_url:
        return
    try:
        from app.core.security.net import post_webhook

        await post_webhook(
            settings.alert_webhook_url,
            {"type": "pipeline_failed", "run_id": str(run.id), "error": message[:300]},
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("failure webhook failed: %s", exc)