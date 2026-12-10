"""用户与 API Key 模型。"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field

from app.schemas.common import ORMModel


class UserOut(ORMModel):
    id: uuid.UUID
    email: EmailStr
    nickname: str
    avatar_url: str
    bio: str
    role: str
    department: str
    is_active: bool
    created_at: datetime


class UserUpdateIn(BaseModel):
    nickname: str | None = Field(default=None, max_length=64)
    avatar_url: str | None = Field(default=None, max_length=500)
    bio: str | None = Field(default=None, max_length=500)
    department: str | None = Field(default=None, max_length=64)


class ApiKeyCreateIn(BaseModel):
    name: str = Field(default="default", max_length=64)


class ApiKeyOut(ORMModel):
    id: uuid.UUID
    name: str
    masked: str
    is_active: bool
    last_used_at: datetime | None
    created_at: datetime


class ApiKeyCreatedOut(ApiKeyOut):
    plain_key: str
