"""文档结果版本查询与差异比较。"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.db.models import DocumentVersion


async def list_versions(
    session: AsyncSession,
    document_id: uuid.UUID,
    *,
    page: int = 1,
    size: int = 20,
) -> tuple[list[DocumentVersion], int]:
    stmt = select(DocumentVersion).where(DocumentVersion.document_id == document_id)
    total = int(await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    stmt = stmt.order_by(DocumentVersion.version.desc()).offset((page - 1) * size).limit(size)
    return list((await session.execute(stmt)).scalars().all()), total


async def get_version(session: AsyncSession, document_id: uuid.UUID, version: int) -> DocumentVersion:
    row = (
        await session.execute(
            select(DocumentVersion).where(
                DocumentVersion.document_id == document_id,
                DocumentVersion.version == version,
            )
        )
    ).scalar_one_or_none()
    if not row:
        raise NotFoundError("文档版本不存在")
    return row


async def compare_versions(
    session: AsyncSession,
    document_id: uuid.UUID,
    left_version: int,
    right_version: int,
) -> dict[str, Any]:
    left = await get_version(session, document_id, left_version)
    right = await get_version(session, document_id, right_version)
    old = left.artifact or {}
    new = right.artifact or {}
    sections = (
        "text",
        "ocr",
        "tables",
        "entities",
        "fields",
        "doc_class",
        "keywords",
        "summary",
        "cost",
        "meta",
        "generated_file",
    )
    changed = [key for key in sections if old.get(key) != new.get(key)]
    old_fields = dict(old.get("fields") or {})
    new_fields = dict(new.get("fields") or {})
    common = set(old_fields) & set(new_fields)
    return {
        "document_id": document_id,
        "left_version": left_version,
        "right_version": right_version,
        "changed_sections": changed,
        "fields_added": sorted(set(new_fields) - set(old_fields)),
        "fields_removed": sorted(set(old_fields) - set(new_fields)),
        "fields_changed": sorted(key for key in common if old_fields[key] != new_fields[key]),
        "text_length_left": len(str(old.get("text") or "")),
        "text_length_right": len(str(new.get("text") or "")),
        "entity_count_left": len(old.get("entities") or []),
        "entity_count_right": len(new.get("entities") or []),
        "table_count_left": len(old.get("tables") or []),
        "table_count_right": len(new.get("tables") or []),
    }