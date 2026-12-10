"""密码哈希、JWT、API Key 生成与校验（PRD 8.3 / UC-02 / UC-05）。"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import bcrypt
from jose import JWTError, jwt

from app.core.config import settings

API_KEY_PREFIX = "dbs_"


# ---------------------------------------------------------------- 密码
def hash_password(raw: str) -> str:
    return bcrypt.hashpw(raw.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("utf-8")


def verify_password(raw: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(raw.encode("utf-8"), hashed.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def validate_password_strength(raw: str) -> bool:
    """业务规则：长度 >= 8，且字母/数字/特殊字符至少两类。"""
    if not raw or len(raw) < 8:
        return False
    classes = sum(
        1
        for cond in (
            any(c.isalpha() for c in raw),
            any(c.isdigit() for c in raw),
            any(not c.isalnum() for c in raw),
        )
        if cond
    )
    return classes >= 2


# ---------------------------------------------------------------- JWT
def _create_token(subject: str, token_type: str, expires: timedelta, extra: dict[str, Any] | None = None) -> str:
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": subject,
        "type": token_type,
        "iat": int(now.timestamp()),
        "exp": int((now + expires).timestamp()),
        "iss": settings.app_name,
    }
    if extra:
        payload.update(extra)
    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


def create_access_token(subject: str, role: str) -> str:
    return _create_token(
        subject,
        "access",
        timedelta(minutes=settings.access_token_expire_minutes),
        {"role": role},
    )


def create_refresh_token(subject: str) -> str:
    return _create_token(subject, "refresh", timedelta(days=settings.refresh_token_expire_days))


def create_reset_token(subject: str) -> str:
    return _create_token(subject, "reset", timedelta(minutes=30))


def decode_token(token: str, expected_type: str = "access") -> dict[str, Any]:
    try:
        payload = jwt.decode(
            token,
            settings.secret_key,
            algorithms=[settings.algorithm],
            issuer=settings.app_name,
        )
    except JWTError as exc:  # 过期 / 签名错误 / issuer 不匹配
        raise ValueError("invalid token") from exc
    if payload.get("type") != expected_type:
        raise ValueError(f"token type mismatch, expect {expected_type}")
    return payload


def access_token_expires_in() -> int:
    return settings.access_token_expire_minutes * 60


# ---------------------------------------------------------------- API Key
def generate_api_key() -> tuple[str, str, str, str]:
    """返回 (完整明文, 前缀(含掩码展示), 末4位, sha256哈希)。明文只在创建时返回一次。"""
    body = secrets.token_urlsafe(32)
    plain = f"{API_KEY_PREFIX}{body}"
    prefix = plain[:12]
    last4 = plain[-4:]
    return plain, prefix, last4, hash_api_key(plain)


def hash_api_key(plain: str) -> str:
    return hashlib.sha256(plain.encode("utf-8")).hexdigest()


def mask_api_key(prefix: str, last4: str) -> str:
    return f"{prefix}****{last4}"
