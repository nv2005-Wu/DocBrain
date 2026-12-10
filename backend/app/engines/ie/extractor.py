"""信息抽取（IE-01 命名实体 / 发票合同关键字段 / IE-05 自定义规则预留）。"""

from __future__ import annotations

import re
from typing import Any

# ------------------------------------------------------------------ 通用实体
_SURNAMES = set(
    "赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜戚谢邹喻柏水窦章云苏潘葛奚范彭郎鲁韦昌马苗凤花方俞任袁柳鲍史唐费廉岑薛雷贺倪汤滕殷罗毕郝邬安常乐于时傅皮卞齐康伍余元卜顾孟平黄和穆萧尹姚邵湛汪祁毛禹狄米贝明臧计伏成戴谈宋茅庞熊纪舒屈项祝董梁杜阮蓝闵席季麻强贾路娄危江童颜郭梅盛林刁钟徐邱骆高夏蔡田樊胡凌霍虞万支柯昝管卢莫经房裘缪干解应宗丁宣贲邓郁单杭洪包诸左石崔吉钮龚程嵇邢滑裴陆荣翁荀羊於惠甄曲家封芮羿储靳汲邴糜松井段富巫乌焦巴弓牧隗山谷车侯宓蓬全郗班仰秋仲伊宫宁仇栾暴甘钭厉戎祖武符刘景詹束龙叶幸司韶郜黎蓟薄印宿白怀蒲邰从鄂索咸籍赖卓蔺屠蒙池乔阴鬱胥能苍双闻莘党翟谭贡劳逄姬申扶堵冉宰郦雍卻璩桑桂濮牛寿通边扈燕冀郏浦尚农温别庄晏柴瞿阎充慕连茹习宦艾鱼容向古易慎戈廖庾终暨居衡步都耿满弘匡国文寇广禄阙东欧殳沃利蔚越夔隆师巩厍聂晁勾敖融冷訾辛阚那简饶空曾毋沙乜养鞠须丰巢关蒯相查后荆红游竺权逯盖益桓公")

_ENTITY_PATTERNS: dict[str, str] = {
    "金额": r"(?:[¥￥]\s*)?(?<![\d.])(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?\s*(?:万元|亿元|元|美元|USD)",
    "日期": r"(?:19|20)\d{2}\s*[-/年.]\s*\d{1,2}\s*[-/月.]\s*\d{1,2}\s*日?(?!\d)",
    "邮箱": r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
    "电话": r"(?<!\d)(?:1[3-9]\d{9}|0\d{2,3}-\d{7,8})(?!\d)",
    "身份证": r"(?<!\d)[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)",
    "统一社会信用代码": r"(?<![0-9A-Z])[0-9A-HJ-NPQRTUWXY]{2}\d{6}[0-9A-HJ-NPQRTUWXY]{10}(?![0-9A-Z])",
    "公司": r"[\u4e00-\u9fa5A-Za-z0-9（）()·]{2,40}?(?:股份有限公司|有限责任公司|有限公司|集团|研究院|事务所|银行|医院|大学|学院)",
    "地址": r"[\u4e00-\u9fa5]{2,12}(?:省|自治区|市)[\u4e00-\u9fa5]{0,12}(?:区|县|市)?[\u4e00-\u9fa5]{0,20}(?:路|街|街道|大道|巷|弄|号)[\u4e00-\u9fa5A-Za-z0-9]{0,20}",
    "比例": r"(?<![\d.])\d+(?:\.\d+)?\s*%|百分之(?:[\u4e00-\u9fa5]{1,6}|\d+(?:\.\d+)?)",
}

_PERSON_LABEL = re.compile(
    r"(?:姓名|联系人|法定代表人|法人代表|负责人|签字|签名|申请人|授权代表|客户经理)\s*[:：]?\s*"
    r"([\u4e00-\u9fa5]{2,4})"
)

