"""抽取规则模型。"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class ExtractionRuleIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    doc_class: str = Field(default="", max_length=32)
    pattern: str = Field(min_length=1, max_length=500)
    group_index: int = Field(default=1, ge=0, le=20)
    flags: str = Field(default="", max_length=20)
    priority: int = Field(default=100, ge=0, le=10000)
    is_active: bool = True


class ExtractionRuleUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    doc_class: str | None = Field(default=None, max_length=32)
    pattern: str | None = Field(default=None, min_length=1, max_length=500)
    group_index: int | None = Field(default=None, ge=0, le=20)
    flags: str | None = Field(default=None, max_length=20)
    priority: int | None = Field(default=None, ge=0, le=10000)
    is_active: bool | None = None


class ExtractionRuleOut(ORMModel):
    id: uuid.UUID
    name: str
    doc_class: str
    pattern: str
    group_index: int
    flags: str
    priority: int
    is_active: bool
    created_at: datetime
    updated_at: datetime
