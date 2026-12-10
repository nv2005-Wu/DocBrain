"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowLeft, FileText, GitBranch, ListChecks, Workflow } from "lucide-react";
import { PageHeader } from "@/components/app-shell";
import { Badge, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { RunPanel } from "@/components/run-panel";
import { useRunStream } from "@/lib/run-store";
import { STEP_LABEL, formatDate } from "@/lib/utils";

interface PlanNode {
  key?: string;
  step_type?: string;
  name?: string;
  depends_on?: string[];
  condition?: { kind?: string };
  timeout_seconds?: number;
  max_attempts?: number;
}

const CONDITION_LABEL: Record<string, string> = {
  ocr_required: "按需 OCR",
  template_available: "有模板时生成",
};

export default function RunDetailPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const { run } = useRunStream(id);
  const plan = (run?.plan || {}) as { version?: string; nodes?: PlanNode[] };
  const nodes = plan.nodes || [];

  return (
    <div>
      <PageHeader
        title="执行记录详情"
        description={
          run
            ? `${run.task_type} · ${run.steps.length} 个步骤 · 管线 v${run.pipeline_version} · ${formatDate(run.created_at)}`
            : id
        }
        actions={
          <Link href="/runs">
            <Button size="sm" variant="ghost">
              <ArrowLeft className="h-3.5 w-3.5" /> 返回
            </Button>
          </Link>
        }
      />

      <div className="grid gap-5 p-7 xl:grid-cols-[1.15fr_1fr]">
        <RunPanel runId={id} showEvents className="h-fit" />

        <div className="space-y-5">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-1.5">
                <ListChecks className="h-4 w-4 text-primary" /> 执行计划
              </CardTitle>
              <Badge tone="muted">v{plan.version || "—"}</Badge>
            </CardHeader>
            <CardContent className="space-y-2">
              {nodes.length === 0 ? (
                <p className="text-xs text-muted-foreground">暂无计划数据</p>
              ) : (
                nodes.map((node, index) => (
                  <div key={node.key || index} className="rounded-lg border px-3 py-2">
                    <div className="flex flex-wrap items-center gap-2 text-xs">
                      <span className="w-5 text-muted-foreground">{index + 1}</span>
                      <span className="font-medium">{node.name || node.key}</span>
                      <Badge tone="muted">{STEP_LABEL[node.step_type || ""] || node.step_type || "—"}</Badge>
                      {node.condition?.kind ? (
                        <Badge tone="warning">{CONDITION_LABEL[node.condition.kind] || node.condition.kind}</Badge>
                      ) : null}
                    </div>
                    <p className="mt-0.5 pl-7 text-[11px] text-muted-foreground">
                      依赖 {node.depends_on?.length ? node.depends_on.join(" / ") : "无"} · 超时{" "}
                      {node.timeout_seconds ?? "—"}s · 最多 {node.max_attempts ?? "—"} 次
                    </p>
                  </div>
                ))
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-1.5">
                <GitBranch className="h-4 w-4 text-primary" /> 关联对象
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-xs">
              {run?.document_id ? (
                <div className="flex items-center justify-between gap-2">
                  <span className="flex items-center gap-1.5 text-muted-foreground">
                    <FileText className="h-3.5 w-3.5" /> 文档
                  </span>
                  <Link href={`/documents/${run.document_id}`} className="truncate font-mono hover:underline">
                    {run.document_id}
                  </Link>
                </div>
              ) : null}
              {run?.task_id ? (
                <div className="flex items-center justify-between gap-2">
                  <span className="flex items-center gap-1.5 text-muted-foreground">
                    <Workflow className="h-3.5 w-3.5" /> 处理任务
                  </span>
                  <span className="truncate font-mono">{run.task_id}</span>
                </div>
              ) : null}
              {run?.workflow_run_id ? (
                <div className="flex items-center justify-between gap-2">
                  <span className="flex items-center gap-1.5 text-muted-foreground">
                    <Workflow className="h-3.5 w-3.5" /> 工作流运行
                  </span>
                  <span className="truncate font-mono">{run.workflow_run_id}</span>
                </div>
              ) : null}
              {!run?.document_id && !run?.task_id && !run?.workflow_run_id ? (
                <p className="text-muted-foreground">无关联对象</p>
              ) : null}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>追踪信息</CardTitle>
            </CardHeader>
            <CardContent className="space-y-1.5 text-xs text-muted-foreground">
              <p className="flex justify-between gap-3">
                <span>配置哈希</span>
                <span className="truncate font-mono">{run?.config_hash ? `${run.config_hash.slice(0, 16)}…` : "—"}</span>
              </p>
              <p className="flex justify-between gap-3">
                <span>开始时间</span>
                <span>{formatDate(run?.started_at)}</span>
              </p>
              <p className="flex justify-between gap-3">
                <span>结束时间</span>
                <span>{formatDate(run?.finished_at)}</span>
              </p>
              <p className="flex justify-between gap-3">
                <span>生成文件</span>
                <span className="truncate font-mono">{run?.result_file_path || "—"}</span>
              </p>
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}