"""汇总四份评测报告为 Markdown（eval_data/reports/REPORT.md）。

用法（backend 目录）：.venv/Scripts/python -m eval.report
"""

from __future__ import annotations

import json
from collections import Counter

from eval.paths import MANIFEST, REPORT_DIR


def _load(name: str) -> dict | None:
    path = REPORT_DIR / name
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _pct(value: float | None) -> str:
    return "-" if value is None else f"{value:.2%}"


def _num(value: float | None, digits: int = 3) -> str:
    return "-" if value is None else f"{value:.{digits}f}"


def corpus_section() -> list[str]:
    if not MANIFEST.exists():
        return ["语料 manifest 不存在。"]
    recs = [json.loads(line) for line in MANIFEST.open(encoding="utf-8") if line.strip()]
    sources = Counter(r["source"] for r in recs)
    langs = Counter(r["lang"] for r in recs)
    tasks = Counter(t for r in recs for t in r["tasks"])
    subsets = Counter(s for r in recs for s in r["subsets"])
    lines = [
        "## 1. 评测语料",
        "",
        f"- 文档总数：**{len(recs)}**（去重后的图像页），中文 {langs.get('zh', 0)} / 英文 {langs.get('en', 0)}",
        f"- 来源：CC-OCR {sources.get('CC-OCR', 0)} 页、XFUND {sources.get('XFUND', 0)} 页、"
        f"RVL-CDIP {sources.get('RVL-CDIP', 0)} 页",
        f"- 任务标注：OCR 全页文本 {tasks.get('ocr_text', 0)}、表格 HTML {tasks.get('table', 0)}、"
        f"KIE 字段 {tasks.get('kie', 0)}、文档类别 {tasks.get('class_label', 0)}",
        "",
        "| 子集 | 页数 | 说明 |",
        "| --- | ---: | --- |",
    ]
    notes = {
        "doc_photo_chn_75": "中文拍照文档（合同/年报/论文/单据）",
        "doc_scan_chn_75": "中文扫描文档",
        "doc_photo_eng_75": "英文拍照文档",
        "doc_scan_eng_75": "英文扫描文档",
        "table_photo_chn_75": "中文表格（HTML 金标）",
        "table_scan_chn_75": "中文扫描表格",
        "table_photo_eng_75": "英文表格",
        "table_scan_eng_75": "英文扫描表格",
        "zh_doc_100": "中文业务单据（入库单/商品表）",
        "zh_handwriting_50": "中文手写",
        "FUNSD_50": "英文表单",
        "IAM_50": "英文手写",
        "CORD_100": "小票（文本 + 结构化字段）",
        "sroie2019_word_347": "英文小票 KIE",
        "EPHOIE_SCUT_311": "中文试卷 KIE",
        "POIE_250": "营养标签 KIE",
        "COLD_CELL_600": "中文表单/单据 KIE",
        "COLD_SIBR_400": "中文票据/表格 KIE",
    }
    for name, count in sorted(subsets.items(), key=lambda kv: (-kv[1], kv[0])):
        lines.append(f"| {name} | {count} | {notes.get(name, 'XFUND 多语种表单' if name.startswith('xfund') else 'RVL-CDIP 扫描件')} |")
    lines.append("")
    lines.append(
        "> 数据均为公开评测集（CC-OCR / XFUND / RVL-CDIP），仅用于本地研究评测；"
        "来源、许可与子集清单见 `eval_data/corpus/SOURCES.json`。"
        "类别标注由标题规则生成并人工抽查，非官方标签。"
    )
    lines.append("")
    return lines


def plan_section() -> list[str]:
    data = _load("plan_eval.json")
    if not data:
        return ["## 2. 执行计划编译\n\n未运行。\n"]
    lines = [
        "## 2. 执行计划编译与条件路由",
        "",
        f"- 用例 **{data['total']}**，通过 **{data['passed']}**，通过率 **{_pct(data['pass_rate'])}**",
        "",
        "| 分组 | 通过数 |",
        "| --- | ---: |",
    ]
    for name, count in data["groups"].items():
        lines.append(f"| {name} | {count} |")
    if data["failed"]:
        lines += ["", "失败用例：", ""]
        lines += [f"- `{item['case']}`：{item['error']}" for item in data["failed"]]
    lines.append("")
    return lines


