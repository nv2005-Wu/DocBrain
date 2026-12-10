"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { GitBranch, Play, Plus, Settings2 } from "lucide-react";
import { PageHeader } from "@/components/app-shell";
import { Badge, Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import { CreateWorkflowDialog, RunWorkflowDialog } from "@/components/workflow-dialogs";
import { ApiError, api } from "@/lib/api";
import type { Page, WorkflowItem } from "@/lib/types";
import { STEP_LABEL, formatDate } from "@/lib/utils";

export default function WorkflowsPage() {
  const toast = useToast();
  const [items, setItems] = useState<WorkflowItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [createOpen, setCreateOpen] = useState(false);
  const [runFor, setRunFor] = useState<WorkflowItem | null>(null);

  async function load() {
    setLoading(true);
    try {
      const data = await api.get<Page<WorkflowItem>>("/workflows?size=100");
      setItems(data.items);
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "加载失败", "error");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function toggle(workflow: WorkflowItem) {
    try {
      await api.patch(`/workflows/${workflow.id}`, { is_active: !workflow.is_active });
      toast.push(workflow.is_active ? "已停用" : "已启用", "success");
      await load();
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "操作失败", "error");
    }
  }

  return (
    <div>
      <PageHeader
        title="工作流"
        description="步骤化编排解析 / OCR / 抽取 / 生成，支持定时目录监听"
        actions={
          <Button size="sm" onClick={() => setCreateOpen(true)}>
            <Plus className="h-3.5 w-3.5" /> 新建工作流
          </Button>
        }
      />

      <div className="space-y-4 p-7">
        {loading ? (
          <div className="grid gap-4 lg:grid-cols-2">
            {[0, 1].map((i) => (
              <Card key={i} className="h-40 animate-pulse" />
            ))}
          </div>
        ) : items.length === 0 ? (
          <Card>
            <EmptyState
              title="还没有工作流"
              description="编排一条「解析 → OCR → 抽取 → 生成」流水线，可手动运行或绑定定时任务。"
              action={
                <Button size="sm" className="mt-2" onClick={() => setCreateOpen(true)}>
                  新建工作流
                </Button>
              }
            />
          </Card>
        ) : (
          <div className="grid gap-4 lg:grid-cols-2">
            {items.map((workflow) => (
              <Card key={workflow.id} className={workflow.is_active ? "" : "opacity-70"}>
                <CardContent className="space-y-4 p-5">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <Link href={`/workflows/${workflow.id}`} className="flex items-center gap-1.5 font-semibold hover:underline">
                        <GitBranch className="h-4 w-4 text-primary" />
                        <span className="truncate">{workflow.name}</span>
                      </Link>
                      <p className="mt-0.5 truncate text-xs text-muted-foreground">
                        {workflow.description || "暂无说明"}
                      </p>
                    </div>
                    <Badge tone={workflow.is_active ? "success" : "muted"}>
                      {workflow.is_active ? "启用" : "停用"}
                    </Badge>
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5">
                    {workflow.steps.map((step, index) => (
                      <span key={step.id} className="flex items-center gap-1.5">
                        <span className="rounded-md border bg-secondary/50 px-2 py-0.5 text-[11px]">
                          {STEP_LABEL[step.type] || step.name}
                        </span>
                        {index < workflow.steps.length - 1 ? <span className="text-xs text-muted-foreground">→</span> : null}
                      </span>
                    ))}
                  </div>

                  <div className="flex items-center justify-between text-[11px] text-muted-foreground">
                    <span>
                      {workflow.steps.length} 个步骤 · 运行 {workflow.run_count} 次
                    </span>
                    <span>{formatDate(workflow.created_at)}</span>
                  </div>

                  <div className="flex items-center gap-2 border-t pt-3">
                    <Button size="sm" onClick={() => setRunFor(workflow)} disabled={!workflow.is_active}>
                      <Play className="h-3.5 w-3.5" /> 运行
                    </Button>
                    <Link href={`/workflows/${workflow.id}`}>
                      <Button size="sm" variant="outline">
                        <Settings2 className="h-3.5 w-3.5" /> 编排
                      </Button>
                    </Link>
                    <Button size="sm" variant="ghost" className="ml-auto" onClick={() => void toggle(workflow)}>
                      {workflow.is_active ? "停用" : "启用"}
                    </Button>
                  </div>
                </CardContent>
              </Card>
            ))}
          </div>
        )}
      </div>

      <CreateWorkflowDialog open={createOpen} onClose={() => setCreateOpen(false)} onCreated={() => void load()} />
      <RunWorkflowDialog workflow={runFor} open={Boolean(runFor)} onClose={() => setRunFor(null)} />
    </div>
  );
}
