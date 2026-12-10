"""认证与安全防护。

子模块职责：
- auth.py       密码哈希 / JWT / API Key
- crypto.py     文件 AES-256-GCM 加解密
- fileguard.py  上传压缩炸弹、图片解压炸弹、EICAR / ClamAV 扫描
- ratelimit.py  API 限流中间件
- net.py        Webhook 回调的 SSRF 防护
"""

from app.core.security.auth import (
    API_KEY_PREFIX,
    access_token_expires_in,
    create_access_token,
    create_refresh_token,
    create_reset_token,
    decode_token,
    generate_api_key,
    hash_api_key,
    hash_password,
    mask_api_key,
    validate_password_strength,
    verify_password,
)
from app.core.security.crypto import decrypt_bytes, encrypt_bytes
from app.core.security.fileguard import (
    UnsafeFileError,
    inspect_archive,
    inspect_image,
    scan_template,
    scan_upload,
)
from app.core.security.net import UnsafeUrlError, post_webhook, validate_public_http_url
from app.core.security.ratelimit import RateLimitMiddleware

__all__ = [
    "API_KEY_PREFIX",
    "RateLimitMiddleware",
    "UnsafeFileError",
    "UnsafeUrlError",
    "access_token_expires_in",
    "create_access_token",
    "create_refresh_token",
    "create_reset_token",
    "decrypt_bytes",
    "decode_token",
    "encrypt_bytes",
    "generate_api_key",
    "hash_api_key",
    "hash_password",
    "inspect_archive",
    "inspect_image",
    "mask_api_key",
    "post_webhook",
    "scan_template",
    "scan_upload",
    "validate_password_strength",
    "validate_public_http_url",
    "verify_password",
]