def runtime_section() -> list[str]:
    data = _load("runtime_eval.json")
    if not data:
        return ["## 3. 执行内核与状态机\n\n未运行。\n"]
    lines = [
        "## 3. 执行内核：重试 / 恢复 / 幂等 / 事件",
        "",
        f"- 场景 **{data['scenarios']}**，通过 **{data['passed']}**，通过率 **{_pct(data['pass_rate'])}**",
        f"- 事件序号断档：**{data['event_seq_gaps']}**",
        "",
        "| 场景 | 结果 | 关键观测 |",
        "| --- | --- | --- |",
    ]
    for item in data["results"]:
        key = {k: v for k, v in item.items() if k not in {"scenario", "passed"}}
        lines.append(f"| {item['scenario']} | {'通过' if item['passed'] else '失败'} | `{json.dumps(key, ensure_ascii=False)}` |")
    lines.append("")
    return lines


def agent_section() -> list[str]:
    data = _load("agent_eval.json")
    if not data:
        return ["## 4. 多 Agent 协作\n\n未运行。\n"]
    lines = [
        "## 4. 多 Agent 上下文传递",
        "",
        f"- 用例 **{data['cases']}**，通过 **{data['passed']}**，通过率 **{_pct(data['pass_rate'])}**",
        "",
        "| 用例 | 结果 |",
        "| --- | --- |",
    ]
    for item in data["results"]:
        lines.append(f"| {item['case']} | {'通过' if item['passed'] else '失败'} |")
    lines.append("")
    return lines


