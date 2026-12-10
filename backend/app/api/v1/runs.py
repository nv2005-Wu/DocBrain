"""统一执行记录 API：步骤、事件流、恢复、单步重试与取消。"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import client_ip, current_user
from app.core.errors import NotFoundError
from app.core.infra.storage import StorageError, storage
from app.db.models import PipelineRun, RunStatus, User
from app.db.session import SessionLocal, get_session
from app.runtime.events import list_events
from app.schemas import (
    Page,
    PipelineEventOut,
    PipelineRunOut,
    PipelineStepOut,
    StepRetryIn,
)
from app.services import run_service

router = APIRouter(prefix="/runs", tags=["执行记录"])

TERMINAL = {RunStatus.SUCCESS.value, RunStatus.FAILED.value, RunStatus.CANCELLED.value}


@router.get("", response_model=Page[PipelineRunOut], summary="执行记录列表")
async def list_runs(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    task_id: uuid.UUID | None = None,
    workflow_run_id: uuid.UUID | None = None,
    document_id: uuid.UUID | None = None,
    status: str = "",
    all_users: bool = False,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> Page[PipelineRunOut]:
    rows, total = await run_service.list_runs(
        session,
        user,
        page=page,
        size=size,
        task_id=task_id,
        workflow_run_id=workflow_run_id,
        document_id=document_id,
        status=status,
        all_users=all_users and user.role == "admin",
    )
    pages = max(1, (total + size - 1) // size)
    return Page[PipelineRunOut](
        items=[PipelineRunOut.model_validate(row) for row in rows],
        total=total,
        page=page,
        size=size,
        pages=pages,
    )


@router.get("/{run_id}", response_model=PipelineRunOut, summary="执行记录详情（含步骤）")
async def get_run(
    run_id: uuid.UUID,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> PipelineRunOut:
    run = await run_service.get_run_for_user(session, user, run_id, all_users=user.role == "admin")
    return PipelineRunOut.model_validate(run)


@router.get("/{run_id}/steps", response_model=list[PipelineStepOut], summary="步骤详情")
async def get_steps(
    run_id: uuid.UUID,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> list[PipelineStepOut]:
    run = await run_service.get_run_for_user(session, user, run_id, all_users=user.role == "admin")
    return [PipelineStepOut.model_validate(step) for step in run.steps]


@router.get("/{run_id}/events/history", response_model=list[PipelineEventOut], summary="事件历史")
async def event_history(
    run_id: uuid.UUID,
    after: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=1000),
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> list[PipelineEventOut]:
    await run_service.get_run_for_user(session, user, run_id, all_users=user.role == "admin")
    events = await list_events(session, run_id, after_seq=after, limit=limit)
    return [PipelineEventOut.model_validate(event) for event in events]


@router.get("/{run_id}/events", summary="执行事件 SSE（支持 Last-Event-ID / after）")
async def event_stream(
    run_id: uuid.UUID,
    request: Request,
    after: int = Query(0, ge=0),
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> StreamingResponse:
    await run_service.get_run_for_user(session, user, run_id, all_users=user.role == "admin")
    last_event_id = request.headers.get("Last-Event-ID", "")
    return run_sse_response(run_id, after=after, last_event_id=last_event_id)


def run_sse_response(run_id: uuid.UUID, *, after: int = 0, last_event_id: str = "") -> StreamingResponse:
    start_seq = max(after, int(last_event_id)) if last_event_id.isdigit() else after

    async def stream():
        last = start_seq
        deadline = time.time() + 900
        yield "retry: 2000\n\n"
        while time.time() < deadline:
            async with SessionLocal() as db:
                run = await db.get(PipelineRun, run_id)
                events = await list_events(db, run_id, after_seq=last, limit=200)
            if run is None:
                yield "event: error\ndata: {\"message\":\"run not found\"}\n\n"
                return
            for event in events:
                last = event.seq
                data = {
                    "seq": event.seq,
                    "type": event.event_type,
                    "run_status": run.status,
                    "progress": run.progress,
                    "payload": event.payload,
                    "created_at": event.created_at.isoformat(),
                }
                yield (
                    f"id: {event.seq}\n"
                    f"event: {event.event_type}\n"
                    f"data: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"
                )
            if run.status in TERMINAL and not events:
                return
            if not events:
                yield ": keep-alive\n\n"
            await asyncio.sleep(1)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@router.get("/{run_id}/result", summary="下载执行生成的文档")
async def download_run_result(
    run_id: uuid.UUID,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    run = await run_service.get_run_for_user(session, user, run_id, all_users=user.role == "admin")
    if not run.result_file_path:
        raise NotFoundError("该执行记录没有生成文件")
    try:
        data = storage.get_bytes(run.result_file_path)
    except StorageError as exc:
        raise NotFoundError("生成文件已丢失") from exc
    filename = run.result_file_path.rsplit("/", 1)[-1]
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


@router.post("/{run_id}/resume", response_model=PipelineRunOut, summary="从失败/中断步骤恢复")
async def resume_run(
    run_id: uuid.UUID,
    request: Request,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> PipelineRunOut:
    run = await run_service.resume_run(session, user, run_id, ip=client_ip(request))
    return PipelineRunOut.model_validate(run)


@router.post("/{run_id}/retry", response_model=PipelineRunOut, summary="单步重跑并重置下游步骤")
async def retry_step(
    run_id: uuid.UUID,
    payload: StepRetryIn,
    request: Request,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> PipelineRunOut:
    run = await run_service.retry_step(
        session, user, run_id, payload.step_key, ip=client_ip(request)
    )
    return PipelineRunOut.model_validate(run)


@router.post("/{run_id}/cancel", response_model=PipelineRunOut, summary="取消执行")
async def cancel_run(
    run_id: uuid.UUID,
    request: Request,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> PipelineRunOut:
    run = await run_service.cancel_run(session, user, run_id, ip=client_ip(request))
    return PipelineRunOut.model_validate(run)