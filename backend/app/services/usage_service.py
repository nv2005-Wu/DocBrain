"""用量统计、配额管理、成本预警与报表（CM-01 ~ CM-03，成本报表为 Phase 2 预留聚合口径）。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import QuotaExceededError
from app.core.logging import get_logger
from app.db.models import ProcessingUsage, Quota, User
from app.services import audit_service

logger = get_logger(__name__)


def current_month() -> str:
    return datetime.now(UTC).strftime("%Y-%m")


async def resolve_quota(session: AsyncSession, user: User, month: str | None = None) -> tuple[int, int]:
    """返回 (月页数额度, 月文档额度)。匹配优先级：用户月度 > 用户长期 > 部门 > 全局默认。"""
    month = month or current_month()
    stmt = select(Quota).where(
        or_(
            and_(
                Quota.scope == "user",
                Quota.subject_id == str(user.id),
                Quota.month.in_([month, ""]),
            ),
            and_(
                Quota.scope == "department",
                Quota.subject_id == (user.department or "__none__"),
            ),
        )
    )
    quotas = (await session.execute(stmt)).scalars().all()
    best: Quota | None = None
    best_score = -1
    for quota in quotas:
        score = 0
        if quota.scope == "user":
            score += 2
            if quota.month == month:
                score += 1
        if score > best_score:
            best, best_score = quota, score
    if best and best.monthly_pages:
        return best.monthly_pages, best.monthly_docs
    return settings.default_monthly_pages, 0


async def get_usage_row(session: AsyncSession, user_id: Any, month: str | None = None) -> ProcessingUsage | None:
    month = month or current_month()
    stmt = select(ProcessingUsage).where(
        ProcessingUsage.user_id == user_id, ProcessingUsage.month == month
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def check_quota(session: AsyncSession, user: User, *, add_docs: int = 1) -> None:
    """上传/建任务前校验配额，超限直接拒绝（HTTP 429）。"""
    month = current_month()
    quota_pages, quota_docs = await resolve_quota(session, user, month)
    usage = await get_usage_row(session, user.id, month)

    if quota_docs and usage and usage.document_count + add_docs > quota_docs:
        raise QuotaExceededError(f"本月文档数配额已用尽（{usage.document_count}/{quota_docs}）")
    if quota_pages and usage and usage.page_count >= quota_pages:
        raise QuotaExceededError(f"本月页数配额已用尽（{usage.page_count}/{quota_pages}）")


async def record_usage(
    session: AsyncSession,
    user: User,
    *,
    documents: int = 0,
    pages: int = 0,
    success: bool = True,
    cost: float = 0.0,
    ip: str = "",
) -> ProcessingUsage:
    month = current_month()
    usage = await get_usage_row(session, user.id, month)
    if usage is None:
        usage = ProcessingUsage(user_id=user.id, month=month, department=user.department, document_count=0)
        session.add(usage)
        await session.flush()

    usage.document_count += documents
    usage.page_count += pages
    usage.cost = round(usage.cost + cost, 4)
    if success:
        usage.success_count += documents
    else:
        usage.failed_count += documents
    await session.flush()

    quota_pages, _ = await resolve_quota(session, user, month)
    if quota_pages > 0:
        ratio = usage.page_count / quota_pages
        if ratio >= settings.quota_alert_ratio:
            await maybe_alert(session, user, usage, quota_pages, ratio, ip)
    return usage


async def maybe_alert(
    session: AsyncSession,
    user: User,
    usage: ProcessingUsage,
    quota_pages: int,
    ratio: float,
    ip: str = "",
) -> None:
    """CM-03：配额使用超阈值自动告警（审计 + webhook）。避免重复刷屏：按月份+用户只告警一次。"""
    from app.core.infra.cache import cache

    flag_key = f"docbrain:quota_alert:{user.id}:{usage.month}"
    if cache.get(flag_key):
        return
    cache.set(flag_key, "1", ex=7200)

    detail = {
        "month": usage.month,
        "pages": usage.page_count,
        "quota_pages": quota_pages,
        "ratio": round(ratio, 3),
        "threshold": settings.quota_alert_ratio,
    }
    await audit_service.log(
        session,
        action="quota.alert",
        user_id=user.id,
        resource_type="quota",
        detail=detail,
        ip=ip,
    )
    logger.warning("quota alert user=%s %s", user.email, detail)

    url = settings.alert_webhook_url
    if url:
        try:
            from app.core.security.net import post_webhook

            await post_webhook(url, {"type": "quota_alert", "user": user.email, **detail})
        except Exception as exc:  # noqa: BLE001
            logger.warning("quota webhook failed: %s", exc)


async def usage_overview(session: AsyncSession, user: User, month: str | None = None) -> dict[str, Any]:
    month = month or current_month()
    usage = await get_usage_row(session, user.id, month)
    quota_pages, quota_docs = await resolve_quota(session, user, month)
    page_count = usage.page_count if usage else 0
    return {
        "user_id": user.id,
        "email": user.email,
        "department": user.department,
        "month": month,
        "document_count": usage.document_count if usage else 0,
        "page_count": page_count,
        "success_count": usage.success_count if usage else 0,
        "failed_count": usage.failed_count if usage else 0,
        "cost": round(usage.cost, 4) if usage else 0.0,
        "quota_pages": quota_pages,
        "quota_docs": quota_docs,
        "usage_ratio": round(page_count / quota_pages, 4) if quota_pages else 0.0,
    }


async def cost_report(session: AsyncSession, month: str | None = None) -> dict[str, Any]:
    month = month or current_month()
    rows = (
        await session.execute(
            select(ProcessingUsage, User).join(User, ProcessingUsage.user_id == User.id).where(
                ProcessingUsage.month == month
            )
        )
    ).all()

    total_docs = sum(r[0].document_count for r in rows)
    total_pages = sum(r[0].page_count for r in rows)
    total_cost = round(sum(r[0].cost for r in rows), 4)

    by_department: dict[str, dict[str, Any]] = {}
    by_user: list[dict[str, Any]] = []
    alerts: list[dict[str, Any]] = []

    for usage, user in rows:
        dept = usage.department or user.department or "未分配部门"
        item = by_department.setdefault(
            dept, {"department": dept, "documents": 0, "pages": 0, "cost": 0.0}
        )
        item["documents"] += usage.document_count
        item["pages"] += usage.page_count
        item["cost"] = round(item["cost"] + usage.cost, 4)

        quota_pages, _ = await resolve_quota(session, user, month)
        ratio = round(usage.page_count / quota_pages, 4) if quota_pages else 0.0
        user_row = {
            "user_id": str(user.id),
            "email": user.email,
            "department": dept,
            "documents": usage.document_count,
            "pages": usage.page_count,
            "cost": round(usage.cost, 4),
            "quota_pages": quota_pages,
            "usage_ratio": ratio,
        }
        by_user.append(user_row)
        if quota_pages and ratio >= settings.quota_alert_ratio:
            alerts.append({"email": user.email, "usage_ratio": ratio, "level": "warning"})

    by_user.sort(key=lambda r: r["pages"], reverse=True)
    return {
        "month": month,
        "total_documents": total_docs,
        "total_pages": total_pages,
        "total_cost": total_cost,
        "by_department": sorted(by_department.values(), key=lambda d: d["pages"], reverse=True),
        "by_user": by_user,
        "top_users": by_user[:5],
        "alerts": alerts,
    }
