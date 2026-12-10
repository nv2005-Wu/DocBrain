"""把公开数据集（CC-OCR / XFUND / RVL-CDIP）归一化为 DocBrain 评测语料。

用法（在 backend 目录）：
    .venv/Scripts/python -m eval.corpus_build
产出：
    eval_data/corpus/images/<xx>/<sha>.jpg
    eval_data/corpus/manifest.jsonl
"""

from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import io
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from PIL import Image

from eval.paths import CORPUS_DIR, MANIFEST, RAW_DIR
from eval.textnorm import cjk_ratio

csv.field_size_limit(10**9)

CC_LICENSE = "MIT License (Alibaba Cloud, CC-OCR 2023)"
XFUND_LICENSE = "XFUND (research use; Clova AI)"
RVL_LICENSE = "RVL-CDIP / IIT-CDIP Test Collection (research use)"

# (相对路径, 任务, GT 格式, 标注语言先验)
CC_SOURCES: list[tuple[str, str, str, str]] = [
    ("doc_parsing/doc/doc_photo_chn_75.tsv", "ocr_text", "latex", "zh"),
    ("doc_parsing/doc/doc_photo_eng_75.tsv", "ocr_text", "latex", "en"),
    ("doc_parsing/doc/doc_scan_chn_75.tsv", "ocr_text", "latex", "zh"),
    ("doc_parsing/doc/doc_scan_eng_75.tsv", "ocr_text", "latex", "en"),
    ("doc_parsing/table/table_photo_chn_75.tsv", "table", "html", "zh"),
    ("doc_parsing/table/table_photo_eng_75.tsv", "table", "html", "en"),
    ("doc_parsing/table/table_scan_chn_75.tsv", "table", "html", "zh"),
    ("doc_parsing/table/table_scan_eng_75.tsv", "table", "html", "en"),
    ("kie/constrained_category/CORD_100.tsv", "kie", "json", "en"),
    ("kie/constrained_category/EPHOIE_SCUT_311.tsv", "kie", "json", "zh"),
    ("kie/constrained_category/POIE_250.tsv", "kie", "json", "en"),
    ("kie/constrained_category/sroie2019_word_347.tsv", "kie", "json", "en"),
    ("kie/open_category/COLD_CELL_600.tsv", "kie", "json", "zh"),
    ("kie/open_category/COLD_SIBR_400.tsv", "kie", "json", "zh"),
    ("multi_scene_ocr/document_text/CORD_100.tsv", "ocr_text", "plain", "en"),
    ("multi_scene_ocr/document_text/FUNSD_50.tsv", "ocr_text", "plain", "en"),
    ("multi_scene_ocr/document_text/IAM_50.tsv", "ocr_text", "plain", "en"),
    ("multi_scene_ocr/document_text/zh_doc_100.tsv", "ocr_text", "plain", "zh"),
    ("multi_scene_ocr/document_text/zh_handwriting_50.tsv", "ocr_text", "plain", "zh"),
]

RVL_CLASSES = [
    "letter", "form", "email", "handwritten", "advertisement", "scientific_report",
    "scientific_publication", "specification", "file_folder", "news_article", "budget",
    "invoice", "presentation", "questionnaire", "resume", "memo",
]


def _image_ext(data: bytes) -> str | None:
    try:
        with Image.open(io.BytesIO(data)) as img:
            fmt = (img.format or "").lower()
    except Exception:
        return None
    return {"jpeg": "jpg", "png": "png", "tiff": "tif", "bmp": "bmp", "webp": "webp"}.get(fmt)


def _store_image(data: bytes) -> tuple[str, str] | None:
    ext = _image_ext(data)
    if not ext:
        return None
    sha = hashlib.sha256(data).hexdigest()
    rel = Path("images") / sha[:2] / f"{sha}.{ext}"
    path = CORPUS_DIR / rel
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return sha, rel.as_posix()


def _parse_answer(task: str, answer: str) -> dict[str, Any] | None:
    answer = (answer or "").strip()
    if not answer:
        return None
    if task == "table":
        return {"html": answer}
    if task == "kie":
        try:
            parsed = json.loads(answer)
        except json.JSONDecodeError:
            return {"text": answer}
        if isinstance(parsed, dict) and parsed:
            return {"json": parsed}
        return {"text": answer}
    return {"text": answer}


def _walk_values(obj: Any, prefix: str = "") -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    if isinstance(obj, dict):
        for key, value in obj.items():
            pairs.extend(_walk_values(value, key if not prefix else f"{prefix}/{key}"))
    elif isinstance(obj, list):
        for item in obj:
            pairs.extend(_walk_values(item, prefix))
    elif isinstance(obj, (str, int, float)) and str(obj).strip():
        pairs.append((prefix, str(obj).strip()))
    return pairs


