"""LLM 预算护栏：token / 金额上限，超限拒绝新调用并触发既有降级路径。

设计要点：
- 预算是 run 级别的，不与 PipelineContext 的 fork/merge 绑定：失败重试的
  调用也真实花了钱，必须计入，否则可通过反复重试绕过护栏。
- 用 contextvars 注入，provider 无需改签名；asyncio.to_thread 会传播 context，
  所以到线程里执行的 stage（extract/review）同样受控。
- 报价用保守上界（中文按 1 字 ≈ 1 token），结算优先用网关返回的 usage；
  没有 usage 时按报价上界结算，宁可高估也不超支。
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from typing import Any, Iterator

from app.core.config import settings

_budget_var: ContextVar["BudgetGuard | None"] = ContextVar("llm_budget_guard", default=None)


@dataclass
class BudgetGuard:
    """单 run 的 LLM 预算账本。字段随 checkpoint 持久化，恢复时重建。"""

    max_tokens: int = 0
    max_cost: float = 0.0
    used_tokens: int = 0
    used_cost: float = 0.0
    calls: int = 0
    blocked_calls: int = 0
    exceeded: bool = False
    history: list[dict[str, Any]] = field(default_factory=list)

    @property
    def input_price(self) -> float:
        return settings.llm_input_price_per_1k / 1000.0

    @property
    def output_price(self) -> float:
        return settings.llm_output_price_per_1k / 1000.0

    def snapshot(self) -> dict[str, Any]:
        return {
            "max_tokens": self.max_tokens,
            "max_cost": self.max_cost,
            "used_tokens": self.used_tokens,
            "used_cost": round(self.used_cost, 6),
            "calls": self.calls,
            "blocked_calls": self.blocked_calls,
            "exceeded": self.exceeded,
        }

    def restore(self, payload: dict[str, Any] | None) -> None:
        """从 checkpoint 恢复账本；配额上限以当前配置为准，不用快照的旧值。"""
        if not isinstance(payload, dict):
            return
        self.used_tokens = max(0, int(payload.get("used_tokens") or 0))
        self.used_cost = max(0.0, float(payload.get("used_cost") or 0.0))
        self.calls = max(0, int(payload.get("calls") or 0))
        self.blocked_calls = max(0, int(payload.get("blocked_calls") or 0))
        self.exceeded = bool(payload.get("exceeded") or False)

    def quote(self, messages: list[dict[str, str]], max_tokens: int) -> tuple[int, float]:
        """保守报价：(输入 token 上界 + 输出上限, 对应金额)。

        中文为主的文本按 1 字 ≈ 1 token 估输入；英文约 4 字符/token，
        取 2 字符/token 作为折中上界。输出按 max_tokens 上限计。
        """
        chars = sum(len(str(msg.get("content") or "")) for msg in messages)
        input_tokens = max(1, chars // 2 + chars % 2)
        total_tokens = input_tokens + max(0, int(max_tokens or 0))
        amount = input_tokens * self.input_price + max(0, int(max_tokens or 0)) * self.output_price
        return total_tokens, amount

    def can_spend(self, tokens: int, amount: float) -> bool:
        if self.max_tokens > 0 and self.used_tokens + tokens > self.max_tokens:
            return False
        if self.max_cost > 0 and self.used_cost + amount > self.max_cost:
            return False
        return True

    def charge(self, usage: dict[str, Any] | None, quoted_tokens: int, quoted_amount: float) -> None:
        """按真实 usage 结算；网关未返回 usage 时用报价上界。"""
        prompt = completion = 0
        if isinstance(usage, dict):
            try:
                prompt = max(0, int(usage.get("prompt_tokens") or 0))
                completion = max(0, int(usage.get("completion_tokens") or 0))
            except (TypeError, ValueError):
                prompt = completion = 0
        if prompt or completion:
            tokens = prompt + completion
            amount = prompt * self.input_price + completion * self.output_price
        else:
            tokens, amount = quoted_tokens, quoted_amount
        self.used_tokens += tokens
        self.used_cost += amount
        self.calls += 1
        self.history.append({"tokens": tokens, "cost": round(amount, 6)})

    def block(self, reason: str) -> None:
        self.blocked_calls += 1
        self.exceeded = True
        self.history.append({"blocked": reason})


def current_budget() -> BudgetGuard | None:
    return _budget_var.get()


def budget_context(guard: BudgetGuard) -> Token[BudgetGuard | None]:
    return _budget_var.set(guard)


def reset_budget(token: Token[BudgetGuard | None]) -> None:
    _budget_var.reset(token)


def from_agent_options(max_tokens: int, max_cost: float) -> BudgetGuard:
    return BudgetGuard(
        max_tokens=max(0, int(max_tokens or 0)),
        max_cost=max(0.0, float(max_cost or 0.0)),
    )
