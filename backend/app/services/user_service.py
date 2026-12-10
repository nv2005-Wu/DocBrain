"""用户注册 / 登录 / 锁定 / 资料（UC-01 ~ UC-04 / UC-06）。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import AuthError, ValidationError_
from app.core.logging import get_logger
from app.core.security import hash_password, validate_password_strength, verify_password
from app.db.models import User, UserRole
from app.services import audit_service

logger = get_logger(__name__)


async def count_users(session: AsyncSession) -> int:
    return int(await session.scalar(select(func.count()).select_from(User)) or 0)


async def get_by_email(session: AsyncSession, email: str) -> User | None:
    return (await session.execute(select(User).where(User.email == email.lower()))).scalar_one_or_none()


async def create_user(
    session: AsyncSession,
    *,
    email: str,
    password: str,
    nickname: str = "",
    role: str = UserRole.USER.value,
    department: str = "",
    is_active: bool = True,
    ip: str = "",
) -> User:
    email = email.lower().strip()
    if await get_by_email(session, email):
        raise ValidationError_("该邮箱已注册")
    if not validate_password_strength(password):
        raise ValidationError_("密码需 >= 8 位，且包含字母/数字/特殊字符至少两种")

    # 首个注册用户自动成为管理员，避免空库无管理入口
    if await count_users(session) == 0:
        role = UserRole.ADMIN.value

    user = User(
        email=email,
        password_hash=hash_password(password),
        nickname=nickname or email.split("@")[0][:64],
        role=role,
        department=department,
        is_active=is_active,
    )
    session.add(user)
    await session.flush()
    await audit_service.log(
        session, action="user.register", user_id=user.id, resource_type="user",
        resource_id=str(user.id), ip=ip, detail={"email": email, "role": user.role},
    )
    logger.info("user created email=%s role=%s", email, user.role)
    return user


async def authenticate(session: AsyncSession, email: str, password: str, *, ip: str = "") -> User:
    user = await get_by_email(session, email)
    if not user:
        # 统一错误信息，避免邮箱枚举
        raise AuthError("邮箱或密码错误")

    now = datetime.now(UTC)
    if user.locked_until and user.locked_until > now:
        remaining = int((user.locked_until - now).total_seconds() // 60) + 1
        raise AuthError(f"账户已锁定，请 {remaining} 分钟后重试")

    if not verify_password(password, user.password_hash):
        user.failed_login_count += 1
        if user.failed_login_count >= settings.login_max_failures:
            user.locked_until = now + timedelta(minutes=settings.login_lock_minutes)
            user.failed_login_count = 0
            await audit_service.log(
                session, action="user.locked", user_id=user.id, resource_type="user",
                resource_id=str(user.id), ip=ip, detail={"minutes": settings.login_lock_minutes},
            )
        await session.flush()
        raise AuthError("邮箱或密码错误")

    if not user.is_active:
        raise AuthError("账户已被禁用，请联系管理员")

    user.failed_login_count = 0
    user.locked_until = None
    await session.flush()
    await audit_service.log(
        session, action="user.login", user_id=user.id, resource_type="user",
        resource_id=str(user.id), ip=ip,
    )
    return user


async def update_profile(
    session: AsyncSession,
    user: User,
    *,
    nickname: str | None = None,
    avatar_url: str | None = None,
    bio: str | None = None,
    department: str | None = None,
) -> User:
    if nickname is not None:
        user.nickname = nickname[:64]
    if avatar_url is not None:
        user.avatar_url = avatar_url[:500]
    if bio is not None:
        user.bio = bio[:500]
    if department is not None:
        user.department = department[:64]
    await session.flush()
    return user


async def change_password(session: AsyncSession, user: User, old: str, new: str) -> None:
    if not verify_password(old, user.password_hash):
        raise AuthError("原密码不正确")
    if not validate_password_strength(new):
        raise ValidationError_("新密码需 >= 8 位，且包含字母/数字/特殊字符至少两种")
    user.password_hash = hash_password(new)
    await session.flush()
    await audit_service.log(
        session, action="user.password_change", user_id=user.id, resource_type="user", resource_id=str(user.id)
    )


async def reset_password(session: AsyncSession, email: str, new_password: str) -> User:
    user = await get_by_email(session, email)
    if not user:
        raise ValidationError_("邮箱不存在")
    if not validate_password_strength(new_password):
        raise ValidationError_("新密码需 >= 8 位，且包含字母/数字/特殊字符至少两种")
    user.password_hash = hash_password(new_password)
    user.failed_login_count = 0
    user.locked_until = None
    await session.flush()
    await audit_service.log(
        session, action="user.password_reset", user_id=user.id, resource_type="user", resource_id=str(user.id)
    )
    return user


async def list_users(
    session: AsyncSession,
    *,
    page: int = 1,
    size: int = 20,
    keyword: str = "",
    role: str = "",
    active: bool | None = None,
) -> tuple[list[User], int]:
    stmt = select(User)
    if keyword:
        stmt = stmt.where((User.email.ilike(f"%{keyword}%")) | (User.nickname.ilike(f"%{keyword}%")))
    if role:
        stmt = stmt.where(User.role == role)
    if active is not None:
        stmt = stmt.where(User.is_active.is_(active))
    total = int(await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    stmt = stmt.order_by(User.created_at.desc()).offset((page - 1) * size).limit(size)
    return list((await session.execute(stmt)).scalars().all()), total
