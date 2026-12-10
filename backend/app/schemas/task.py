"""任务模型。"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel

TaskType = Literal["parse", "ocr", "extract", "generate", "full"]


class TaskCreateIn(BaseModel):
    document_id: uuid.UUID
    task_type: TaskType = "full"
    template_id: uuid.UUID | None = None
    priority: int = Field(default=5, ge=0, le=9)
    config: dict[str, Any] = Field(default_factory=dict)


class BatchTaskCreateIn(BaseModel):
    document_ids: list[uuid.UUID]
    task_type: TaskType = "full"
    template_id: uuid.UUID | None = None
    priority: int = Field(default=5, ge=0, le=9)
    config: dict[str, Any] = Field(default_factory=dict)


class TaskOut(ORMModel):
    id: uuid.UUID
    document_id: uuid.UUID | None
    template_id: uuid.UUID | None
    task_type: str
    status: str
    priority: int
    progress: int
    retry_count: int
    duration_ms: int
    error_message: str
    result_file_path: str
    output_data: dict[str, Any]
    created_at: datetime
    finished_at: datetime | None
    run_id: uuid.UUID | None = None
