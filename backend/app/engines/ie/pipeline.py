"""信息抽取统一入口（IE Agent 调用的纯函数集合）。"""

from __future__ import annotations

from typing import Any

from app.core.config import settings
from app.engines.ie.classifier import classify
from app.engines.ie.extractor import extract_custom, extract_entities, extract_fields
from app.engines.ie.keyword import extract_keywords, summarize


def extract_all(
    text: str,
    tables: list[dict[str, Any]] | None = None,
    config: dict[str, Any] | None = None,
    use_llm: bool = False,
    doc_class: str | None = None,
    class_confidence: float | None = None,
) -> dict[str, Any]:
    """doc_class 由上游路由（Router）给定时直接采用，避免抽取阶段二次分类覆盖决策。"""
    config = config or {}
    tables = tables or []

    cls = classify(text)
    label = doc_class or cls["label"]
    confidence = cls["confidence"] if class_confidence is None else float(class_confidence)
    entities = extract_entities(text, max_per_type=int(config.get("max_per_type", 50)))
    fields = extract_fields(text, label) if label != "其他" else {}
    keywords = extract_keywords(text, top_k=int(config.get("top_k", settings.ie_keyword_top_k)))
    summary = summarize(text, keywords)
    rules = config.get("rules") or []
    applicable = [
        rule
        for rule in rules
        if not rule.get("doc_class") or rule.get("doc_class") == label
    ]
    custom = extract_custom(text, applicable)

    result: dict[str, Any] = {
        "doc_class": label,
        "class_confidence": confidence,
        "class_scores": cls["scores"],
        "entities": entities,
        "fields": fields,
        "keywords": keywords,
        "summary": summary,
        "custom_rules": custom,
        "stats": {
            "char_count": len(text),
            "table_count": len(tables),
            "entity_count": len(entities),
            "routed": bool(doc_class),
        },
    }

    if use_llm:
        from app.engines.llm.provider import contract_risk_analysis

        risk = contract_risk_analysis(text)
        if risk:
            result["risk_analysis"] = risk
    return result
