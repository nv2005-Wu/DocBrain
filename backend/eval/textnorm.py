"""评测用的文本归一化：LaTeX/HTML 去标记、字符/数值对齐。"""

from __future__ import annotations

import re
import unicodedata
from html.parser import HTMLParser

_CJK = re.compile(r"[\u3400-\u9fff]")


def has_cjk(text: str) -> bool:
    return bool(_CJK.search(text or ""))


def cjk_ratio(text: str) -> float:
    if not text:
        return 0.0
    chars = [c for c in text if not c.isspace()]
    if not chars:
        return 0.0
    return sum(1 for c in chars if _CJK.match(c)) / len(chars)


def nfkc(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "")


_TABULAR_BEGIN = re.compile(r"\\begin\{tabular\}(?:\[[^\]]*\])?\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}")
_NESTED_CMD = re.compile(r"\\([A-Za-z]+)\*?(?:\[[^\]]*\])?\s*\{([^{}]*)\}")
_MULTI = re.compile(r"\\(?:multirow|multicolumn)\s*(?:\[[^\]]*\])?\s*\{[^{}]*\}\s*(?:\{[^{}]*\})?\s*\{([^{}]*)\}")
_SPACING = re.compile(r"\\(?:hline|qquad|quad|,|;|:|!|\\|newline|par)\b|\\\\|\\\[|\\\]")
_SYMBOLS = {
    r"\checkmark": "✓",
    r"\square": "□",
    r"\ldots": "…",
    r"\cdots": "…",
    r"\mu": "",
    r"\alpha": "α",
    r"\beta": "β",
    r"\gamma": "γ",
}


def strip_latex(text: str) -> str:
    """把 CC-OCR doc_parsing 的 LaTeX 参考文本还原为可比较的纯文本。"""
    s = text or ""
    s = _TABULAR_BEGIN.sub(" ", s)
    s = s.replace(r"\end{tabular}", " ").replace(r"\begin{tabular}", " ")
    for _ in range(6):
        new = _NESTED_CMD.sub(r"\2", s)
        if new == s:
            break
        s = new
    s = _MULTI.sub(r"\1", s)
    for raw, repl in _SYMBOLS.items():
        s = s.replace(raw, repl)
    s = _SPACING.sub(" ", s)
    s = re.sub(r"\\[A-Za-z]+\*?", " ", s)
    s = s.replace("{", " ").replace("}", " ").replace("$", " ").replace("&", " ")
    s = s.replace("~", " ")
    return re.sub(r"[ \t]+", " ", s).strip()


def plain_text(text: str, fmt: str = "plain") -> str:
    """GT 转纯文本；fmt=latex 时先剥 LaTeX 标记。"""
    s = strip_latex(text) if fmt == "latex" else (text or "")
    return nfkc(s)


def compact(text: str) -> str:
    """去掉全部空白，用于 CER / 值匹配。"""
    return re.sub(r"\s+", "", nfkc(text or ""))


def match_key(text: str) -> str:
    """值匹配键：NFKC + 小写 + 去空白 + 统一日期分隔符 + 去掉货币符号。"""
    s = compact(text).lower()
    s = s.replace("¥", "").replace("￥", "")
    s = re.sub(r"(\d)[./年](\d{1,2})[./月](\d{1,2})日?", r"\1-\2-\3", s)
    return s


def normalize_date(text: str) -> str:
    s = match_key(text)
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return ""


def normalize_amount(text: str) -> str:
    s = compact(text).replace("¥", "").replace("￥", "")
    s = re.sub(r"(元|人民币|RMB|CNY)$", "", s, flags=re.IGNORECASE)
    s = s.replace(",", "")
    m = re.fullmatch(r"\d+(?:\.\d+)?", s)
    if not m:
        return ""
    value = float(s)
    return f"{value:.2f}".rstrip("0").rstrip(".")


class _TableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.grid: list[list[str]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None
        self._spans: list[tuple[int, int]] = []
        self._colspans: list[int] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self._row = []
            self._spans = []
            self._colspans = []
            self.grid.append(self._row)
        elif tag in {"td", "th"} and self._row is not None:
            self._cell = []
            attrs_map = dict(attrs)
            try:
                self._spans.append(int(attrs_map.get("rowspan") or 1))
                self._colspans.append(int(attrs_map.get("colspan") or 1))
            except ValueError:
                self._spans.append(1)
                self._colspans.append(1)

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in {"td", "th"} and self._cell is not None:
            text = re.sub(r"\s+", " ", "".join(self._cell)).strip()
            self._row.append(text)
            self._cell = None


def html_grid(html: str) -> list[list[str]]:
    parser = _TableParser()
    parser.feed(html or "")
    rows = [[c for c in row] for row in parser.grid if row]
    width = max((len(r) for r in rows), default=0)
    return [r + [""] * (width - len(r)) for r in rows]


def trim_grid(rows: list[list[str]]) -> list[list[str]]:
    rows = [[c.strip() for c in row] for row in rows]
    rows = [r for r in rows if any(c for c in r)]
    if not rows:
        return []
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    keep_cols = [i for i in range(width) if any(r[i] for r in rows)]
    return [[r[i] for i in keep_cols] for r in rows]