_FIELD_RULES: dict[str, list[tuple[str, str]]] = {
    "发票": [
        ("发票代码", r"发票代码\s*[:：]?\s*([0-9]{10,12})"),
        ("发票号码", r"发票号码\s*[:：]?\s*([0-9]{6,20})"),
        ("开票日期", r"开票日期\s*[:：]?\s*((?:19|20)\d{2}\s*[-/年.]\s*\d{1,2}\s*[-/月.]\s*\d{1,2}\s*日?)"),
        ("校验码", r"校验码\s*[:：]?\s*([0-9A-Za-z]{8,25})"),
        ("购买方", r"(?:购买方|购方)(?:名称)?\s*[:：]?\s*([\u4e00-\u9fa5A-Za-z0-9（）()]{2,40})"),
        ("销售方", r"(?:销售方|销方)(?:名称)?\s*[:：]?\s*([\u4e00-\u9fa5A-Za-z0-9（）()]{2,40})"),
        ("价税合计", r"价税合计(?:（小写）|\s*(?:\(小写\))?)?\s*[:：]?\s*([¥￥]?\s*\d[\d,]*(?:\.\d{1,2})?\s*元?)"),
        ("税额", r"税额\s*[:：]?\s*([¥￥]?\s*\d[\d,]*(?:\.\d{1,2})?\s*元?)"),
    ],
    "合同": [
        ("合同编号", r"合同(?:编号|编码|号)\s*[:：]?\s*([A-Za-z0-9\-—_/]{4,40})"),
        ("甲方", r"甲\s*方(?:（.*?）)?\s*[:：]?\s*([\u4e00-\u9fa5A-Za-z0-9（）()]{2,50})"),
        ("乙方", r"乙\s*方(?:（.*?）)?\s*[:：]?\s*([\u4e00-\u9fa5A-Za-z0-9（）()]{2,50})"),
        ("签订日期", r"(?:签订|签署|订立)(?:日期|时间)\s*[:：]?\s*((?:19|20)\d{2}\s*[-/年.]\s*\d{1,2}\s*[-/月.]\s*\d{1,2}\s*日?)"),
        ("合同金额", r"(?:合同金额|合同总价|总金额|金额)\s*[:：]?\s*([¥￥]?\s*\d[\d,]*(?:\.\d{1,2})?\s*(?:万元|元))"),
        ("有效期", r"(?:有效期限|合同期限|服务期限)\s*[:：]?\s*([^\n，,。；;]{4,40})"),
    ],
    "简历": [
        ("姓名", r"姓\s*名\s*[:：]?\s*([\u4e00-\u9fa5]{2,4})"),
        ("手机", r"(?:手机|电话|联系方式)\s*[:：]?\s*(1[3-9]\d{9})"),
        ("邮箱", r"(?:邮箱|E-mail|Email)\s*[:：]?\s*([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})"),
        ("学历", r"(?:学历|学位)\s*[:：]?\s*([^\n，,。；;]{2,20})"),
        ("毕业院校", r"(?:毕业院校|学校)\s*[:：]?\s*([^\n，,。；;]{2,30})"),
    ],
}


def extract_entities(text: str, max_per_type: int = 50) -> list[dict[str, Any]]:
    if not text.strip():
        return []

    found: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    def add(kind: str, value: str, confidence: float) -> None:
        value = re.sub(r"\s+", " ", value).strip()
        if not value or (kind, value) in seen:
            return
        seen.add((kind, value))
        found.append({"type": kind, "value": value, "confidence": round(confidence, 3)})

    for kind, pattern in _ENTITY_PATTERNS.items():
        for match in re.finditer(pattern, text):
            add(kind, match.group(0), 0.92 if kind not in {"公司", "地址"} else 0.78)

    for match in _PERSON_LABEL.finditer(text):
        add("人名", match.group(1), 0.85)

    # 无标签人名：仅在全文较短时启用，降低误报
    if len(text) < 4000:
        for token in re.findall(r"[\u4e00-\u9fa5]{2,4}", text):
            if token[0] in _SURNAMES and len(token) >= 2 and token not in {"公司", "有限", "合同", "日期"}:
                add("人名", token, 0.5)

    by_type: dict[str, int] = {}
    filtered: list[dict[str, Any]] = []
    for item in found:
        count = by_type.get(item["type"], 0)
        if count >= max_per_type:
            continue
        by_type[item["type"]] = count + 1
        filtered.append(item)
    return filtered


