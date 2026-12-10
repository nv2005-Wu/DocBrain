"""管理后台接口：用户管理 / 平台统计 / 审计日志（UC-06 / 8.3 / 10.2）。"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import client_ip, require_admin
from app.core.errors import PermissionError_, ValidationError_
from app.core.infra.redis_utils import queue_depths
from app.core.infra.storage import storage
from app.db.models import AuditLog, Document, ProcessingTask, TaskStatus, User, UserRole
from app.db.session import get_session
from app.schemas import AdminStatsOut, AdminUserActionIn, AuditOut, Page, UserOut
from app.services import audit_service, doc_service, ocr_status, user_service

router = APIRouter(prefix="/admin", tags=["管理后台"])


@router.get("/users", response_model=Page[UserOut], summary="用户列表（UC-06）")
async def list_users(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    q: str = "",
    role: str = "",
    active: bool | None = None,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> Page[UserOut]:
    rows, total = await user_service.list_users(session, page=page, size=size, keyword=q, role=role, active=active)
    pages = max(1, (total + size - 1) // size)
    return Page[UserOut](
        items=[UserOut.model_validate(u) for u in rows], total=total, page=page, size=size, pages=pages
    )


@router.patch("/users/{user_id}", response_model=UserOut, summary="禁用/启用、调整角色与部门")
async def patch_user(
    user_id: uuid.UUID,
    payload: AdminUserActionIn,
    request: Request,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> UserOut:
    target = await session.get(User, user_id)
    if not target:
        raise ValidationError_("用户不存在")
    if target.id == admin.id and (payload.is_active is False or (payload.role and payload.role != UserRole.ADMIN.value)):
        raise PermissionError_("不能禁用自己或撤销自己的管理员角色")

    changes: dict[str, Any] = {}
    if payload.is_active is not None:
        target.is_active = payload.is_active
        changes["is_active"] = payload.is_active
    if payload.role is not None:
        target.role = payload.role
        changes["role"] = payload.role
    if payload.department is not None:
        target.department = payload.department[:64]
        changes["department"] = target.department

    await audit_service.log(
        session, action="admin.user_update", user_id=admin.id, resource_type="user",
        resource_id=str(target.id), ip=client_ip(request), detail=changes,
    )
    await session.commit()
    return UserOut.model_validate(target)


@router.get("/stats", response_model=AdminStatsOut, summary="平台运行统计")
async def stats(admin: User = Depends(require_admin), session: AsyncSession = Depends(get_session)) -> AdminStatsOut:
    users = int(await session.scalar(select(func.count()).select_from(User)) or 0)
    documents = int(await session.scalar(select(func.count()).select_from(Document)) or 0)
    tasks = int(await session.scalar(select(func.count()).select_from(ProcessingTask)) or 0)
    failed = int(
        await session.scalar(
            select(func.count()).where(ProcessingTask.status == TaskStatus.FAILED.value)
        )
        or 0
    )
    from app.core.config import settings

    return AdminStatsOut(
        users=users,
        documents=documents,
        tasks=tasks,
        failed_tasks=failed,
        storage_backend=storage.backend,
        storage_encrypt=settings.encrypt_files,
        ocr_engine=ocr_status(),
        ocr_available=ocr_status().startswith("paddleocr"),
        task_mode=settings.task_mode,
        queue_depths=queue_depths(),
    )


@router.get("/audit-logs", response_model=Page[AuditOut], summary="审计日志（管理员）")
async def audit_logs(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    action: str = "",
    user_id: uuid.UUID | None = None,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> Page[AuditOut]:
    stmt = select(AuditLog)
    if action:
        stmt = stmt.where(AuditLog.action.ilike(f"%{action}%"))
    if user_id:
        stmt = stmt.where(AuditLog.user_id == user_id)
    total = int(await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    stmt = stmt.order_by(AuditLog.created_at.desc()).offset((page - 1) * size).limit(size)
    rows = (await session.execute(stmt)).scalars().all()
    pages = max(1, (total + size - 1) // size)
    return Page[AuditOut](
        items=[AuditOut.model_validate(a) for a in rows], total=total, page=page, size=size, pages=pages
    )


@router.post("/purge", summary="立即执行软删除清理")
async def purge(admin: User = Depends(require_admin), session: AsyncSession = Depends(get_session)) -> dict:
    count = await doc_service.purge_expired(session)
    await session.commit()
    return {"purged": count}
