"""用量 / 配额 / 审计 / 管理台模型。"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class UsageOut(BaseModel):
    user_id: uuid.UUID
    email: str
    department: str
    month: str
    document_count: int
    page_count: int
    success_count: int
    failed_count: int
    cost: float
    quota_pages: int
    usage_ratio: float


class QuotaUpsertIn(BaseModel):
    scope: Literal["user", "department"] = "user"
    subject_id: str
    monthly_pages: int = Field(default=0, ge=0)
    monthly_docs: int = Field(default=0, ge=0)
    month: str = ""
    alert_ratio: float = Field(default=0.8, ge=0.1, le=1.0)


class QuotaOut(ORMModel):
    id: uuid.UUID
    scope: str
    subject_id: str
    monthly_pages: int
    monthly_docs: int
    month: str
    alert_ratio: float


class CostReportOut(BaseModel):
    month: str
    total_documents: int
    total_pages: int
    total_cost: float
    by_department: list[dict[str, Any]]
    by_user: list[dict[str, Any]]
    top_users: list[dict[str, Any]]
    alerts: list[dict[str, Any]]


class AuditOut(ORMModel):
    id: uuid.UUID
    user_id: uuid.UUID | None
    action: str
    resource_type: str
    resource_id: str
    ip: str
    detail: dict[str, Any]
    created_at: datetime


class AdminUserActionIn(BaseModel):
    is_active: bool | None = None
    role: Literal["user", "doc_engineer", "admin"] | None = None
    department: str | None = Field(default=None, max_length=64)


class AdminStatsOut(BaseModel):
    users: int
    documents: int
    tasks: int
    failed_tasks: int
    storage_backend: str
    storage_encrypt: bool
    ocr_engine: str
    ocr_available: bool
    task_mode: str
    queue_depths: dict[str, int]
