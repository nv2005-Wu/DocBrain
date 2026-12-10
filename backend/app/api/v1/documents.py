"""文档上传与管理接口（DU-01 ~ DU-05 / DP-06 / IE-06 / OC-06）。"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import client_ip, current_user
from app.api.v1.runs import run_sse_response
from app.core.config import settings
from app.core.errors import AppError, ValidationError_
from app.db.models import Document, ProcessingTask, User
from app.db.session import get_session
from app.schemas import (
    DocumentDetailOut,
    DocumentOut,
    DocumentUpdateIn,
    DocumentVersionCompareOut,
    DocumentVersionDetailOut,
    DocumentVersionOut,
    Page,
    UploadBatchOut,
    UploadItemOut,
)
from app.services import doc_service, process_service, run_service, usage_service, version_service

router = APIRouter(prefix="/documents", tags=["文档"])


def _to_out(document: Document) -> DocumentOut:
    return DocumentOut.model_validate(document)


@router.post("/upload", response_model=UploadBatchOut, summary="上传单个文档（可自动触发处理）")
async def upload(
    request: Request,
    file: Annotated[UploadFile, File(description="PDF/DOCX/XLSX/图片")],
    folder: Annotated[str, Form()] = "",
    tags: Annotated[str, Form()] = "",
    auto_process: Annotated[bool, Form()] = True,
    priority: Annotated[int, Form(ge=0, le=9)] = 5,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> UploadBatchOut:
    return await _handle_upload(
        request=request,
        files=[file],
        folder=folder,
        tags=tags,
        auto_process=auto_process,
        priority=priority,
        user=user,
        session=session,
    )


@router.post("/upload-batch", response_model=UploadBatchOut, summary="批量上传（DU-02）")
async def upload_batch(
    request: Request,
    files: Annotated[list[UploadFile], File(description="多选文件")],
    folder: Annotated[str, Form()] = "",
    tags: Annotated[str, Form()] = "",
    auto_process: Annotated[bool, Form()] = True,
    priority: Annotated[int, Form(ge=0, le=9)] = 5,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> UploadBatchOut:
    return await _handle_upload(
        request=request,
        files=files,
        folder=folder,
        tags=tags,
        auto_process=auto_process,
        priority=priority,
        user=user,
        session=session,
    )


async def _handle_upload(
    *,
    request: Request,
    files: list[UploadFile],
    folder: str,
    tags: str,
    auto_process: bool,
    priority: int,
    user: User,
    session: AsyncSession,
) -> UploadBatchOut:
    if not files:
        raise ValidationError_("未选择任何文件")
    await usage_service.check_quota(session, user, add_docs=len(files))

    tag_list = [t.strip() for t in tags.split(",") if t.strip()][:20]
    items: list[UploadItemOut] = []
    created_tasks: list[ProcessingTask] = []
    accepted = rejected = 0
    ip = client_ip(request)

    for upload_file in files:
        filename = upload_file.filename or "unnamed"
        try:
            data = await upload_file.read()
            document = await doc_service.upload_document(
                session, user, filename=filename, data=data, folder=folder, tags=tag_list, ip=ip
            )
            if auto_process:
                task = await process_service.create_task(
                    session,
                    user,
                    document_id=document.id,
                    task_type="full",
                    priority=priority,
                    ip=ip,
                )
                created_tasks.append(task)
            items.append(UploadItemOut(document_id=document.id, filename=document.filename, status="accepted"))
            accepted += 1
        except AppError as exc:
            await session.rollback()
            items.append(
                UploadItemOut(
                    document_id=uuid.UUID(int=0), filename=filename, status="rejected", message=exc.message
                )
            )
            rejected += 1

    await session.commit()
    for task in created_tasks:
        process_service.dispatch(task.id, task.priority)
    return UploadBatchOut(items=items, accepted=accepted, rejected=rejected)


@router.get("", response_model=Page[DocumentOut], summary="文档列表（搜索/筛选/排序）")
async def list_documents(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    q: str = "",
    status: str = "",
    file_type: str = "",
    folder: str = "",
    sort: str = "-created_at",
    include_deleted: bool = False,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> Page[DocumentOut]:
    rows, total = await doc_service.list_documents(
        session,
        user,
        page=page,
        size=size,
        keyword=q,
        status=status,
        file_type=file_type,
        folder=folder,
        sort=sort,
        include_deleted=include_deleted,
        all_users=False,
    )
    pages = max(1, (total + size - 1) // size)
    return Page[DocumentOut](items=[_to_out(d) for d in rows], total=total, page=page, size=size, pages=pages)


@router.get("/stats", summary="当前用户文档概览")
async def stats(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)) -> dict:
    counts = await doc_service.stats_for_user(session, user)
    usage = await usage_service.usage_overview(session, user)
    recent = await doc_service.recent_documents(session, user, limit=5)
    return {
        "counts": counts,
        "usage": usage,
        "recent": [
            {
                "id": str(d.id),
                "filename": d.filename,
                "status": d.status,
                "doc_class": d.doc_class,
                "created_at": d.created_at.isoformat(),
            }
            for d in recent
        ],
    }


@router.get("/{document_id}", response_model=DocumentDetailOut, summary="文档详情（含文本/实体/表格）")
async def detail(
    document_id: uuid.UUID,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> DocumentDetailOut:
    document = await doc_service.get_document(session, user, document_id)
    return DocumentDetailOut.model_validate(document)


@router.patch("/{document_id}", response_model=DocumentOut, summary="更新文档信息 / OCR 校对（OC-06）")
async def update_document(
    document_id: uuid.UUID,
    payload: DocumentUpdateIn,
    request: Request,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> DocumentOut:
    document = await doc_service.update_document(
        session,
        user,
        document_id,
        filename=payload.filename,
        folder=payload.folder,
        tags=payload.tags,
        ocr_text=payload.ocr_text,
        ip=client_ip(request),
    )
    await session.commit()
    return _to_out(document)


@router.delete("/{document_id}", summary="删除文档（软删除，7 天后物理清理）")
async def delete_document(
    document_id: uuid.UUID,
    request: Request,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    await doc_service.soft_delete(
        session, user, document_id, all_users=(user.role == "admin"), ip=client_ip(request)
    )
    await session.commit()
    return {"message": f"已删除，将在 {settings.soft_delete_days} 天后物理清理"}


@router.get("/{document_id}/content", summary="在线预览（DU-04）")
async def content(
    document_id: uuid.UUID,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    document = await doc_service.get_document(session, user, document_id, all_users=(user.role == "admin"))
    data = await doc_service.get_content(document)
    return Response(
        content=data,
        media_type=doc_service.content_type(document),
        headers={"Content-Disposition": f"inline; filename*=UTF-8''{quote(document.filename)}"},
    )


@router.get("/{document_id}/download", summary="下载原始文件")
async def download(
    document_id: uuid.UUID,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    document = await doc_service.get_document(session, user, document_id, all_users=(user.role == "admin"))
    data = await doc_service.get_content(document)
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(document.filename)}"},
    )


@router.get("/{document_id}/export", summary="导出结构化结果（IE-06）")
async def export(
    document_id: uuid.UUID,
    format: str = Query("json", pattern="^(json|csv|xlsx|excel)$"),
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    document = await doc_service.get_document(session, user, document_id)
    payload, filename, mime = await doc_service.export_document(document, format)
    return Response(
        content=payload,
        media_type=mime,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


@router.get("/{document_id}/versions", response_model=Page[DocumentVersionOut], summary="结果版本列表")
async def list_versions(
    document_id: uuid.UUID,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> Page[DocumentVersionOut]:
    document = await doc_service.get_document(session, user, document_id)
    rows, total = await version_service.list_versions(session, document.id, page=page, size=size)
    pages = max(1, (total + size - 1) // size)
    return Page[DocumentVersionOut](
        items=[DocumentVersionOut.model_validate(row) for row in rows],
        total=total,
        page=page,
        size=size,
        pages=pages,
    )


@router.get("/{document_id}/versions/compare", response_model=DocumentVersionCompareOut, summary="比较两个结果版本")
async def compare_versions(
    document_id: uuid.UUID,
    left: int = Query(..., ge=1),
    right: int = Query(..., ge=1),
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> DocumentVersionCompareOut:
    document = await doc_service.get_document(session, user, document_id)
    return DocumentVersionCompareOut(
        **(await version_service.compare_versions(session, document.id, left, right))
    )


@router.get(
    "/{document_id}/versions/{version}",
    response_model=DocumentVersionDetailOut,
    summary="结果版本详情",
)
async def get_version(
    document_id: uuid.UUID,
    version: int,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> DocumentVersionDetailOut:
    document = await doc_service.get_document(session, user, document_id)
    row = await version_service.get_version(session, document.id, version)
    return DocumentVersionDetailOut.model_validate(row)


@router.get("/{document_id}/progress", summary="处理进度（SSE 实时推送，DP-05）")
async def progress_stream(
    document_id: uuid.UUID,
    request: Request,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> StreamingResponse:
    document = await doc_service.get_document(session, user, document_id)
    run = await run_service.latest_run_for_document(session, document.id)
    if run:
        return run_sse_response(run.id, after=0, last_event_id=request.headers.get("Last-Event-ID", ""))
    task_id = await _latest_task_id(session, document.id)

    async def event_stream():
        started = time.time()
        last_payload = None
        while time.time() - started < 600:
            payload = process_service.read_progress(task_id) if task_id else None
            if not payload:
                payload = {"task_id": str(task_id) if task_id else None, "status": document.status,
                           "progress": 100 if document.status == "done" else 0, "message": ""}
            if payload.get("status") in {"success", "failed", "done"}:
                yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
                break
            if payload != last_payload:
                yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
                last_payload = payload
            else:
                yield ": keep-alive\n\n"
            await asyncio.sleep(1)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


@router.post("/{document_id}/reprocess", summary="手动重试（DP-06）")
async def reprocess(
    document_id: uuid.UUID,
    request: Request,
    priority: int = Query(5, ge=0, le=9),
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    document = await doc_service.get_document(session, user, document_id)
    task = await process_service.create_task(
        session, user, document_id=document.id, task_type="full", priority=priority, ip=client_ip(request)
    )
    await session.commit()
    process_service.dispatch(task.id, task.priority)
    return {"task_id": str(task.id), "message": "已重新提交处理"}


async def _latest_task_id(session: AsyncSession, document_id: uuid.UUID) -> uuid.UUID | None:
    row = (
        await session.execute(
            select(ProcessingTask.id)
            .where(ProcessingTask.document_id == document_id)
            .order_by(ProcessingTask.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return row
