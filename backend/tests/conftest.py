"""测试环境：SQLite + 本地存储 + inline 任务 + mock OCR（不依赖 Docker 基础设施）。"""

from __future__ import annotations

import os
import tempfile
import uuid
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="docbrain_test_"))
os.environ.update(
    {
        "DATABASE_URL": f"sqlite+aiosqlite:///{(TMP / 'test.db').as_posix()}",
        "AUTO_CREATE_TABLES": "false",
        "LOCAL_STORAGE_DIR": str(TMP / "storage"),
        "S3_ENDPOINT": "",
        "TASK_MODE": "inline",
        "OCR_ENGINE": "mock",
        "ENCRYPT_FILES": "true",
        "ENCRYPTION_KEY": "test-key-0123456789abcdef0123456789",
        "SECRET_KEY": "unit-test-secret-key-do-not-use-in-prod",
        "API_RATE_LIMIT_PER_MINUTE": "10000",
        "LOG_JSON": "false",
        "DEBUG": "true",
        "LLM_ENABLED": "false",
        "ALERT_WEBHOOK_URL": "",
        "COST_PER_PAGE": "0.05",
    }
)

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.db.models import Base
from app.db.session import engine
from app.main import app


@pytest_asyncio.fixture(scope="session", autouse=True)
async def _prepare_database():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    await engine.dispose()


@pytest_asyncio.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


async def register(client: AsyncClient, *, role: str = "doc_engineer", email: str | None = None) -> dict:
    email = email or f"user_{uuid.uuid4().hex[:8]}@example.com"
    resp = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "Passw0rd!", "nickname": "测试用户", "role": role},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    return {"email": email, "token": data["access_token"], "headers": {"Authorization": f"Bearer {data['access_token']}"}}


@pytest.fixture
def sample_pdf() -> bytes:
    """生成一份含合同要素的 PDF（中文字体用 reportlab 内置 STSong）。"""
    import io

    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfgen import canvas

    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    pdf.setFont("STSong-Light", 12)
    lines = [
        "采购合同",
        "合同编号：HT-2025-0001",
        "甲方：重庆豆包科技有限公司",
        "乙方：北京示例供应链有限公司",
        "签订日期：2025-08-10",
        "合同金额：128000.00元",
        "第一条 甲方委托乙方提供服务器采购与部署服务。",
        "第二条 乙方应于2025年09月30日前完成交付，逾期按日万分之五支付违约金。",
        "第三条 双方对本合同内容负有保密义务。",
        "联系人：张三  电话：13800001234  邮箱：zhangsan@example.com",
    ]
    y = 780
    for line in lines:
        pdf.drawString(60, y, line)
        y -= 26
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


@pytest.fixture
def sample_docx() -> bytes:
    import io

    from docx import Document

    doc = Document()
    doc.add_heading("季度工作报告", level=1)
    doc.add_paragraph("本季度营业收入为 1200 万元，同比增长 18%。")
    doc.add_paragraph("姓名：李四  联系人电话：13900002222")
    table = doc.add_table(rows=2, cols=3)
    for i, value in enumerate(["项目", "金额", "负责人"]):
        table.rows[0].cells[i].text = value
    for i, value in enumerate(["云服务", "300000元", "王五"]):
        table.rows[1].cells[i].text = value
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


@pytest.fixture
def sample_xlsx() -> bytes:
    import io

    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "月度报表"
    ws.append(["月份", "营业收入", "利润率"])
    ws.append(["2025-07", 1200000, "12%"])
    ws.append(["2025-08", 1350000, "15%"])
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
