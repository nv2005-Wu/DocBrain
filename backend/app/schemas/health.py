"""健康检查模型。"""

from __future__ import annotations

from pydantic import BaseModel


class HealthOut(BaseModel):
    status: str
    version: str
    database: str
    redis: str
    storage: str
    ocr: str
