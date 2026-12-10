"""文档模型：基础信息、详情、批量上传、结果版本。"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class DocumentOut(ORMModel):
    id: uuid.UUID
    filename: str
    file_type: str
    file_size: int
    page_count: int
    status: str
    doc_class: str
    folder: str
    tags: list[str]
    created_at: datetime
    processed_at: datetime | None


class DocumentDetailOut(DocumentOut):
    parsed_text: str
    ocr_text: str
    layout: dict[str, Any]
    entities: list[dict[str, Any]]
    tables: list[dict[str, Any]]
    meta: dict[str, Any]


class DocumentUpdateIn(BaseModel):
    filename: str | None = Field(default=None, max_length=255)
    folder: str | None = Field(default=None, max_length=128)
    tags: list[str] | None = None
    ocr_text: str | None = None  # OC-06 在线校对


class UploadItemOut(BaseModel):
    document_id: uuid.UUID
    filename: str
    status: str
    message: str = ""


class UploadBatchOut(BaseModel):
    items: list[UploadItemOut]
    accepted: int
    rejected: int


class DocumentVersionOut(ORMModel):
    id: uuid.UUID
    document_id: uuid.UUID
    run_id: uuid.UUID | None
    version: int
    pipeline_version: str
    model_version: str
    config_hash: str
    created_at: datetime


class DocumentVersionDetailOut(DocumentVersionOut):
    artifact: dict[str, Any]


class DocumentVersionCompareOut(BaseModel):
    document_id: uuid.UUID
    left_version: int
    right_version: int
    changed_sections: list[str]
    fields_added: list[str]
    fields_removed: list[str]
    fields_changed: list[str]
    text_length_left: int
    text_length_right: int
    entity_count_left: int
    entity_count_right: int
    table_count_left: int
    table_count_right: int
