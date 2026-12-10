"""工作流编排 / 运行 / 定时任务用例（DW-01 / DW-04）。"""

from __future__ import annotations

import asyncio
import json

import pytest

from tests.conftest import register


async def _wait_run(client, run_id: str, headers: dict, timeout: float = 30.0) -> dict:
    deadline = asyncio.get_event_loop().time() + timeout
    last: dict = {}
    while asyncio.get_event_loop().time() < deadline:
        resp = await client.get(f"/api/v1/workflows/runs/{run_id}", headers=headers)
        assert resp.status_code == 200, resp.text
        last = resp.json()
        if last["status"] in {"success", "failed"}:
            return last
        await asyncio.sleep(0.3)
    return last


@pytest.mark.asyncio
async def test_workflow_parse_extract_run(client, sample_pdf):
    info = await register(client, role="doc_engineer")

    resp = await client.post(
        "/api/v1/workflows",
        headers=info["headers"],
        json={
            "name": "标准抽取流程",
            "description": "解析 + 抽取",
            "steps": [
                {"id": "s1", "type": "parse", "name": "解析"},
                {"id": "s2", "type": "extract", "name": "信息提取"},
            ],
        },
    )
    assert resp.status_code == 200, resp.text
    workflow = resp.json()
    assert [s["type"] for s in workflow["steps"]] == ["parse", "extract"]

    up = await client.post(
        "/api/v1/documents/upload",
        headers=info["headers"],
        files={"file": ("wf.pdf", sample_pdf, "application/pdf")},
        data={"auto_process": "false"},
    )
    doc_id = up.json()["items"][0]["document_id"]

    run = await client.post(
        f"/api/v1/workflows/{workflow['id']}/run", headers=info["headers"], json={"document_id": doc_id}
    )
    assert run.status_code == 200, run.text
    run_id = run.json()["run_id"]
    pipeline_run_id = run.json()["pipeline_run_id"]
    assert pipeline_run_id

    detail = await _wait_run(client, run_id, info["headers"])
    assert detail["status"] == "success", detail
    assert all(step["status"] == "success" for step in detail["steps_state"])

    runs = await client.get(
        f"/api/v1/runs?workflow_run_id={run_id}", headers=info["headers"]
    )
    assert runs.status_code == 200, runs.text
    items = runs.json()["items"]
    assert len(items) == 1
    assert items[0]["id"] == pipeline_run_id
    assert items[0]["workflow_run_id"] == run_id
    assert items[0]["steps"]

    doc = await client.get(f"/api/v1/documents/{doc_id}", headers=info["headers"])
    assert doc.json()["status"] == "done"
    assert doc.json()["entities"]


@pytest.mark.asyncio
async def test_workflow_with_generate_step(client, sample_pdf):
    info = await register(client, role="doc_engineer")

    tpl = await client.post(
        "/api/v1/templates",
        headers=info["headers"],
        data={
            "name": "工作流模板",
            "type": "pdf",
            "structure": json.dumps(
                {"title": "流程生成文档", "blocks": [{"type": "paragraph", "text": "文件名：${filename}"}]},
                ensure_ascii=False,
            ),
        },
    )
    template_id = tpl.json()["id"]

    wf = await client.post(
        "/api/v1/workflows",
        headers=info["headers"],
        json={
            "name": "解析→抽取→生成",
            "steps": [
                {"id": "s1", "type": "parse"},
                {"id": "s2", "type": "extract"},
                {"id": "s3", "type": "generate", "config": {"template_id": template_id}},
            ],
        },
    )
    assert wf.status_code == 200, wf.text
    workflow_id = wf.json()["id"]

    up = await client.post(
        "/api/v1/documents/upload",
        headers=info["headers"],
        files={"file": ("gen.pdf", sample_pdf, "application/pdf")},
        data={"auto_process": "false"},
    )
    doc_id = up.json()["items"][0]["document_id"]

    run = await client.post(
        f"/api/v1/workflows/{workflow_id}/run", headers=info["headers"], json={"document_id": doc_id}
    )
    pipeline_run_id = run.json()["pipeline_run_id"]
    assert pipeline_run_id
    detail = await _wait_run(client, run.json()["run_id"], info["headers"])
    assert detail["status"] == "success", detail
    assert any("生成文件" in (s.get("message") or "") for s in detail["steps_state"])

    result = await client.get(f"/api/v1/runs/{pipeline_run_id}/result", headers=info["headers"])
    assert result.status_code == 200, result.text
    assert result.content
    assert "attachment" in result.headers.get("content-disposition", "")


@pytest.mark.asyncio
async def test_workflow_invalid_step_rejected(client):
    info = await register(client, role="doc_engineer")
    resp = await client.post(
        "/api/v1/workflows",
        headers=info["headers"],
        json={"name": "非法", "steps": [{"type": "unknown"}]},
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_schedule_job_validation(client, tmp_path):
    info = await register(client, role="doc_engineer")
    wf = await client.post(
        "/api/v1/workflows",
        headers=info["headers"],
        json={"name": "定时流程", "steps": [{"type": "parse"}]},
    )
    workflow_id = wf.json()["id"]

    bad_cron = await client.post(
        "/api/v1/schedules",
        headers=info["headers"],
        json={"workflow_id": workflow_id, "name": "坏 cron", "cron": "not-a-cron", "watch_dir": str(tmp_path)},
    )
    assert bad_cron.status_code == 422

    unsafe_dir = await client.post(
        "/api/v1/schedules",
        headers=info["headers"],
        json={"workflow_id": workflow_id, "name": "越权目录", "cron": "0 2 * * *", "watch_dir": "C:\\Windows"},
    )
    assert unsafe_dir.status_code == 422
