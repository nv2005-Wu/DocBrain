"""执行上下文：跨步骤传递的状态载体 + 可恢复快照。

上下文属于执行层（谁传、谁序列化、谁恢复），因此从 app.agents.base 迁入本模块。
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any


@dataclass
class PipelineContext:
    filename: str
    kind: str
    file_bytes: bytes
    config: dict[str, Any] = field(default_factory=dict)
    page_count: int = 0
    parse: Any = None
    ocr: Any = None
    text: str = ""
    tables: list[dict[str, Any]] = field(default_factory=list)
    blocks: list[dict[str, Any]] = field(default_factory=list)
    entities: list[dict[str, Any]] = field(default_factory=list)
    fields: dict[str, Any] = field(default_factory=dict)
    doc_class: str = ""
    keywords: list[dict[str, Any]] = field(default_factory=list)
    summary: str = ""
    generated: dict[str, Any] | None = None
    cost: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)

    def warn(self, message: str) -> None:
        """记录告警并去重：同一条问题不应在每一步各写一遍。"""
        if message and message not in self.warnings:
            self.warnings.append(message)


SNAPSHOT_FIELDS = (
    "kind",
    "page_count",
    "text",
    "ocr",
    "tables",
    "blocks",
    "entities",
    "fields",
    "doc_class",
    "keywords",
    "summary",
    "cost",
    "warnings",
    "meta",
)


def serialize_context(ctx: PipelineContext) -> dict[str, Any]:
    payload = {name: getattr(ctx, name) for name in SNAPSHOT_FIELDS}
    payload["_snapshot_version"] = 1
    return payload


def restore_context(
    payload: dict[str, Any] | None,
    *,
    filename: str,
    file_bytes: bytes,
    config: dict[str, Any] | None = None,
) -> PipelineContext:
    payload = payload or {}
    ctx = PipelineContext(
        filename=filename,
        kind=str(payload.get("kind") or ""),
        file_bytes=file_bytes,
        config=dict(config or {}),
    )
    for name in SNAPSHOT_FIELDS:
        if name in payload:
            setattr(ctx, name, payload[name])
    ctx.meta = dict(payload.get("meta") or {})
    ctx.tables = list(payload.get("tables") or [])
    ctx.blocks = list(payload.get("blocks") or [])
    ctx.entities = list(payload.get("entities") or [])
    ctx.keywords = list(payload.get("keywords") or [])
    ctx.warnings = list(payload.get("warnings") or [])
    ctx.cost = dict(payload.get("cost") or {})
    ctx.fields = dict(payload.get("fields") or {})
    return ctx


# 一次步骤尝试只能在自己的上下文副本上工作：
# 超时 / 异常后原线程可能仍在后台运行并继续写 ctx，若共享同一对象就会污染
# 后续重试与 checkpoint。这里做一份"可变状态深拷贝、不可变文件引用共享"的分支。
_FORK_DEEP_FIELDS = (
    "config",
    "tables",
    "blocks",
    "entities",
    "fields",
    "keywords",
    "cost",
    "warnings",
    "meta",
)
_FORK_SHALLOW_FIELDS = (
    "kind",
    "page_count",
    "parse",
    "ocr",
    "text",
    "doc_class",
    "summary",
    "generated",
)


def fork_context(ctx: PipelineContext) -> PipelineContext:
    """为单次 attempt 创建隔离副本；file_bytes 体积大且只读，共享引用。

    parse/generated 等对象在步骤内会被整体替换而非原地修改，浅拷贝即可；
    若后续步骤改为原地修改这些对象，需同步把它们加入 _FORK_DEEP_FIELDS。
    """
    clone = PipelineContext(
        filename=ctx.filename,
        kind=ctx.kind,
        file_bytes=ctx.file_bytes,
    )
    for name in _FORK_SHALLOW_FIELDS:
        setattr(clone, name, getattr(ctx, name))
    for name in _FORK_DEEP_FIELDS:
        setattr(clone, name, copy.deepcopy(getattr(ctx, name)))
    return clone


def merge_context(dst: PipelineContext, src: PipelineContext) -> None:
    """仅在一个 attempt 成功后，把副本状态提交回主上下文。"""
    for name in (*_FORK_SHALLOW_FIELDS, *_FORK_DEEP_FIELDS):
        setattr(dst, name, getattr(src, name))


def restore_from_snapshot(
    snapshot: dict[str, Any] | None,
    *,
    filename: str,
    file_bytes: bytes,
    config: dict[str, Any] | None,
    pipeline_version: str = "",
) -> PipelineContext:
    """回退/恢复的唯一入口：从 checkpoint 重建全新上下文，丢弃内存中的脏状态。"""
    ctx = restore_context(snapshot, filename=filename, file_bytes=file_bytes, config=config)
    if pipeline_version:
        ctx.meta["pipeline_version"] = pipeline_version
    return ctx
