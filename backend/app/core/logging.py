"""结构化 JSON 日志（PRD 8.5）。"""

from __future__ import annotations

import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime

from app.core.config import settings

# 结构化日志上下文：由执行内核在 run/step 边界注入，
# JSON formatter 自动附带，无需在每条日志里手写 run_id。
trace_run_id: ContextVar[str] = ContextVar("trace_run_id", default="")
trace_step: ContextVar[str] = ContextVar("trace_step", default="")

_RESERVED = {
    "args",
    "asctime",
    "created",
    "exc_info",
    "exc_text",
    "filename",
    "funcName",
    "levelname",
    "levelno",
    "lineno",
    "module",
    "msecs",
    "message",
    "msg",
    "name",
    "pathname",
    "process",
    "processName",
    "relativeCreated",
    "stack_info",
    "thread",
    "threadName",
    "taskName",
}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key, value in record.__dict__.items():
            if key not in _RESERVED and not key.startswith("_"):
                payload[key] = value
        # 自动附带执行链路标识（空值不写，避免噪声）
        if rid := trace_run_id.get():
            payload["run_id"] = rid
        if step := trace_step.get():
            payload["step"] = step
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def setup_logging() -> None:
    handler = logging.StreamHandler(sys.stdout)
    if settings.log_json:
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s"))

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(settings.log_level.upper())

    for name in ("uvicorn", "uvicorn.error", "uvicorn.access", "celery"):
        logger = logging.getLogger(name)
        logger.handlers = [handler]
        logger.propagate = False
        logger.setLevel(settings.log_level.upper())


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)


class trace_context:
    """在 run/step 边界绑定 trace 字段，退出后自动恢复。

    用法：``with trace_context(run_id=str(run.id), step=node.key):``
    """

    def __init__(self, *, run_id: str | None = None, step: str | None = None) -> None:
        self.run_id = run_id
        self.step = step
        self._tokens: list[tuple[ContextVar, object]] = []

    def __enter__(self) -> "trace_context":
        if self.run_id is not None:
            token = trace_run_id.set(self.run_id)
            self._tokens.append((trace_run_id, token))
        if self.step is not None:
            token = trace_step.set(self.step)
            self._tokens.append((trace_step, token))
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        for var, token in reversed(self._tokens):
            var.reset(token)  # type: ignore[arg-type]
