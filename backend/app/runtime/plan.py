"""声明式执行计划：把任务类型/工作流编译成可校验 DAG。"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from app.core.config import settings
from app.runtime.agent_policy import AgentOptions

PIPELINE_VERSION = "2.0"

STEP_LABELS = {
    "parse": "文档解析",
    "ocr": "OCR 识别",
    "route": "类型路由",
    "extract": "信息抽取",
    "review": "结果评审",
    "generate": "文档生成",
    "cost": "成本核算",
}

# LLM 决策步骤的超时必须显著大于 LLM 自身的连接/读取超时，
# 否则 LLM 稍慢就触发步骤级重试，造成重复计费与重复副作用。
_LLM_STEP_TIMEOUT = max(60, settings.llm_timeout * 2)
STEP_TIMEOUTS = {
    "parse": 300,
    "ocr": 900,
    "route": _LLM_STEP_TIMEOUT,
    "extract": 300,
    "review": _LLM_STEP_TIMEOUT,
    "generate": 180,
    "cost": 30,
}


@dataclass(frozen=True)
class PlanNode:
    key: str
    step_type: str
    name: str
    depends_on: tuple[str, ...] = ()
    condition: dict[str, Any] = field(default_factory=dict)
    config: dict[str, Any] = field(default_factory=dict)
    timeout_seconds: int = 300
    max_attempts: int = 3

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "step_type": self.step_type,
            "name": self.name,
            "depends_on": list(self.depends_on),
            "condition": self.condition,
            "config": self.config,
            "timeout_seconds": self.timeout_seconds,
            "max_attempts": self.max_attempts,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> PlanNode:
        return cls(
            key=str(payload["key"]),
            step_type=str(payload["step_type"]),
            name=str(payload.get("name") or STEP_LABELS.get(payload["step_type"], payload["step_type"])),
            depends_on=tuple(str(x) for x in payload.get("depends_on", [])),
            condition=dict(payload.get("condition") or {}),
            config=dict(payload.get("config") or {}),
            timeout_seconds=int(payload.get("timeout_seconds") or 300),
            max_attempts=max(1, int(payload.get("max_attempts") or 3)),
        )


@dataclass(frozen=True)
class ExecutionPlan:
    nodes: tuple[PlanNode, ...]
    version: str = PIPELINE_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {"version": self.version, "nodes": [node.to_dict() for node in self.nodes]}

    @classmethod
    def from_dict(cls, payload: dict[str, Any] | None) -> ExecutionPlan:
        payload = payload or {}
        return cls(
            version=str(payload.get("version") or PIPELINE_VERSION),
            nodes=tuple(PlanNode.from_dict(item) for item in payload.get("nodes", [])),
        )

    def node(self, key: str) -> PlanNode:
        for item in self.nodes:
            if item.key == key:
                return item
        raise KeyError(f"plan node not found: {key}")

    def downstream_keys(self, key: str) -> set[str]:
        found: set[str] = set()
        changed = True
        while changed:
            changed = False
            for node in self.nodes:
                if node.key in found:
                    continue
                if key in node.depends_on or any(dep in found for dep in node.depends_on):
                    found.add(node.key)
                    changed = True
        return found


def _node(
    key: str,
    step_type: str,
    *,
    depends_on: tuple[str, ...] = (),
    condition: dict[str, Any] | None = None,
    config: dict[str, Any] | None = None,
    timeout_seconds: int | None = None,
    max_attempts: int | None = None,
) -> PlanNode:
    return PlanNode(
        key=key,
        step_type=step_type,
        name=STEP_LABELS.get(step_type, step_type),
        depends_on=depends_on,
        condition=condition or {},
        config=config or {},
        timeout_seconds=timeout_seconds or STEP_TIMEOUTS.get(step_type, 300),
        max_attempts=max_attempts or 3,
    )


def compile_task_plan(
    task_type: str,
    *,
    has_template: bool = False,
    config: dict[str, Any] | None = None,
    max_attempts: int = 3,
) -> ExecutionPlan:
    """把任务类型编译成静态 DAG；OCR/生成由运行时条件决定是否跳过。

    Agent 模式（config.agent.enabled）开启时，在 OCR 之后插入 route 节点、
    在抽取之后插入 review 节点；默认关闭，计划结构与原实现完全一致。
    """
    config = dict(config or {})
    options = AgentOptions.from_config(config)
    nodes: list[PlanNode] = [_node("parse", "parse", config=config, max_attempts=max_attempts)]
    last = "parse"

    if task_type == "parse":
        pass
    elif task_type == "ocr":
        nodes.append(
            _node(
                "ocr",
                "ocr",
                depends_on=(last,),
                config={**config, "force_ocr": True},
                max_attempts=max_attempts,
            )
        )
        last = "ocr"
    elif task_type in {"extract", "generate", "full"}:
        ocr_condition = {} if config.get("force_ocr") else {"kind": "ocr_required"}
        nodes.append(
            _node(
                "ocr",
                "ocr",
                depends_on=(last,),
                condition=ocr_condition,
                config=config,
                max_attempts=max_attempts,
            )
        )
        last = "ocr"

        # 类型路由：在拿到文本（必要时已 OCR）之后、抽取之前决定用哪套 schema
        if options.stage_enabled and options.router_enabled:
            nodes.append(
                _node("route", "route", depends_on=(last,), config=config, max_attempts=2)
            )
            last = "route"

        nodes.append(_node("extract", "extract", depends_on=(last,), config=config, max_attempts=max_attempts))
        last = "extract"

        # 结果评审：抽取之后、生成之前；回退只会影响抽取及下游，不会白做一次生成
        if options.stage_enabled and options.review_enabled:
            nodes.append(_node("review", "review", depends_on=(last,), config=config, max_attempts=2))
            last = "review"

        if task_type == "generate":
            if not has_template:
                raise ValueError("generate 任务必须指定模板")
            nodes.append(
                _node("generate", "generate", depends_on=(last,), config=config, max_attempts=max_attempts)
            )
            last = "generate"
        elif task_type == "full":
            nodes.append(
                _node(
                    "generate",
                    "generate",
                    depends_on=(last,),
                    condition={"kind": "template_available"},
                    config=config,
                    max_attempts=max_attempts,
                )
            )
            last = "generate"

    nodes.append(_node("cost", "cost", depends_on=(last,), config=config, max_attempts=1))
    _validate(nodes)
    return ExecutionPlan(nodes=tuple(nodes))


def compile_workflow_plan(steps: list[dict[str, Any]], *, max_attempts: int = 3) -> ExecutionPlan:
    """把用户工作流步骤编译成 DAG；显式 parse/OCR 步骤保持强制执行。"""
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, raw in enumerate(steps or []):
        step_type = str(raw.get("type") or "").lower()
        if step_type not in {"parse", "ocr", "extract", "generate"}:
            raise ValueError(f"不支持的步骤类型：{step_type}")
        key = str(raw.get("id") or f"s{index + 1}")[:64]
        if key in seen:
            key = f"{key}_{index + 1}"
        seen.add(key)
        normalized.append(
            {
                "key": key,
                "step_type": step_type,
                "name": str(raw.get("name") or STEP_LABELS[step_type])[:100],
                "config": dict(raw.get("config") or {}),
            }
        )
    if not normalized:
        raise ValueError("工作流至少需要一个步骤")

    if not any(item["step_type"] == "parse" for item in normalized) and any(
        item["step_type"] in {"extract", "generate"} for item in normalized
    ):
        normalized.insert(
            0,
            {"key": "parse", "step_type": "parse", "name": STEP_LABELS["parse"], "config": {}},
        )

    nodes: list[PlanNode] = []
    previous: str | None = None
    for item in normalized:
        node = _node(
            item["key"],
            item["step_type"],
            depends_on=(previous,) if previous else (),
            config=item["config"],
            max_attempts=max_attempts,
        )
        nodes.append(node)
        previous = node.key

    if previous:
        nodes.append(_node("cost", "cost", depends_on=(previous,), max_attempts=1))
    _validate(nodes)
    return ExecutionPlan(nodes=tuple(nodes))


def _validate(nodes: list[PlanNode]) -> None:
    keys = [node.key for node in nodes]
    if len(keys) != len(set(keys)):
        raise ValueError("执行计划存在重复步骤 key")
    known = set(keys)
    for node in nodes:
        for dep in node.depends_on:
            if dep not in known:
                raise ValueError(f"步骤 {node.key} 依赖不存在的步骤 {dep}")

    indegree = {key: 0 for key in keys}
    children: dict[str, list[str]] = {key: [] for key in keys}
    for node in nodes:
        for dep in node.depends_on:
            children[dep].append(node.key)
            indegree[node.key] += 1
    ready = [key for key, degree in indegree.items() if degree == 0]
    visited = 0
    while ready:
        key = ready.pop()
        visited += 1
        for child in children[key]:
            indegree[child] -= 1
            if indegree[child] == 0:
                ready.append(child)
    if visited != len(keys):
        raise ValueError("执行计划存在循环依赖")


def config_hash(*, plan: ExecutionPlan, config: dict[str, Any], template_id: str = "") -> str:
    payload = {
        "plan": plan.to_dict(),
        "config": config,
        "template_id": template_id,
        "pipeline_version": plan.version,
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()