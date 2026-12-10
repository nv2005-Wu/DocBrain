"""Redis 缓存/限流门面，Redis 不可用时自动降级为进程内实现（保证本地可跑）。"""

from __future__ import annotations

import contextlib
import threading
import time
from typing import Any

import redis

from app.core.config import settings

_MEMORY: dict[str, tuple[str, float | None]] = {}
_MEMORY_LOCK = threading.Lock()


class Cache:
    def __init__(self) -> None:
        self._client: redis.Redis | None = None
        self._client_failed = False

    # -------------------------------------------------------------- 连接
    def _redis(self) -> redis.Redis | None:
        if self._client_failed:
            return None
        if self._client is not None:
            return self._client
        try:
            client = redis.Redis.from_url(settings.redis_url, decode_responses=True, socket_timeout=1.5)
            client.ping()
            self._client = client
        except Exception:  # noqa: BLE001 - 降级为内存
            self._client_failed = True
            return None
        return self._client

    # -------------------------------------------------------------- 基础
    def get(self, key: str) -> str | None:
        client = self._redis()
        if client:
            try:
                return client.get(key)
            except Exception:  # noqa: BLE001
                pass
        with _MEMORY_LOCK:
            item = _MEMORY.get(key)
            if not item:
                return None
            value, expire_at = item
            if expire_at and expire_at < time.time():
                _MEMORY.pop(key, None)
                return None
            return value

    def set(self, key: str, value: str, ex: int | None = None) -> None:
        client = self._redis()
        if client:
            try:
                client.set(key, value, ex=ex)
                return
            except Exception:  # noqa: BLE001
                pass
        with _MEMORY_LOCK:
            _MEMORY[key] = (value, time.time() + ex if ex else None)

    def delete(self, key: str) -> None:
        client = self._redis()
        if client:
            with contextlib.suppress(Exception):
                client.delete(key)
        with _MEMORY_LOCK:
            _MEMORY.pop(key, None)

    def incr(self, key: str, ex: int | None = None) -> int:
        client = self._redis()
        if client:
            try:
                value = client.incr(key)
                if ex and value == 1:
                    client.expire(key, ex)
                return int(value)
            except Exception:  # noqa: BLE001
                pass
        with _MEMORY_LOCK:
            cur, expire_at = _MEMORY.get(key, ("0", None))
            new = int(cur) + 1
            if expire_at and expire_at < time.time():
                expire_at, new = (time.time() + ex if ex else None), 1
            _MEMORY[key] = (str(new), expire_at if expire_at else (time.time() + ex if ex else None))
            return new

    def push_json(self, key: str, payload: Any, ex: int = 3600) -> None:
        import json

        self.set(key, json.dumps(payload, ensure_ascii=False, default=str), ex=ex)

    def read_json(self, key: str) -> Any | None:
        import json

        raw = self.get(key)
        return json.loads(raw) if raw else None


cache = Cache()
