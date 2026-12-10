"""外部回调安全：限制协议、凭据、私网/环回地址和重定向，避免 SSRF。"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlsplit

import httpx

from app.core.config import settings


class UnsafeUrlError(ValueError):
    pass


def validate_public_http_url(url: str, *, allow_private: bool | None = None) -> str:
    raw = (url or "").strip()
    if not raw:
        raise UnsafeUrlError("URL 不能为空")
    if len(raw) > 500:
        raise UnsafeUrlError("URL 过长")
    parts = urlsplit(raw)
    if parts.scheme not in {"http", "https"}:
        raise UnsafeUrlError("仅允许 http/https URL")
    if parts.username or parts.password:
        raise UnsafeUrlError("URL 不允许包含凭据")
    host = (parts.hostname or "").strip().lower()
    if not host:
        raise UnsafeUrlError("URL 缺少主机名")
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".localhost"):
        raise UnsafeUrlError("不允许访问本机地址")

    allow_private = settings.webhook_allow_private if allow_private is None else allow_private
    if allow_private:
        return raw
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, parts.port or (443 if parts.scheme == "https" else 80))}
    except OSError as exc:
        raise UnsafeUrlError(f"无法解析主机：{exc}") from exc
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            raise UnsafeUrlError("不允许访问内网或保留地址")
    return raw


async def post_webhook(url: str, payload: dict) -> None:
    safe_url = validate_public_http_url(url)
    timeout = httpx.Timeout(settings.webhook_timeout_seconds)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False, trust_env=False) as client:
        resp = await client.post(safe_url, json=payload)
        if resp.status_code >= 400:
            raise httpx.HTTPStatusError(
                f"webhook returned {resp.status_code}", request=resp.request, response=resp
            )