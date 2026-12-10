"""健康检查：数据库 / Redis / 存储 / OCR（部署探针使用）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.infra.storage import storage
from app.db.session import get_session
from app.schemas import HealthOut
from app.services import ocr_status

router = APIRouter(tags=["健康检查"])


@router.get("/health", response_model=HealthOut, summary="健康检查")
async def health(session: AsyncSession = Depends(get_session)) -> HealthOut:
    database = "ok"
    try:
        await session.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001
        database = f"error: {str(exc)[:80]}"

    redis_state = "ok"
    try:
        from app.core.infra.cache import cache

        cache.set("docbrain:health", "1", ex=30)
        if cache.get("docbrain:health") != "1":
            redis_state = "degraded(memory)"
    except Exception as exc:  # noqa: BLE001
        redis_state = f"error: {str(exc)[:80]}"

    ocr = ocr_status()
    return HealthOut(
        status="ok" if database == "ok" else "degraded",
        version=settings.app_version,
        database=database,
        redis=redis_state,
        storage=storage.backend,
        ocr=ocr,
    )
