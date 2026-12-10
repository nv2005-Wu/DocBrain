"""轻量版面分析：DocLayout-YOLO ONNX（CPU，约 0.2-0.4 秒/页）。

定位：
- 只做「表格/标题/正文/图」等大区域检测，不做单元格结构识别；
- 输出与 OCR bbox 同一原图坐标系，供 table_from_ocr_lines 过滤页眉/标题噪声；
- 模型缺失、依赖缺失或推理异常时一律返回空列表，由调用方回退到纯几何算法。

模型文件不在版本库里，首次使用需下载到 backend/models/doclayout_yolo/。
"""

from __future__ import annotations

import ast
import io
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image

from app.core.config import BACKEND_DIR, PROJECT_DIR, settings
from app.core.logging import get_logger
from app.engines.ie.layout_types import LayoutRegion

logger = get_logger(__name__)

DEFAULT_MODEL_PATH = BACKEND_DIR / "models" / "doclayout_yolo" / "doclayout_yolo_docstructbench_imgsz1024.onnx"


class LayoutAnalyzer:
    """ONNX Runtime 版 DocLayout-YOLO。

    与 PaddleOCR 2.x 完全解耦：不引入 paddle / torch，失败不影响主链路。
    """

    def __init__(
        self,
        model_path: str | Path | None = None,
        *,
        enabled: bool | None = None,
        imgsz: int | None = None,
        conf: float | None = None,
        iou: float | None = None,
    ) -> None:
        self.path = Path(model_path or settings.layout_model_path or DEFAULT_MODEL_PATH)
        if not self.path.is_absolute():
            self.path = PROJECT_DIR / self.path
        self.enabled = settings.layout_enabled if enabled is None else enabled
        self.imgsz = int(imgsz or settings.layout_imgsz)
        self.conf = float(conf if conf is not None else settings.layout_conf)
        self.iou = float(iou if iou is not None else settings.layout_iou)
        self._session: Any | None = None
        self._names: dict[int, str] = {}
        self._lock = threading.Lock()
        self._error: str | None = None

    def available(self) -> bool:
        if not self.enabled:
            self._error = "layout model disabled"
            return False
        if not self.path.exists():
            self._error = f"layout model not found: {self.path}"
            return False
        try:
            import cv2  # noqa: F401
            import onnxruntime  # noqa: F401
        except Exception as exc:  # noqa: BLE001
            self._error = f"layout dependencies missing: {exc}"
            return False
        return True

    @property
    def error(self) -> str | None:
        return self._error

    def _ensure_session(self) -> bool:
        if self._session is not None:
            return True
        if not self.available():
            return False
        with self._lock:
            if self._session is not None:
                return True
            try:
                import onnxruntime as ort

                providers = ["CPUExecutionProvider"]
                if "CUDAExecutionProvider" in ort.get_available_providers():
                    providers.insert(0, "CUDAExecutionProvider")
                session = ort.InferenceSession(str(self.path), providers=providers)
                meta = session.get_modelmeta().custom_metadata_map
                names = ast.literal_eval(meta.get("names", "{}"))
                self._names = {int(k): str(v) for k, v in names.items()}
                self._session = session
                self._error = None
                logger.info("layout model initialised path=%s inputs=%s", self.path, [i.name for i in session.get_inputs()])
                return True
            except Exception as exc:  # noqa: BLE001
                self._error = f"layout model load failed: {exc}"
                logger.warning(self._error)
                return False

    @staticmethod
    def _letterbox(image: Any, size: int, stride: int = 32) -> tuple[Any, float, tuple[int, int]]:
        """YOLO letterbox：最长边缩到 size，短边补到 stride 倍数。"""
        import cv2

        h, w = image.shape[:2]
        scale = min(size / h, size / w)
        resized_w, resized_h = int(round(w * scale)), int(round(h * scale))
        resized = cv2.resize(image, (resized_w, resized_h), interpolation=cv2.INTER_LINEAR)
        pad_w = (size - resized_w) % stride
        pad_h = (size - resized_h) % stride
        top, bottom = pad_h // 2, pad_h - pad_h // 2
        left, right = pad_w // 2, pad_w - pad_w // 2
        canvas = cv2.copyMakeBorder(
            resized, top, bottom, left, right, cv2.BORDER_CONSTANT, value=(114, 114, 114)
        )
        return canvas, scale, (left, top)

    @staticmethod
    def _scale_boxes(boxes: Any, scale: float, pad: tuple[int, int]) -> Any:
        import numpy as np

        out = np.asarray(boxes, dtype=np.float32).copy()
        px, py = pad
        out[:, 0] = (out[:, 0] - px) / scale
        out[:, 1] = (out[:, 1] - py) / scale
        out[:, 2] = (out[:, 2] - px) / scale
        out[:, 3] = (out[:, 3] - py) / scale
        return out

    def detect(self, image_bytes: bytes, page: int = 1) -> list[LayoutRegion]:
        """检测页面版面区域；任何异常都降级为空列表。"""
        if not self._ensure_session():
            return []
        try:
            import cv2
            import numpy as np

            with Image.open(io.BytesIO(image_bytes)) as img:
                rgb = np.array(img.convert("RGB"))
            # ONNX 转换脚本按 RGB 输入、内部转 BGR 导出，保持一致。
            bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
            canvas, scale, pad = self._letterbox(bgr, self.imgsz)
            blob = np.transpose(canvas, (2, 0, 1))[None].astype(np.float32) / 255.0
            preds = self._session.run(None, {"images": blob})[0][0]

            # YOLOv10 输出 [N, 6]：x1,y1,x2,y2,conf,class_id（已按 imgsz 坐标）。
            keep = preds[:, 4] >= self.conf
            if not np.any(keep):
                return []
            boxes = self._scale_boxes(preds[keep, :4], scale, pad)
            scores = preds[keep, 4]
            class_ids = preds[keep, 5].astype(int)
            indices = cv2.dnn.NMSBoxes(boxes.tolist(), scores.tolist(), self.conf, self.iou)
            if len(indices) == 0:
                return []
            regions: list[LayoutRegion] = []
            for index in np.asarray(indices).reshape(-1):
                x1, y1, x2, y2 = boxes[index]
                label = self._names.get(int(class_ids[index]), str(int(class_ids[index])))
                regions.append(
                    LayoutRegion(
                        label=label,
                        score=float(scores[index]),
                        box=(float(x1), float(y1), float(x2), float(y2)),
                        page=page,
                    )
                )
            return regions
        except Exception as exc:  # noqa: BLE001
            logger.warning("layout inference failed: %s", exc)
            self._error = str(exc)
            return []


@lru_cache(maxsize=1)
def get_layout_analyzer() -> LayoutAnalyzer:
    return LayoutAnalyzer()
