"""Redis 队列观测（PO-04 限流与队列积压可视化）。"""

from __future__ import annotations

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

QUEUE_NAMES = ("high", "default", "low")


def queue_depths() -> dict[str, int]:
    result = {name: 0 for name in QUEUE_NAMES}
    try:
        import redis

        client = redis.Redis.from_url(settings.celery_broker_url, decode_responses=True, socket_timeout=1.5)
        for name in QUEUE_NAMES:
            result[name] = int(client.llen(name))
        client.close()
    except Exception as exc:  # noqa: BLE001
        logger.debug("queue depth unavailable: %s", exc)
    return result
