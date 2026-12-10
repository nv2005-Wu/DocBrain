"""工作流与定时任务模型。"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class WorkflowStepIn(BaseModel):
    id: str = Field(default="", max_length=64)
    type: Literal["parse", "ocr", "extract", "generate"] = "parse"
    name: str = ""
    config: dict[str, Any] = Field(default_factory=dict)


class WorkflowCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=255)
    steps: list[WorkflowStepIn] = Field(default_factory=list)


class WorkflowUpdateIn(BaseModel):
    name: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=255)
    steps: list[WorkflowStepIn] | None = None
    is_active: bool | None = None


class WorkflowOut(ORMModel):
    id: uuid.UUID
    name: str
    description: str
    steps: list[dict[str, Any]]
    is_active: bool
    run_count: int
    created_at: datetime


class RunCreateIn(BaseModel):
    document_id: uuid.UUID
    priority: int = Field(default=5, ge=0, le=9)


class RunOut(ORMModel):
    id: uuid.UUID
    workflow_id: uuid.UUID
    document_id: uuid.UUID | None
    status: str
    current_step: str
    steps_state: list[dict[str, Any]]
    error_message: str
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class ScheduledJobCreateIn(BaseModel):
    workflow_id: uuid.UUID
    name: str = Field(min_length=1, max_length=100)
    cron: str = Field(default="0 2 * * *", max_length=64)
    watch_dir: str = Field(default="", max_length=500)
    webhook_url: str = Field(default="", max_length=500)
    is_active: bool = True


class ScheduledJobOut(ORMModel):
    id: uuid.UUID
    workflow_id: uuid.UUID
    name: str
    cron: str
    watch_dir: str
    is_active: bool
    last_run_at: datetime | None
    next_run_at: datetime | None
    last_status: str
