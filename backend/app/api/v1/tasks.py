"""处理任务接口（DP-05 进度 / DP-06 重试 / PO-03 优先级）。"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import client_ip, current_user
from app.api.v1.runs import run_sse_response
from app.core.errors import AppError, NotFoundError, ValidationError_
from app.core.infra.storage import StorageError, storage
from app.db.models import PipelineRun, ProcessingTask, TaskStatus, User
from app.db.session import get_session
from app.schemas import BatchTaskCreateIn, Page, PipelineRunOut, TaskCreateIn, TaskOut
from app.services import audit_service, process_service, run_service

router = APIRouter(prefix="/tasks", tags=["处理任务"])


@router.post("", response_model=TaskOut, summary="创建单个处理任务")
async def create_task(
    payload: TaskCreateIn,
    request: Request,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> TaskOut:
    task = await process_service.create_task(
        session,
        user,
        document_id=payload.document_id,
        task_type=payload.task_type,
        template_id=payload.template_id,
        priority=payload.priority,
        config=payload.config,
        ip=client_ip(request),
    )
    await session.commit()
    process_service.dispatch(task.id, task.priority)
    run = await run_service.latest_run_for_task(session, task.id)
    return TaskOut.model_validate(task).model_copy(update={"run_id": run.id if run else None})


@router.post("/batch", summary="批量处理（分布式并行，PO-01）")
async def create_batch(
    payload: BatchTaskCreateIn,
    request: Request,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    if not payload.document_ids:
        raise ValidationError_("document_ids 不能为空")
    tasks: list[ProcessingTask] = []
    errors: list[dict[str, str]] = []
    for document_id in payload.document_ids[:500]:
        try:
            task = await process_service.create_task(
                session,
                user,
                document_id=document_id,
                task_type=payload.task_type,
                template_id=payload.template_id,
                priority=payload.priority,
                config=payload.config,
                ip=client_ip(request),
            )
            tasks.append(task)
        except AppError as exc:
            errors.append({"document_id": str(document_id), "error": exc.message})
    await session.commit()
    for task in tasks:
        process_service.dispatch(task.id, task.priority)
    return {
        "task_ids": [str(t.id) for t in tasks],
        "created": len(tasks),
        "errors": errors,
    }


@router.get("", response_model=Page[TaskOut], summary="任务列表")
async def list_tasks(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    status: str = "",
    task_type: str = "",
    document_id: uuid.UUID | None = None,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> Page[TaskOut]:
    rows, total = await process_service.list_tasks(
        session, user, page=page, size=size, status=status, task_type=task_type, document_id=document_id
    )
    pages = max(1, (total + size - 1) // size)
    run_map = await _run_map(session, [row.id for row in rows])
    return Page[TaskOut](
        items=[
            TaskOut.model_validate(t).model_copy(update={"run_id": run_map.get(t.id)}) for t in rows
        ],
        total=total,
        page=page,
        size=size,
        pages=pages,
    )


@router.get("/{task_id}", response_model=TaskOut, summary="任务详情")
async def task_detail(
    task_id: uuid.UUID,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> TaskOut:
    task = await process_service.get_task(session, user, task_id)
    run = await run_service.latest_run_for_task(session, task.id)
    return TaskOut.model_validate(task).model_copy(update={"run_id": run.id if run else None})


@router.get("/{task_id}/events", summary="任务进度 SSE（DP-05）")
async def task_events(
    task_id: uuid.UUID,
    request: Request,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> StreamingResponse:
    task = await process_service.get_task(session, user, task_id)
    run = await run_service.latest_run_for_task(session, task.id)
    if run:
        return run_sse_response(run.id, after=0, last_event_id=request.headers.get("Last-Event-ID", ""))
    initial = {"task_id": str(task.id), "status": task.status, "progress": task.progress, "message": ""}

    async def stream():
        started = time.time()
        last = None
        yield f"data: {json.dumps(initial, ensure_ascii=False)}\n\n"
        while time.time() - started < 600:
            payload = process_service.read_progress(task.id)
            if payload is None:
                payload = initial
            if payload.get("status") in {"success", "failed"}:
                yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
                break
            if payload != last:
                yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
                last = payload
            else:
                yield ": keep-alive\n\n"
            await asyncio.sleep(1)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/{task_id}/retry", summary="失败任务重试（DP-06 / DW-05）")
async def retry_task(
    task_id: uuid.UUID,
    request: Request,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    task = await process_service.get_task(session, user, task_id)
    if task.status == TaskStatus.RUNNING.value:
        raise ValidationError_("任务执行中，无法重试")
    run = await run_service.latest_run_for_task(session, task.id)
    if run:
        run = await run_service.resume_run(session, user, run.id, ip=client_ip(request))
        return {
            "task_id": str(task.id),
            "run_id": str(run.id),
            "message": "已从失败/中断步骤恢复",
        }
    task.status = TaskStatus.PENDING.value
    task.error_message = ""
    task.progress = 0
    await audit_service.log(
        session, action="task.retry", user_id=user.id, resource_type="task",
        resource_id=str(task.id), ip=client_ip(request),
    )
    await session.commit()
    process_service.dispatch(task.id, task.priority)
    return {"task_id": str(task.id), "message": "已重新排队"}


@router.get("/{task_id}/run", response_model=PipelineRunOut, summary="任务最新执行记录")
async def task_run(
    task_id: uuid.UUID,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> PipelineRunOut:
    task = await process_service.get_task(session, user, task_id)
    run = await run_service.latest_run_for_task(session, task.id)
    if not run:
        raise NotFoundError("该任务还没有执行记录")
    return PipelineRunOut.model_validate(run)


@router.post("/{task_id}/cancel", response_model=PipelineRunOut, summary="取消任务执行")
async def cancel_task(
    task_id: uuid.UUID,
    request: Request,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> PipelineRunOut:
    task = await process_service.get_task(session, user, task_id)
    run = await run_service.latest_run_for_task(session, task.id)
    if not run:
        raise NotFoundError("该任务还没有执行记录")
    run = await run_service.cancel_run(session, user, run.id, ip=client_ip(request))
    return PipelineRunOut.model_validate(run)


@router.get("/{task_id}/result", summary="下载生成文件（DG-02 输出）")
async def download_result(
    task_id: uuid.UUID,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    task = await process_service.get_task(session, user, task_id)
    if not task.result_file_path:
        raise NotFoundError("该任务没有生成文件")
    try:
        data = storage.get_bytes(task.result_file_path)
    except StorageError as exc:
        raise NotFoundError("生成文件已丢失") from exc
    filename = task.result_file_path.rsplit("/", 1)[-1]
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


async def _run_map(session: AsyncSession, task_ids: list[uuid.UUID]) -> dict[uuid.UUID, uuid.UUID]:
    if not task_ids:
        return {}
    rows = (
        await session.execute(
            select(PipelineRun.task_id, PipelineRun.id)
            .where(PipelineRun.task_id.in_(task_ids))
            .order_by(PipelineRun.created_at.desc())
        )
    ).all()
    result: dict[uuid.UUID, uuid.UUID] = {}
    for task_id, run_id in rows:
        if task_id and task_id not in result:
            result[task_id] = run_id
    return result
