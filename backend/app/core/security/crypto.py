"""AES-256-GCM 静态加密（PRD 10.2 文件 AES 加密存储）。"""

from __future__ import annotations

import hashlib
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import settings

_MAGIC = b"DBENC1"  # 标记已加密内容，便于平滑兼容明文历史文件


def _key() -> bytes:
    raw = settings.encryption_key.encode("utf-8")
    # 统一派生为 32 字节，同时允许用户配置任意长度的口令
    return hashlib.sha256(raw).digest()


def encrypt_bytes(data: bytes) -> bytes:
    nonce = os.urandom(12)
    cipher = AESGCM(_key())
    return _MAGIC + nonce + cipher.encrypt(nonce, data, None)


def decrypt_bytes(data: bytes) -> bytes:
    if not data.startswith(_MAGIC):
        return data  # 历史明文
    nonce = data[len(_MAGIC) : len(_MAGIC) + 12]
    payload = data[len(_MAGIC) + 12 :]
    cipher = AESGCM(_key())
    return cipher.decrypt(nonce, payload, None)
