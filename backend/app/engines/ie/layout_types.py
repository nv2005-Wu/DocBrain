"""版面区域数据结构。

这里只放不依赖 cv2 / onnxruntime 的轻量类型，表格聚类模块可以安全导入。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LayoutRegion:
    """版面分析模型输出的一个区域，坐标与 OCR bbox 同一原图坐标系。"""

    label: str
    score: float
    box: tuple[float, float, float, float]  # x1, y1, x2, y2
    page: int = 1

    @property
    def is_table(self) -> bool:
        return self.label == "table"

    def contains(self, x: float, y: float, margin: float = 0.0) -> bool:
        x1, y1, x2, y2 = self.box
        return x1 - margin <= x <= x2 + margin and y1 - margin <= y <= y2 + margin

    def to_dict(self) -> dict[str, object]:
        return {
            "label": self.label,
            "score": round(float(self.score), 4),
            "box": [round(float(v), 1) for v in self.box],
            "page": self.page,
        }

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> "LayoutRegion":
        box = data.get("box") or [0, 0, 0, 0]
        return cls(
            label=str(data.get("label", "")),
            score=float(data.get("score", 0.0) or 0.0),
            box=(float(box[0]), float(box[1]), float(box[2]), float(box[3])),
            page=int(data.get("page", 1) or 1),
        )
