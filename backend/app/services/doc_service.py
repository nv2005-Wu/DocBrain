"""文档上传 / 管理 / 预览 / 导出（DU-01 ~ DU-05，IE-06，10.3 上传安全）。"""

from __future__ import annotations

import io
import os
import re
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import NotFoundError, ValidationError_
from app.core.infra.storage import StorageError, storage
from app.core.logging import get_logger
from app.core.security.fileguard import UnsafeFileError, scan_upload
from app.db.models import Document, DocumentStatus, User
from app.engines.generation import safe_spreadsheet_text
from app.engines.parsers.base import detect_kind
from app.services import audit_service

logger = get_logger(__name__)

MIME_BY_EXT = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "bmp": "image/bmp",
    "tif": "image/tiff",
    "tiff": "image/tiff",
}


def _sanitize_name(name: str) -> str:
    name = os.path.basename(name.replace("\\", "/"))
    name = re.sub(r"[\x00-\x1f]", "", name).strip()
    return name[:255] or "unnamed"


def _virus_scan(data: bytes, filename: str, kind: str) -> None:
    try:
        scan_upload(data, filename=filename, kind=kind)
    except UnsafeFileError as exc:
        raise ValidationError_(str(exc)) from exc


def _quick_page_count(data: bytes, kind: str) -> int:
    try:
        if kind == "pdf":
            import fitz

            doc = fitz.open(stream=data, filetype="pdf")
            try:
                return doc.page_count
            finally:
                doc.close()
        if kind == "xlsx":
            from openpyxl import load_workbook

            wb = load_workbook(io.BytesIO(data), read_only=True)
            try:
                return max(len(wb.sheetnames), 1)
            finally:
                wb.close()
    except Exception:  # noqa: BLE001
        pass
    return 1


async def upload_document(
    session: AsyncSession,
    user: User,
    *,
    filename: str,
    data: bytes,
    folder: str = "",
    tags: list[str] | None = None,
    ip: str = "",
) -> Document:
    filename = _sanitize_name(filename)
    if not data:
        raise ValidationError_("文件内容为空")
    if len(data) > settings.max_upload_bytes:
        raise ValidationError_(f"文件超过 {settings.max_upload_size_mb}MB 限制")

    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    kind = detect_kind(filename, data)
    if ext not in settings.allowed_ext_set:
        raise ValidationError_(f"不支持的文件类型 .{ext}，允许：{', '.join(sorted(settings.allowed_ext_set))}")
    if kind in {"unknown", "ole", "pptx", "empty"}:
        raise ValidationError_(f"文件内容与扩展名不匹配或格式不受支持（识别为 {kind}）")

    _virus_scan(data, filename, kind)

    doc_id = uuid.uuid4()
    object_key = f"documents/{user.id}/{doc_id}/{filename}"
    try:
        storage.put_bytes(object_key, data)
    except StorageError as exc:
        raise ValidationError_(f"文件存储失败：{exc}") from exc

    document = Document(
        id=doc_id,
        user_id=user.id,
        filename=filename,
        file_path=object_key,
        file_type=kind,
        file_size=len(data),
        page_count=_quick_page_count(data, kind),
        status=DocumentStatus.PENDING.value,
        is_encrypted=settings.encrypt_files,
        folder=folder or "",
        tags=tags or [],
    )
    session.add(document)
    await session.flush()
    await audit_service.log(
        session,
        action="document.upload",
        user_id=user.id,
        resource_type="document",
        resource_id=str(document.id),
        ip=ip,
        detail={"filename": filename, "size": len(data), "kind": kind},
    )
    logger.info("uploaded document id=%s kind=%s size=%s", document.id, kind, len(data))
    return document


