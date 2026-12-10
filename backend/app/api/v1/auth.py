"""认证接口：注册 / 登录 / 刷新 / 重置密码（UC-01 ~ UC-03）。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import client_ip, current_user
from app.core.config import settings
from app.core.errors import AuthError, ValidationError_
from app.core.logging import get_logger
from app.core.security import (
    access_token_expires_in,
    create_access_token,
    create_refresh_token,
    create_reset_token,
    decode_token,
)
from app.db.models import User
from app.db.session import get_session
from app.schemas import (
    LoginIn,
    PasswordChangeIn,
    PasswordResetConfirmIn,
    PasswordResetIn,
    RefreshIn,
    RegisterIn,
    TokenOut,
    UserOut,
)
from app.services import audit_service, user_service

router = APIRouter(prefix="/auth", tags=["认证"])
logger = get_logger(__name__)


def _issue(user: User) -> TokenOut:
    return TokenOut(
        access_token=create_access_token(str(user.id), user.role),
        refresh_token=create_refresh_token(str(user.id)),
        expires_in=access_token_expires_in(),
        user=UserOut.model_validate(user),
    )


@router.post("/register", response_model=TokenOut, summary="邮箱注册（首个用户自动成为管理员）")
async def register(
    payload: RegisterIn,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> TokenOut:
    user = await user_service.create_user(
        session,
        email=payload.email,
        password=payload.password,
        nickname=payload.nickname,
        role=payload.role,
        ip=client_ip(request),
    )
    await session.commit()
    return _issue(user)


@router.post("/login", response_model=TokenOut, summary="邮箱登录，返回 JWT")
async def login(
    payload: LoginIn,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> TokenOut:
    user = await user_service.authenticate(session, payload.email, payload.password, ip=client_ip(request))
    await session.commit()
    return _issue(user)


@router.post("/refresh", response_model=TokenOut, summary="用 refresh_token 换新 access_token")
async def refresh(payload: RefreshIn, session: AsyncSession = Depends(get_session)) -> TokenOut:
    try:
        data = decode_token(payload.refresh_token, expected_type="refresh")
    except ValueError as exc:
        raise AuthError("refresh_token 无效或已过期") from exc
    user = await session.get(User, uuid.UUID(str(data["sub"])))
    if not user or not user.is_active:
        raise AuthError("用户不存在或已被禁用")
    return _issue(user)


@router.get("/me", response_model=UserOut, summary="当前登录用户")
async def me(user: User = Depends(current_user)) -> UserOut:
    return UserOut.model_validate(user)


@router.post("/password/reset-request", summary="发送重置密码邮件（开发环境直接返回 token）")
async def request_reset(
    payload: PasswordResetIn,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    user = await user_service.get_by_email(session, payload.email)
    # 不论邮箱是否存在都返回相同结果，避免枚举
    if user:
        token = create_reset_token(user.email)
        await audit_service.log(
            session, action="user.reset_request", user_id=user.id, resource_type="user",
            resource_id=str(user.id), ip=client_ip(request),
        )
        await session.commit()
        logger.info("password reset token issued for %s", user.email)
        if settings.debug:
            return {"message": "重置邮件已发送（开发模式直接返回 token）", "reset_token": token}
    return {"message": "重置邮件已发送，请检查邮箱"}


@router.post("/password/reset-confirm", summary="凭 token 重置密码")
async def confirm_reset(payload: PasswordResetConfirmIn, session: AsyncSession = Depends(get_session)) -> dict:
    try:
        data = decode_token(payload.token, expected_type="reset")
    except ValueError as exc:
        raise ValidationError_("重置链接无效或已过期") from exc
    await user_service.reset_password(session, data["sub"], payload.new_password)
    await session.commit()
    return {"message": "密码已重置，请重新登录"}


@router.post("/password/change", summary="修改密码（需登录）")
async def change_password(
    payload: PasswordChangeIn,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    await user_service.change_password(session, user, payload.old_password, payload.new_password)
    await session.commit()
    return {"message": "密码已修改"}


@router.post("/logout", summary="登出（无状态 JWT，仅记录审计）")
async def logout(request: Request, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)) -> dict:
    await audit_service.log(
        session, action="user.logout", user_id=user.id, resource_type="user",
        resource_id=str(user.id), ip=client_ip(request),
    )
    await session.commit()
    return {"message": "已退出登录"}