def doc_section() -> list[str]:
    data = _load("doc_eval_full.json")
    if not data:
        return ["## 5. 解析 / OCR / 信息抽取\n\n未运行。\n"]
    cfg = data["config"]
    ocr_docs = (data.get("ocr") or {}).get("overall", {}).get("docs", 0)
    table_docs = (data.get("table") or {}).get("overall", {}).get("docs", 0)
    kie_docs = (data.get("kie") or {}).get("docs", 0)
    lines = [
        "## 5. 解析 / OCR / 信息抽取（公开标注语料）",
        "",
        f"- OCR 引擎：`{cfg['provider']}`，抽样分层：OCR 文本 {ocr_docs} 页、表格 {table_docs} 页、"
        f"KIE {kie_docs} 页；图像增强：{'开' if cfg['enhance'] else '关'}",
        "",
        "### 5.1 OCR 文本准确率",
        "",
    ]
    ocr = data.get("ocr")
    if ocr and ocr["overall"].get("docs"):
        o = ocr["overall"]
        lines += [
            f"- 文档级 CER **{_pct(o['cer'])}**（95% CI {_pct(o['cer_ci95'][0])}–{_pct(o['cer_ci95'][1])}），"
            f"字符 F1 **{_pct(o.get('char_f1'))}**，片段召回 **{_pct(o.get('token_recall'))}**",
            f"- 平均置信度 **{_pct(ocr.get('avg_confidence'))}**，低置信页占比 **{_pct(ocr.get('low_conf_rate'))}**，"
            f"单页耗时 **{_num(ocr.get('avg_ms'), 0)} ms**（P95 {_num(ocr.get('p95_ms'), 0)} ms）",
            "",
            "| 语言 | 页数 | CER | 字符 F1 | 片段召回 |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
        for lang, item in ocr.get("by_lang", {}).items():
            lines.append(
                f"| {lang} | {item.get('docs', 0)} | {_pct(item.get('cer'))} | "
                f"{_pct(item.get('char_f1'))} | {_pct(item.get('token_recall'))} |"
            )
        lines += ["", "| 子集 | 页数 | CER | 字符 F1 | 片段召回 |", "| --- | ---: | ---: | ---: | ---: |"]
        for name, item in ocr.get("by_subset", {}).items():
            lines.append(
                f"| {name} | {item.get('docs', 0)} | {_pct(item.get('cer'))} | "
                f"{_pct(item.get('char_f1'))} | {_pct(item.get('token_recall'))} |"
            )
        lines.append("")

    table = data.get("table")
    if table and table["overall"].get("docs"):
        o = table["overall"]
        lines += [
            "### 5.2 表格单元格准确率",
            "",
            f"- 表格页 **{o['docs']}**，单元格 F1 **{_pct(o['cell_f1'])}**（P {_pct(o['cell_precision'])} / R {_pct(o['cell_recall'])}），"
            f"网格完全命中率 **{_pct(o['grid_cell_accuracy'])}**，表格检出率 **{_pct(o['detected_rate'])}**",
            "",
            "| 子集 | 页数 | 单元格 F1 | 网格命中 | 检出率 |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
        for name, item in table.get("by_subset", {}).items():
            lines.append(
                f"| {name} | {item['docs']} | {_pct(item['cell_f1'])} | "
                f"{_pct(item['grid_cell_accuracy'])} | {_pct(item['detected_rate'])} |"
            )
        lines.append("")

    kie = data.get("kie")
    if kie:
        e = kie["entity_micro"]
        lines += [
            "### 5.3 关键信息抽取",
            "",
            f"- 值召回样本中的字段值 **{kie.get('value_total', 0)}** 个（含英文票证）",
            f"- 实体召回 **{_pct(e['recall'])}**（金标 {e['gold']} 条 / 预测 {e['pred']} 条；"
            "金标只覆盖数据集 schema 字段，正文中未标注的同名实体不计入，故精确率不可比，仅看召回）",
            f"- 金标字段值在 OCR 文本中的召回率 **{_pct(kie.get('value_recall'))}**",
        ]
        by_type = kie.get("entity_by_type") or {}
        if by_type:
            lines += ["", "| 实体类型 | 金标 | 预测 | 召回 |", "| --- | ---: | ---: | ---: |"]
            for kind, item in by_type.items():
                lines.append(f"| {kind} | {item['gold']} | {item['pred']} | {_pct(item['recall'])} |")
        fields = kie.get("fields") or {}
        if fields.get("docs"):
            lines += [
                "",
                f"- 模板字段抽取（发票/合同/简历规则）：样本 {fields['docs']} 份，"
                f"P **{_pct(fields['precision'])}** / R **{_pct(fields['recall'])}** / F1 **{_pct(fields['f1'])}**",
            ]
        lines.append("")

    cls = data.get("classify")
    if cls:
        clean = cls["clean"]
        supports = [v["support"] for v in clean["classes"].values() if v["support"]]
        majority = max(supports) / sum(supports) if supports else None
        lines += [
            "### 5.4 文档类型分类",
            "",
            f"- 标注文档 **{sum(supports)}** 份；"
            f"干净文本准确率 **{_pct(clean['accuracy'])}**，宏 F1 **{_pct(clean['macro_f1'])}**"
            f"（参与宏平均：{'、'.join(clean.get('macro_classes', []))}；"
            f"多数类基线准确率 {_pct(majority)}）",
        ]
        if cls.get("end_to_end"):
            e2e = cls["end_to_end"]
            lines.append(f"- 端到端（OCR 文本）准确率 **{_pct(e2e['accuracy'])}**，宏 F1 **{_pct(e2e['macro_f1'])}**")
        lines.append(f"- 英文文档判为“其他”的比例 **{_pct(cls.get('english_other_rate'))}**（{cls.get('english_docs', 0)} 份）")
        lines += ["", "| 类别 | 支持数 | P | R | F1 |", "| --- | ---: | ---: | ---: | ---: |"]
        for label, item in clean["classes"].items():
            if not item["support"]:
                continue
            lines.append(
                f"| {label} | {item['support']} | {_pct(item['precision'])} | {_pct(item['recall'])} | {_pct(item['f1'])} |"
            )
        top_confusions = sorted(clean.get("confusion", {}).items(), key=lambda kv: -kv[1])[:5]
        if top_confusions:
            lines += ["", "主要混淆：" + "；".join(f"`{pair}` {count} 次" for pair, count in top_confusions)]
        lines.append("")

    lines += [
        "### 5.5 图像增强消融（中文扫描/拍照 24 页）",
        "",
    ]
    base = _load("doc_eval_base24.json")
    enh = _load("doc_eval_enh24.json")
    if base and enh:
        b = base["ocr"]["overall"]
        e = enh["ocr"]["overall"]
        lines += [
            f"- 关闭增强：CER **{_pct(b['cer'])}**，字符 F1 **{_pct(b['char_f1'])}**，片段召回 **{_pct(b['token_recall'])}**",
            f"- 开启增强：CER **{_pct(e['cer'])}**，字符 F1 **{_pct(e['char_f1'])}**，片段召回 **{_pct(e['token_recall'])}**",
            "- 结论：现有预处理（灰度/去噪/纠偏/放大）对清晰扫描件反而降低识别率，"
            "应改为按来源或质量自适应开启，而非默认全开。",
            "",
        ]
    else:
        lines += ["未运行消融。", ""]

    lines += [
        "### 5.6 结果解读与局限",
        "",
        "- 文档级 CER 对阅读顺序敏感；表单类 GT 是线性化的字段串，OCR 按检测框顺序输出，"
        "因此同时报告不依赖顺序的字符 F1 与片段召回。",
        "- CORD / SROIE / POIE 为英文票证，DocBrain 的字段模板面向中文发票/合同/简历，"
        "英文样本只参与 OCR 与“字段值召回”，不参与中文模板字段 F1。",
        "- 分类标注来自公开页面标题的规则标注 + 人工抽查，`其他` 类中仍混有少量表格页；"
        "发票/简历两类在公开中文语料中样本不足，未纳入宏平均。",
        "- 表格指标使用“单元格文本多重集”与“网格完全命中”两个口径：前者衡量内容是否正确，"
        "后者要求行列结构完全一致，OCR 聚类重建在复杂报表上通常后者偏低。",
        "",
    ]
    return lines


def main() -> None:
    lines = [
        "# DocBrain 评测报告",
        "",
        "评测对象为简历中描述的四块后端模块：执行计划编译、持久化执行内核、多 Agent 协作、"
        "多格式解析/OCR/信息抽取。数据与脚本均在本仓库 `backend/eval/` 与 `eval_data/`。",
        "",
    ]
    lines += corpus_section()
    lines += plan_section()
    lines += runtime_section()
    lines += agent_section()
    lines += doc_section()
    lines += [
        "## 6. 复现",
        "",
        "```bash",
        "cd backend",
        ".venv/Scripts/python -m eval.corpus_build",
        ".venv/Scripts/python -m eval.label_classes",
        ".venv/Scripts/python -m eval.run_plan_eval",
        ".venv/Scripts/python -m eval.run_runtime_eval",
        ".venv/Scripts/python -m eval.run_agent_eval",
        ".venv/Scripts/python -m eval.run_doc_eval --tasks ocr,table,kie,classify \\",
        "    --per-subset ocr:20,kie:40,table:0 --workers 1 --tag full",
        ".venv/Scripts/python -m eval.run_doc_eval --tasks ocr --subsets doc_scan_chn_75,doc_photo_chn_75 \\",
        "    --limit 24 --tag base24",
        ".venv/Scripts/python -m eval.run_doc_eval --tasks ocr --subsets doc_scan_chn_75,doc_photo_chn_75 \\",
        "    --limit 24 --enhance --tag enh24",
        ".venv/Scripts/python -m eval.report",
        "```",
        "",
    ]
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    out = REPORT_DIR / "REPORT.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"report -> {out}")


if __name__ == "__main__":
    main()