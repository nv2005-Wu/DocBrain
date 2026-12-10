"""执行内核、文档版本、规则与模板版本的集成用例。"""

from __future__ import annotations

import asyncio
import json
import uuid

import pytest
from sqlalchemy import select

from app.db.models import (
    Document,
    PipelineStep,
    ProcessingTask,
    RunStatus,
    StepStatus,
    TaskStatus,
    User,
)
from app.db.session import SessionLocal
from app.services import run_service
from tests.conftest import register


async def _wait_run(client, run_id: str, headers: dict, timeout: float = 30.0) -> dict:
    deadline = asyncio.get_event_loop().time() + timeout
    last: dict = {}
    while asyncio.get_event_loop().time() < deadline:
        resp = await client.get(f"/api/v1/runs/{run_id}", headers=headers)
        assert resp.status_code == 200, resp.text
        last = resp.json()
        if last["status"] in {"success", "failed", "cancelled"}:
            return last
        await asyncio.sleep(0.2)
    return last


async def _upload(client, headers: dict, sample_pdf, *, auto: bool = False) -> str:
    resp = await client.post(
        "/api/v1/documents/upload",
        headers=headers,
        files={"file": ("合同.pdf", sample_pdf, "application/pdf")},
        data={"auto_process": "true" if auto else "false"},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["items"][0]["document_id"]


@pytest.mark.asyncio
async def test_run_steps_events_and_document_versions(client, sample_pdf):
    info = await register(client, role="doc_engineer")
    doc_id = await _upload(client, info["headers"], sample_pdf)

    created = await client.post(
        "/api/v1/tasks",
        headers=info["headers"],
        json={"document_id": doc_id, "task_type": "full", "priority": 5},
    )
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["run_id"]
    run = await _wait_run(client, body["run_id"], info["headers"])
    assert run["status"] == "success", run

    step_types = {step["step_type"]: step["status"] for step in run["steps"]}
    assert step_types["parse"] == "success"
    assert step_types["extract"] == "success"
    assert step_types["cost"] == "success"
    assert step_types["ocr"] == "skipped"
    assert step_types["generate"] == "skipped"

    events = await client.get(
        f"/api/v1/runs/{run['id']}/events/history", headers=info["headers"]
    )
    assert events.status_code == 200
    event_types = [event["event_type"] for event in events.json()]
    assert "run.started" in event_types
    assert "run.succeeded" in event_types

    versions = await client.get(
        f"/api/v1/documents/{doc_id}/versions", headers=info["headers"]
    )
    assert versions.status_code == 200
    assert versions.json()["total"] == 1
    version = versions.json()["items"][0]
    detail = await client.get(
        f"/api/v1/documents/{doc_id}/versions/{version['version']}", headers=info["headers"]
    )
    assert detail.status_code == 200
    artifact = detail.json()["artifact"]
    assert artifact["doc_class"] == "合同"
    assert artifact["entities"]


@pytest.mark.asyncio
async def test_resume_failed_run_and_retry_single_step(client, sample_pdf):
    info = await register(client, role="doc_engineer")
    doc_id = await _upload(client, info["headers"], sample_pdf)

    async with SessionLocal() as session:
        user = (await session.execute(select(User).where(User.email == info["email"]))).scalar_one()
        document = await session.get(Document, uuid.UUID(doc_id))
        task = ProcessingTask(
            document_id=document.id,
            user_id=user.id,
            task_type="extract",
            status=TaskStatus.FAILED.value,
            error_message="simulated failure",
        )
        session.add(task)
        await session.flush()
        run = await run_service.create_run_for_task(session, task, document)
        run.status = RunStatus.FAILED.value
        run.error_message = "simulated failure"
        first = (
            await session.execute(
                select(PipelineStep)
                .where(PipelineStep.run_id == run.id)
                .order_by(PipelineStep.sequence.asc())
            )
        ).scalars().first()
        first.status = StepStatus.FAILED.value
        first.attempts = 3
        first.error_message = "simulated failure"
        await session.commit()
        run_id = run.id

    resumed = await client.post(f"/api/v1/runs/{run_id}/resume", headers=info["headers"])
    assert resumed.status_code == 200, resumed.text
    detail = await _wait_run(client, str(run_id), info["headers"])
    assert detail["status"] == "success", detail

    retried = await client.post(
        f"/api/v1/runs/{run_id}/retry",
        headers=info["headers"],
        json={"step_key": "extract"},
    )
    assert retried.status_code == 200, retried.text
    detail = await _wait_run(client, str(run_id), info["headers"])
    assert detail["status"] == "success", detail
    assert next(step for step in detail["steps"] if step["step_key"] == "extract")["attempts"] >= 1

    versions = await client.get(
        f"/api/v1/documents/{doc_id}/versions", headers=info["headers"]
    )
    assert versions.json()["total"] >= 2


@pytest.mark.asyncio
async def test_custom_rule_is_applied(client, sample_pdf):
    info = await register(client, role="doc_engineer")
    rule = await client.post(
        "/api/v1/rules",
        headers=info["headers"],
        json={
            "name": "合同编号规则",
            "doc_class": "合同",
            "pattern": r"合同编号\s*[:：]?\s*(HT-[0-9-]+)",
            "group_index": 1,
        },
    )
    assert rule.status_code == 200, rule.text

    doc_id = await _upload(client, info["headers"], sample_pdf)
    created = await client.post(
        "/api/v1/tasks",
        headers=info["headers"],
        json={"document_id": doc_id, "task_type": "full"},
    )
    await _wait_run(client, created.json()["run_id"], info["headers"])
    doc = await client.get(f"/api/v1/documents/{doc_id}", headers=info["headers"])
    assert doc.json()["meta"]["custom_rules"][0]["value"] == "HT-2025-0001"


@pytest.mark.asyncio
async def test_custom_rule_flags_and_redos_guard(client, sample_pdf):
    info = await register(client, role="doc_engineer")
    unsafe = await client.post(
        "/api/v1/rules",
        headers=info["headers"],
        json={"name": "危险规则", "pattern": r"(a+)+$"},
    )
    assert unsafe.status_code == 422, unsafe.text

    rule = await client.post(
        "/api/v1/rules",
        headers=info["headers"],
        json={
            "name": "忽略大小写",
            "doc_class": "合同",
            "pattern": r"合同编号\s*[:：]?\s*(ht-[0-9-]+)",
            "group_index": 1,
            "flags": "i",
        },
    )
    assert rule.status_code == 200, rule.text

    doc_id = await _upload(client, info["headers"], sample_pdf)
    created = await client.post(
        "/api/v1/tasks",
        headers=info["headers"],
        json={"document_id": doc_id, "task_type": "full"},
    )
    await _wait_run(client, created.json()["run_id"], info["headers"])
    doc = await client.get(f"/api/v1/documents/{doc_id}", headers=info["headers"])
    assert doc.json()["meta"]["custom_rules"][0]["value"] == "HT-2025-0001"


@pytest.mark.asyncio
async def test_template_versions_and_restore(client):
    info = await register(client, role="doc_engineer")
    created = await client.post(
        "/api/v1/templates",
        headers=info["headers"],
        data={
            "name": "版本模板",
            "type": "pdf",
            "structure": json.dumps(
                {"title": "v1", "blocks": [{"type": "paragraph", "text": "${name}"}]}
            ),
        },
    )
    assert created.status_code == 200, created.text
    template_id = created.json()["id"]

    updated = await client.patch(
        f"/api/v1/templates/{template_id}",
        headers=info["headers"],
        json={
            "structure": {"title": "v2", "blocks": [{"type": "paragraph", "text": "${name}"}]}
        },
    )
    assert updated.status_code == 200
    assert updated.json()["version"] == 2

    versions = await client.get(
        f"/api/v1/templates/{template_id}/versions", headers=info["headers"]
    )
    assert [item["version"] for item in versions.json()] == [2, 1]

    restored = await client.post(
        f"/api/v1/templates/{template_id}/versions/1/restore", headers=info["headers"]
    )
    assert restored.status_code == 200, restored.text
    assert restored.json()["version"] == 3
    assert restored.json()["structure"]["title"] == "v1"