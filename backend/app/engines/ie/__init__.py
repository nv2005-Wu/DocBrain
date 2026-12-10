"""信息抽取门面。

- classifier  文档类型打分
- extractor   实体 / 字段 / 自定义规则
- keyword     关键词与摘要
- pipeline    extract_all 统一入口（IE Agent 调用）
"""

from app.engines.ie.classifier import classify
from app.engines.ie.extractor import (
    extract_custom,
    extract_entities,
    extract_fields,
    field_label_present,
    field_names,
)
from app.engines.ie.keyword import extract_keywords, summarize
from app.engines.ie.pipeline import extract_all

__all__ = [
    "classify",
    "extract_all",
    "extract_custom",
    "extract_entities",
    "extract_fields",
    "field_label_present",
    "field_names",
    "extract_keywords",
    "summarize",
]
