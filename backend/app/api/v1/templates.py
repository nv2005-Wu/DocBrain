"""模板管理与文档生成接口（DG-01 ~ DG-04）。"""

from __future__ import annotations

import asyncio
import base64
import json
import uuid
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import client_ip, current_user, require_engineer
from app.core.config import settings
from app.core.errors import NotFoundError, ValidationError_
from app.core.security.fileguard import UnsafeFileError, scan_template
from app.db.models import Document, Template, User
from app.db.session import get_session
from app.engines.generation import RenderError, render
from app.schemas import (
    GenerateBatchIn,
    GenerateIn,
    Page,
    TemplateOut,
    TemplateUpdateIn,
    TemplateVersionDetailOut,
    TemplateVersionOut,
)
from app.services import doc_service, process_service, template_service

router = APIRouter(prefix="/templates", tags=["模板"])


def _to_out(template: Template) -> TemplateOut:
    return TemplateOut.model_validate(template)


@router.post("", response_model=TemplateOut, summary="创建模板（Word/Excel 上传文件，PDF 传结构）")
async def create_template(
    request: Request,
    name: Annotated[str, Form()],
    type: Annotated[str, Form(pattern="^(word|pdf|excel)$")] = "word",
    description: Annotated[str, Form()] = "",
    structure: Annotated[str, Form(description="PDF 模板结构 JSON")] = "",
    variables: Annotated[str, Form(description="变量定义 JSON")] = "",
    file: Annotated[UploadFile | None, File()] = None,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> TemplateOut:
    content = None
    if file is not None:
        content = await file.read()
        if len(content) > 10 * 1024 * 1024:
            raise ValidationError_("模板文件不得超过 10MB")
        try:
            scan_template(content, type)
        except UnsafeFileError as exc:
            raise ValidationError_(str(exc)) from exc

    structure_dict = {}
    if structure:
        try:
            structure_dict = json.loads(structure)
        except json.JSONDecodeError as exc:
            raise ValidationError_(f"structure 不是合法 JSON：{exc}") from exc

    variable_list = []
    if variables:
        try:
            variable_list = json.loads(variables)
        except json.JSONDecodeError as exc:
            raise ValidationError_(f"variables 不是合法 JSON：{exc}") from exc

    template = await template_service.create_template(
        session,
        user,
        name=name,
        tpl_type=type,
        content=content,
        description=description,
        structure=structure_dict,
        variables=variable_list,
        ip=client_ip(request),
    )
    await session.commit()
    return _to_out(template)


@router.get("", response_model=Page[TemplateOut], summary="模板列表")
async def list_templates(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    q: str = "",
    type: str = "",
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> Page[TemplateOut]:
    rows, total = await template_service.list_templates(session, user, page=page, size=size, keyword=q, tpl_type=type)
    pages = max(1, (total + size - 1) // size)
    return Page[TemplateOut](items=[_to_out(t) for t in rows], total=total, page=page, size=size, pages=pages)


@router.get("/{template_id}", response_model=TemplateOut, summary="模板详情（含变量定义）")
async def template_detail(
    template_id: uuid.UUID,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> TemplateOut:
    template = await template_service.get_template(session, user, template_id)
    return _to_out(template)


@router.patch("/{template_id}", response_model=TemplateOut, summary="更新模板")
async def update_template(
    template_id: uuid.UUID,
    payload: TemplateUpdateIn,
    request: Request,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> TemplateOut:
    template = await template_service.update_template(
        session,
        user,
        template_id,
        name=payload.name,
        description=payload.description,
        variables=payload.variables,
        structure=payload.structure,
        is_active=payload.is_active,
        ip=client_ip(request),
    )
    await session.commit()
    return _to_out(template)


@router.delete("/{template_id}", summary="停用模板")
async def delete_template(
    template_id: uuid.UUID,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    await template_service.update_template(session, user, template_id, is_active=False)
    await session.commit()
    return {"message": "模板已停用"}


@router.get("/{template_id}/download", summary="下载模板源文件")
async def download_template(
    template_id: uuid.UUID,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    template = await template_service.get_template(session, user, template_id)
    if not template.content:
        raise NotFoundError("PDF 结构模板没有源文件")
    ext = "docx" if template.type == "word" else "xlsx"
    return Response(
        content=template.content,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(template.name)}.{ext}"},
    )


@router.get("/{template_id}/versions", response_model=list[TemplateVersionOut], summary="模板版本列表")
async def list_template_versions(
    template_id: uuid.UUID,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> list[TemplateVersionOut]:
    rows = await template_service.list_versions(session, user, template_id)
    return [TemplateVersionOut.model_validate(row) for row in rows]


@router.get(
    "/{template_id}/versions/{version}",
    response_model=TemplateVersionDetailOut,
    summary="模板版本详情",
)
async def get_template_version(
    template_id: uuid.UUID,
    version: int,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> TemplateVersionDetailOut:
    row = await template_service.get_version(session, user, template_id, version)
    payload = TemplateVersionDetailOut.model_validate(row)
    payload.content_base64 = base64.b64encode(row.content or b"").decode("ascii")
    return payload


@router.post(
    "/{template_id}/versions/{version}/restore",
    response_model=TemplateOut,
    summary="恢复模板版本（生成新版本）",
)
async def restore_template_version(
    template_id: uuid.UUID,
    version: int,
    request: Request,
    user: User = Depends(require_engineer),
    session: AsyncSession = Depends(get_session),
) -> TemplateOut:
    template = await template_service.restore_version(
        session, user, template_id, version, ip=client_ip(request)
    )
    await session.commit()
    return _to_out(template)


@router.post("/{template_id}/preview", summary="模板预览（用示例数据渲染，DG-01）")
async def preview_template(
    template_id: uuid.UUID,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    template = await template_service.get_template(session, user, template_id)
    sample = {v["name"]: f"【{v.get('label') or v['name']}】" for v in (template.variables or [])}
    sample.update({"date": "2025-08-10", "summary": "示例摘要文本"})

    try:
        payload, ext, mime = await asyncio.wait_for(
            asyncio.to_thread(
                render, template.type, template.content, template.structure, sample, template.name
            ),
            timeout=settings.template_render_timeout_seconds,
        )
    except TimeoutError as exc:
        raise ValidationError_("模板渲染超时") from exc
    except RenderError as exc:
        raise ValidationError_(str(exc)) from exc
    return Response(
        content=payload,
        media_type=mime,
        headers={"Content-Disposition": f"inline; filename*=UTF-8''{quote(template.name)}.{ext}"},
    )


@router.post("/{template_id}/generate", summary="基于模板生成文档（DG-02）")
async def generate(
    template_id: uuid.UUID,
    payload: GenerateIn,
    request: Request,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    template = await template_service.get_template(session, user, template_id)
    document = await _resolve_document(session, user, payload.document_id)
    task = await process_service.create_task(
        session,
        user,
        document_id=document.id,
        task_type="generate",
        template_id=template.id,
        config={"data": payload.data, "filename": payload.filename},
        ip=client_ip(request),
    )
    await session.commit()
    process_service.dispatch(task.id, task.priority)
    return {"task_id": str(task.id), "message": "生成任务已提交"}


@router.post("/{template_id}/generate-batch", summary="批量生成（DG-04）")
async def generate_batch(
    template_id: uuid.UUID,
    payload: GenerateBatchIn,
    request: Request,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    template = await template_service.get_template(session, user, template_id)
    if not payload.items:
        raise ValidationError_("items 不能为空")
    if len(payload.items) > 200:
        raise ValidationError_("单批最多 200 条")

    document = await _resolve_document(session, user, payload.document_id)
    task_ids: list[str] = []
    for item in payload.items:
        task = await process_service.create_task(
            session,
            user,
            document_id=document.id,
            task_type="generate",
            template_id=template.id,
            priority=payload.priority,
            config={"data": item},
            ip=client_ip(request),
        )
        task_ids.append(str(task.id))
    await session.commit()
    for task_id in task_ids:
        process_service.dispatch(task_id, payload.priority)
    return {"task_ids": task_ids, "created": len(task_ids)}


async def _resolve_document(session: AsyncSession, user: User, document_id: uuid.UUID | None) -> Document:
    if document_id:
        return await doc_service.get_document(session, user, document_id)
    row = (
        await session.execute(
            select(Document)
            .where(Document.user_id == user.id, Document.deleted_at.is_(None))
            .order_by(Document.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if not row:
        raise ValidationError_("请先上传文档，或在请求中指定 document_id")
    return row
