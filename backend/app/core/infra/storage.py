"""统一对象存储门面：MinIO(S3) / 本地文件系统，写入时按配置做 AES 加密。"""

from __future__ import annotations

import io
import mimetypes
from pathlib import Path

from app.core.config import settings
from app.core.logging import get_logger
from app.core.security.crypto import decrypt_bytes, encrypt_bytes

logger = get_logger(__name__)


class StorageError(RuntimeError):
    pass


class Storage:
    """对外只暴露 put_bytes / get_bytes / delete / exists / presigned_url。"""

    def __init__(self) -> None:
        self._minio = None
        self._bucket = settings.s3_bucket
        self._backend = "local"
        if settings.s3_endpoint:
            try:
                from minio import Minio

                self._minio = Minio(
                    settings.s3_endpoint,
                    access_key=settings.s3_access_key,
                    secret_key=settings.s3_secret_key,
                    secure=settings.s3_secure,
                )
                self._backend = "minio"
            except Exception as exc:  # noqa: BLE001
                logger.warning("minio init failed, fallback to local storage: %s", exc)
        self._root = settings.local_storage_path

    @property
    def backend(self) -> str:
        return self._backend

    # ------------------------------------------------------------ 初始化
    def ensure_bucket(self) -> None:
        if not self._minio:
            self._root.mkdir(parents=True, exist_ok=True)
            return
        try:
            if not self._minio.bucket_exists(self._bucket):
                self._minio.make_bucket(self._bucket)
                logger.info("created bucket %s", self._bucket)
        except Exception as exc:  # noqa: BLE001
            logger.warning("ensure bucket failed: %s", exc)

    # ------------------------------------------------------------ 路径
    def _local_path(self, key: str) -> Path:
        target = (self._root / key).resolve()
        if not str(target).startswith(str(self._root.resolve())):
            raise StorageError("illegal object key")
        return target

    @staticmethod
    def _content_type(key: str) -> str:
        return mimetypes.guess_type(key)[0] or "application/octet-stream"

    # ------------------------------------------------------------ 读写
    def put_bytes(self, key: str, data: bytes, encrypt: bool | None = None) -> None:
        do_encrypt = settings.encrypt_files if encrypt is None else encrypt
        payload = encrypt_bytes(data) if do_encrypt else data
        if self._minio:
            try:
                self._minio.put_object(
                    self._bucket,
                    key,
                    io.BytesIO(payload),
                    length=len(payload),
                    content_type=self._content_type(key),
                )
                return
            except Exception as exc:
                raise StorageError(f"minio put failed: {exc}") from exc
        path = self._local_path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)

    def get_bytes(self, key: str) -> bytes:
        if self._minio:
            try:
                resp = self._minio.get_object(self._bucket, key)
                try:
                    raw = resp.read()
                finally:
                    resp.close()
                    resp.release_conn()
            except Exception as exc:
                raise StorageError(f"minio get failed: {exc}") from exc
        else:
            path = self._local_path(key)
            if not path.exists():
                raise StorageError(f"object not found: {key}")
            raw = path.read_bytes()
        return decrypt_bytes(raw)

    def put_text(self, key: str, text: str) -> None:
        self.put_bytes(key, text.encode("utf-8"))

    def get_text(self, key: str) -> str:
        return self.get_bytes(key).decode("utf-8", errors="ignore")

    def exists(self, key: str) -> bool:
        if self._minio:
            try:
                self._minio.stat_object(self._bucket, key)
                return True
            except Exception:  # noqa: BLE001
                return False
        return self._local_path(key).exists()

    def delete(self, key: str) -> None:
        if self._minio:
            try:
                self._minio.remove_object(self._bucket, key)
            except Exception as exc:  # noqa: BLE001
                logger.warning("minio delete failed %s: %s", key, exc)
            return
        path = self._local_path(key)
        if path.exists():
            path.unlink()

    def presigned_url(self, key: str, expires_seconds: int = 3600) -> str | None:
        """MinIO 场景返回直链；本地模式返回 None，由 API 代理输出。"""
        if not self._minio:
            return None
        from datetime import timedelta

        try:
            return self._minio.presigned_get_object(
                self._bucket, key, expires=timedelta(seconds=expires_seconds)
            )
        except Exception:  # noqa: BLE001
            return None


storage = Storage()
