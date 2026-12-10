"""处理任务编排与执行（PO-01 分布式并行 / PO-03 优先级 / PO-04 限流 / DW-05 重试）。"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import NotFoundError, RateLimitError, ValidationError_
from app.core.infra.cache import cache
from app.core.logging import get_logger
from app.db.models import (
    Document,
    DocumentStatus,
    ProcessingTask,
    TaskStatus,
    Template,
    User,
)
from app.db.session import SessionLocal
from app.runtime.engine import PipelineEngine
from app.services import audit_service, run_service, usage_service

logger = get_logger(__name__)



def progress_key(task_id: uuid.UUID | str) -> str:
    return f"docbrain:task:{task_id}"


def queue_for_priority(priority: int) -> str:
    if priority <= 3:
        return "high"
    if priority <= 6:
        return "default"
    return "low"


async def publish_progress(
    task_id: uuid.UUID | str,
    *,
    status: str,
    progress: int,
    message: str = "",
    document_id: uuid.UUID | str | None = None,
) -> None:
    payload = {
        "task_id": str(task_id),
        "document_id": str(document_id) if document_id else None,
        "status": status,
        "progress": progress,
        "message": message,
        "ts": datetime.now(UTC).isoformat(),
    }
    cache.push_json(progress_key(task_id), payload, ex=3600)


def read_progress(task_id: uuid.UUID | str) -> dict[str, Any] | None:
    return cache.read_json(progress_key(task_id))


async def check_user_concurrency(session: AsyncSession, user_id: uuid.UUID) -> None:
    running = int(
        await session.scalar(
            select(func.count()).where(
                ProcessingTask.user_id == user_id,
                ProcessingTask.status.in_([TaskStatus.PENDING.value, TaskStatus.RUNNING.value]),
            )
        )
        or 0
    )
    if running >= settings.max_concurrent_tasks_per_user * 3:  # 排队上限放宽 3 倍
        raise RateLimitError("待处理任务过多，请稍后再提交")


async def create_task(
    session: AsyncSession,
    user: User,
    *,
    document_id: uuid.UUID,
    task_type: str = "full",
    template_id: uuid.UUID | None = None,
    priority: int = 5,
    config: dict[str, Any] | None = None,
    ip: str = "",
) -> ProcessingTask:
    if task_type == "generate" and not template_id:
        raise ValidationError_("generate 任务必须指定模板")

    document = await session.get(Document, document_id)
    if not document or document.deleted_at is not None:
        raise NotFoundError("文档不存在或已删除")
    if document.user_id != user.id:
        raise ValidationError_("只能处理自己上传的文档")

    if template_id:
        template = await session.get(Template, template_id)
        if not template or not template.is_active:
            raise NotFoundError("模板不存在或已停用")
        if template.user_id != user.id and user.role != "admin":
            raise ValidationError_("无权使用该模板")

    await check_user_concurrency(session, user.id)
    await usage_service.check_quota(session, user)

    task = ProcessingTask(
        document_id=document.id,
        template_id=template_id,
        user_id=user.id,
        task_type=task_type,
        priority=priority,
        status=TaskStatus.PENDING.value,
        config=config or {},
        input_data={"filename": document.filename, "task_type": task_type},
    )
    session.add(task)
    document.status = DocumentStatus.PENDING.value
    await session.flush()

    try:
        await run_service.create_run_for_task(session, task, document, config=config)
    except ValueError as exc:
        raise ValidationError_(str(exc)) from exc

    await audit_service.log(
        session,
        action="task.create",
        user_id=user.id,
        resource_type="task",
        resource_id=str(task.id),
        ip=ip,
        detail={"document_id": str(document.id), "task_type": task_type, "priority": priority},
    )
    await publish_progress(task.id, status="pending", progress=0, message="任务已创建", document_id=document.id)
    return task


async def list_tasks(
    session: AsyncSession,
    user: User,
    *,
    page: int = 1,
    size: int = 20,
    status: str = "",
    task_type: str = "",
    document_id: uuid.UUID | None = None,
    all_users: bool = False,
) -> tuple[list[ProcessingTask], int]:
    stmt = select(ProcessingTask)
    if not all_users:
        stmt = stmt.where(ProcessingTask.user_id == user.id)
    if status:
        stmt = stmt.where(ProcessingTask.status == status)
    if task_type:
        stmt = stmt.where(ProcessingTask.task_type == task_type)
    if document_id:
        stmt = stmt.where(ProcessingTask.document_id == document_id)
    total = int(await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    stmt = stmt.order_by(ProcessingTask.created_at.desc()).offset((page - 1) * size).limit(size)
    return list((await session.execute(stmt)).scalars().all()), total


async def get_task(session: AsyncSession, user: User, task_id: uuid.UUID, *, all_users: bool = False) -> ProcessingTask:
    task = await session.get(ProcessingTask, task_id)
    if not task:
        raise NotFoundError("任务不存在")
    if not all_users and task.user_id != user.id:
        raise NotFoundError("任务不存在")
    return task


# ------------------------------------------------------------------ 投递
def dispatch(task_id: uuid.UUID | str, priority: int = 5) -> None:
    """按 TASK_MODE 投递：Celery 队列（含优先级队列），或进程内后台执行。"""
    task_id = str(task_id)
    if settings.task_mode == "celery":
        from app.workers.celery_app import celery_app

        celery_app.send_task(
            "docbrain.process_task",
            args=[task_id],
            queue=queue_for_priority(priority),
        )
        logger.info("task %s dispatched to celery queue=%s", task_id, queue_for_priority(priority))
        return

    try:
        loop = asyncio.get_running_loop()
        loop.create_task(execute_task(uuid.UUID(task_id)))
        logger.info("task %s dispatched inline", task_id)
    except RuntimeError:  # 无事件循环（极少见）
        asyncio.run(execute_task(uuid.UUID(task_id)))


# ------------------------------------------------------------------ 执行
async def execute_task(task_id: uuid.UUID) -> None:
    """兼容旧 Celery 入口：解析到最新 PipelineRun 后交给新执行引擎。"""
    async with SessionLocal() as session:
        run = await run_service.get_or_create_run_for_task(session, task_id)
        run_id = run.id
    await PipelineEngine().execute(run_id)
