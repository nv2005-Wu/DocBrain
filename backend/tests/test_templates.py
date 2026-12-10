"""模板创建 / 预览 / 生成用例（DG-01 ~ DG-04）。"""

from __future__ import annotations

import asyncio
import json

import pytest

from tests.conftest import register

TEMPLATE_STRUCTURE = {
    "title": "合同摘要报告",
    "blocks": [
        {"type": "paragraph", "text": "文件：${filename}    生成日期：${date}"},
        {"type": "h2", "text": "一、关键信息"},
        {"type": "paragraph", "text": "合同编号：${合同编号}；甲方：${甲方}；乙方：${乙方}"},
        {"type": "paragraph", "text": "合同金额：${合同金额}"},
        {"type": "h2", "text": "二、实体清单"},
        {"type": "table", "headers": ["类型", "值"], "rows": [["金额", "${金额}"], ["日期", "${日期}"]]},
        {"type": "paragraph", "text": "摘要：${summary}"},
    ],
    "footer": "本报告由 DocBrain 自动生成，仅用于内部审阅。",
}


async def _create_document(client, info, sample_pdf) -> str:
    resp = await client.post(
        "/api/v1/documents/upload",
        headers=info["headers"],
        files={"file": ("contract.pdf", sample_pdf, "application/pdf")},
        data={"auto_process": "true"},
    )
    return resp.json()["items"][0]["document_id"]


async def _wait(client, url: str, headers: dict, timeout: float = 25.0, want: set[str] = None) -> dict:
    if want is None:
        want = {"done", "success"}
    deadline = asyncio.get_event_loop().time() + timeout
    last: dict = {}
    while asyncio.get_event_loop().time() < deadline:
        resp = await client.get(url, headers=headers)
        assert resp.status_code == 200, resp.text
        last = resp.json()
        if last.get("status") in want | {"failed"}:
            return last
        await asyncio.sleep(0.25)
    return last


@pytest.mark.asyncio
async def test_template_crud_preview_and_generate(client, sample_pdf):
    info = await register(client, role="doc_engineer")

    resp = await client.post(
        "/api/v1/templates",
        headers=info["headers"],
        data={
            "name": "合同摘要模板",
            "type": "pdf",
            "description": "把合同抽取结果渲染为 PDF",
            "structure": json.dumps(TEMPLATE_STRUCTURE, ensure_ascii=False),
        },
    )
    assert resp.status_code == 200, resp.text
    template = resp.json()
    names = {v["name"] for v in template["variables"]}
    assert {"filename", "合同编号", "summary"}.issubset(names) or "filename" in names

    preview = await client.post(f"/api/v1/templates/{template['id']}/preview", headers=info["headers"])
    assert preview.status_code == 200
    assert preview.content[:4] == b"%PDF"

    doc_id = await _create_document(client, info, sample_pdf)
    await _wait(client, f"/api/v1/documents/{doc_id}", info["headers"], want={"done"})

    gen = await client.post(
        f"/api/v1/templates/{template['id']}/generate",
        headers=info["headers"],
        json={"document_id": doc_id, "data": {"合同编号": "HT-TEST-8888"}},
    )
    assert gen.status_code == 200, gen.text
    task_id = gen.json()["task_id"]

    task = await _wait(client, f"/api/v1/tasks/{task_id}", info["headers"])
    assert task["status"] == "success", task
    assert task["result_file_path"].endswith(".pdf")

    result = await client.get(f"/api/v1/tasks/{task_id}/result", headers=info["headers"])
    assert result.status_code == 200
    assert result.content[:4] == b"%PDF"


@pytest.mark.asyncio
async def test_template_rejects_empty_structure(client):
    info = await register(client, role="doc_engineer")
    resp = await client.post(
        "/api/v1/templates",
        headers=info["headers"],
        data={"name": "空模板", "type": "pdf", "structure": "{}"},
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_word_template_upload(client, sample_docx):
    """Word 模板：上传 docx 并自动识别变量（此处无变量，但流程应可用）。"""
    info = await register(client, role="doc_engineer")
    resp = await client.post(
        "/api/v1/templates",
        headers=info["headers"],
        data={"name": "Word 模板", "type": "word"},
        files={
            "file": (
                "tpl.docx",
                sample_docx,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["type"] == "word"
