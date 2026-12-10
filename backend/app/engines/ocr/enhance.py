"""图像增强（OC-03）：灰度、自动对比度、去噪、纠偏、分辨率补强。"""

from __future__ import annotations

import io

import numpy as np
from PIL import Image, ImageFilter, ImageOps

from app.core.logging import get_logger

logger = get_logger(__name__)


def _deskew(gray: Image.Image, max_angle: float = 6.0, step: float = 1.0) -> tuple[Image.Image, float]:
    """投影法估计倾斜角，返回纠偏后的图像与角度。"""
    small = gray.copy()
    if small.width > 600:
        ratio = 600 / small.width
        small = small.resize((600, max(1, int(small.height * ratio))), Image.Resampling.BILINEAR)

    arr = np.array(small, dtype=np.uint8)
    binary = arr < 160  # 暗像素视为文字
    if binary.sum() < 50:
        return gray, 0.0

    best_angle, best_score = 0.0, -1.0
    angle = -max_angle
    while angle <= max_angle + 1e-9:
        rotated = small.rotate(angle, resample=Image.Resampling.BILINEAR, expand=False, fillcolor=255)
        b = np.array(rotated, dtype=np.uint8) < 160
        profile = b.sum(axis=1).astype(np.float64)
        score = float(np.var(profile))
        if score > best_score:
            best_angle, best_score = angle, score
        angle += step

    if abs(best_angle) < 0.5:
        return gray, 0.0
    fixed = gray.rotate(best_angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=255)
    return fixed, best_angle


def enhance_image(image_bytes: bytes, *, denoise: bool = True, deskew: bool = True, upscale: bool = True) -> bytes:
    """返回增强后的 PNG 字节流。任何异常都回退原图，绝不阻断 OCR。"""
    try:
        with Image.open(io.BytesIO(image_bytes)) as img:
            gray = img.convert("L")
            gray = ImageOps.autocontrast(gray, cutoff=1)
            if denoise:
                gray = gray.filter(ImageFilter.MedianFilter(size=3))
            gray = gray.filter(ImageFilter.UnsharpMask(radius=1.2, percent=60, threshold=3))
            if deskew:
                gray, angle = _deskew(gray)
            if upscale and gray.width < 1200:
                scale = min(2.0, 1200 / max(gray.width, 1))
                gray = gray.resize(
                    (int(gray.width * scale), int(gray.height * scale)), Image.Resampling.LANCZOS
                )
            out = io.BytesIO()
            gray.save(out, format="PNG", optimize=True)
            return out.getvalue()
    except Exception as exc:  # noqa: BLE001
        logger.warning("image enhance failed, fallback original: %s", exc)
        return image_bytes
