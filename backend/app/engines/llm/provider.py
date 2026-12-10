"""可选 LLM Provider（OpenAI 兼容协议，默认关闭）。

仅用于场景 S-02「合同关键条款 / 风险条款识别」这类需要语义判断的环节，
Phase 1 的核心流水线不依赖本模块。
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from app.core.config import settings
from app.core.logging import get_logger
from app.runtime.budget import current_budget

logger = get_logger(__name__)


def _within_budget(messages: list[dict[str, str]], max_tokens: int) -> tuple[bool, int, float]:
    """报价并检查预算。没有注入预算对象时永远放行。"""
    guard = current_budget()
    if guard is None:
        return True, 0, 0.0
    tokens, amount = guard.quote(messages, max_tokens)
    if not guard.can_spend(tokens, amount):
        guard.block("token_or_cost_limit")
        logger.warning(
            "llm call blocked by budget: used_tokens=%s/%s used_cost=%.6f/%.6f",
            guard.used_tokens,
            guard.max_tokens,
            guard.used_cost,
            guard.max_cost,
        )
        return False, tokens, amount
    return True, tokens, amount


def _charge(data: dict[str, Any], quoted_tokens: int, quoted_amount: float) -> None:
    guard = current_budget()
    if guard is not None:
        guard.charge((data.get("usage") or {}), quoted_tokens, quoted_amount)


def available() -> bool:
    return settings.llm_enabled and bool(settings.llm_api_key)


def _post(payload: dict[str, Any]) -> dict[str, Any]:
    if not available():
        raise RuntimeError("LLM 未启用，请配置 LLM_ENABLED=true 与 LLM_API_KEY")
    url = settings.llm_base_url.rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {settings.llm_api_key}", "Content-Type": "application/json"}
    with httpx.Client(timeout=settings.llm_timeout) as client:
        resp = client.post(url, json=payload, headers=headers)
        resp.raise_for_status()
        return resp.json()


def chat(messages: list[dict[str, str]], *, temperature: float = 0.1, max_tokens: int = 1200) -> str:
    ok, quoted_tokens, quoted_amount = _within_budget(messages, max_tokens)
    if not ok:
        raise RuntimeError("LLM 预算已用尽")
    data = _post(
        {
            "model": settings.llm_model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
    )
    _charge(data, quoted_tokens, quoted_amount)
    return data["choices"][0]["message"]["content"]


def parse_json_object(content: str) -> dict[str, Any] | None:
    """从模型输出里抠出第一个 JSON 对象，容忍 ```json 包裹和前后解释文字。"""
    if not content:
        return None
    text = content.strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        parsed = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def chat_json(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.1,
    max_tokens: int = 800,
) -> dict[str, Any] | None:
    """要求模型返回 JSON 对象。未启用、超时、非 JSON 时统一返回 None，由调用方降级。"""
    if not available():
        return None
    try:
        content = chat(messages, temperature=temperature, max_tokens=max_tokens)
    except Exception as exc:  # noqa: BLE001
        logger.warning("llm chat_json failed: %s", exc)
        return None
    return parse_json_object(content)


def chat_function_call(
    *,
    name: str,
    description: str,
    parameters: dict[str, Any],
    messages: list[dict[str, str]],
    temperature: float = 0.0,
    max_tokens: int = 800,
) -> dict[str, Any] | None:
    """标准 OpenAI function calling：只暴露一个函数并强制模型调用它。

    返回模型填好的 argument 对象；未启用、超时、网关不实现 tool_calls 时返回 None，
    由调用方降级。相较让模型自由输出 JSON，这样至少有一层参数 schema 约束。
    """
    if not available():
        return None
    ok, quoted_tokens, quoted_amount = _within_budget(messages, max_tokens)
    if not ok:
        return None
    tool = {
        "type": "function",
        "function": {"name": name, "description": description, "parameters": parameters},
    }
    payload = {
        "model": settings.llm_model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "tools": [tool],
        "tool_choice": {"type": "function", "function": {"name": name}},
    }
    try:
        data = _post(payload)
    except Exception as exc:  # noqa: BLE001
        logger.warning("llm function call failed: %s", exc)
        return None
    _charge(data, quoted_tokens, quoted_amount)

    message = (data.get("choices") or [{}])[0].get("message") or {}
    for call in message.get("tool_calls") or []:
        function = call.get("function") or {}
        if function.get("name") != name:
            continue
        try:
            args = json.loads(function.get("arguments") or "{}")
        except json.JSONDecodeError:
            return None
        if not isinstance(args, dict) or not _matches_schema(args, parameters):
            logger.warning("llm tool arguments failed local schema validation")
            return None
        return args
    # 兼容不支持 tool_calls 的网关：退回解析 content 里的 JSON。
    # 这条路径绕过了服务端 schema 约束，必须在本地按同一份 schema 校验，
    # 否则模型自由输出的字段/类型会直接进入决策层。
    fallback = parse_json_object(message.get("content") or "")
    return fallback if _matches_schema(fallback, parameters) else None


def _matches_schema(payload: dict[str, Any] | None, schema: dict[str, Any]) -> bool:
    """轻量校验：必填项存在、类型匹配、enum 值合法。覆盖本项目的工具 schema。"""
    if not isinstance(payload, dict):
        return False
    for required in schema.get("required") or []:
        if required not in payload:
            return False
    for key, rule in (schema.get("properties") or {}).items():
        if key not in payload:
            continue
        value = payload[key]
        expected = rule.get("type")
        if expected == "string" and not isinstance(value, str):
            return False
        if expected == "boolean" and not isinstance(value, bool):
            return False
        if expected == "number" and isinstance(value, bool):
            return False
        if expected == "number" and not isinstance(value, (int, float)):
            return False
        if expected == "array" and not isinstance(value, list):
            return False
        if "enum" in rule and value not in rule["enum"]:
            return False
        if expected == "number":
            if "minimum" in rule and value < rule["minimum"]:
                return False
            if "maximum" in rule and value > rule["maximum"]:
                return False
    return True


_RISK_PROMPT = """你是合同审查助手。请阅读下面的合同文本，输出 JSON：
{"risks": [{"clause": "条款原文或摘要", "level": "high|medium|low", "reason": "风险原因", "suggestion": "修改建议"}],
 "key_clauses": [{"name": "条款名", "content": "条款摘要"}]}
只输出 JSON，不要额外解释。合同文本：
"""


def contract_risk_analysis(text: str) -> dict[str, Any] | None:
    if not available():
        return None
    try:
        content = chat([{"role": "user", "content": _RISK_PROMPT + text[:12000]}], max_tokens=1600)
        cleaned = content.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except Exception as exc:  # noqa: BLE001
        logger.warning("llm contract analysis failed: %s", exc)
    return None
