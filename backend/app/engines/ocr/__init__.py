"""OCR 工厂：按配置选择 Provider，并缓存实例（模型加载昂贵）。"""

from __future__ import annotations

from functools import lru_cache

from app.core.config import settings
from app.core.logging import get_logger
from app.engines.ocr.base import OCRLine, OCRProvider, OCRResult
from app.engines.ocr.paddle_provider import MockOCRProvider, PaddleOCRProvider

logger = get_logger(__name__)


@lru_cache
def get_ocr_provider() -> OCRProvider:
    if settings.ocr_engine == "paddle":
        provider = PaddleOCRProvider()
        if provider.available():
            logger.info("OCR provider = paddleocr (lang=%s)", settings.ocr_lang)
            return provider
        logger.warning("PaddleOCR 未安装或不可用，降级为 mock：%s", provider.import_error)
    return MockOCRProvider()


def ocr_status() -> str:
    provider = get_ocr_provider()
    return provider.name if provider.available() else f"{provider.name}(unavailable)"


__all__ = ["OCRLine", "OCRProvider", "OCRResult", "get_ocr_provider", "ocr_status"]
