"""基础设施门面：对象存储 / 缓存 / 队列观测。

- storage.py       MinIO(S3) 与本地文件系统统一门面（写入加密）
- cache.py         Redis 缓存与限流计数，不可用时降级为进程内实现
- redis_utils.py   Celery 队列积压观测
"""

from app.core.infra.cache import Cache, cache
from app.core.infra.redis_utils import queue_depths
from app.core.infra.storage import Storage, StorageError, storage

__all__ = ["Cache", "Storage", "StorageError", "cache", "queue_depths", "storage"]
