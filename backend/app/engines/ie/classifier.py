"""文档自动分类（IE-03）：关键词加权打分，可解释、无需模型。"""

from __future__ import annotations

from typing import Any

CLASS_KEYWORDS: dict[str, dict[str, float]] = {
    "合同": {
        "甲方": 3, "乙方": 3, "合同": 2, "协议": 2, "违约": 2, "签署": 1.5, "条款": 1.5,
        "期限": 1, "盖章": 1, "履行": 1, "争议": 1, "保密": 1,
    },
    "发票": {
        "发票": 4, "税率": 2, "税额": 3, "价税合计": 3, "购买方": 2, "销售方": 2,
        "发票代码": 3, "发票号码": 3, "开票日期": 2, "合计": 1,
    },
    "简历": {
        "教育背景": 3, "工作经历": 3, "求职意向": 3, "项目经验": 2, "技能": 1.5,
        "毕业院校": 2, "实习": 1.5, "自我评价": 2, "学历": 1.5,
    },
    "报表": {
        "合计": 2, "序号": 2, "项目": 1.5, "本月": 1.5, "同比": 2, "环比": 2,
        "营业收入": 2.5, "利润": 2, "统计": 1.5, "单位": 1,
    },
    "报告": {
        "报告": 2.5, "分析": 2, "结论": 2, "建议": 1.5, "摘要": 1.5, "背景": 1,
        "调研": 1.5, "方案": 1.5, "趋势": 1.5, "数据": 1,
    },
}


def classify(text: str) -> dict[str, Any]:
    if not text.strip():
        return {"label": "其他", "confidence": 0.0, "scores": {}}

    lowered = text[:20000]
    scores: dict[str, float] = {}
    for label, keywords in CLASS_KEYWORDS.items():
        scores[label] = sum(weight * min(lowered.count(word), 12) for word, weight in keywords.items())

    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    top_label, top_score = ranked[0]
    second_score = ranked[1][1] if len(ranked) > 1 else 0.0

    if top_score < 3:
        return {"label": "其他", "confidence": 0.3, "scores": {k: round(v, 2) for k, v in scores.items()}}

    gap = (top_score - second_score) / max(top_score, 1)
    confidence = round(min(0.99, 0.55 + gap * 0.45), 3)
    return {"label": top_label, "confidence": confidence, "scores": {k: round(v, 2) for k, v in scores.items()}}
