"""PDF 解析：文本层抽取 + 版面分析 + 表格识别 + 扫描件判定。"""

from __future__ import annotations

from statistics import median

import fitz  # PyMuPDF

from app.core.config import settings
from app.engines.parsers.base import Block, ParseResult, TableData


class PdfParser:
    name = "pymupdf"

    def supports(self, filename: str, data: bytes) -> bool:
        return data[:5] == b"%PDF-"

    def parse(self, data: bytes, filename: str) -> ParseResult:
        doc = fitz.open(stream=data, filetype="pdf")
        try:
            return self._parse_doc(doc, filename)
        finally:
            doc.close()

    # ------------------------------------------------------------- 内部
    def _parse_doc(self, doc: fitz.Document, filename: str) -> ParseResult:
        result = ParseResult(pages=doc.page_count)
        result.metadata.update(
            {
                "title": (doc.metadata or {}).get("title", "") or "",
                "author": (doc.metadata or {}).get("author", "") or "",
                "producer": (doc.metadata or {}).get("producer", "") or "",
                "encrypted": bool(doc.is_encrypted),
            }
        )

        page_texts: list[str] = []
        image_area_total = 0.0

        for pno in range(doc.page_count):
            page = doc[pno]
            max(page.rect.width * page.rect.height, 1.0)
            raw = page.get_text("dict")
            spans = [s for b in raw["blocks"] if b.get("type") == 0 for ln in b.get("lines", []) for s in ln["spans"]]
            base_size = median([s["size"] for s in spans]) if spans else 10.0
            page_chars = 0

            for b in raw["blocks"]:
                bbox = tuple(round(v, 1) for v in b.get("bbox", (0, 0, 0, 0)))
                if b.get("type") == 1:  # 图片块
                    w = bbox[2] - bbox[0]
                    h = bbox[3] - bbox[1]
                    image_area_total += max(w * h, 0)
                    result.blocks.append(Block(type="image", page=pno + 1, bbox=bbox))
                    continue

                line_texts = []
                max_size = 0.0
                for line in b.get("lines", []):
                    for span in line.get("spans", []):
                        max_size = max(max_size, span["size"])
                    txt = "".join(s["text"] for s in line.get("spans", []))
                    if txt.strip():
                        line_texts.append(txt.strip())
                text = " ".join(line_texts).strip()
                if not text:
                    continue
                page_chars += len(text)

                if max_size >= base_size * 1.25 and len(text) <= 60:
                    block_type, level = "title", 1
                elif max_size >= base_size * 1.1 and len(text) <= 30:
                    block_type, level = "title", 2
                elif text.startswith(("•", "-", "·", "▪", "1.", "2.", "（1）", "(1)")):
                    block_type, level = "list", 0
                else:
                    block_type, level = "paragraph", 0

                result.blocks.append(Block(type=block_type, text=text, page=pno + 1, bbox=bbox, level=level))

            # 表格（PyMuPDF 1.23+）
            try:
                finder = page.find_tables()
                for table in finder.tables:
                    rows = [[(cell or "").replace("\n", " ").strip() for cell in row] for row in table.extract()]
                    rows = [r for r in rows if any(c for c in r)]
                    if len(rows) < 2:
                        continue
                    result.tables.append(
                        TableData(page=pno + 1, rows=rows, headers=rows[0], source="native")
                    )
            except Exception:  # noqa: BLE001 - 表格检测失败不影响正文
                result.add_warning(f"第 {pno + 1} 页表格检测失败，已跳过")

            page_texts.append(
                "\n".join(b.text for b in result.blocks if b.page == pno + 1 and b.text)
            )

        result.text = "\n\n".join(t for t in page_texts if t).strip()

        # 兜底标题识别：全文无字号差异时，把首页首个短段落当标题（字体统一生成的 PDF 很常见）
        if not any(block.type == "title" for block in result.blocks):
            for block in result.blocks:
                if block.page == 1 and block.type == "paragraph" and 0 < len(block.text) <= 40:
                    block.type, block.level = "title", 1
                    break

        avg_chars = result.char_count / max(doc.page_count, 1)
        threshold = max(settings.ocr_min_text_ratio * 1000, 20)
        image_ratio = image_area_total / max(doc.page_count, 1) / (doc[0].rect.width * doc[0].rect.height)
        result.metadata["avg_chars_per_page"] = round(avg_chars, 1)
        result.metadata["image_area_ratio"] = round(image_ratio, 3)

        if avg_chars < threshold:
            result.needs_ocr = True
            result.add_warning(
                f"文本层稀疏（{avg_chars:.1f} 字符/页），判定为扫描件，转 OCR 处理（DP-02 智能路由）"
            )
        elif image_ratio > 0.6 and avg_chars < threshold * 4:
            result.needs_ocr = True

        return result


def render_pages(data: bytes, dpi: int = 200, max_pages: int | None = None, page_indexes: list[int] | None = None) -> list[bytes]:
    """把 PDF 页渲染为 PNG，供 OCR 使用（DP-02）。"""
    doc = fitz.open(stream=data, filetype="pdf")
    try:
        limit = min(doc.page_count, max_pages or doc.page_count, settings.ocr_max_pages)
        indexes = page_indexes if page_indexes is not None else list(range(limit))
        images: list[bytes] = []
        for idx in indexes:
            if idx >= doc.page_count:
                continue
            pix = doc[idx].get_pixmap(dpi=dpi, colorspace=fitz.csRGB, alpha=False)
            images.append(pix.tobytes("png"))
        return images
    finally:
        doc.close()


pdf_parser = PdfParser()