async def list_documents(
    session: AsyncSession,
    user: User,
    *,
    page: int = 1,
    size: int = 20,
    keyword: str = "",
    status: str = "",
    file_type: str = "",
    folder: str = "",
    sort: str = "-created_at",
    include_deleted: bool = False,
    all_users: bool = False,
) -> tuple[list[Document], int]:
    stmt: Select = select(Document)
    if not all_users:
        stmt = stmt.where(Document.user_id == user.id)
    if not include_deleted:
        stmt = stmt.where(Document.deleted_at.is_(None))
    if keyword:
        stmt = stmt.where(Document.filename.ilike(f"%{keyword}%"))
    if status:
        stmt = stmt.where(Document.status == status)
    if file_type:
        stmt = stmt.where(Document.file_type == file_type)
    if folder:
        stmt = stmt.where(Document.folder == folder)

    sort_field = sort.lstrip("-")
    column = getattr(Document, sort_field, Document.created_at)
    stmt = stmt.order_by(column.desc() if sort.startswith("-") else column.asc())

    total = int(await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = (
        await session.execute(stmt.offset((page - 1) * size).limit(size))
    ).scalars().all()
    return list(rows), total


async def get_document(session: AsyncSession, user: User, document_id: uuid.UUID, *, all_users: bool = False) -> Document:
    document = await session.get(Document, document_id)
    if not document or document.deleted_at is not None:
        raise NotFoundError("文档不存在或已删除")
    if not all_users and document.user_id != user.id:
        raise NotFoundError("文档不存在或已删除")  # 不泄露他人文档存在性
    return document


async def update_document(
    session: AsyncSession,
    user: User,
    document_id: uuid.UUID,
    *,
    filename: str | None = None,
    folder: str | None = None,
    tags: list[str] | None = None,
    ocr_text: str | None = None,
    ip: str = "",
) -> Document:
    document = await get_document(session, user, document_id)
    if filename:
        document.filename = _sanitize_name(filename)
    if folder is not None:
        document.folder = folder[:128]
    if tags is not None:
        document.tags = [t[:32] for t in tags][:20]
    if ocr_text is not None:
        document.ocr_text = ocr_text
        document.meta = {**(document.meta or {}), "ocr_edited": True, "ocr_edited_at": datetime.now(UTC).isoformat()}
        await audit_service.log(
            session, action="document.ocr_edit", user_id=user.id, resource_type="document",
            resource_id=str(document.id), ip=ip,
        )
    await session.flush()
    return document


async def soft_delete(session: AsyncSession, user: User, document_id: uuid.UUID, *, all_users: bool = False, ip: str = "") -> Document:
    document = await get_document(session, user, document_id, all_users=all_users)
    document.deleted_at = datetime.now(UTC)
    await session.flush()
    await audit_service.log(
        session, action="document.delete", user_id=user.id, resource_type="document",
        resource_id=str(document.id), ip=ip, detail={"policy": f"{settings.soft_delete_days} 天后物理清理"},
    )
    return document


async def purge_expired(session: AsyncSession) -> int:
    """软删除 7 天后物理清理（DU-05 / 10.3 临时文件清理）。"""
    cutoff = datetime.now(UTC) - timedelta(days=settings.soft_delete_days)
    rows = (
        await session.execute(
            select(Document).where(Document.deleted_at.is_not(None), Document.deleted_at <= cutoff)
        )
    ).scalars().all()
    count = 0
    for document in rows:
        try:
            storage.delete(document.file_path)
        except Exception as exc:  # noqa: BLE001
            logger.warning("purge storage failed %s: %s", document.file_path, exc)
        await session.delete(document)
        count += 1
    if count:
        await session.flush()
        logger.info("purged %s expired documents", count)
    return count


async def get_content(document: Document) -> bytes:
    try:
        return storage.get_bytes(document.file_path)
    except StorageError as exc:
        raise NotFoundError("文件已不存在或存储不可用") from exc


def content_type(document: Document) -> str:
    ext = document.filename.rsplit(".", 1)[-1].lower() if "." in document.filename else ""
    return MIME_BY_EXT.get(ext, "application/octet-stream")


async def export_document(document: Document, fmt: str) -> tuple[bytes, str, str]:
    """IE-06 导出：JSON / CSV / Excel。"""
    fmt = fmt.lower()
    base = document.filename.rsplit(".", 1)[0] or "document"

    if fmt == "json":
        import json

        payload = {
            "id": str(document.id),
            "filename": document.filename,
            "file_type": document.file_type,
            "page_count": document.page_count,
            "doc_class": document.doc_class,
            "status": document.status,
            "parsed_text": document.parsed_text,
            "ocr_text": document.ocr_text,
            "entities": document.entities,
            "tables": document.tables,
            "layout": document.layout,
            "meta": document.meta,
            "created_at": document.created_at.isoformat() if document.created_at else None,
        }
        return (
            json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"),
            f"{base}.json",
            "application/json",
        )

    if fmt == "csv":
        from app.engines.ie.tables import tables_to_csv

        lines = ["类型,值,置信度"]
        for entity in document.entities:
            value = str(safe_spreadsheet_text(str(entity.get("value", "")))).replace('"', '""')
            lines.append(f'{entity.get("type","")},"{value}",{entity.get("confidence",0)}')
        safe_tables = [
            {
                **table,
                "rows": [
                    [safe_spreadsheet_text(str(cell)) for cell in row]
                    for row in table.get("rows", [])
                ],
            }
            for table in document.tables
        ]
        content = "\n".join(lines) + "\n\n" + tables_to_csv(safe_tables)
        return content.encode("utf-8-sig"), f"{base}.csv", "text/csv"

    if fmt in {"xlsx", "excel"}:
        from openpyxl import Workbook

        wb = Workbook()
        ws = wb.active
        ws.title = "概览"
        ws.append(["字段", "值"])
        for key, value in (
            ("文件名", document.filename),
            ("类型", document.file_type),
            ("页数", document.page_count),
            ("文档分类", document.doc_class),
            ("状态", document.status),
            ("摘要", (document.meta or {}).get("summary", "")),
        ):
            ws.append([key, safe_spreadsheet_text(str(value))])

        ws2 = wb.create_sheet("实体")
        ws2.append(["类型", "值", "置信度"])
        for entity in document.entities:
            ws2.append(
                [
                    entity.get("type", ""),
                    safe_spreadsheet_text(str(entity.get("value", ""))),
                    entity.get("confidence", 0),
                ]
            )

        for index, table in enumerate(document.tables, start=1):
            sheet = wb.create_sheet(f"表格{index}"[:31])
            for row in table.get("rows", []):
                sheet.append([safe_spreadsheet_text(str(cell)) for cell in row])

        buffer = io.BytesIO()
        wb.save(buffer)
        return (
            buffer.getvalue(),
            f"{base}.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    raise ValidationError_("导出格式仅支持 json / csv / xlsx")


async def stats_for_user(session: AsyncSession, user: User) -> dict[str, int]:
    rows = (
        await session.execute(
            select(Document.status, func.count())
            .where(Document.user_id == user.id, Document.deleted_at.is_(None))
            .group_by(Document.status)
        )
    ).all()
    result = {"total": 0, "pending": 0, "processing": 0, "done": 0, "failed": 0}
    for status, count in rows:
        result[status] = count
        result["total"] += count
    return result


async def recent_documents(session: AsyncSession, user: User, limit: int = 5) -> list[Document]:
    stmt = (
        select(Document)
        .where(Document.user_id == user.id, Document.deleted_at.is_(None))
        .order_by(Document.created_at.desc())
        .limit(limit)
    )
    return list((await session.execute(stmt)).scalars().all())
