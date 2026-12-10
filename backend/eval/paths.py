"""评测目录约定：语料与报告放在仓库根的 eval_data/，不进入 backend 包。"""

from __future__ import annotations

import os
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
EVAL_DATA = Path(os.environ.get("DOCBRAIN_EVAL_DATA", BACKEND_DIR.parent / "eval_data")).resolve()
RAW_DIR = EVAL_DATA / "raw"
CORPUS_DIR = EVAL_DATA / "corpus"
IMAGE_DIR = CORPUS_DIR / "images"
CACHE_DIR = EVAL_DATA / "cache"
REPORT_DIR = EVAL_DATA / "reports"
MANIFEST = CORPUS_DIR / "manifest.jsonl"
LABELS = CORPUS_DIR / "class_labels.jsonl"