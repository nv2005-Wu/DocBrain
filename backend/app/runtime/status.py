"""运行状态常量与超时判定。

engine 与 run_service 历史上各写了一份 `_is_stale`，行为还不一致
（engine 硬编码 900 秒，run_service 读配置）。这里收敛为唯一实现，
避免两处判定漂移。
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logging import get_logger
from app.db.models import PipelineRun, RunStatus, StepStatus

logger = get_logger(__name__)

TERMINAL_RUN_STATUSES = frozenset(
    {RunStatus.SUCCESS.value, RunStatus.FAILED.value, RunStatus.CANCELLED.value}
)
TERMINAL_STEP_STATUSES = frozenset({StepStatus.SUCCESS.value, StepStatus.SKIPPED.value})


def is_stale(run: PipelineRun, seconds: int | None = None) -> bool:
    """run 是否已长时间无进展。

    seconds 缺省读 settings.pipeline_stale_seconds。updated_at / started_at
    都为空时视为陈旧：时间信息不可信的记录不能当作“正在跑”。
    """
    reference = run.updated_at or run.started_at
    if not reference:
        return True
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=UTC)
    limit = seconds if seconds is not None else settings.pipeline_stale_seconds
    return (datetime.now(UTC) - reference).total_seconds() > limit


# ---------------------------------------------------------------- 执行租约
# 判定规则：租约未过期即视为有人在执行，"是否存活"由心跳续约证明。
# 僵尸任务停止续约后租约自然过期，其他 worker 才能原子接管。

def new_owner() -> str:
    return uuid.uuid4().hex


def lease_active(run: PipelineRun, *, now: datetime | None = None) -> bool:
    """租约是否仍有效：无租约视为无效（可被接管）。"""
    if not run.lease_owner or not run.lease_expires_at:
        return False
    expiry = run.lease_expires_at
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=UTC)
    return expiry > (now or datetime.now(UTC))


async def try_acquire_lease(
    session: AsyncSession,
    run: PipelineRun,
    owner: str,
    *,
    now: datetime | None = None,
) -> bool:
    """原子抢占租约。仅当无有效租约、或自己已持有时成功。

    用一条带 WHERE 的 UPDATE + rowcount 判定，避免"先读后写"的竞态：
    两个 worker 同时读到无租约时，只有一个能 UPDATE 成功。
    """
    now = now or datetime.now(UTC)
    expiry = now + timedelta(seconds=settings.pipeline_lease_seconds)
    result = await session.execute(
        update(PipelineRun)
        .where(PipelineRun.id == run.id)
        .where(PipelineRun.status.in_([RunStatus.PENDING.value, RunStatus.RUNNING.value]))
        .where(
            (PipelineRun.lease_owner.is_(None))
            | (PipelineRun.lease_owner == owner)
            | (PipelineRun.lease_expires_at.is_(None))
            | (PipelineRun.lease_expires_at <= now)
        )
        .values(lease_owner=owner, lease_expires_at=expiry)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        await session.rollback()
        return False
    run.lease_owner = owner
    run.lease_expires_at = expiry
    return True


async def renew_lease(session: AsyncSession, run_id: Any, owner: str) -> bool:
    """心跳续约。返回 False 表示租约已被他人接管，当前执行者应让出。"""
    expiry = datetime.now(UTC) + timedelta(seconds=settings.pipeline_lease_seconds)
    result = await session.execute(
        update(PipelineRun)
        .where(PipelineRun.id == run_id)
        .where(PipelineRun.lease_owner == owner)
        .values(lease_expires_at=expiry)
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    return result.rowcount == 1


async def release_lease(session: AsyncSession, run_id: Any, owner: str) -> None:
    """只在仍持有租约时释放，避免误删接管者的租约。"""
    await session.execute(
        update(PipelineRun)
        .where(PipelineRun.id == run_id)
        .where(PipelineRun.lease_owner == owner)
        .values(lease_owner=None, lease_expires_at=None)
        .execution_options(synchronize_session=False)
    )
    await session.commit()


async def lease_heartbeat(run_id: Any, owner: str) -> None:
    """后台心跳：定期续约；一旦续约失败（被接管）立即停止。"""
    from app.db.session import SessionLocal

    interval = max(1, settings.pipeline_heartbeat_seconds)
    while True:
        await asyncio.sleep(interval)
        try:
            async with SessionLocal() as session:
                ok = await renew_lease(session, run_id, owner)
        except Exception as exc:  # noqa: BLE001
            logger.warning("lease heartbeat failed for run %s: %s", run_id, exc)
            continue
        if not ok:
            logger.warning("lease lost for run %s (owner %s), yielding", run_id, owner)
            return
