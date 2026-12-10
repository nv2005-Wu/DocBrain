"""执行结果落库：文档快照、版本产物、生成文件归档和幂等计费。"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.infra.storage import storage
from app.db.models import (
    Document,
    DocumentStatus,
    DocumentVersion,
    PipelineRun,
    UsageEvent,
    User,
)
from app.runtime.context import PipelineContext
from app.services import usage_service


def apply_ctx_to_document(document: Document, ctx: PipelineContext, *, run_id: str = "") -> None:
    document.page_count = ctx.page_count
    document.parsed_text = getattr(ctx.parse, "text", "") or ctx.text or ""
    document.ocr_text = "\n".join(line["text"] for line in (ctx.ocr or {}).get("lines", []))
    document.layout = {"blocks": ctx.blocks[:2000], "warnings": ctx.warnings[:20]}
    document.entities = ctx.entities
    document.tables = ctx.tables
    document.doc_class = ctx.doc_class
    document.meta = {
        **ctx.meta,
        "summary": ctx.summary,
        "keywords": ctx.keywords,
        "fields": ctx.fields,
        "cost": ctx.cost,
        "warnings": ctx.warnings[:20],
        "pipeline_run_id": run_id,
        "pipeline_version": ctx.meta.get("pipeline_version", ""),
    }
    document.status = DocumentStatus.DONE.value
    document.processed_at = datetime.now(UTC)


def store_generated(user_id: Any, owner_id: Any, ctx: PipelineContext) -> str:
    if not ctx.generated:
        return ""
    output_key = f"outputs/{user_id}/{owner_id}/{ctx.generated['filename']}"
    storage.put_bytes(output_key, ctx.generated["bytes"], encrypt=True)
    return output_key


def build_artifact(ctx: PipelineContext, *, result_file_path: str = "") -> dict[str, Any]:
    parsed = ctx.parse
    return {
        "format": "docbrain.document.v1",
        "text": ctx.text,
        "ocr": ctx.ocr,
        "tables": ctx.tables,
        "blocks": ctx.blocks[:2000],
        "entities": ctx.entities,
        "fields": ctx.fields,
        "doc_class": ctx.doc_class,
        "keywords": ctx.keywords,
        "summary": ctx.summary,
        "cost": ctx.cost,
        "warnings": ctx.warnings[:50],
        "meta": ctx.meta,
        "parse": {
            "text": getattr(parsed, "text", "") or "",
            "pages": getattr(parsed, "pages", ctx.page_count),
            "char_count": getattr(parsed, "char_count", len(ctx.text or "")),
            "metadata": getattr(parsed, "metadata", {}),
        },
        "generated_file": result_file_path,
    }


async def create_document_version(
    session: AsyncSession,
    *,
    document: Document,
    run: PipelineRun,
    ctx: PipelineContext,
    result_file_path: str = "",
) -> DocumentVersion:
    current = int(
        await session.scalar(
            select(func.max(DocumentVersion.version)).where(DocumentVersion.document_id == document.id)
        )
        or 0
    )
    version = DocumentVersion(
        document_id=document.id,
        run_id=run.id,
        version=current + 1,
        pipeline_version=run.pipeline_version,
        model_version=_model_version(ctx),
        config_hash=run.config_hash,
        artifact=build_artifact(ctx, result_file_path=result_file_path),
    )
    session.add(version)
    await session.flush()
    return version


def _model_version(ctx: PipelineContext) -> str:
    parser = str(ctx.meta.get("parser", "") or "")
    ocr = str(ctx.meta.get("ocr_engine", "") or "")
    return f"parser={parser};ocr={ocr}"[:100]


async def record_usage_once(
    session: AsyncSession,
    *,
    user: User,
    run: PipelineRun,
    success: bool,
    pages: int,
    cost: float | Decimal | str = 0,
    ip: str = "",
) -> bool:
    """按 run 维度幂等记账；返回是否本次真正写入。

    费用只在实际交付结果（success）时计入；失败是平台侧问题，
    记账仅作审计（cost=0），不由用户承担重试产生的资源消耗。
    固定 event_key 保证同一 run 的失败/成功各最多记一笔，
    重复投递或并发记账不会重复扣费。
    """
    event_key = f"run:{run.id}:{'success' if success else 'failed'}"
    exists = await session.scalar(select(UsageEvent.id).where(UsageEvent.event_key == event_key))
    if exists:
        return False

    amount = Decimal(str(cost or 0)).quantize(Decimal("0.000001"))
    event = UsageEvent(
        user_id=user.id,
        run_id=run.id,
        event_key=event_key,
        kind="success" if success else "failed",
        document_count=1,
        page_count=max(0, int(pages or 0)),
        cost=amount,
        month=usage_service.current_month(),
        detail={"task_type": run.task_type, "run_status": run.status},
    )
    # 用 SAVEPOINT 隔离幂等冲突：直接 session.rollback() 会连带回滚调用方
    # （_fail_run / _finalize）此前对 run/document/task 的状态写入，
    # 导致"事件表记了失败但 run 仍 RUNNING"的状态不一致。
    try:
        async with session.begin_nested():
            session.add(event)
            await session.flush()
    except IntegrityError:
        return False

    await usage_service.record_usage(
        session,
        user,
        documents=1,
        pages=max(0, int(pages or 0)),
        success=success,
        cost=float(amount),
        ip=ip,
    )
    return True