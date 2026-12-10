"""用量、配额与成本报表接口（CM-01 ~ CM-03）。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import current_user, require_admin
from app.db.models import ProcessingUsage, Quota, User
from app.db.session import get_session
from app.schemas import CostReportOut, QuotaOut, QuotaUpsertIn, UsageOut
from app.services import usage_service

router = APIRouter(prefix="/usage", tags=["用量与配额"])


@router.get("/me", summary="我的用量（CM-01）")
async def my_usage(
    month: str = Query(default=""),
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return await usage_service.usage_overview(session, user, month or usage_service.current_month())


@router.get("/users", response_model=list[UsageOut], summary="全部用户用量（管理员）")
async def all_usage(
    month: str = Query(default=""),
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> list[UsageOut]:
    month = month or usage_service.current_month()
    rows = (
        await session.execute(
            select(ProcessingUsage, User)
            .join(User, ProcessingUsage.user_id == User.id)
            .where(ProcessingUsage.month == month)
            .order_by(ProcessingUsage.page_count.desc())
        )
    ).all()
    result: list[UsageOut] = []
    for usage, user in rows:
        quota_pages, _ = await usage_service.resolve_quota(session, user, month)
        result.append(
            UsageOut(
                user_id=user.id,
                email=user.email,
                department=usage.department or user.department,
                month=month,
                document_count=usage.document_count,
                page_count=usage.page_count,
                success_count=usage.success_count,
                failed_count=usage.failed_count,
                cost=round(usage.cost, 4),
                quota_pages=quota_pages,
                usage_ratio=round(usage.page_count / quota_pages, 4) if quota_pages else 0.0,
            )
        )
    return result


@router.get("/report", response_model=CostReportOut, summary="月度成本报表（CM-04 口径）")
async def cost_report(
    month: str = Query(default=""),
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> CostReportOut:
    report = await usage_service.cost_report(session, month or usage_service.current_month())
    return CostReportOut(**report)


@router.get("/quotas", response_model=list[QuotaOut], summary="配额规则列表（管理员）")
async def list_quotas(
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> list[QuotaOut]:
    rows = (await session.execute(select(Quota).order_by(Quota.created_at.desc()))).scalars().all()
    return [QuotaOut.model_validate(q) for q in rows]


@router.put("/quotas", response_model=QuotaOut, summary="设置用户/部门月度配额（CM-02）")
async def upsert_quota(
    payload: QuotaUpsertIn,
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> QuotaOut:
    stmt = select(Quota).where(
        Quota.scope == payload.scope, Quota.subject_id == payload.subject_id, Quota.month == payload.month
    )
    quota = (await session.execute(stmt)).scalar_one_or_none()
    if quota:
        quota.monthly_pages = payload.monthly_pages
        quota.monthly_docs = payload.monthly_docs
        quota.alert_ratio = payload.alert_ratio
    else:
        quota = Quota(
            scope=payload.scope,
            subject_id=payload.subject_id,
            monthly_pages=payload.monthly_pages,
            monthly_docs=payload.monthly_docs,
            month=payload.month,
            alert_ratio=payload.alert_ratio,
        )
        session.add(quota)
    await session.commit()
    return QuotaOut.model_validate(quota)


@router.get("/months", summary="可查询的月份列表（管理员）")
async def months(
    admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> list[str]:
    rows = (await session.execute(select(ProcessingUsage.month).distinct().order_by(ProcessingUsage.month.desc()))).scalars().all()
    current = datetime.now(UTC).strftime("%Y-%m")
    return list(dict.fromkeys([current, *rows]))
