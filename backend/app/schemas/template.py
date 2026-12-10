"""模板与生成模型。"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class TemplateOut(ORMModel):
    id: uuid.UUID
    name: str
    type: str
    description: str
    variables: list[dict[str, Any]]
    structure: dict[str, Any] | None = None
    version: int
    is_active: bool
    used_count: int
    created_at: datetime


class TemplateVersionOut(ORMModel):
    id: uuid.UUID
    template_id: uuid.UUID
    version: int
    structure: dict[str, Any]
    variables: list[dict[str, Any]]
    created_by: uuid.UUID | None
    created_at: datetime


class TemplateVersionDetailOut(TemplateVersionOut):
    content_base64: str = ""


class TemplateUpdateIn(BaseModel):
    name: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=255)
    variables: list[dict[str, Any]] | None = None
    structure: dict[str, Any] | None = None
    is_active: bool | None = None


class GenerateIn(BaseModel):
    document_id: uuid.UUID | None = None
    template_id: uuid.UUID | None = None  # 也可由路径参数提供
    data: dict[str, Any] = Field(default_factory=dict)
    filename: str | None = None


class GenerateBatchIn(BaseModel):
    document_id: uuid.UUID | None = None
    items: list[dict[str, Any]] = Field(default_factory=list)
    priority: int = Field(default=5, ge=0, le=9)
