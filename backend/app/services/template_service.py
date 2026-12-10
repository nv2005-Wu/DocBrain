"""模板管理与批量文档生成（DG-01 ~ DG-04）。"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError, ValidationError_
from app.db.models import Template, TemplateType, TemplateVersion, User
from app.engines.generation import find_variables
from app.services import audit_service

ALLOWED_TYPES = {TemplateType.WORD.value, TemplateType.PDF.value, TemplateType.EXCEL.value}


async def create_template(
    session: AsyncSession,
    user: User,
    *,
    name: str,
    tpl_type: str,
    content: bytes | None = None,
    description: str = "",
    structure: dict[str, Any] | None = None,
    variables: list[dict[str, Any]] | None = None,
    ip: str = "",
) -> Template:
    tpl_type = tpl_type.lower()
    if tpl_type not in ALLOWED_TYPES:
        raise ValidationError_("模板类型仅支持 word / pdf / excel")

    if tpl_type == "word":
        if not content or not content[:2] == b"PK":
            raise ValidationError_("Word 模板需上传 .docx 文件")
    elif tpl_type == "excel":
        if not content or not content[:2] == b"PK":
            raise ValidationError_("Excel 模板需上传 .xlsx 文件")
    else:
        structure = structure or {}
        if not structure.get("blocks"):
            raise ValidationError_("PDF 模板需要提供 structure.blocks 结构")

    detected = find_variables(content if tpl_type != "pdf" else structure, tpl_type)
    merged: dict[str, dict[str, Any]] = {v["name"]: v for v in (variables or [])}
    for item in detected:
        merged.setdefault(item["name"], item)

    template = Template(
        user_id=user.id,
        name=name[:100],
        type=tpl_type,
        description=description[:255],
        content=content or b"",
        structure=structure or {},
        variables=list(merged.values()),
    )
    session.add(template)
    await session.flush()
    await _snapshot(session, template, user.id)
    await audit_service.log(
        session, action="template.create", user_id=user.id, resource_type="template",
        resource_id=str(template.id), ip=ip, detail={"name": name, "type": tpl_type, "variables": len(merged)},
    )
    return template


async def list_templates(
    session: AsyncSession,
    user: User,
    *,
    page: int = 1,
    size: int = 20,
    keyword: str = "",
    tpl_type: str = "",
    active_only: bool = True,
    all_users: bool = False,
) -> tuple[list[Template], int]:
    stmt = select(Template)
    if not all_users:
        stmt = stmt.where(Template.user_id == user.id)
    if keyword:
        stmt = stmt.where(Template.name.ilike(f"%{keyword}%"))
    if tpl_type:
        stmt = stmt.where(Template.type == tpl_type)
    if active_only:
        stmt = stmt.where(Template.is_active.is_(True))
    total = int(await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    stmt = stmt.order_by(Template.created_at.desc()).offset((page - 1) * size).limit(size)
    return list((await session.execute(stmt)).scalars().all()), total


async def get_template(session: AsyncSession, user: User, template_id: uuid.UUID, *, all_users: bool = False) -> Template:
    template = await session.get(Template, template_id)
    if not template or not template.is_active:
        raise NotFoundError("模板不存在或已停用")
    if not all_users and template.user_id != user.id:
        raise NotFoundError("模板不存在或已停用")
    return template


async def update_template(
    session: AsyncSession,
    user: User,
    template_id: uuid.UUID,
    *,
    name: str | None = None,
    description: str | None = None,
    variables: list[dict[str, Any]] | None = None,
    structure: dict[str, Any] | None = None,
    is_active: bool | None = None,
    ip: str = "",
) -> Template:
    template = await get_template(session, user, template_id)
    old_structure = template.structure
    old_variables = template.variables
    if name:
        template.name = name[:100]
    if description is not None:
        template.description = description[:255]
    if variables is not None:
        template.variables = variables
    if structure is not None:
        template.structure = structure
    if (variables is not None and variables != old_variables) or (
        structure is not None and structure != old_structure
    ):
        template.version += 1
        await _snapshot(session, template, user.id)
    if is_active is not None:
        template.is_active = is_active
    await session.flush()
    await audit_service.log(
        session, action="template.update", user_id=user.id, resource_type="template",
        resource_id=str(template.id), ip=ip, detail={"name": template.name, "version": template.version},
    )
    return template


async def _snapshot(session: AsyncSession, template: Template, user_id: uuid.UUID) -> TemplateVersion:
    version = TemplateVersion(
        template_id=template.id,
        version=template.version,
        content=template.content or b"",
        structure=template.structure or {},
        variables=template.variables or [],
        created_by=user_id,
    )
    session.add(version)
    await session.flush()
    return version


async def list_versions(session: AsyncSession, user: User, template_id: uuid.UUID) -> list[TemplateVersion]:
    await get_template(session, user, template_id)
    rows = await session.execute(
        select(TemplateVersion)
        .where(TemplateVersion.template_id == template_id)
        .order_by(TemplateVersion.version.desc())
    )
    return list(rows.scalars().all())


async def get_version(
    session: AsyncSession, user: User, template_id: uuid.UUID, version: int
) -> TemplateVersion:
    await get_template(session, user, template_id)
    row = (
        await session.execute(
            select(TemplateVersion).where(
                TemplateVersion.template_id == template_id,
                TemplateVersion.version == version,
            )
        )
    ).scalar_one_or_none()
    if not row:
        raise NotFoundError("模板版本不存在")
    return row


async def restore_version(
    session: AsyncSession,
    user: User,
    template_id: uuid.UUID,
    version: int,
    *,
    ip: str = "",
) -> Template:
    template = await get_template(session, user, template_id)
    snapshot = await get_version(session, user, template_id, version)
    template.content = snapshot.content
    template.structure = snapshot.structure
    template.variables = snapshot.variables
    template.version += 1
    await _snapshot(session, template, user.id)
    await audit_service.log(
        session,
        action="template.restore",
        user_id=user.id,
        resource_type="template",
        resource_id=str(template.id),
        ip=ip,
        detail={"restored_from": version, "new_version": template.version},
    )
    await session.flush()
    return template
