"""上传文件安全：压缩炸弹、图片解压炸弹、EICAR 与可选 ClamAV 扫描。"""

from __future__ import annotations

import io
import socket
import struct
import zipfile

from PIL import Image, UnidentifiedImageError

from app.core.config import settings

EICAR_SIGNATURE = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR"
MAX_ARCHIVE_ENTRIES = 5000
MAX_ARCHIVE_BYTES = 512 * 1024 * 1024
MAX_ARCHIVE_RATIO = 200
MAX_IMAGE_PIXELS = 40_000_000


class UnsafeFileError(ValueError):
    pass


def inspect_archive(data: bytes, *, label: str = "文档") -> None:
    if not data.startswith(b"PK"):
        return
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_ARCHIVE_ENTRIES:
                raise UnsafeFileError(f"{label}压缩包条目过多")
            total_size = 0
            compressed = 0
            for info in infos:
                if info.flag_bits & 0x1:
                    raise UnsafeFileError(f"{label}不允许加密压缩包")
                if info.file_size > MAX_ARCHIVE_BYTES:
                    raise UnsafeFileError(f"{label}内部文件过大")
                total_size += info.file_size
                compressed += max(info.compress_size, 1)
            if total_size > MAX_ARCHIVE_BYTES:
                raise UnsafeFileError(f"{label}解压后体积过大")
            if total_size / max(compressed, 1) > MAX_ARCHIVE_RATIO:
                raise UnsafeFileError(f"{label}压缩比异常，疑似压缩炸弹")
    except zipfile.BadZipFile as exc:
        raise UnsafeFileError(f"{label}压缩包损坏") from exc


def inspect_image(data: bytes) -> None:
    try:
        with Image.open(io.BytesIO(data)) as image:
            width, height = image.size
            if width <= 0 or height <= 0 or width * height > MAX_IMAGE_PIXELS:
                raise UnsafeFileError("图片像素数超出安全限制")
    except UnidentifiedImageError as exc:
        raise UnsafeFileError("图片格式无法识别") from exc


def _scan_clamd(data: bytes) -> None:
    if not settings.clamav_host:
        raise UnsafeFileError("已启用 ClamAV 扫描但未配置 CLAMAV_HOST")
    with socket.create_connection(
        (settings.clamav_host, settings.clamav_port), timeout=5
    ) as sock:
        sock.sendall(b"zINSTREAM\0")
        for offset in range(0, len(data), 64 * 1024):
            chunk = data[offset : offset + 64 * 1024]
            sock.sendall(struct.pack("!I", len(chunk)) + chunk)
        sock.sendall(struct.pack("!I", 0))
        response = b""
        while True:
            part = sock.recv(4096)
            if not part:
                break
            response += part
            if b"\0" in part or len(response) > 65536:
                break
    if b"FOUND" in response:
        raise UnsafeFileError("文件命中病毒特征")


def scan_upload(data: bytes, *, filename: str, kind: str) -> None:
    if settings.virus_scan_mode == "off":
        return
    if EICAR_SIGNATURE in data[:4096]:
        raise UnsafeFileError(f"文件命中病毒特征（EICAR）：{filename}")
    if kind in {"docx", "xlsx"}:
        inspect_archive(data, label="Office 文档")
    if kind == "image":
        inspect_image(data)
    if settings.virus_scan_mode == "clamd":
        _scan_clamd(data)


def scan_template(data: bytes, tpl_type: str) -> None:
    if settings.virus_scan_mode == "off":
        return
    if EICAR_SIGNATURE in data[:4096]:
        raise UnsafeFileError("模板命中病毒特征（EICAR）")
    if tpl_type in {"word", "excel"}:
        inspect_archive(data, label="模板")
    if settings.virus_scan_mode == "clamd":
        _scan_clamd(data)