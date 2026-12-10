"""执行内核评测：重试、恢复、单步重跑、重复调度、状态与事件完整性。

用独立临时 SQLite + 本地存储，故障通过包裹 StageExecutor.run 注入。
用法（backend 目录）：.venv/Scripts/python -m eval.run_runtime_eval
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import tempfile
import time
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="docbrain_runtime_eval_"))
os.environ.update(
    {
        "DATABASE_URL": f"sqlite+aiosqlite:///{(TMP / 'eval.db').as_posix()}",
        "AUTO_CREATE_TABLES": "false",
        "LOCAL_STORAGE_DIR": str(TMP / "storage"),
        "S3_ENDPOINT": "",
        "TASK_MODE": "inline",
        "OCR_ENGINE": "mock",
        "ENCRYPT_FILES": "false",
        "SECRET_KEY": "runtime-eval-secret-key-do-not-use-in-prod",
        "API_RATE_LIMIT_PER_MINUTE": "10000",
        "LOG_JSON": "false",
        "DEBUG": "true",
        "LLM_ENABLED": "false",
        "ALERT_WEBHOOK_URL": "",
    }
)

from sqlalchemy import select  # noqa: E402

from app.core.infra.storage import storage  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db.models import (  # noqa: E402
    Base,
    Document,
    PipelineEvent,
    PipelineRun,
    PipelineStep,
    ProcessingTask,
    RunStatus,
    User,
)
from app.db.session import SessionLocal, engine  # noqa: E402
from app.runtime.engine import PipelineEngine  # noqa: E402
from app.runtime.events import list_events  # noqa: E402
from app.runtime.stages import StageExecutor  # noqa: E402
from app.services import run_service  # noqa: E402
from eval.paths import REPORT_DIR  # noqa: E402


def _pdf_bytes() -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfgen import canvas

    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    pdf.setFont("STSong-Light", 12)
    for i, line in enumerate(
        [
            "技术服务合同",
            "甲方：北京示例科技有限公司",
            "乙方：上海测试信息技术有限公司",
            "合同编号：HT-2026-0012",
            "合同金额：人民币 120000.00 元",
            "签订日期：2026-03-05",
            "第一条 甲方委托乙方提供文档智能化处理服务。",
            "第二条 乙方应按期交付，验收标准以附件为准。",
            "第三条 任何一方违约，应承担违约责任。",
            "第四条 有效期：2026-03-05 至 2027-03-04。",
        ]
    ):
        pdf.drawString(60, 780 - i * 26, line)
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


class Harness:
    def __init__(self) -> None:
        self.calls: Counter[str] = Counter()
        self.fail: Counter[str] = Counter()
        self._orig = StageExecutor.run

    def install(self, fail: dict[str, int]) -> None:
        self.calls.clear()
        self.fail = Counter(fail)

        def patched(executor: StageExecutor, node, ctx):
            self.calls[node.key] += 1
            if self.fail[node.key] > 0:
                self.fail[node.key] -= 1
                raise RuntimeError("注入故障：模拟步骤执行失败")
            return self._orig(executor, node, ctx)

        StageExecutor.run = patched

    def uninstall(self) -> None:
        StageExecutor.run = self._orig


HARNESS = Harness()
PDF = _pdf_bytes()


async def make_run(task_type: str = "full", config: dict | None = None) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    async with SessionLocal() as session:
        user = User(
            email=f"eval_{uuid.uuid4().hex[:8]}@example.com",
            password_hash=hash_password("Passw0rd!"),
            nickname="评测用户",
            role="doc_engineer",
        )
        session.add(user)
        await session.flush()
        key = f"eval/{uuid.uuid4().hex}.pdf"
        storage.put_bytes(key, PDF, encrypt=False)
        document = Document(
            user_id=user.id,
            filename="技术服务合同.pdf",
            file_path=key,
            file_type="pdf",
            file_size=len(PDF),
            is_encrypted=False,
        )
        session.add(document)
        await session.flush()
        task = ProcessingTask(document_id=document.id, user_id=user.id, task_type=task_type, config=config or {})
        session.add(task)
        await session.flush()
        run = await run_service.create_run_for_task(session, task, document)
        await session.commit()
        return run.id, task.id, user.id


async def snapshot(run_id: uuid.UUID) -> dict:
    async with SessionLocal() as session:
        run = await session.get(PipelineRun, run_id)
        steps = list(
            (
                await session.execute(
                    select(PipelineStep).where(PipelineStep.run_id == run_id).order_by(PipelineStep.sequence)
                )
            )
            .scalars()
            .all()
        )
        events = list(
            (
                await session.execute(
                    select(PipelineEvent).where(PipelineEvent.run_id == run_id).order_by(PipelineEvent.seq)
                )
            )
            .scalars()
            .all()
        )
        task = await session.get(ProcessingTask, run.task_id) if run.task_id else None
        return {
            "status": run.status,
            "progress": run.progress,
            "error": run.error_message,
            "checkpoint": bool(run.checkpoint),
            "steps": {s.step_key: {"status": s.status, "attempts": s.attempts, "error": s.error_message} for s in steps},
            "events": [{"seq": e.seq, "type": e.event_type, "payload": e.payload} for e in events],
            "task_retry": task.retry_count if task else None,
            "task_status": task.status if task else None,
        }


def seq_gaps(events: list[dict]) -> int:
    return sum(1 for a, b in zip(events, events[1:], strict=False) if b["seq"] != a["seq"] + 1)


async def wait_terminal(run_id: uuid.UUID, timeout: float = 90.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        snap = await snapshot(run_id)
        if snap["status"] in {"success", "failed", "cancelled"}:
            return snap
        await asyncio.sleep(0.2)
    return await snapshot(run_id)


async def main() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    results: list[dict] = []

    def record(name: str, ok: bool, detail: dict) -> None:
        results.append({"scenario": name, "passed": ok, **detail})

    # 1. 正常全流程（OCR / 生成条件跳过）
    run_id, _, _ = await make_run("full")
    HARNESS.install({})
    await PipelineEngine().execute(run_id)
    snap = await snapshot(run_id)
    types = [e["type"] for e in snap["events"]]
    expect = {"run.started", "step.started", "step.succeeded", "step.skipped", "run.succeeded"}
    record(
        "happy_path",
        snap["status"] == "success"
        and snap["steps"]["ocr"]["status"] == "skipped"
        and snap["steps"]["generate"]["status"] == "skipped"
        and snap["progress"] == 100
        and snap["checkpoint"]
        and expect <= set(types)
        and seq_gaps(snap["events"]) == 0
        and all(v == 1 for v in HARNESS.calls.values()),
        {"status": snap["status"], "steps": snap["steps"], "calls": dict(HARNESS.calls),
         "event_types": types, "gaps": seq_gaps(snap["events"])},
    )

    # 2. 重试后成功（extract 失败 2 次）
    run_id, _, _ = await make_run("extract")
    HARNESS.install({"extract": 2})
    await PipelineEngine().execute(run_id)
    snap = await snapshot(run_id)
    failed_events = [e for e in snap["events"] if e["type"] == "step.failed"]
    record(
        "retry_then_success",
        snap["status"] == "success"
        and snap["steps"]["extract"]["attempts"] == 3
        and HARNESS.calls["extract"] == 3
        and len(failed_events) == 2
        and all(e["payload"].get("will_retry") for e in failed_events),
        {"status": snap["status"], "attempts": snap["steps"]["extract"]["attempts"],
         "calls": dict(HARNESS.calls), "failed_events": len(failed_events)},
    )

    # 3. 永久失败 + 4. 断点恢复（不重复执行已完成步骤）
    run_id, _, _ = await make_run("extract")
    HARNESS.install({"extract": 3})
    await PipelineEngine().execute(run_id)
    failed = await snapshot(run_id)
    parse_calls_before = HARNESS.calls["parse"]
    record(
        "permanent_failure",
        failed["status"] == "failed"
        and failed["steps"]["extract"]["status"] == "failed"
        and failed["task_retry"] == 3
        and any(e["type"] == "run.failed" for e in failed["events"]),
        {"status": failed["status"], "task_retry": failed["task_retry"],
         "attempts": failed["steps"]["extract"]["attempts"]},
    )

    HARNESS.uninstall()
    async with SessionLocal() as session:
        run = await session.get(PipelineRun, run_id)
        user = await session.get(User, run.user_id)
        await run_service.resume_run(session, user, run_id, ip="eval")
    resumed = await wait_terminal(run_id)
    record(
        "resume_after_failure",
        resumed["status"] == "success"
        and HARNESS.calls["parse"] == parse_calls_before == 1
        and any(e["type"] == "run.resumed" for e in resumed["events"]),
        {"status": resumed["status"], "parse_calls": HARNESS.calls.get("parse"),
         "extract_attempts": resumed["steps"]["extract"]["attempts"]},
    )

    # 5. 单步重跑：上游不重跑，下游重置后重跑
    run_id, _, _ = await make_run("extract")
    HARNESS.install({"extract": 3})
    await PipelineEngine().execute(run_id)
    parse_calls_before = HARNESS.calls["parse"]
    HARNESS.uninstall()
    async with SessionLocal() as session:
        run = await session.get(PipelineRun, run_id)
        user = await session.get(User, run.user_id)
        await run_service.retry_step(session, user, run_id, "extract", ip="eval")
    retried = await wait_terminal(run_id)
    record(
        "retry_single_step",
        retried["status"] == "success"
        and HARNESS.calls["parse"] == parse_calls_before == 1
        and retried["steps"]["extract"]["attempts"] == 1
        and retried["steps"]["cost"]["status"] == "success",
        {"status": retried["status"], "parse_calls": HARNESS.calls.get("parse"),
         "extract_attempts": retried["steps"]["extract"]["attempts"]},
    )

    # 6. 已完成 run 重复调度：不产生重复执行/重复事件
    run_id, _, _ = await make_run("extract")
    HARNESS.install({})
    await PipelineEngine().execute(run_id)
    before = await snapshot(run_id)
    await PipelineEngine().execute(run_id)
    after = await snapshot(run_id)
    record(
        "duplicate_dispatch",
        len(before["events"]) == len(after["events"]) and HARNESS.calls["parse"] == 1,
        {"events_before": len(before["events"]), "events_after": len(after["events"]),
         "calls": dict(HARNESS.calls)},
    )

    # 7. 运行中重复调度被跳过
    run_id, _, _ = await make_run("extract")
    async with SessionLocal() as session:
        run = await session.get(PipelineRun, run_id)
        run.status = RunStatus.RUNNING.value
        run.started_at = datetime.now(UTC)
        await session.commit()
    HARNESS.install({})
    await PipelineEngine().execute(run_id)
    snap = await snapshot(run_id)
    record(
        "running_dispatch_skipped",
        snap["status"] == "running" and len(snap["events"]) == 0 and sum(HARNESS.calls.values()) == 0,
        {"status": snap["status"], "events": len(snap["events"]), "calls": dict(HARNESS.calls)},
    )

    # 8. 陈旧锁接管
    run_id, _, _ = await make_run("extract")
    async with SessionLocal() as session:
        run = await session.get(PipelineRun, run_id)
        run.status = RunStatus.RUNNING.value
        run.started_at = datetime.now(UTC) - timedelta(seconds=3600)
        run.updated_at = datetime.now(UTC) - timedelta(seconds=3600)
        await session.commit()
    HARNESS.install({})
    await PipelineEngine().execute(run_id)
    snap = await snapshot(run_id)
    record(
        "stale_lock_takeover",
        snap["status"] == "success",
        {"status": snap["status"], "calls": dict(HARNESS.calls)},
    )

    # 9. 取消后不再执行
    run_id, _, _ = await make_run("extract")
    async with SessionLocal() as session:
        run = await session.get(PipelineRun, run_id)
        run.status = RunStatus.CANCELLED.value
        run.finished_at = datetime.now(UTC)
        await session.commit()
    HARNESS.install({})
    await PipelineEngine().execute(run_id)
    snap = await snapshot(run_id)
    record(
        "cancelled_not_executed",
        snap["status"] == "cancelled" and sum(HARNESS.calls.values()) == 0,
        {"status": snap["status"], "calls": dict(HARNESS.calls)},
    )

    # 10. 事件回放（SSE Last-Event-ID 语义）
    run_id, _, _ = await make_run("extract")
    HARNESS.install({})
    await PipelineEngine().execute(run_id)
    snap = await snapshot(run_id)
    events = snap["events"]
    mid = len(events) // 2
    async with SessionLocal() as session:
        tail = await list_events(session, run_id, after_seq=events[mid]["seq"])
        replay_all = await list_events(session, run_id, after_seq=0)
        empty = await list_events(session, run_id, after_seq=events[-1]["seq"])
    record(
        "event_replay",
        [e.seq for e in tail] == [e["seq"] for e in events[mid + 1:]]
        and len(replay_all) == len(events)
        and empty == [],
        {"events": len(events), "tail": len(tail), "empty_after_last": len(empty)},
    )

    total = len(results)
    passed = sum(1 for r in results if r["passed"])
    report = {
        "scenarios": total,
        "passed": passed,
        "pass_rate": round(passed / total, 4) if total else 0.0,
        "event_seq_gaps": sum(r.get("gaps", 0) for r in results if "gaps" in r),
        "results": results,
    }
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    (REPORT_DIR / "runtime_eval.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2)[:6000])


if __name__ == "__main__":
    asyncio.run(main())