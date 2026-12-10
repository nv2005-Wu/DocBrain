"""构建评测语料（v2）：从 eval_data/raw/ 的四类轻量样本生成统一 manifest。

数据源（全部高可信、人工标注、可下载）：
- UniKIE Contract-cn  中文合同图像 + 19 类字段真值（arXiv 2602.07038）
- CC-OCR EPHOIE       中文单据图像 + 键值真值（CC-OCR 2023, MIT）
- CC-OCR table_chn    中文表格图像 + HTML 单元格真值（CC-OCR 2023, MIT）
- CC-OCR doc_chn      中文扫描文档图像 + LaTeX 全文真值（CC-OCR 2023, MIT）

用法（backend 目录）：
    uv run python -m eval.build_corpus
产出：
    eval_data/corpus/manifest.jsonl
    eval_data/corpus/class_labels.jsonl
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from eval.paths import CORPUS_DIR, LABELS, MANIFEST, RAW_DIR

LICENSE_CC = "MIT License (Alibaba Cloud, CC-OCR 2023)"
LICENSE_UNIKIE = "UniKIE (arXiv 2602.07038)"

# 分类标签映射到项目 DOC_CLASSES（合同/发票/简历/报表/报告/其他）：
# - UniKIE 合同 -> 合同
# - EPHOIE 学生单据 -> 其他（项目无"学生单据"类）
# - CC-OCR 中文表格 -> 报表
# - CC-OCR 中文扫描文档 -> 报告



def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def build_contract() -> list[dict[str, Any]]:
    """中文合同：KIE 字段抽取 + 分类标签。"""
    root = RAW_DIR / "unikie_contract"
    if not (root / "gt.jsonl").exists():
        return []
    records = []
    for row in _read_jsonl(root / "gt.jsonl"):
        fields = {k: str(v) for k, v in (row.get("fields") or {}).items() if str(v).strip()}
        pairs = [[k, v] for k, v in fields.items()]
        records.append({
            "doc_id": row["doc_id"],
            "image": row["image"],
            "lang": "zh",
            "subsets": ["contract_unikie"],
            "source": "UniKIE",
            "license": LICENSE_UNIKIE,
            "tasks": {
                "kie": {"json": fields, "pairs": pairs, "subset": "contract_unikie"},
                "class_label": {"label": "合同", "subset": "contract_unikie"},
            },
        })
    print(f"[contract] {len(records)} 入库")
    return records


def build_kie() -> list[dict[str, Any]]:
    """中文单据（EPHOIE）：KIE 字段抽取 + 分类标签。schema=student_form。"""
    root = RAW_DIR / "ephoie_kie"
    if not (root / "gt.jsonl").exists():
        return []
    records = []
    for row in _read_jsonl(root / "gt.jsonl"):
        fields = {k: str(v) for k, v in (row.get("fields") or {}).items() if str(v).strip()}
        pairs = [[k, v] for k, v in fields.items()]
        records.append({
            "doc_id": row["doc_id"],
            "image": row["image"],
            "lang": "zh",
            "subsets": ["form_ephoie"],
            "source": "CC-OCR/EPHOIE",
            "license": LICENSE_CC,
            "tasks": {
                "kie": {"json": fields, "pairs": pairs, "subset": "form_ephoie"},
                "class_label": {"label": "其他", "subset": "form_ephoie"},
            },
        })
    print(f"[form] {len(records)} 入库")
    return records


def build_table() -> list[dict[str, Any]]:
    """中文表格：HTML 单元格真值 + 分类标签。"""
    root = RAW_DIR / "ccocr_table_chn"
    if not (root / "gt.jsonl").exists():
        return []
    records = []
    for row in _read_jsonl(root / "gt.jsonl"):
        records.append({
            "doc_id": row["doc_id"],
            "image": row["image"],
            "lang": "zh",
            "subsets": ["table_chn"],
            "source": "CC-OCR",
            "license": LICENSE_CC,
            "tasks": {
                "table": {"html": row["html"], "subset": "table_chn"},
                "class_label": {"label": "报表", "subset": "table_chn"},
            },
        })
    print(f"[table] {len(records)} 入库")
    return records


def build_doc() -> list[dict[str, Any]]:
    """中文扫描文档：LaTeX 全文真值（OCR CER）+ 分类标签。"""
    root = RAW_DIR / "ccocr_doc_chn"
    if not (root / "gt.jsonl").exists():
        return []
    records = []
    for row in _read_jsonl(root / "gt.jsonl"):
        records.append({
            "doc_id": row["doc_id"],
            "image": row["image"],
            "lang": "zh",
            "subsets": ["doc_chn"],
            "source": "CC-OCR",
            "license": LICENSE_CC,
            "tasks": {
                "ocr_text": {"text": row["text"], "format": row["format"], "subset": "doc_chn"},
                "class_label": {"label": "报告", "subset": "doc_chn"},
            },
        })
    print(f"[doc] {len(records)} 入库")
    return records


def main() -> None:
    records = build_contract() + build_kie() + build_table() + build_doc()
    CORPUS_DIR.mkdir(parents=True, exist_ok=True)
    with MANIFEST.open("w", encoding="utf-8") as fh:
        for rec in records:
            # 图片存在 eval_data/raw/，run_doc_eval 从 eval_data/corpus/ 相对解析
            rec = dict(rec)
            rec["image"] = "../raw/" + rec["image"]
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    with LABELS.open("w", encoding="utf-8") as fh:
        for rec in records:
            label = rec["tasks"].get("class_label", {}).get("label")
            if label:
                fh.write(json.dumps({"doc_id": rec["doc_id"], "label": label}, ensure_ascii=False) + "\n")
    print(f"documents={len(records)} manifest -> {MANIFEST} labels -> {LABELS}")


if __name__ == "__main__":
    main()
