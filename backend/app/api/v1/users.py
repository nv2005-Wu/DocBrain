"""个人资料与 API Key 管理（UC-04 / UC-05）。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import client_ip, current_user
from app.core.errors import NotFoundError, PermissionError_
from app.core.security import generate_api_key, mask_api_key
from app.db.models import ApiKey, User
from app.db.session import get_session
from app.schemas import ApiKeyCreatedOut, ApiKeyCreateIn, ApiKeyOut, UserOut, UserUpdateIn
from app.services import audit_service, user_service

router = APIRouter(tags=["用户中心"])


def _to_out(key: ApiKey) -> ApiKeyOut:
    return ApiKeyOut(
        id=key.id,
        name=key.name,
        masked=mask_api_key(key.prefix, key.last4),
        is_active=key.is_active,
        last_used_at=key.last_used_at,
        created_at=key.created_at,
    )


@router.patch("/users/me", response_model=UserOut, summary="更新个人信息")
async def update_me(
    payload: UserUpdateIn,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> UserOut:
    updated = await user_service.update_profile(
        session,
        user,
        nickname=payload.nickname,
        avatar_url=payload.avatar_url,
        bio=payload.bio,
        department=payload.department,
    )
    await session.commit()
    return UserOut.model_validate(updated)


@router.get("/users/api-keys", response_model=list[ApiKeyOut], summary="API Key 列表（仅显示遮罩）")
async def list_api_keys(
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> list[ApiKeyOut]:
    rows = (
        await session.execute(select(ApiKey).where(ApiKey.user_id == user.id).order_by(ApiKey.created_at.desc()))
    ).scalars().all()
    return [_to_out(key) for key in rows]


@router.post("/users/api-keys", response_model=ApiKeyCreatedOut, summary="创建 API Key（明文仅返回一次）")
async def create_api_key(
    payload: ApiKeyCreateIn,
    request: Request,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> ApiKeyCreatedOut:
    if user.role == "user":
        raise PermissionError_("普通用户暂未开放 API Key，请联系管理员升级为文档工程师")  # 权限矩阵约束
    plain, prefix, last4, key_hash = generate_api_key()
    record = ApiKey(user_id=user.id, name=payload.name, prefix=prefix, last4=last4, key_hash=key_hash)
    session.add(record)
    await session.flush()
    await audit_service.log(
        session, action="apikey.create", user_id=user.id, resource_type="api_key",
        resource_id=str(record.id), ip=client_ip(request), detail={"name": payload.name},
    )
    await session.commit()

    out = ApiKeyCreatedOut(
        **_to_out(record).model_dump(),
        plain_key=plain,
    )
    return out


@router.delete("/users/api-keys/{key_id}", summary="禁用 API Key")
async def delete_api_key(
    key_id: uuid.UUID,
    request: Request,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    record = await session.get(ApiKey, key_id)
    if not record or record.user_id != user.id:
        raise NotFoundError("API Key 不存在")
    record.is_active = False
    await audit_service.log(
        session, action="apikey.revoke", user_id=user.id, resource_type="api_key",
        resource_id=str(record.id), ip=client_ip(request),
    )
    await session.commit()
    return {"message": "API Key 已禁用"}
