"use client";

import { useState } from "react";
import { ChevronDown, ChevronUp, GripVertical, Plus, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input, Select, Textarea } from "@/components/ui/field";
import type { TemplateItem, WorkflowStep } from "@/lib/types";

const STEP_TYPES: Array<{ value: WorkflowStep["type"]; label: string }> = [
  { value: "parse", label: "解析文档" },
  { value: "ocr", label: "OCR 识别" },
  { value: "extract", label: "信息提取" },
  { value: "generate", label: "文档生成" },
];

export function StepEditor({
  steps,
  templates,
  onChange,
}: {
  steps: WorkflowStep[];
  templates: TemplateItem[];
  onChange: (steps: WorkflowStep[]) => void;
}) {
  const [expanded, setExpanded] = useState<string | null>(null);
  const [dragIndex, setDragIndex] = useState<number | null>(null);

  function patch(index: number, partial: Partial<WorkflowStep>) {
    onChange(steps.map((step, i) => (i === index ? { ...step, ...partial } : step)));
  }

  function reorder(from: number, to: number) {
    if (from === to) return;
    const list = [...steps];
    const [moved] = list.splice(from, 1);
    list.splice(to, 0, moved);
    onChange(list.map((step, i) => ({ ...step, id: `s${i + 1}` })));
  }

  function addStep() {
    const next = steps.length + 1;
    onChange([
      ...steps,
      {
        id: `s${next}`,
        type: "extract",
        name: "信息提取",
        config: {},
      },
    ]);
  }

  return (
    <div className="space-y-2">
      {steps.map((step, index) => (
        <div
          key={step.id}
          draggable
          onDragStart={() => setDragIndex(index)}
          onDragOver={(event) => event.preventDefault()}
          onDrop={() => {
            if (dragIndex !== null) reorder(dragIndex, index);
            setDragIndex(null);
          }}
          className="rounded-lg border bg-card"
        >
          <div className="flex items-center gap-2 px-2.5 py-2">
            <span className="cursor-grab text-muted-foreground" title="拖拽调整顺序">
              <GripVertical className="h-4 w-4" />
            </span>
            <span className="w-6 shrink-0 text-xs tabular-nums text-muted-foreground">{index + 1}</span>
            <Select
              className="h-8 w-32 shrink-0 text-xs"
              value={step.type}
              onChange={(event) => {
                const type = event.target.value as WorkflowStep["type"];
                patch(index, {
                  type,
                  name: STEP_TYPES.find((item) => item.value === type)?.label || step.name,
                  config: type === "generate" ? {} : step.config,
                });
              }}
            >
              {STEP_TYPES.map((item) => (
                <option key={item.value} value={item.value}>
                  {item.label}
                </option>
              ))}
            </Select>
            <Input
              className="h-8 flex-1 text-xs"
              value={step.name}
              onChange={(event) => patch(index, { name: event.target.value })}
            />
            {step.type === "generate" ? (
              <Select
                className="h-8 w-44 shrink-0 text-xs"
                value={String(step.config.template_id || "")}
                onChange={(event) =>
                  patch(index, { config: { ...step.config, template_id: event.target.value || undefined } })
                }
              >
                <option value="">选择模板…</option>
                {templates.map((template) => (
                  <option key={template.id} value={template.id}>
                    {template.name}
                  </option>
                ))}
              </Select>
            ) : null}
            <Button
              size="icon"
              variant="ghost"
              className="h-7 w-7"
              onClick={() => setExpanded(expanded === step.id ? null : step.id)}
              title="高级配置"
            >
              {expanded === step.id ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
            </Button>
            <Button
              size="icon"
              variant="ghost"
              className="h-7 w-7"
              onClick={() => onChange(steps.filter((_, i) => i !== index))}
              title="删除步骤"
            >
              <Trash2 className="h-4 w-4 text-rose-500" />
            </Button>
          </div>

          {expanded === step.id ? (
            <div className="border-t px-3 py-2">
              <p className="mb-1 text-[11px] text-muted-foreground">
                {step.type === "generate"
                  ? "config.data：生成变量（JSON），run 时可被运行参数覆盖"
                  : step.type === "ocr"
                    ? "config.lang：识别语种，默认 ch；config.force：强制 OCR"
                    : "config：传给该步骤的扩展参数（JSON）"}
              </p>
              <Textarea
                className="min-h-[90px] font-mono text-xs"
                value={JSON.stringify(step.config, null, 2)}
                onChange={(event) => {
                  try {
                    patch(index, { config: JSON.parse(event.target.value || "{}") });
                  } catch {
                    // 保留用户输入，不覆盖非法 JSON
                  }
                }}
              />
            </div>
          ) : null}
        </div>
      ))}
      <div className="flex items-center gap-2">
        <Button size="sm" variant="outline" onClick={addStep}>
          <Plus className="h-3.5 w-3.5" /> 添加步骤
        </Button>
        <span className="text-[11px] text-muted-foreground">拖拽左侧手柄可调整执行顺序</span>
      </div>
    </div>
  );
}
