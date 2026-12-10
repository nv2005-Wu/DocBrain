"""关键词与摘要（IE-04）：CJK 2-gram 词频统计 + 抽取式摘要。"""

from __future__ import annotations

import re
from collections import Counter

_CJK = re.compile(r"[\u4e00-\u9fa5]")
_LATIN = re.compile(r"[A-Za-z][A-Za-z0-9_\-]{2,}")
_SENTENCE = re.compile(r"[。！？!?\n]+")

_STOPWORDS = set(
    ["的", "了", "和", "是", "在", "有", "我", "我们", "你", "您", "他", "她", "它", "这", "那", "这些", "那些", "与", "及", "或", "并", "被", "把", "对", "从", "到", "为", "以", "由", "于", "之", "其", "也", "都", "还", "就", "而", "但", "如果", "因为", "所以", "可以", "需要", "进行", "通过", "以及", "一个", "一种", "每个", "相关", "有关", "上述", "如下", "以下", "其中", "根据", "按照", "本", "该", "此", "等", "中", "上", "下", "内", "外", "前", "后", "时", "分", "秒", "年", "月", "日", "页", "第", "号", "元", "表", "图", "项目", "内容", "情况", "问题", "工作", "方面"]
)


def extract_keywords(text: str, top_k: int = 10) -> list[dict[str, object]]:
    if not text.strip():
        return []

    clean = re.sub(r"[\s\d\W_]+", " ", text[:30000])
    candidates: Counter[str] = Counter()

    for sentence in _SENTENCE.split(clean):
        tokens = _CJK.findall(sentence)
        for n in (2, 3, 4):
            for i in range(len(tokens) - n + 1):
                gram = "".join(tokens[i : i + n])
                if gram in _STOPWORDS or len(gram) < 2:
                    continue
                if any(ch in _STOPWORDS for ch in (gram[0], gram[-1])) and len(gram) <= 2:
                    continue
                candidates[gram] += 1.4 if n == 2 else 1.0

    for word in _LATIN.findall(text[:30000]):
        if word.lower() not in _STOPWORDS:
            candidates[word] += 1.2

    results: list[dict[str, object]] = []
    seen: set[str] = set()
    for gram, count in candidates.most_common(top_k * 4):
        if count < 2:
            continue
        # 去掉被更长且同频词完全包含的短词
        if any(gram != other and gram in other and candidates[other] >= count for other in seen):
            continue
        if any(gram != other and other in gram for other in seen):
            continue
        seen.add(gram)
        results.append({"word": gram, "weight": round(float(count), 2)})
        if len(results) >= top_k:
            break
    return results


def summarize(text: str, keywords: list[dict[str, object]] | None = None, max_chars: int = 320) -> str:
    """抽取式摘要：优先关键词密度高的句子，不足时补首段。"""
    if not text.strip():
        return ""

    sentences = [s.strip() for s in _SENTENCE.split(text[:20000]) if len(s.strip()) >= 8]
    if not sentences:
        return text[:max_chars]

    words = [str(k["word"]) for k in (keywords or [])]
    scored: list[tuple[float, int, str]] = []
    for idx, sentence in enumerate(sentences[:60]):
        score = sum(sentence.count(word) for word in words)
        scored.append((score, -idx, sentence))

    picked: list[str] = []
    total = 0
    for _, neg_idx, sentence in sorted(scored, reverse=True):
        if total + len(sentence) > max_chars and picked:
            continue
        picked.append((sentence, -neg_idx))
        total += len(sentence)
        if total >= max_chars * 0.8:
            break

    ordered = [s for s, _ in sorted(picked, key=lambda item: item[1])]
    if not ordered:
        ordered = [sentences[0]]
    return "。".join(ordered).rstrip("。") + "。"
