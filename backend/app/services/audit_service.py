"""审计日志服务（PRD 10.2 数据安全 / 8.3 访问审计）。"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuditLog


async def log(
    session: AsyncSession,
    *,
    action: str,
    user_id: uuid.UUID | str | None = None,
    resource_type: str = "",
    resource_id: str = "",
    ip: str = "",
    detail: dict[str, Any] | None = None,
) -> None:
    """写审计流水。注意：不在这里 commit，跟随调用方事务。"""
    session.add(
        AuditLog(
            user_id=uuid.UUID(str(user_id)) if user_id else None,
            action=action,
            resource_type=resource_type,
            resource_id=str(resource_id)[:64],
            ip=(ip or "")[:64],
            detail=detail or {},
        )
    )
    await session.flush()
