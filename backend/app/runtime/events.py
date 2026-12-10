"""持久化任务事件，SSE 从事件表恢复。"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import PipelineEvent, PipelineRun


async def append_event(
    session: AsyncSession,
    run_id: uuid.UUID,
    event_type: str,
    payload: dict[str, Any] | None = None,
) -> PipelineEvent:
    # 锁住 run 行，使同一 run 的事件序号分配串行化。
    # 原实现 max(seq)+1 在应用层并发计算，两个执行者会拿到相同 seq 并触发
    # uq_pipeline_events_run_seq 冲突，进而回滚整个事务。
    await session.execute(select(PipelineRun.id).where(PipelineRun.id == run_id).with_for_update())
    current = int(
        await session.scalar(select(func.max(PipelineEvent.seq)).where(PipelineEvent.run_id == run_id)) or 0
    )
    event = PipelineEvent(
        run_id=run_id,
        seq=current + 1,
        event_type=event_type[:32],
        payload=payload or {},
    )
    session.add(event)
    await session.flush()
    return event


async def list_events(
    session: AsyncSession,
    run_id: uuid.UUID,
    *,
    after_seq: int = 0,
    limit: int = 200,
) -> list[PipelineEvent]:
    stmt = (
        select(PipelineEvent)
        .where(PipelineEvent.run_id == run_id, PipelineEvent.seq > after_seq)
        .order_by(PipelineEvent.seq.asc())
        .limit(limit)
    )
    return list((await session.execute(stmt)).scalars().all())