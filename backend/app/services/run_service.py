"""统一 PipelineRun 的创建、恢复、重试、取消与模板/规则装载。"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import NotFoundError, ValidationError_
from app.db.models import (
    Document,
    DocumentStatus,
    ExtractionRule,
    PipelineRun,
    PipelineStep,
    ProcessingTask,
    RunStatus,
    StepStatus,
    TaskStatus,
    Template,
    User,
    Workflow,
    WorkflowRun,
)
from app.runtime.events import append_event
from app.runtime.plan import (
    PIPELINE_VERSION,
    ExecutionPlan,
    compile_task_plan,
    compile_workflow_plan,
    config_hash,
)
from app.runtime.status import TERMINAL_RUN_STATUSES, TERMINAL_STEP_STATUSES, is_stale


def queue_for_priority(priority: int) -> str:
    if priority <= 3:
        return "high"
    if priority <= 6:
        return "default"
    return "low"


async def load_active_rules(session: AsyncSession, user_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            select(ExtractionRule)
            .where(ExtractionRule.user_id == user_id, ExtractionRule.is_active.is_(True))
            .order_by(ExtractionRule.priority.asc(), ExtractionRule.created_at.asc())
            .limit(50)
        )
    ).scalars().all()
    return [
        {
            "name": row.name,
            "doc_class": row.doc_class,
            "pattern": row.pattern,
            "group": row.group_index,
            "flags": row.flags,
        }
        for row in rows
    ]


async def load_template_payload(session: AsyncSession, template_id: uuid.UUID | str | None) -> dict[str, Any] | None:
    if not template_id:
        return None
    try:
        template_uuid = template_id if isinstance(template_id, uuid.UUID) else uuid.UUID(str(template_id))
    except ValueError:
        raise ValidationError_("模板 ID 非法") from None
    template = await session.get(Template, template_uuid)
    if not template or not template.is_active:
        raise ValidationError_("模板不存在或已停用")
    return {
        "id": template.id,
        "name": template.name,
        "type": template.type,
        "content": template.content,
        "structure": template.structure,
        "variables": template.variables,
        "version": template.version,
    }


async def create_run_for_task(
    session: AsyncSession,
    task: ProcessingTask,
    document: Document,
    *,
    config: dict[str, Any] | None = None,
) -> PipelineRun:
    config = dict(config or task.config or {})
    plan = compile_task_plan(task.task_type, has_template=bool(task.template_id), config=config)
    rules = await load_active_rules(session, task.user_id)
    run = PipelineRun(
        task_id=task.id,
        document_id=document.id,
        template_id=task.template_id,
        user_id=task.user_id,
        task_type=task.task_type,
        status=RunStatus.PENDING.value,
        plan=plan.to_dict(),
        config={**config, "rules": rules},
        pipeline_version=PIPELINE_VERSION,
        config_hash=config_hash(plan=plan, config=config, template_id=str(task.template_id or "")),
        idempotency_key=config.get("idempotency_key"),
    )
    session.add(run)
    await session.flush()
    _materialize_steps(session, run, plan)
    await session.flush()
    return run


async def create_run_for_workflow(
    session: AsyncSession,
    workflow_run: WorkflowRun,
    workflow: Workflow,
    document: Document,
) -> PipelineRun:
    plan = compile_workflow_plan(list(workflow.steps or []))
    rules = await load_active_rules(session, workflow_run.user_id)
    run = PipelineRun(
        workflow_run_id=workflow_run.id,
        document_id=document.id,
        user_id=workflow_run.user_id,
        task_type="workflow",
        status=RunStatus.PENDING.value,
        plan=plan.to_dict(),
        config={"rules": rules},
        pipeline_version=PIPELINE_VERSION,
        config_hash=config_hash(plan=plan, config={}),
    )
    session.add(run)
    await session.flush()
    _materialize_steps(session, run, plan)
    await session.flush()
    return run


def _materialize_steps(session: AsyncSession, run: PipelineRun, plan: ExecutionPlan) -> None:
    for index, node in enumerate(plan.nodes):
        session.add(
            PipelineStep(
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
        )


async def latest_run_for_task(session: AsyncSession, task_id: uuid.UUID) -> PipelineRun | None:
    return (
        await session.execute(
            select(PipelineRun).where(PipelineRun.task_id == task_id).order_by(PipelineRun.created_at.desc()).limit(1)
        )
    ).scalar_one_or_none()


async def latest_run_for_document(session: AsyncSession, document_id: uuid.UUID) -> PipelineRun | None:
    return (
        await session.execute(
            select(PipelineRun)
            .where(PipelineRun.document_id == document_id)
            .order_by(PipelineRun.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def get_or_create_run_for_task(session: AsyncSession, task_id: uuid.UUID) -> PipelineRun:
    run = await latest_run_for_task(session, task_id)
    if run:
        return run
    task = await session.get(ProcessingTask, task_id)
    if not task or not task.document_id:
        raise NotFoundError("任务或文档不存在")
    document = await session.get(Document, task.document_id)
    if not document:
        raise NotFoundError("文档不存在")
    run = await create_run_for_task(session, task, document)
    await session.commit()
    return run


async def get_run_for_user(
    session: AsyncSession,
    user: User,
    run_id: uuid.UUID,
    *,
    all_users: bool = False,
) -> PipelineRun:
    run = await session.get(PipelineRun, run_id)
    if not run or (not all_users and run.user_id != user.id):
        raise NotFoundError("执行记录不存在")
    return run


async def list_runs(
    session: AsyncSession,
    user: User,
    *,
    page: int = 1,
    size: int = 20,
    task_id: uuid.UUID | None = None,
    workflow_run_id: uuid.UUID | None = None,
    document_id: uuid.UUID | None = None,
    status: str = "",
    all_users: bool = False,
) -> tuple[list[PipelineRun], int]:
    stmt = select(PipelineRun)
    if not all_users:
        stmt = stmt.where(PipelineRun.user_id == user.id)
    if task_id:
        stmt = stmt.where(PipelineRun.task_id == task_id)
    if workflow_run_id:
        stmt = stmt.where(PipelineRun.workflow_run_id == workflow_run_id)
    if document_id:
        stmt = stmt.where(PipelineRun.document_id == document_id)
    if status:
        stmt = stmt.where(PipelineRun.status == status)
    total = int(await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    stmt = stmt.order_by(PipelineRun.created_at.desc()).offset((page - 1) * size).limit(size)
    return list((await session.execute(stmt)).scalars().all()), total


async def resume_run(
    session: AsyncSession,
    user: User,
    run_id: uuid.UUID,
    *,
    ip: str = "",
) -> PipelineRun:
    run = await get_run_for_user(session, user, run_id)
    if run.status == RunStatus.RUNNING.value and not is_stale(run):
        raise ValidationError_("任务正在执行，无法恢复")
    plan = ExecutionPlan.from_dict(run.plan)
    step_map = {step.step_key: step for step in run.steps}
    target: PipelineStep | None = None
    for node in plan.nodes:
        step = step_map[node.key]
        if step.status not in TERMINAL_STEP_STATUSES:
            target = step
            break
    if target is None:
        raise ValidationError_("执行计划已全部完成，无需恢复")

    target.status = StepStatus.PENDING.value
    target.attempts = 0
    target.error_message = ""
    target.output_data = {}
    target.checkpoint = {}
    target.started_at = None
    target.finished_at = None
    run.checkpoint = checkpoint_before(plan, step_map, target.step_key)
    await _reset_downstream(plan, step_map, target.step_key)
    run.status = RunStatus.PENDING.value
    run.error_message = ""
    run.current_step = ""
    run.finished_at = None
    await _sync_queued_status(session, run)
    await append_event(session, run.id, "run.resumed", {"step": target.step_key, "ip": ip})
    await session.commit()
    dispatch_run(run.id)
    return run


async def retry_step(
    session: AsyncSession,
    user: User,
    run_id: uuid.UUID,
    step_key: str,
    *,
    ip: str = "",
) -> PipelineRun:
    run = await get_run_for_user(session, user, run_id)
    if run.status == RunStatus.RUNNING.value and not is_stale(run):
        raise ValidationError_("任务正在执行，无法重试步骤")
    plan = ExecutionPlan.from_dict(run.plan)
    step_map = {step.step_key: step for step in run.steps}
    step = step_map.get(step_key)
    if not step:
        raise NotFoundError("步骤不存在")
    step.status = StepStatus.PENDING.value
    step.attempts = 0
    step.error_message = ""
    step.output_data = {}
    step.checkpoint = {}
    step.started_at = None
    step.finished_at = None
    run.checkpoint = checkpoint_before(plan, step_map, step_key)
    await _reset_downstream(plan, step_map, step_key)
    run.status = RunStatus.PENDING.value
    run.error_message = ""
    run.current_step = ""
    step_index = next(index for index, node in enumerate(plan.nodes) if node.key == step_key)
    generate_index = next(
        (index for index, node in enumerate(plan.nodes) if node.step_type == "generate"),
        len(plan.nodes),
    )
    if step_index <= generate_index:
        run.result_file_path = ""
    run.finished_at = None
    await _sync_queued_status(session, run)
    await append_event(session, run.id, "step.requeued", {"step": step_key, "ip": ip})
    await session.commit()
    dispatch_run(run.id)
    return run


async def cancel_run(
    session: AsyncSession,
    user: User,
    run_id: uuid.UUID,
    *,
    ip: str = "",
) -> PipelineRun:
    run = await get_run_for_user(session, user, run_id)
    if run.status in TERMINAL_RUN_STATUSES:
        return run
    run.status = RunStatus.CANCELLED.value
    run.current_step = ""
    run.finished_at = datetime.now(UTC)
    for step in run.steps:
        if step.status in {StepStatus.PENDING.value, StepStatus.RUNNING.value}:
            step.status = StepStatus.CANCELLED.value
            step.finished_at = run.finished_at
    if run.task_id:
        task = await session.get(ProcessingTask, run.task_id)
        if task:
            task.status = TaskStatus.CANCELLED.value
            task.finished_at = run.finished_at
    if run.workflow_run_id:
        workflow_run = await session.get(WorkflowRun, run.workflow_run_id)
        if workflow_run:
            workflow_run.status = RunStatus.CANCELLED.value
            workflow_run.finished_at = run.finished_at
    if run.document_id:
        document = await session.get(Document, run.document_id)
        if document and document.status == DocumentStatus.PROCESSING.value:
            document.status = DocumentStatus.CANCELLED.value
    await append_event(session, run.id, "run.cancelled", {"ip": ip})
    await session.commit()
    return run


def checkpoint_before(plan: ExecutionPlan, step_map: dict[str, PipelineStep], step_key: str) -> dict[str, Any]:
    """取 step_key 之前最近一个成功步骤的 checkpoint。

    重跑某步前，把状态回滚到它前面的位置；找不到则回滚到空（从头算）。
    """
    previous: PipelineStep | None = None
    for node in plan.nodes:
        if node.key == step_key:
            break
        candidate = step_map[node.key]
        if candidate.status in TERMINAL_STEP_STATUSES and candidate.checkpoint:
            previous = candidate
    return dict(previous.checkpoint if previous else {})


async def _reset_downstream(plan: ExecutionPlan, step_map: dict[str, PipelineStep], step_key: str) -> None:
    for key in plan.downstream_keys(step_key):
        step = step_map[key]
        step.status = StepStatus.PENDING.value
        step.attempts = 0
        step.error_message = ""
        step.output_data = {}
        step.checkpoint = {}
        step.started_at = None
        step.finished_at = None


async def _sync_queued_status(session: AsyncSession, run: PipelineRun) -> None:
    if run.task_id:
        task = await session.get(ProcessingTask, run.task_id)
        if task:
            task.status = TaskStatus.PENDING.value
            task.progress = 0
            task.error_message = ""
    if run.workflow_run_id:
        workflow_run = await session.get(WorkflowRun, run.workflow_run_id)
        if workflow_run:
            workflow_run.status = RunStatus.PENDING.value
            workflow_run.error_message = ""
            workflow_run.finished_at = None
    if run.document_id:
        document = await session.get(Document, run.document_id)
        if document:
            document.status = DocumentStatus.PENDING.value


def dispatch_run(run_id: uuid.UUID, priority: int = 5) -> None:
    if settings.task_mode == "celery":
        from app.workers.celery_app import celery_app

        celery_app.send_task("docbrain.execute_run", args=[str(run_id)], queue=queue_for_priority(priority))
        return
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(_execute_inline(run_id))
    except RuntimeError:
        asyncio.run(_execute_inline(run_id))


async def _execute_inline(run_id: uuid.UUID) -> None:
    from app.runtime.engine import PipelineEngine

    await PipelineEngine().execute(run_id)