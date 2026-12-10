"""把公开数据集的 KIE 标注映射到 DocBrain 的实体类型 / 字段模板。"""

from __future__ import annotations

import re
from typing import Any

from eval.textnorm import match_key, normalize_date

DATE_KEYS = {
    "date", "日期", "开票日期", "填报时间", "时间", "签订日期", "签发日期", "填报日期",
}
AMOUNT_KEYS = {
    "total", "total_price", "subtotal_price", "tax_price", "合计", "金额", "价税合计",
    "税额", "总价", "小计", "subtotal", "discount_price", "creditcardprice",
}
COMPANY_KEYS = {
    "company", "公司名称", "单位", "销售方", "购买方", "供货单位", "填报单位", "供应商",
    "单位名称", "开票单位",
}
PERSON_KEYS = {"姓名", "name", "业务员", "制单人", "审核人", "联系人", "法定代表人", "负责人"}
ADDRESS_KEYS = {"address", "地址", "单位地址", "住所"}

_COMPANY_SUFFIX = re.compile(r"(股份有限公司|有限责任公司|有限公司|集团|研究院|事务所|银行|医院|大学|学院)$")
_CJK_NAME = re.compile(r"[\u4e00-\u9fa5]{2,4}")
_AMOUNT_SUFFIX = re.compile(r"(元|万元|亿元|美元|USD)\s*$")


def _is_amount(value: str) -> bool:
    text = value.strip()
    if not (text.startswith(("¥", "￥")) or _AMOUNT_SUFFIX.search(text)):
        return False
    return bool(re.search(r"\d", text))


def _is_address(value: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fa5]", value)) and bool(re.search(r"[市省区路街号]", value))


def gold_entities(pairs: list[list[str]]) -> set[tuple[str, str]]:
    gold: set[tuple[str, str]] = set()
    for key, value in pairs:
        value = (value or "").strip()
        if not value:
            continue
        k = match_key(key).split("/")[-1]
        if k in DATE_KEYS:
            normalized = normalize_date(value)
            if normalized:
                gold.add(("日期", normalized))
        elif k in AMOUNT_KEYS and _is_amount(value):
            gold.add(("金额", match_key(value).replace("¥", "").replace("￥", "")))
        elif k in COMPANY_KEYS and _COMPANY_SUFFIX.search(value):
            gold.add(("公司", match_key(value)))
        elif k in PERSON_KEYS and _CJK_NAME.fullmatch(value):
            gold.add(("人名", value))
        elif k in ADDRESS_KEYS and _is_address(value):
            gold.add(("地址", match_key(value)))
    return gold


def pred_entities(entities: list[dict[str, Any]]) -> set[tuple[str, str]]:
    pred: set[tuple[str, str]] = set()
    for item in entities:
        kind = item.get("type")
        value = str(item.get("value", "")).strip()
        if not kind or not value:
            continue
        if kind == "日期":
            normalized = normalize_date(value)
            if normalized:
                pred.add((kind, normalized))
        elif kind == "金额":
            pred.add((kind, match_key(value).replace("¥", "").replace("￥", "")))
        elif kind == "人名":
            if _CJK_NAME.fullmatch(value):
                pred.add((kind, value))
        else:
            pred.add((kind, match_key(value)))
    return pred


# v2 schema：按实际评测语料的真实字段定义（高可信人工标注），已移除简历。
# 合同 = UniKIE Contract-cn 英文键字段；票据 = CC-OCR EPHOIE 中文字段。
FIELD_ALIASES = {
    "contract_title": "合同标题", "party_a_name": "甲方", "party_b_name": "乙方",
    "contract_date": "签订日期", "amount": "合同金额", "duration": "有效期",
    "effective_date": "生效日期", "payment_method": "付款方式", "location": "签订地点",
    "sign_date": "签署日期", "signature_date": "签署日期",
}
FIELD_SCHEMAS: dict[str, set[str]] = {
    "合同": {
        "合同标题", "甲方", "乙方", "签订日期", "合同金额", "有效期",
        "生效日期", "付款方式", "签订地点", "签署日期",
    },
    "票据": {"学校", "姓名", "学号", "年级", "科目", "考号", "分数"},
}


def field_gold(pairs: list[list[str]]) -> tuple[str, dict[str, str]] | None:
    """返回 (DocBrain 文档类, 字段金标)；没有可映射字段时返回 None。"""
    best_class, best_fields = "", {}
    for doc_class, schema in FIELD_SCHEMAS.items():
        fields: dict[str, str] = {}
        for key, value in pairs:
            name = FIELD_ALIASES.get(key.strip(), key.strip())
            if name in schema and value.strip():
                fields.setdefault(name, value.strip())
        if len(fields) > len(best_fields):
            best_class, best_fields = doc_class, fields
    if not best_fields:
        return None
    return best_class, best_fields


def norm_field_value(value: str) -> str:
    return match_key(value)


def field_scores(gold: dict[str, str], pred: dict[str, Any]) -> tuple[int, int, int]:
    gold_pairs = {(k, norm_field_value(str(v))) for k, v in gold.items()}
    pred_pairs = {(k, norm_field_value(str(v))) for k, v in (pred or {}).items()}
    tp = len(gold_pairs & pred_pairs)
    return tp, len(gold_pairs), len(pred_pairs)