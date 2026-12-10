"""认证模型：注册 / 登录 / 刷新 / 改密 / Token。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.schemas.user import UserOut


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=64)
    nickname: str = Field(default="", max_length=64)
    role: Literal["user", "doc_engineer"] = "user"

    @field_validator("password")
    @classmethod
    def _pwd(cls, v: str) -> str:
        from app.core.security import validate_password_strength

        if not validate_password_strength(v):
            raise ValueError("密码需 >= 8 位，且包含字母/数字/特殊字符至少两种")
        return v


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class RefreshIn(BaseModel):
    refresh_token: str


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


class PasswordResetIn(BaseModel):
    email: EmailStr


class PasswordResetConfirmIn(BaseModel):
    token: str
    new_password: str = Field(min_length=8, max_length=64)


class PasswordChangeIn(BaseModel):
    old_password: str
    new_password: str = Field(min_length=8, max_length=64)


TokenOut.model_rebuild()