def build_ccocr(records: dict[str, dict[str, Any]], limit: int | None) -> None:
    for rel, task, fmt, lang_hint in CC_SOURCES:
        path = RAW_DIR / "ccocr" / rel
        if not path.exists():
            print(f"[skip] {rel} 不存在", file=sys.stderr)
            continue
        rows = list(csv.DictReader(path.open(encoding="utf-8"), delimiter="\t"))
        if limit:
            rows = rows[:limit]
        subset = path.stem
        ok = 0
        for row in rows:
            raw = row.get("image") or ""
            try:
                data = base64.b64decode(raw, validate=False)
            except Exception:
                continue
            stored = _store_image(data)
            if not stored:
                continue
            sha, rel_path = stored
            payload = _parse_answer(task, row.get("answer", ""))
            if payload is None:
                continue
            rec = records.get(sha)
            if rec is None:
                rec = {
                    "doc_id": sha[:16],
                    "image": rel_path,
                    "lang": lang_hint,
                    "subsets": [],
                    "source": "CC-OCR",
                    "license": CC_LICENSE,
                    "tasks": {},
                }
                records[sha] = rec
            if subset not in rec["subsets"]:
                rec["subsets"].append(subset)
            if task in rec["tasks"]:
                continue
            if task == "ocr_text":
                payload["format"] = fmt
                payload["subset"] = subset
            else:
                payload["subset"] = subset
                payload["pairs"] = _walk_values(payload.get("json", {}))
            rec["tasks"][task] = payload
            ok += 1
        print(f"[cc-ocr] {subset}: {ok}/{len(rows)} 入库")


def build_xfund(records: dict[str, dict[str, Any]], limit: int | None) -> None:
    path = RAW_DIR / "xfund" / "val.parquet"
    if not path.exists():
        print("[skip] xfund/val.parquet 不存在", file=sys.stderr)
        return
    import pyarrow.parquet as pq

    table = pq.read_table(path, columns=["id", "words", "image"])
    rows = table.to_pylist()
    if limit:
        rows = rows[:limit]
    ok = 0
    for row in rows:
        image_field = row.get("image") or {}
        data = image_field.get("bytes") if isinstance(image_field, dict) else None
        if not data:
            continue
        stored = _store_image(data)
        if not stored:
            continue
        sha, rel_path = stored
        lang = str(row["id"]).split("_")[0]
        gt = " ".join(w for w in (row.get("words") or []) if w)
        if len(gt) < 20:
            continue
        rec = records.get(sha)
        if rec is None:
            rec = {
                "doc_id": sha[:16],
                "image": rel_path,
                "lang": "zh" if lang == "zh" else "en",
                "subsets": [],
                "source": "XFUND",
                "license": XFUND_LICENSE,
                "tasks": {},
            }
            records[sha] = rec
        subset = f"xfund_{lang}"
        if subset not in rec["subsets"]:
            rec["subsets"].append(subset)
        rec["tasks"].setdefault("ocr_text", {"text": gt, "format": "plain", "subset": subset})
        ok += 1
    print(f"[xfund] {ok}/{len(rows)} 入库")


def build_rvl(records: dict[str, dict[str, Any]], limit: int | None) -> None:
    import pyarrow.parquet as pq

    ok = 0
    for split in ("test", "train"):
        path = RAW_DIR / "rvl" / f"{split}.parquet"
        if not path.exists():
            continue
        rows = pq.read_table(path, columns=["image", "label"]).to_pylist()
        if limit:
            rows = rows[:limit]
        for row in rows:
            image_field = row.get("image") or {}
            data = image_field.get("bytes") if isinstance(image_field, dict) else None
            if not data:
                continue
            stored = _store_image(data)
            if not stored:
                continue
            sha, rel_path = stored
            label = int(row["label"])
            rec = {
                "doc_id": sha[:16],
                "image": rel_path,
                "lang": "en",
                "subsets": [f"rvl_{split}"],
                "source": "RVL-CDIP",
                "license": RVL_LICENSE,
                "tasks": {
                    "class_label": {
                        "label": RVL_CLASSES[label] if 0 <= label < len(RVL_CLASSES) else str(label),
                        "subset": f"rvl_{split}",
                    }
                },
            }
            records[sha] = rec
            ok += 1
    print(f"[rvl] {ok} 入库")


def write_manifest(records: dict[str, dict[str, Any]]) -> None:
    CORPUS_DIR.mkdir(parents=True, exist_ok=True)
    with MANIFEST.open("w", encoding="utf-8") as fh:
        for sha in sorted(records):
            rec = records[sha]
            gt = rec["tasks"].get("ocr_text", {}).get("text")
            if isinstance(gt, str) and gt:
                rec["cjk_ratio"] = round(cjk_ratio(gt), 3)
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None, help="每个子集最多取多少条（调试用）")
    parser.add_argument("--no-parquet", action="store_true", help="跳过 XFUND / RVL")
    args = parser.parse_args()

    records: dict[str, dict[str, Any]] = {}
    build_ccocr(records, args.limit)
    if not args.no_parquet:
        build_xfund(records, args.limit)
        build_rvl(records, args.limit)
    write_manifest(records)

    tasks = Counter()
    langs = Counter()
    sources = Counter()
    for rec in records.values():
        tasks.update(rec["tasks"].keys())
        langs[rec["lang"]] += 1
        sources[rec["source"]] += 1
    print(f"documents={len(records)} tasks={dict(tasks)} langs={dict(langs)} sources={dict(sources)}")
    print(f"manifest -> {MANIFEST}")


if __name__ == "__main__":
    main()