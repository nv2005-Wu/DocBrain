"""文档上传 → 解析 → 抽取 → 导出 全链路用例（inline 任务模式）。"""

from __future__ import annotations

import asyncio
import json

import pytest

from tests.conftest import register


async def _wait_document(client, doc_id: str, headers: dict, timeout: float = 25.0) -> dict:
    deadline = asyncio.get_event_loop().time() + timeout
    last: dict = {}
    while asyncio.get_event_loop().time() < deadline:
        resp = await client.get(f"/api/v1/documents/{doc_id}", headers=headers)
        assert resp.status_code == 200, resp.text
        last = resp.json()
        if last["status"] in {"done", "failed"}:
            return last
        await asyncio.sleep(0.25)
    return last


@pytest.mark.asyncio
async def test_upload_and_process_pdf(client, sample_pdf):
    info = await register(client, role="user")
    resp = await client.post(
        "/api/v1/documents/upload",
        headers=info["headers"],
        files={"file": ("采购合同.pdf", sample_pdf, "application/pdf")},
        data={"auto_process": "true", "priority": "3", "folder": "合同", "tags": "重要,采购"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["accepted"] == 1
    doc_id = body["items"][0]["document_id"]

    detail = await _wait_document(client, doc_id, info["headers"])
    assert detail["status"] == "done", detail
    assert detail["doc_class"] == "合同"
    assert "采购合同" in detail["parsed_text"]
    assert detail["page_count"] >= 1
    assert detail["entities"], "应至少抽取出实体"
    assert any(e["type"] == "公司" for e in detail["entities"])
    assert detail["meta"]["cost"]["total_cost"] > 0
    assert detail["tags"] == ["重要", "采购"]

    # IE-06 导出
    exported = await client.get(f"/api/v1/documents/{doc_id}/export?format=json", headers=info["headers"])
    assert exported.status_code == 200
    payload = json.loads(exported.content)
    assert payload["doc_class"] == "合同"

    csv_resp = await client.get(f"/api/v1/documents/{doc_id}/export?format=csv", headers=info["headers"])
    assert csv_resp.status_code == 200
    assert "公司" in csv_resp.content.decode("utf-8-sig")

    xlsx_resp = await client.get(f"/api/v1/documents/{doc_id}/export?format=xlsx", headers=info["headers"])
    assert xlsx_resp.status_code == 200
    assert xlsx_resp.content[:2] == b"PK"


@pytest.mark.asyncio
async def test_ocr_edit_and_delete(client, sample_pdf):
    info = await register(client, role="user")
    resp = await client.post(
        "/api/v1/documents/upload",
        headers=info["headers"],
        files={"file": ("c.pdf", sample_pdf, "application/pdf")},
        data={"auto_process": "true"},
    )
    doc_id = resp.json()["items"][0]["document_id"]
    await _wait_document(client, doc_id, info["headers"])

    patched = await client.patch(
        f"/api/v1/documents/{doc_id}",
        headers=info["headers"],
        json={"ocr_text": "人工校对后的文本", "tags": ["校对完成"]},
    )
    assert patched.status_code == 200
    assert patched.json()["tags"] == ["校对完成"]

    deleted = await client.delete(f"/api/v1/documents/{doc_id}", headers=info["headers"])
    assert deleted.status_code == 200
    missing = await client.get(f"/api/v1/documents/{doc_id}", headers=info["headers"])
    assert missing.status_code == 404


@pytest.mark.asyncio
async def test_upload_batch_with_one_bad_file(client, sample_pdf, sample_docx):
    info = await register(client, role="doc_engineer")
    resp = await client.post(
        "/api/v1/documents/upload-batch",
        headers=info["headers"],
        files=[
            ("files", ("a.pdf", sample_pdf, "application/pdf")),
            ("files", ("b.docx", sample_docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")),
            ("files", ("bad.exe", b"MZ\x00\x00binary", "application/octet-stream")),
        ],
        data={"auto_process": "true"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["accepted"] == 2
    assert body["rejected"] == 1
    assert any(item["status"] == "rejected" for item in body["items"])


@pytest.mark.asyncio
async def test_quota_and_stats(client, sample_pdf):
    info = await register(client, role="doc_engineer")
    resp = await client.post(
        "/api/v1/documents/upload",
        headers=info["headers"],
        files={"file": ("q.pdf", sample_pdf, "application/pdf")},
        data={"auto_process": "true"},
    )
    doc_id = resp.json()["items"][0]["document_id"]
    await _wait_document(client, doc_id, info["headers"])

    stats = await client.get("/api/v1/documents/stats", headers=info["headers"])
    assert stats.status_code == 200
    body = stats.json()
    assert body["counts"]["total"] >= 1
    assert body["usage"]["page_count"] >= 1

    usage = await client.get("/api/v1/usage/me", headers=info["headers"])
    assert usage.status_code == 200
    assert usage.json()["quota_pages"] > 0
