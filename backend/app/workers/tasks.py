"""Celery 任务定义。每个任务独立事件循环，并在结束时释放连接池。"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

from app.core.logging import get_logger, setup_logging
from app.db.session import SessionLocal, dispose_engine
from app.runtime.engine import PipelineEngine
from app.services.process_service import execute_task
from app.services.workflow_service import poll_scheduled_jobs
from app.workers.celery_app import celery_app

logger = get_logger(__name__)
setup_logging()


def _run(coro: Any) -> Any:
    """在全新事件循环中执行协程，结束后释放 async 引擎，避免跨 loop 复用连接。"""

    async def wrapper() -> Any:
        try:
            return await coro
        finally:
            await dispose_engine()

    return asyncio.run(wrapper())


@celery_app.task(name="docbrain.process_task", bind=True, max_retries=0)
def process_task(self, task_id: str) -> dict[str, str]:
    logger.info("celery process_task start %s", task_id)
    _run(execute_task(uuid.UUID(task_id)))
    return {"task_id": task_id, "status": "finished"}


@celery_app.task(name="docbrain.execute_run", bind=True, max_retries=0)
def execute_pipeline_run(self, run_id: str) -> dict[str, str]:
    logger.info("celery execute_run start %s", run_id)
    _run(PipelineEngine().execute(uuid.UUID(run_id)))
    return {"run_id": run_id, "status": "finished"}


@celery_app.task(name="docbrain.poll_schedules")
def poll_schedules() -> dict[str, int]:
    triggered = _run(poll_scheduled_jobs())
    return {"triggered": int(triggered or 0)}


@celery_app.task(name="docbrain.purge_documents")
def purge_documents() -> dict[str, int]:
    from app.services.doc_service import purge_expired

    async def _purge() -> int:
        async with SessionLocal() as session:
            count = await purge_expired(session)
            await session.commit()
            return count

    return {"purged": int(_run(_purge()) or 0)}
