"""工作流编排 / 运行 / 监控 / 定时任务接口（DW-01 / DW-02 / DW-04）。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import client_ip, current_user
from app.db.models import User
from app.db.session import get_session
from app.schemas import (
    Page,
    RunCreateIn,
    RunOut,
    ScheduledJobCreateIn,
    ScheduledJobOut,
    WorkflowCreateIn,
    WorkflowOut,
    WorkflowUpdateIn,
)
from app.services import workflow_service

router = APIRouter(prefix="/workflows", tags=["工作流"])
schedule_router = APIRouter(prefix="/schedules", tags=["定时任务"])


@router.post("", response_model=WorkflowOut, summary="创建工作流（编排步骤）")
async def create_workflow(
    payload: WorkflowCreateIn,
    request: Request,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> WorkflowOut:
    workflow = await workflow_service.create_workflow(
        session,
        user,
        name=payload.name,
        description=payload.description,
        steps=[s.model_dump() for s in payload.steps],
        ip=client_ip(request),
    )
    await session.commit()
    return WorkflowOut.model_validate(workflow)


@router.get("", response_model=Page[WorkflowOut], summary="工作流列表")
async def list_workflows(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> Page[WorkflowOut]:
    rows, total = await workflow_service.list_workflows(session, user, page=page, size=size)
    pages = max(1, (total + size - 1) // size)
    return Page[WorkflowOut](
        items=[WorkflowOut.model_validate(w) for w in rows], total=total, page=page, size=size, pages=pages
    )


@router.get("/runs", response_model=Page[RunOut], summary="运行记录列表（DW-04 流程监控）")
async def list_runs(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    workflow_id: uuid.UUID | None = None,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> Page[RunOut]:
    rows, total = await workflow_service.list_runs(session, user, workflow_id=workflow_id, page=page, size=size)
    pages = max(1, (total + size - 1) // size)
    return Page[RunOut](
        items=[RunOut.model_validate(r) for r in rows], total=total, page=page, size=size, pages=pages
    )


@router.get("/runs/{run_id}", response_model=RunOut, summary="运行详情（步骤级状态）")
async def run_detail(
    run_id: uuid.UUID,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> RunOut:
    run = await workflow_service.get_run(session, user, run_id)
    return RunOut.model_validate(run)


@router.get("/{workflow_id}", response_model=WorkflowOut, summary="工作流详情")
async def workflow_detail(
    workflow_id: uuid.UUID,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> WorkflowOut:
    workflow = await workflow_service.get_workflow(session, user, workflow_id)
    return WorkflowOut.model_validate(workflow)


@router.patch("/{workflow_id}", response_model=WorkflowOut, summary="更新工作流（拖拽编排结果保存）")
async def update_workflow(
    workflow_id: uuid.UUID,
    payload: WorkflowUpdateIn,
    request: Request,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> WorkflowOut:
    workflow = await workflow_service.update_workflow(
        session,
        user,
        workflow_id,
        name=payload.name,
        description=payload.description,
        steps=[s.model_dump() for s in payload.steps] if payload.steps is not None else None,
        is_active=payload.is_active,
        ip=client_ip(request),
    )
    await session.commit()
    return WorkflowOut.model_validate(workflow)


@router.post("/{workflow_id}/run", summary="运行工作流")
async def run_workflow(
    workflow_id: uuid.UUID,
    payload: RunCreateIn,
    request: Request,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    run = await workflow_service.start_run(
        session, user, workflow_id=workflow_id, document_id=payload.document_id, ip=client_ip(request)
    )
    await session.commit()
    workflow_service.dispatch_run(getattr(run, "_pipeline_run_id", run.id))
    return {"run_id": str(run.id), "pipeline_run_id": str(getattr(run, "_pipeline_run_id", "")), "message": "工作流已开始执行"}


# ------------------------------------------------------------------ 定时任务
@schedule_router.post("", response_model=ScheduledJobOut, summary="创建定时任务（DW-02）")
async def create_job(
    payload: ScheduledJobCreateIn,
    request: Request,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> ScheduledJobOut:
    job = await workflow_service.create_job(
        session,
        user,
        workflow_id=payload.workflow_id,
        name=payload.name,
        cron=payload.cron,
        watch_dir=payload.watch_dir,
        webhook_url=payload.webhook_url,
        is_active=payload.is_active,
    )
    await session.commit()
    return ScheduledJobOut.model_validate(job)


@schedule_router.get("", response_model=list[ScheduledJobOut], summary="定时任务列表")
async def list_jobs(
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> list[ScheduledJobOut]:
    jobs = await workflow_service.list_jobs(session, user)
    return [ScheduledJobOut.model_validate(j) for j in jobs]


@schedule_router.patch("/{job_id}", response_model=ScheduledJobOut, summary="启停定时任务")
async def toggle_job(
    job_id: uuid.UUID,
    is_active: bool = Query(...),
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> ScheduledJobOut:
    job = await workflow_service.set_job_active(session, user, job_id, is_active)
    await session.commit()
    return ScheduledJobOut.model_validate(job)


@schedule_router.post("/poll", summary="手动触发一次调度轮询（调试用）")
async def trigger_poll(user: User = Depends(current_user)) -> dict:
    triggered = await workflow_service.poll_scheduled_jobs()
    return {"triggered": triggered}
