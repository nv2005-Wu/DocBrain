"""Agent 模式策略：开关解析、决策记账、回退判定。

刻意放在 runtime 而不是 agents：这里没有智能，只是"允不允许、记在哪、退到哪"的规则。
真正的判断（类型、可用性）在 app/agents/router.py 与 reviewer.py。
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from app.runtime.context import PipelineContext

DEFAULT_MAX_REVIEW_ROUNDS = 2
DEFAULT_MIN_FIELD_COVERAGE = 0.5
ROLLBACK_TARGETS = {"route", "extract"}


@dataclass(frozen=True)
class AgentOptions:
    enabled: bool = False
    router_enabled: bool = True
    review_enabled: bool = True
    max_review_rounds: int = DEFAULT_MAX_REVIEW_ROUNDS
    min_field_coverage: float = DEFAULT_MIN_FIELD_COVERAGE
    max_tokens: int = 0
    max_cost: float = 0.0

    @property
    def stage_enabled(self) -> bool:
        return self.enabled and (self.router_enabled or self.review_enabled)

    @classmethod
    def from_config(cls, config: dict[str, Any] | None) -> AgentOptions:
        """任务级配置优先，其次读全局 settings；非法值一律退回默认。"""
        from app.core.config import settings

        raw = (config or {}).get("agent")
        if raw is None:
            if not settings.agent_enabled:
                return cls(enabled=False)
            return cls(
                enabled=True,
                router_enabled=settings.agent_router,
                review_enabled=settings.agent_review,
                max_review_rounds=max(0, settings.agent_max_review_rounds),
                min_field_coverage=settings.agent_min_field_coverage,
                max_tokens=max(0, settings.agent_max_tokens),
                max_cost=max(0.0, settings.agent_max_cost),
            )
        if raw is False:
            return cls(enabled=False)
        if raw is True:
            return cls(enabled=True)
        if not isinstance(raw, dict):
            return cls(enabled=False)

        base = cls(enabled=bool(raw.get("enabled", True)))
        try:
            rounds = int(raw.get("max_review_rounds", DEFAULT_MAX_REVIEW_ROUNDS))
        except (TypeError, ValueError):
            rounds = DEFAULT_MAX_REVIEW_ROUNDS
        try:
            coverage = float(raw.get("min_field_coverage", DEFAULT_MIN_FIELD_COVERAGE))
        except (TypeError, ValueError):
            coverage = DEFAULT_MIN_FIELD_COVERAGE
        budget = raw.get("budget") if isinstance(raw.get("budget"), dict) else {}
        try:
            tokens = int(budget.get("max_tokens", settings.agent_max_tokens))
        except (TypeError, ValueError):
            tokens = settings.agent_max_tokens
        try:
            cost = float(budget.get("max_cost", settings.agent_max_cost))
        except (TypeError, ValueError):
            cost = settings.agent_max_cost
        return replace(
            base,
            router_enabled=bool(raw.get("router", True)),
            review_enabled=bool(raw.get("review", True)),
            max_review_rounds=max(0, rounds),
            min_field_coverage=max(0.0, min(1.0, coverage)),
            max_tokens=max(0, tokens),
            max_cost=max(0.0, cost),
        )


def record_decision(ctx: PipelineContext, kind: str, payload: dict[str, Any]) -> None:
    """决策记账：写进 ctx.meta，随 checkpoint 持久化，可用于回放与审计。"""
    trace = ctx.meta.setdefault("decisions", [])
    if not isinstance(trace, list):
        trace = []
        ctx.meta["decisions"] = trace
    trace.append({"kind": kind, **payload})


def review_rounds(config: dict[str, Any] | None) -> int:
    state = (config or {}).get("agent_state")
    if not isinstance(state, dict):
        return 0
    try:
        return int(state.get("review_rounds", 0))
    except (TypeError, ValueError):
        return 0


def bump_review_round(config: dict[str, Any] | None) -> dict[str, Any]:
    """返回新的 config 对象（JSON 列需要整体赋值才会被检测到变更）。"""
    config = dict(config or {})
    rounds = review_rounds(config) + 1
    config["agent_state"] = {**(config.get("agent_state") or {}), "review_rounds": rounds}
    return config


def should_rollback(review_output: dict[str, Any], rounds: int, options: AgentOptions) -> str | None:
    """评审不通过且还有轮次时，返回回退目标节点 key。"""
    if review_output.get("passed"):
        return None
    if rounds >= options.max_review_rounds:
        return None
    target = str(review_output.get("rollback_to") or "extract")
    return target if target in ROLLBACK_TARGETS else "extract"
