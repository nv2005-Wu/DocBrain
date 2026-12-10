"""执行记录模型：run / step / event。"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class PipelineStepOut(ORMModel):
    id: uuid.UUID
    run_id: uuid.UUID
    step_key: str
    step_type: str
    name: str
    sequence: int
    status: str
    attempts: int
    max_attempts: int
    condition: dict[str, Any]
    output_data: dict[str, Any]
    error_message: str
    duration_ms: int
    started_at: datetime | None
    finished_at: datetime | None


class PipelineEventOut(ORMModel):
    id: uuid.UUID
    run_id: uuid.UUID
    seq: int
    event_type: str
    payload: dict[str, Any]
    created_at: datetime


class PipelineRunOut(ORMModel):
    id: uuid.UUID
    task_id: uuid.UUID | None
    workflow_run_id: uuid.UUID | None
    document_id: uuid.UUID | None
    template_id: uuid.UUID | None
    task_type: str
    status: str
    progress: int
    current_step: str
    plan: dict[str, Any]
    config_hash: str
    pipeline_version: str
    result_file_path: str
    error_message: str
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    steps: list[PipelineStepOut] = Field(default_factory=list)


class StepRetryIn(BaseModel):
    step_key: str = Field(min_length=1, max_length=64)
