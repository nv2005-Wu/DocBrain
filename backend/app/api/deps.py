"""FastAPI 依赖：认证（JWT + API Key）、角色校验。"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AuthError, PermissionError_
from app.core.security import decode_token, hash_api_key
from app.db.models import ApiKey, User, UserRole
from app.db.session import get_session

bearer = HTTPBearer(auto_error=False)

ROLE_RANK = {UserRole.USER.value: 1, UserRole.DOC_ENGINEER.value: 2, UserRole.ADMIN.value: 3}


async def _load_api_key_user(key: str, session: AsyncSession) -> User | None:
    result = await session.execute(
        select(ApiKey).where(ApiKey.key_hash == hash_api_key(key), ApiKey.is_active.is_(True))
    )
    api_key = result.scalar_one_or_none()
    if not api_key:
        return None
    api_key.last_used_at = datetime.now(UTC)
    user = await session.get(User, api_key.user_id)
    if user and user.is_active:
        return user
    return None


async def current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    session: AsyncSession = Depends(get_session),
) -> User:
    # 1) X-API-Key（用于批量处理 API，UC-05）
    api_key = request.headers.get("X-API-Key")
    if api_key:
        user = await _load_api_key_user(api_key.strip(), session)
        if user:
            request.state.api_key_auth = True
            return user
        raise AuthError("API Key 无效或已禁用")

    # 2) Bearer JWT
    if not credentials or not credentials.credentials:
        raise AuthError()
    try:
        payload = decode_token(credentials.credentials, expected_type="access")
        user_id = uuid.UUID(str(payload.get("sub")))
    except (ValueError, AttributeError, TypeError) as exc:
        raise AuthError(str(exc)) from exc

    user = await session.get(User, user_id)
    if not user or not user.is_active:
        raise AuthError("用户不存在或已被禁用")
    return user


def require_at_least(role: str) -> Callable:
    async def _checker(user: User = Depends(current_user)) -> User:
        if ROLE_RANK.get(user.role, 0) < ROLE_RANK[role]:
            raise PermissionError_()
        return user

    return _checker


require_engineer = require_at_least(UserRole.DOC_ENGINEER.value)
require_admin = require_at_least(UserRole.ADMIN.value)


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else ""
