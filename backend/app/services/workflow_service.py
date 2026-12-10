"""工作流编排、执行与定时任务（DW-01 / DW-02 / DW-04 / DW-05）。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from croniter import croniter
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import NotFoundError, ValidationError_
from app.core.logging import get_logger
from app.core.security.net import UnsafeUrlError, validate_public_http_url
from app.db.models import (
    DocumentStatus,
    RunStatus,
    ScheduledJob,
    Template,
    User,
    Workflow,
    WorkflowRun,
)
from app.db.session import SessionLocal
from app.services import audit_service, doc_service, run_service

logger = get_logger(__name__)

VALID_STEPS = {"parse", "ocr", "extract", "generate"}
STEP_LABELS = {"parse": "解析", "ocr": "OCR 识别", "extract": "信息提取", "generate": "文档生成"}


# ------------------------------------------------------------------ 工作流 CRUD
def _normalize_steps(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for index, step in enumerate(steps or []):
        step_type = (step.get("type") or "").lower()
        if step_type not in VALID_STEPS:
            raise ValidationError_(f"不支持的步骤类型：{step_type}")
        normalized.append(
            {
                "id": step.get("id") or f"s{index + 1}",
                "type": step_type,
                "name": step.get("name") or STEP_LABELS[step_type],
                "config": step.get("config") or {},
            }
        )
    if not normalized:
        raise ValidationError_("工作流至少需要一个步骤")
    return normalized


async def create_workflow(
    session: AsyncSession,
    user: User,
    *,
    name: str,
    description: str = "",
    steps: list[dict[str, Any]] | None = None,
    ip: str = "",
) -> Workflow:
    normalized = _normalize_steps(steps or [])
    workflow = Workflow(user_id=user.id, name=name[:100], description=description[:255], steps=normalized)
    session.add(workflow)
    await session.flush()
    await audit_service.log(
        session, action="workflow.create", user_id=user.id, resource_type="workflow",
        resource_id=str(workflow.id), ip=ip, detail={"name": name, "steps": [s["type"] for s in normalized]},
    )
    return workflow


async def list_workflows(session: AsyncSession, user: User, *, page: int = 1, size: int = 20) -> tuple[list[Workflow], int]:
    stmt = select(Workflow).where(Workflow.user_id == user.id)
    total = int(await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    stmt = stmt.order_by(Workflow.created_at.desc()).offset((page - 1) * size).limit(size)
    return list((await session.execute(stmt)).scalars().all()), total


async def get_workflow(session: AsyncSession, user: User, workflow_id: uuid.UUID) -> Workflow:
    workflow = await session.get(Workflow, workflow_id)
    if not workflow or workflow.user_id != user.id:
        raise NotFoundError("工作流不存在")
    return workflow


async def update_workflow(
    session: AsyncSession,
    user: User,
    workflow_id: uuid.UUID,
    *,
    name: str | None = None,
    description: str | None = None,
    steps: list[dict[str, Any]] | None = None,
    is_active: bool | None = None,
    ip: str = "",
) -> Workflow:
    workflow = await get_workflow(session, user, workflow_id)
    if name:
        workflow.name = name[:100]
    if description is not None:
        workflow.description = description[:255]
    if steps is not None:
        workflow.steps = _normalize_steps(steps)
    if is_active is not None:
        workflow.is_active = is_active
    await session.flush()
    await audit_service.log(
        session, action="workflow.update", user_id=user.id, resource_type="workflow",
        resource_id=str(workflow.id), ip=ip,
    )
    return workflow


# ------------------------------------------------------------------ 运行
async def start_run(
    session: AsyncSession,
    user: User,
    *,
    workflow_id: uuid.UUID,
    document_id: uuid.UUID,
    ip: str = "",
) -> WorkflowRun:
    workflow = await get_workflow(session, user, workflow_id)
    document = await doc_service.get_document(session, user, document_id)

    run = WorkflowRun(
        workflow_id=workflow.id,
        document_id=document.id,
        user_id=user.id,
        status=RunStatus.PENDING.value,
        steps_state=[
            {"id": step["id"], "type": step["type"], "name": step["name"], "status": "pending", "message": ""}
            for step in workflow.steps
        ],
    )
    session.add(run)
    workflow.run_count += 1
    document.status = DocumentStatus.PENDING.value
    await session.flush()
    try:
        pipeline_run = await run_service.create_run_for_workflow(session, run, workflow, document)
    except ValueError as exc:
        raise ValidationError_(str(exc)) from exc
    run._pipeline_run_id = pipeline_run.id
    await audit_service.log(
        session, action="workflow.run_start", user_id=user.id, resource_type="workflow_run",
        resource_id=str(run.id), ip=ip, detail={"workflow": workflow.name, "document": document.filename},
    )
    return run


def dispatch_run(run_id: uuid.UUID | str) -> None:
    run_service.dispatch_run(uuid.UUID(str(run_id)))


def _persist_steps(run: WorkflowRun, state: list[dict[str, Any]]) -> None:
    """JSON 列需显式标记变更，否则 SQLAlchemy 无法感知列表内 dict 的原地修改。"""
    from sqlalchemy.orm.attributes import flag_modified

    run.steps_state = [dict(item) for item in state]
    flag_modified(run, "steps_state")


async def _resolve_step_templates(session: AsyncSession, steps: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    templates: dict[str, dict[str, Any]] = {}
    for step in steps:
        if step["type"] != "generate":
            continue
        template_id = (step.get("config") or {}).get("template_id")
        if not template_id:
            continue
        try:
            template = await session.get(Template, uuid.UUID(str(template_id)))
        except ValueError:
            continue
        if template and template.is_active:
            templates[step["id"]] = {
                "id": template.id,
                "name": template.name,
                "type": template.type,
                "content": template.content,
                "structure": template.structure,
            }
    return templates


async def _notify_run_failure(run: WorkflowRun | None, message: str) -> None:
    if not settings.alert_webhook_url or not run:
        return
    try:
        import httpx

        async with httpx.AsyncClient(timeout=5) as client:
            await client.post(
                settings.alert_webhook_url,
                json={"type": "workflow_failed", "run_id": str(run.id), "error": message[:300]},
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("workflow failure webhook failed: %s", exc)


async def list_runs(
    session: AsyncSession,
    user: User,
    *,
    workflow_id: uuid.UUID | None = None,
    page: int = 1,
    size: int = 20,
) -> tuple[list[WorkflowRun], int]:
    stmt = select(WorkflowRun).where(WorkflowRun.user_id == user.id)
    if workflow_id:
        stmt = stmt.where(WorkflowRun.workflow_id == workflow_id)
    total = int(await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    stmt = stmt.order_by(WorkflowRun.created_at.desc()).offset((page - 1) * size).limit(size)
    return list((await session.execute(stmt)).scalars().all()), total


async def get_run(session: AsyncSession, user: User, run_id: uuid.UUID) -> WorkflowRun:
    run = await session.get(WorkflowRun, run_id)
    if not run or run.user_id != user.id:
        raise NotFoundError("运行记录不存在")
    return run


# ------------------------------------------------------------------ 定时任务
def _next_run(cron: str, base: datetime | None = None) -> datetime:
    try:
        return croniter(cron, base or datetime.now(UTC)).get_next(datetime)
    except Exception as exc:
        raise ValidationError_(f"cron 表达式非法：{cron}") from exc


def _safe_watch_dir(path: str) -> Path:
    target = Path(path).expanduser().resolve()
    root = Path(settings.local_storage_dir).resolve()
    inbox = (root / "inbox").resolve()
    if not (str(target) == str(inbox) or str(target).startswith(str(inbox) + "\\") or str(target).startswith(str(inbox) + "/")):
        raise ValidationError_(f"watch_dir 必须位于 {inbox} 目录之内，避免任意路径扫描")
    target.mkdir(parents=True, exist_ok=True)
    return target


async def create_job(
    session: AsyncSession,
    user: User,
    *,
    workflow_id: uuid.UUID,
    name: str,
    cron: str,
    watch_dir: str,
    webhook_url: str = "",
    is_active: bool = True,
) -> ScheduledJob:
    await get_workflow(session, user, workflow_id)
    _next_run(cron)
    target = _safe_watch_dir(watch_dir or str(Path(settings.local_storage_dir) / "inbox"))
    if webhook_url:
        try:
            webhook_url = validate_public_http_url(webhook_url)
        except UnsafeUrlError as exc:
            raise ValidationError_(str(exc)) from exc

    job = ScheduledJob(
        user_id=user.id,
        workflow_id=workflow_id,
        name=name[:100],
        cron=cron,
        watch_dir=str(target),
        webhook_url=webhook_url[:500],
        is_active=is_active,
        next_run_at=_next_run(cron),
    )
    session.add(job)
    await session.flush()
    await audit_service.log(
        session, action="schedule.create", user_id=user.id, resource_type="scheduled_job",
        resource_id=str(job.id), detail={"cron": cron, "watch_dir": str(target)},
    )
    return job


async def list_jobs(session: AsyncSession, user: User) -> list[ScheduledJob]:
    stmt = select(ScheduledJob).where(ScheduledJob.user_id == user.id).order_by(ScheduledJob.created_at.desc())
    return list((await session.execute(stmt)).scalars().all())


async def set_job_active(session: AsyncSession, user: User, job_id: uuid.UUID, is_active: bool) -> ScheduledJob:
    job = await session.get(ScheduledJob, job_id)
    if not job or job.user_id != user.id:
        raise NotFoundError("定时任务不存在")
    job.is_active = is_active
    if is_active:
        job.next_run_at = _next_run(job.cron)
    await session.flush()
    return job


async def poll_scheduled_jobs() -> int:
    """Celery Beat 每分钟调用：扫描到期任务 → 扫描目录 → 自动建文档 + 触发工作流。"""
    triggered = 0
    async with SessionLocal() as session:
        now = datetime.now(UTC)
        jobs = (
            await session.execute(
                select(ScheduledJob).where(
                    ScheduledJob.is_active.is_(True),
                    (ScheduledJob.next_run_at.is_(None)) | (ScheduledJob.next_run_at <= now),
                )
            )
        ).scalars().all()

        for job in jobs:
            status = "success"
            try:
                user = await session.get(User, job.user_id)
                if not user:
                    continue
                files = _scan_dir(Path(job.watch_dir))
                for path in files:
                    data = path.read_bytes()
                    document = await doc_service.upload_document(
                        session, user, filename=path.name, data=data, ip="scheduler"
                    )
                    run = await start_run(
                        session, user, workflow_id=job.workflow_id, document_id=document.id, ip="scheduler"
                    )
                    await session.commit()
                    dispatch_run(getattr(run, "_pipeline_run_id", run.id))
                    triggered += 1
                job.last_status = status
            except Exception as exc:  # noqa: BLE001
                logger.warning("scheduled job %s failed: %s", job.id, exc)
                job.last_status = f"failed: {str(exc)[:100]}"
                status = "failed"
            finally:
                job.last_run_at = datetime.now(UTC)
                job.next_run_at = _next_run(job.cron, datetime.now(UTC))
            await session.commit()

            if job.webhook_url and status != "success":
                try:
                    from app.core.security.net import post_webhook

                    await post_webhook(job.webhook_url, {"type": "schedule_failed", "job": job.name})
                except Exception:  # noqa: BLE001
                    pass
    return triggered


def _scan_dir(directory: Path, limit: int = 20) -> list[Path]:
    if not directory.exists():
        return []
    allowed = settings.allowed_ext_set
    files = [
        p
        for p in sorted(directory.iterdir(), key=lambda x: x.stat().st_mtime)
        if p.is_file() and p.suffix.lower().lstrip(".") in allowed
    ]
    return files[:limit]
