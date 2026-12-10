"""下载轻量版面分析模型 DocLayout-YOLO ONNX（约 72MB）。

用法：
    python scripts/fetch_doclayout_model.py

模型来自 ModelScope 镜像，下载后校验 SHA-256。文件默认放在 backend/models/，该目录不入库。
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

MODEL_URL = (
    "https://modelscope.cn/api/v1/models/AI-ModelScope/DocLayout-YOLO-DocStructBench-onnx/"
    "repo?Revision=master&FilePath=doclayout_yolo_docstructbench_imgsz1024.onnx"
)
SHA256 = "fece9af02f618b603ff7921ccec6861d13e7e1f9830e091dfb7e8ad9311e5b21"
DEST = (
    Path(__file__).resolve().parents[1]
    / "models"
    / "doclayout_yolo"
    / "doclayout_yolo_docstructbench_imgsz1024.onnx"
)


def digest(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def main() -> int:
    DEST.parent.mkdir(parents=True, exist_ok=True)
    if DEST.exists() and digest(DEST) == SHA256:
        print(f"already downloaded: {DEST}")
        return 0

    if shutil.which("curl"):
        subprocess.run(
            ["curl", "-L", "--fail", "--ssl-no-revoke", MODEL_URL, "-o", str(DEST)],
            check=True,
        )
    else:
        urllib.request.urlretrieve(MODEL_URL, DEST)

    actual = digest(DEST)
    if actual != SHA256:
        DEST.unlink(missing_ok=True)
        print(f"sha256 mismatch: expected {SHA256}, got {actual}", file=sys.stderr)
        return 1
    print(f"downloaded: {DEST} ({DEST.stat().st_size / 1024 / 1024:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
