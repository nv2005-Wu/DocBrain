"""内置 Stage 实现：解析 / OCR / 抽取 / 生成 / 成本核算。

原来 app/agents 下的 4 个「Agent」只是这些步骤的薄壳（`run(ctx) -> ctx`），
没有"下一步做什么"的决策权，因此在这里就地实现，不再单独占一层目录。
真正的 Agent（路由、评审）在 app/agents/。
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.agents.reviewer import review
from app.agents.router import route
from app.core.config import settings
from app.engines.cost import CostOptimizer
from app.engines.generation import RenderError, render
from app.engines.ie import extract_all
from app.engines.ie.layout import get_layout_analyzer
from app.engines.ie.tables import normalize_tables, table_from_ocr_lines
from app.engines.ocr import get_ocr_provider
from app.engines.ocr.base import OCRLine
from app.engines.ocr.enhance import enhance_image
from app.engines.parsers import ParseError, parse_document, render_pages
from app.runtime.agent_policy import AgentOptions, record_decision
from app.runtime.context import PipelineContext
from app.runtime.plan import PlanNode

CN_TZ = ZoneInfo("Asia/Shanghai")


@dataclass
class StageOutcome:
    summary: dict[str, Any] = field(default_factory=dict)
    skipped: bool = False
    message: str = ""
    warnings: list[str] = field(default_factory=list)

    @property
    def output(self) -> dict[str, Any]:
        return {
            "summary": self.summary,
            "skipped": self.skipped,
            "message": self.message,
            "warnings": self.warnings,
        }


def _safe_name(raw: str, ext: str) -> str:
    stem = re.sub(r"[\\/:*?\"<>|\s]+", "_", raw).strip("_") or "docbrain"
    return f"{stem}_{datetime.now(CN_TZ).strftime('%Y%m%d%H%M%S')}.{ext}"


def template_context(ctx: PipelineContext, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    """把抽取结果摊平成模板变量，方便模板里直接 ${购买方}、${summary} 引用。"""
    data: dict[str, Any] = {
        "filename": ctx.filename,
        "date": datetime.now(CN_TZ).strftime("%Y-%m-%d"),
        "datetime": datetime.now(CN_TZ).strftime("%Y-%m-%d %H:%M:%S"),
        "doc_class": ctx.doc_class,
        "summary": ctx.summary,
        "page_count": ctx.page_count,
        "keywords": [k["word"] for k in ctx.keywords],
    }
    data.update(ctx.fields)

    grouped: dict[str, list[str]] = {}
    for entity in ctx.entities:
        grouped.setdefault(entity["type"], [])
        if entity["value"] not in grouped[entity["type"]]:
            grouped[entity["type"]].append(entity["value"])
    for kind, values in grouped.items():
        data[kind] = values[0] if len(values) == 1 else values
        data[f"{kind}_list"] = values
    data["entities"] = ctx.entities
    data["tables"] = [
        {"headers": t["headers"], "rows": t["rows"], "page": t.get("page", 1)} for t in ctx.tables
    ]
    data["table"] = data["tables"][0] if ctx.tables else {"headers": [], "rows": []}

    if extra:
        data.update(extra)
    return data


class StageExecutor:
    def __init__(
        self,
        *,
        template: dict[str, Any] | None = None,
        templates: dict[str, dict[str, Any]] | None = None,
        data: dict[str, Any] | None = None,
        rules: list[dict[str, Any]] | None = None,
        started_monotonic: float | None = None,
    ) -> None:
        self.template = template
        self.templates = templates or {}
        self.data = data or {}
        self.rules = rules or []
        self.started_monotonic = started_monotonic or time.monotonic()
        self.last_message = ""

    def progress(self, percent: int, message: str) -> None:
        self.last_message = message

    def run(self, node: PlanNode, ctx: PipelineContext) -> StageOutcome:
        handler = getattr(self, f"_run_{node.step_type}", None)
        if handler is None:
            raise ValueError(f"未知步骤类型：{node.step_type}")
        self.last_message = ""
        outcome: StageOutcome = handler(ctx, node)
        outcome.message = outcome.message or self.last_message
        return outcome

    # ---------------------------------------------------------------- 能力步骤
    def _run_parse(self, ctx: PipelineContext, node: PlanNode) -> StageOutcome:
        self.progress(5, "解析：识别文档类型")
        try:
            result, kind = parse_document(ctx.file_bytes, ctx.filename)
        except ParseError as exc:
            raise RuntimeError(f"{exc}") from exc

        ctx.parse = result
        ctx.kind = kind
        ctx.text = result.text
        ctx.page_count = max(result.pages, 1)
        ctx.blocks = [b.to_dict() for b in result.blocks]
        ctx.tables = [t.to_dict() for t in result.tables]
        ctx.meta = dict(result.metadata)
        ctx.meta["parser"] = "pymupdf" if kind == "pdf" else kind
        for warning in result.warnings:
            ctx.warn(warning)

        needs_ocr = (
            kind == "image"
            or bool(getattr(result, "needs_ocr", False))
            or bool(ctx.config.get("force_ocr"))
        )
        ctx.meta["ocr_required"] = needs_ocr
        self.progress(
            30,
            f"解析完成：{ctx.page_count} 页 / {result.char_count} 字符 / {len(ctx.tables)} 个表格",
        )
        return StageOutcome(
            summary={
                "kind": ctx.kind,
                "page_count": ctx.page_count,
                "char_count": len(ctx.text or ""),
                "table_count": len(ctx.tables),
                "ocr_required": needs_ocr,
            },
            warnings=list(ctx.warnings),
        )

    def _run_ocr(self, ctx: PipelineContext, node: PlanNode) -> StageOutcome:
        before = len(ctx.warnings)
        if not ctx.meta.get("ocr_required"):
            ctx.meta["ocr_skipped"] = "文本层完整，跳过 OCR（智能路由）"
            self.progress(60, "OCR：文本层完整，跳过")
            return StageOutcome(
                summary=self._ocr_summary(ctx),
                message="文本层完整，跳过 OCR",
                warnings=[],
            )

        provider = get_ocr_provider()
        if provider.name == "mock":
            ctx.warn("当前 OCR 引擎为 mock 占位，未执行真实文字识别")
        else:
            self.progress(35, f"OCR：{provider.name} 初始化")

        images = self._ocr_images(ctx)
        if not images:
            ctx.warn("没有可识别的图像页")
            return StageOutcome(summary=self._ocr_summary(ctx), warnings=list(ctx.warnings)[before:])

        all_lines: list[OCRLine] = []
        confidences: list[float] = []
        layout_regions: list = []
        layout_ms: list[float] = []
        layout = get_layout_analyzer()
        if settings.layout_enabled and not layout.available():
            ctx.warn(f"版面分析模型不可用，表格重建回退纯几何算法：{layout.error}")
        for index, image in enumerate(images, start=1):
            if ctx.config.get("enhance", True):
                image = enhance_image(image)
            layout_started = time.perf_counter()
            page_regions = layout.detect(image, page=index)
            layout_ms.append((time.perf_counter() - layout_started) * 1000)
            layout_regions.extend(page_regions)
            result = provider.recognize(image, page=index, lang=ctx.config.get("lang"))
            for line in result.lines:
                line.page = index
                all_lines.append(line)
            if result.lines:
                confidences.append(result.avg_confidence)
            for warning in result.warnings:
                ctx.warn(warning)
            percent = 35 + int(30 * index / max(len(images), 1))
            self.progress(percent, f"OCR 识别中：第 {index}/{len(images)} 页")

        ocr_text = "\n".join(line.text for line in all_lines if line.text.strip())
        ctx.ocr = {"engine": provider.name, "lines": [ln.to_dict() for ln in all_lines]}
        ctx.meta["ocr_engine"] = provider.name
        ctx.meta["ocr_pages"] = len(images)
        ctx.meta["layout_regions"] = len(layout_regions)
        ctx.meta["layout_table_regions"] = sum(1 for r in layout_regions if r.is_table)
        ctx.meta["layout_avg_ms"] = round(sum(layout_ms) / max(len(layout_ms), 1), 1)
        if confidences:
            avg = sum(confidences) / len(confidences)
            ctx.meta["ocr_confidence"] = round(avg, 4)
            if avg < 0.85:
                ctx.warn(f"OCR 平均置信度偏低（{avg:.2%}），建议人工校对（OC-06）")

        if ocr_text and len(ocr_text) > len(ctx.text):
            ctx.text = ocr_text
        elif ocr_text and ctx.text:
            ctx.text = f"{ctx.text}\n\n【OCR 补充文本】\n{ocr_text}"

        # OCR 表格重建（按 bbox 聚类），与原生表格去重合并
        ocr_tables = table_from_ocr_lines(all_lines, regions=layout_regions or None)
        for table in ocr_tables:
            table["index"] = len(ctx.tables) + 1
            ctx.tables.append(table)

        self.progress(68, f"OCR 完成：{len(all_lines)} 行文本 / {len(ocr_tables)} 个重建表格")
        return StageOutcome(summary=self._ocr_summary(ctx), warnings=list(ctx.warnings)[before:])

    def _ocr_summary(self, ctx: PipelineContext) -> dict[str, Any]:
        return {
            "engine": ctx.meta.get("ocr_engine", ""),
            "ocr_pages": int(ctx.meta.get("ocr_pages", 0) or 0),
            "confidence": ctx.meta.get("ocr_confidence"),
            "line_count": len((ctx.ocr or {}).get("lines", [])),
            "table_count": len(ctx.tables),
        }

    def _ocr_images(self, ctx: PipelineContext) -> list[bytes]:
        max_pages = int(ctx.config.get("max_pages", settings.ocr_max_pages))
        if ctx.kind == "pdf":
            return render_pages(ctx.file_bytes, dpi=settings.ocr_image_dpi, max_pages=max_pages)
        if ctx.kind == "image":
            return [ctx.file_bytes]
        return []

    def _run_extract(self, ctx: PipelineContext, node: PlanNode) -> StageOutcome:
        config = dict(ctx.config or {})
        if self.rules:
            config["rules"] = self.rules
            ctx.config = config
        before = len(ctx.warnings)

        self.progress(70, "抽取：结构化信息抽取")
        ctx.tables = normalize_tables(ctx.tables)[: int(ctx.config.get("max_tables", 50))]
        if not ctx.text.strip() and not ctx.tables:
            ctx.warn("无可抽取内容：文档既无文本也无表格")
            self.progress(88, "抽取：无内容可抽取")
            return StageOutcome(
                summary={"doc_class": ctx.doc_class, "field_count": 0, "entity_count": 0},
                warnings=list(ctx.warnings)[before:],
            )

        use_llm = bool(ctx.config.get("use_llm")) and ctx.doc_class == "合同"
        result = extract_all(
            ctx.text,
            ctx.tables,
            ctx.config,
            use_llm=use_llm,
            doc_class=ctx.doc_class or None,
            class_confidence=ctx.meta.get("route_confidence"),
        )

        ctx.entities = result["entities"]
        ctx.fields = result["fields"]
        ctx.doc_class = result["doc_class"]
        ctx.keywords = result["keywords"]
        ctx.summary = result["summary"]
        ctx.meta["class_confidence"] = result["class_confidence"]
        ctx.meta["ie_stats"] = result["stats"]
        if result.get("custom_rules"):
            ctx.meta["custom_rules"] = result["custom_rules"]
        if result.get("risk_analysis"):
            ctx.meta["risk_analysis"] = result["risk_analysis"]
        if use_llm and "risk_analysis" not in ctx.meta:
            ctx.warn("LLM 合同风险分析未返回结果，已跳过（不影响核心流水线）")

        self.progress(
            88,
            f"抽取完成：{ctx.doc_class}（置信度 {result['class_confidence']:.0%}）"
            f"，{len(ctx.entities)} 个实体，{len(ctx.tables)} 个表格",
        )
        return StageOutcome(
            summary={
                "doc_class": ctx.doc_class,
                "class_confidence": ctx.meta.get("class_confidence"),
                "entity_count": len(ctx.entities),
                "field_count": len(ctx.fields),
                "fields": sorted(ctx.fields),
                "table_count": len(ctx.tables),
                "keyword_count": len(ctx.keywords),
            },
            warnings=list(ctx.warnings)[before:],
        )

    def _run_generate(self, ctx: PipelineContext, node: PlanNode) -> StageOutcome:
        template = self.templates.get(node.key) or self.template
        if not template:
            raise ValueError("生成步骤缺少模板")
        data = {**self.data, **(node.config.get("data") or {})}

        self.progress(90, f"生成：渲染 {template.get('type')} 模板")
        context = template_context(ctx, data)
        try:
            payload, ext, mime = render(
                template.get("type", "word"),
                template.get("content") or b"",
                template.get("structure") or {},
                context,
                title=template.get("name", "DocBrain 文档"),
            )
        except RenderError as exc:
            raise RuntimeError(str(exc)) from exc

        ctx.generated = {
            "bytes": payload,
            "ext": ext,
            "content_type": mime,
            "filename": _safe_name(template.get("name", "文档"), ext),
            "template_id": str(template.get("id", "")),
        }
        self.progress(96, f"生成完成：{ctx.generated['filename']}（{len(payload) / 1024:.1f} KB）")
        generated = ctx.generated
        return StageOutcome(
            summary={
                "filename": generated.get("filename", ""),
                "ext": generated.get("ext", ""),
                "content_type": generated.get("content_type", ""),
                "size": len(generated.get("bytes") or b""),
                "template_id": generated.get("template_id", ""),
            }
        )

    def _run_cost(self, ctx: PipelineContext, node: PlanNode) -> StageOutcome:
        elapsed_ms = int((time.monotonic() - self.started_monotonic) * 1000)
        ctx.meta["duration_ms"] = elapsed_ms
        ctx.cost = CostOptimizer().compute(
            pages=ctx.page_count,
            ocr_pages=int(ctx.meta.get("ocr_pages", 0) or 0),
            duration_ms=elapsed_ms,
            cached=bool(ctx.config.get("cache_hit")),
            engine=str(ctx.meta.get("ocr_engine", "")),
        )
        return StageOutcome(
            summary={
                "pages": ctx.cost.get("pages", 0),
                "ocr_pages": ctx.cost.get("ocr_pages", 0),
                "total_cost": ctx.cost.get("total_cost", 0),
                "unit_price": ctx.cost.get("unit_price", 0),
            }
        )

    # ---------------------------------------------------------------- Agent 决策步骤
    def _run_route(self, ctx: PipelineContext, node: PlanNode) -> StageOutcome:
        """LLM 判定文档类型（不可用时回退关键词分类），决定抽取用哪套 schema。"""
        before = len(ctx.warnings)
        decision = route(ctx)
        ctx.doc_class = decision["doc_class"]
        ctx.meta["route_confidence"] = decision["confidence"]
        ctx.meta["schema"] = decision["schema"]
        ctx.meta["router"] = decision
        record_decision(ctx, "route", decision)
        return StageOutcome(
            summary={
                "doc_class": decision["doc_class"],
                "schema": decision["schema"],
                "confidence": decision["confidence"],
                "source": decision["source"],
                "alternatives": decision["alternatives"],
            },
            message=(
                f"路由：{decision['doc_class']}（{decision['schema']}，"
                f"来源 {decision['source']}，置信度 {decision['confidence']:.2f}）"
            ),
            warnings=list(ctx.warnings)[before:],
        )

    def _run_review(self, ctx: PipelineContext, node: PlanNode) -> StageOutcome:
        """评审抽取结果；判定结果交给执行内核决定是否回退。"""
        before = len(ctx.warnings)
        options = AgentOptions.from_config(ctx.config)
        outcome = review(ctx, min_field_coverage=options.min_field_coverage)
        ctx.meta["review"] = outcome
        record_decision(
            ctx,
            "review",
            {
                "passed": outcome["passed"],
                "coverage": outcome["coverage"],
                "rollback_to": outcome["rollback_to"],
                "source": outcome["source"],
                "reason": outcome["reason"],
            },
        )
        return StageOutcome(
            summary=outcome,
            message=(
                f"评审：{'通过' if outcome['passed'] else '未通过'}，字段覆盖率 "
                f"{outcome['coverage']:.2f}，{outcome['reason']}"
            ),
            warnings=list(ctx.warnings)[before:],
        )
