"""PaddleOCR Provider。兼容 PaddleOCR 2.x（ocr）与 3.x（predict）两代 API。"""

from __future__ import annotations

import io
import os
import threading
from typing import Any

from PIL import Image

from app.core.config import settings
from app.core.logging import get_logger
from app.engines.ocr.base import OCRLine, OCRResult
from app.engines.ocr.reading_order import restore_reading_order

# paddle 2.6 的 pb2 文件由旧版 protoc 生成，必须用纯 Python 解析，否则导入即报 Descriptors 错误。
# 该开关需在 import paddleocr 之前生效。
os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")

logger = get_logger(__name__)


class PaddleOCRProvider:
    name = "paddleocr"

    def __init__(self) -> None:
        self._models: dict[str, Any] = {}
        self._lock = threading.Lock()
        self._import_error: str | None = None

    # ------------------------------------------------------------ 可用性
    def available(self) -> bool:
        try:
            import paddleocr  # noqa: F401
        except Exception as exc:  # noqa: BLE001
            self._import_error = str(exc)
            return False
        return True

    @property
    def import_error(self) -> str | None:
        return self._import_error

    # ------------------------------------------------------------ 模型
    def _model(self, lang: str) -> Any:
        if lang in self._models:
            return self._models[lang]
        with self._lock:
            if lang in self._models:
                return self._models[lang]
            from paddleocr import PaddleOCR

            last_error: Exception | None = None
            # 3.x 参数
            for kwargs in (
                {
                    "lang": lang,
                    "use_doc_orientation_classify": False,
                    "use_doc_unwarping": False,
                    "use_textline_orientation": True,
                    "device": "gpu" if settings.ocr_use_gpu else "cpu",
                    "show_log": False,
                },
                {"lang": lang, "use_doc_orientation_classify": False, "use_doc_unwarping": False, "show_log": False},
                {"lang": lang, "use_angle_cls": True, "show_log": False, "use_gpu": settings.ocr_use_gpu},
                {"lang": lang, "use_angle_cls": True, "show_log": False},
                {"lang": lang, "show_log": False},
            ):
                try:
                    model = PaddleOCR(**kwargs)
                    logger.info("paddleocr initialised lang=%s kwargs=%s", lang, sorted(kwargs))
                    self._models[lang] = model
                    return model
                except (TypeError, ValueError) as exc:
                    last_error = exc
                    continue
                except Exception as exc:  # noqa: BLE001
                    last_error = exc
                    break
            raise RuntimeError(f"PaddleOCR 初始化失败：{last_error}")

    # ------------------------------------------------------------ 识别
    def recognize(self, image_bytes: bytes, page: int = 1, lang: str | None = None) -> OCRResult:
        lang = lang or settings.ocr_lang
        result = OCRResult(engine=self.name)
        try:
            with Image.open(io.BytesIO(image_bytes)) as img:
                rgb = img.convert("RGB")
                import numpy as np

                array = np.array(rgb)[:, :, ::-1]  # Paddle 期望 BGR
        except Exception as exc:  # noqa: BLE001
            result.warnings.append(f"图片解码失败：{exc}")
            return result

        model = self._model(lang)
        raw = model.predict(array) if hasattr(model, "predict") else model.ocr(array, cls=True)

        self._extract(raw, page, result)
        if result.lines:
            # 双栏正文按栏优先重排；非双栏原样返回。详见 reading_order 模块说明。
            result.lines = restore_reading_order(result.lines)
        if not result.lines:
            result.warnings.append("OCR 未识别到文字，请检查图片清晰度或语言设置")
        return result

    # ------------------------------------------------------------ 结果归一化
    def _extract(self, obj: Any, page: int, out: OCRResult) -> None:
        if obj is None:
            return
        if hasattr(obj, "json"):
            self._extract(obj.json, page, out)
            return
        if isinstance(obj, dict):
            if "res" in obj and isinstance(obj["res"], (dict, list)):
                self._extract(obj["res"], page, out)
                return
            texts = obj.get("rec_texts") or obj.get("texts")
            if texts:
                scores = obj.get("rec_scores") or obj.get("scores") or []
                polys = obj.get("rec_polys") or obj.get("dt_polys") or obj.get("boxes") or []
                for i, text in enumerate(texts):
                    if not str(text).strip():
                        continue
                    score = float(scores[i]) if i < len(scores) else 1.0
                    box = self._box(polys[i]) if i < len(polys) else []
                    out.lines.append(OCRLine(text=str(text).strip(), confidence=score, box=box, page=page))
                return
            for value in obj.values():
                self._extract(value, page, out)
            return
        if isinstance(obj, (list, tuple)):
            # 2.x 单行结构：[box, (text, score)]
            if (
                len(obj) == 2
                and isinstance(obj[0], (list, tuple))
                and isinstance(obj[1], (list, tuple))
                and len(obj[1]) == 2
                and isinstance(obj[1][0], str)
            ):
                text, score = obj[1][0].strip(), obj[1][1]
                if text:
                    out.lines.append(
                        OCRLine(text=text, confidence=float(score), box=self._box(obj[0]), page=page)
                    )
                return
            for item in obj:
                self._extract(item, page, out)

    @staticmethod
    def _box(points: Any) -> list[list[float]]:
        try:
            if hasattr(points, "tolist"):
                points = points.tolist()
            return [[round(float(p[0]), 1), round(float(p[1]), 1)] for p in points]
        except Exception:  # noqa: BLE001
            return []


class MockOCRProvider:
    """未安装 PaddleOCR 时的占位实现，保证链路可跑通。"""

    name = "mock"

    def available(self) -> bool:
        return True

    def recognize(self, image_bytes: bytes, page: int = 1, lang: str | None = None) -> OCRResult:
        return OCRResult(
            engine=self.name,
            warnings=["OCR_ENGINE=mock：未执行真实识别，请安装 paddleocr 或配置为 paddle"],
        )