def field_names(doc_class: str) -> list[str]:
    """某类文档 schema 中包含的字段名（供路由/评审做覆盖率与完整性校验）。"""
    return [name for name, _ in _FIELD_RULES.get(doc_class, [])]


# 字段在原文中可能出现的标签词。用于区分两种"字段为空"：
#   a) 原文里根本没出现这个字段（如简版发票无校验码）→ 文档本身不具备，抽不到是正常现象；
#   b) 原文里出现了标签但没抽到值 → 抽取遗漏，应计入覆盖率并可能触发回退。
# 别名与 _FIELD_RULES 的正则前缀保持一致，新增字段时两处需同步。
FIELD_LABELS: dict[str, tuple[str, ...]] = {
    "发票代码": ("发票代码",),
    "发票号码": ("发票号码",),
    "开票日期": ("开票日期", "开票时间"),
    "校验码": ("校验码",),
    "购买方": ("购买方", "购方"),
    "销售方": ("销售方", "销方"),
    "价税合计": ("价税合计",),
    "税额": ("税额",),
    "合同编号": ("合同编号", "合同编码", "合同号"),
    "甲方": ("甲方",),
    "乙方": ("乙方",),
    "签订日期": ("签订日期", "签署日期", "订立日期", "签订时间"),
    "合同金额": ("合同金额", "合同总价", "总金额"),
    "有效期": ("有效期限", "合同期限", "服务期限", "有效期"),
    "姓名": ("姓名",),
    "手机": ("手机", "电话", "联系方式"),
    "邮箱": ("邮箱", "e-mail", "email"),
    "学历": ("学历", "学位"),
    "毕业院校": ("毕业院校", "学校"),
}


def field_label_present(name: str, text: str) -> bool:
    """字段标签是否在原文出现；未知字段退回用字段名本身匹配。"""
    labels = FIELD_LABELS.get(name, (name,))
    lowered = (text or "").lower()
    return any(label.lower() in lowered for label in labels)


def extract_fields(text: str, doc_class: str) -> dict[str, Any]:
    rules = _FIELD_RULES.get(doc_class, [])
    fields: dict[str, Any] = {}
    for name, pattern in rules:
        match = re.search(pattern, text)
        if match:
            fields[name] = match.group(1).strip()
    return fields


_RULE_FLAGS = {"i": re.IGNORECASE, "m": re.MULTILINE, "s": re.DOTALL, "x": re.VERBOSE}
_RULE_MAX_SCAN = 200_000
_RULE_MAX_MATCHES = 50


def extract_custom(text: str, rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """IE-05 自定义提取规则：rules = [{name, pattern, group, flags}]"""
    results: list[dict[str, Any]] = []
    scanned = (text or "")[:_RULE_MAX_SCAN]
    for rule in rules or []:
        name = str(rule.get("name", "")).strip()
        pattern = str(rule.get("pattern", "")).strip()
        if not name or not pattern:
            continue
        try:
            flags = sum(_RULE_FLAGS[ch] for ch in str(rule.get("flags", "")) if ch in _RULE_FLAGS)
            group = int(rule.get("group", 0))
            matched = 0
            for match in re.finditer(pattern, scanned, flags):
                value = match.group(group)
                if value and value.strip():
                    results.append({"rule": name, "value": value.strip(), "confidence": 0.9})
                    matched += 1
                if matched >= _RULE_MAX_MATCHES:
                    break
        except (re.error, IndexError, ValueError) as exc:
            results.append({"rule": name, "error": str(exc)})
    return results
