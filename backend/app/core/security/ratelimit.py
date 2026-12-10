"""API 限流中间件（PRD 8.3：每用户 100 次/分钟）。"""

from __future__ import annotations

import json
import time

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.core.config import settings
from app.core.infra.cache import cache

EXEMPT_PATHS = ("/health", "/api/v1/health", "/docs", "/openapi.json", "/redoc", "/metrics")


class RateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if request.method == "OPTIONS" or path in EXEMPT_PATHS or path.startswith("/static"):
            return await call_next(request)

        identity = (
            request.headers.get("X-API-Key")
            or request.headers.get("Authorization")
            or (request.client.host if request.client else "anonymous")
        )
        bucket = int(time.time() // 60)
        key = f"docbrain:rl:{identity[-32:]}:{bucket}"

        try:
            count = cache.incr(key, ex=70)
        except Exception:  # noqa: BLE001 - 限流故障不应阻断业务
            count = 0

        limit = settings.api_rate_limit_per_minute
        if count and count > limit:
            return JSONResponse(
                status_code=429,
                content={
                    "code": "RATE_LIMITED",
                    "message": f"请求过于频繁，限制 {limit} 次/分钟",
                    "retry_after": 60 - int(time.time() % 60),
                },
                headers={"Retry-After": str(60 - int(time.time() % 60))},
            )

        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(limit)
        response.headers["X-RateLimit-Remaining"] = str(max(0, limit - (count or 0)))
        return response


def _json(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False)
