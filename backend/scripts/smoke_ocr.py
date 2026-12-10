"""OCR 冒烟测试：生成一张含中英文的图片，走 PaddleOCR Provider 真实识别。

用法（在 backend 目录）：
    uv run python scripts/smoke_ocr.py
"""

from __future__ import annotations

import io
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
]


def build_image() -> bytes:
    image = Image.new("RGB", (900, 260), "white")
    draw = ImageDraw.Draw(image)
    font = None
    for path in FONT_CANDIDATES:
        try:
            font = ImageFont.truetype(path, 34)
            break
        except OSError:
            continue
    if font is None:
        font = ImageFont.load_default()
    draw.text((40, 40), "DocBrain 合同编号 HT-2026-0001", fill="black", font=font)
    draw.text((40, 110), "甲方：重庆某某科技有限公司", fill="black", font=font)
    draw.text((40, 180), "金额：￥128,000.00  日期：2026-11-28", fill="black", font=font)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def main() -> int:
    from app.engines.ocr.paddle_provider import MockOCRProvider, PaddleOCRProvider

    payload = build_image()
    with open("samples/ocr_smoke.png", "wb") as fh:
        fh.write(payload)

    provider = PaddleOCRProvider()
    if not provider.available():
        print("paddleocr 不可用，降级 mock：", provider.import_error)
        provider = MockOCRProvider()  # type: ignore[assignment]

    result = provider.recognize(payload, page=1)
    print(f"engine={result.engine} lines={len(result.lines)} avg_conf={result.avg_confidence:.3f}")
    for line in result.lines[:10]:
        print(f"  [{line.confidence:.3f}] {line.text}")
    for warning in result.warnings:
        print("  warning:", warning)
    return 0 if result.lines else 1


if __name__ == "__main__":
    sys.exit(main())
