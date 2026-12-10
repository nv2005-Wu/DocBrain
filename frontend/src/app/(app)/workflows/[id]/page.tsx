"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowLeft, ChevronDown, Play, Save } from "lucide-react";
import { PageHeader } from "@/components/app-shell";
import { Badge, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/field";
import { StepEditor } from "@/components/step-editor";
import { RunWorkflowDialog } from "@/components/workflow-dialogs";
import { SchedulePanel } from "@/components/schedule-panel";
import { RunPanel } from "@/components/run-panel";
import { useToast } from "@/components/ui/toast";
import { ApiError, api } from "@/lib/api";
import type { Page, PipelineRun, RunItem, TemplateItem, WorkflowItem, WorkflowStep } from "@/lib/types";
import { STATUS_LABEL, STATUS_TONE, formatDate } from "@/lib/utils";

function WorkflowRunDetails({
  workflowRunId,
  onChanged,
}: {
  workflowRunId: string;
  onChanged: () => void;
}) {
  const [pipelineRunId, setPipelineRunId] = useState<string | null | undefined>(undefined);

  useEffect(() => {
    api
      .get<Page<PipelineRun>>(`/runs?workflow_run_id=${workflowRunId}&size=1`)
      .then((page) => setPipelineRunId(page.items[0]?.id || null))
      .catch(() => setPipelineRunId(null));
  }, [workflowRunId]);

  if (pipelineRunId === undefined) {
    return <p className="mt-2 text-[11px] text-muted-foreground">加载步骤执行详情…</p>;
  }
  if (!pipelineRunId) {
    return <p className="mt-2 text-[11px] text-muted-foreground">该运行没有步骤级执行记录（历史数据）。</p>;
  }
  return (
    <div className="mt-2.5">
      <RunPanel runId={pipelineRunId} title="步骤执行" showLink showEvents onChanged={onChanged} />
    </div>
  );
}

export default function WorkflowDetailPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const toast = useToast();
  const [workflow, setWorkflow] = useState<WorkflowItem | null>(null);
  const [templates, setTemplates] = useState<TemplateItem[]>([]);
  const [steps, setSteps] = useState<WorkflowStep[]>([]);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [runs, setRuns] = useState<RunItem[]>([]);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [runOpen, setRunOpen] = useState(false);
  const poller = useRef<number | null>(null);

  async function loadRuns() {
    try {
      const data = await api.get<Page<RunItem>>(`/workflows/runs?workflow_id=${id}&size=20`);
      setRuns(data.items);
    } catch {
      /* 忽略刷新失败 */
    }
  }

  useEffect(() => {
    Promise.all([
      api.get<WorkflowItem>(`/workflows/${id}`),
      api.get<Page<TemplateItem>>("/templates?size=100").then((page) => page.items),
    ])
      .then(([detail, templateList]) => {
        setWorkflow(detail);
        setSteps(detail.steps);
        setName(detail.name);
        setDescription(detail.description);
        setTemplates(templateList.filter((template) => template.is_active));
      })
      .catch((err) => toast.push(err instanceof ApiError ? err.message : "加载失败", "error"));
    void loadRuns();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  useEffect(() => {
    if (poller.current) {
      window.clearInterval(poller.current);
      poller.current = null;
    }
    if (runs.some((run) => run.status === "running" || run.status === "pending")) {
      poller.current = window.setInterval(() => void loadRuns(), 2000);
    }
    return () => {
      if (poller.current) window.clearInterval(poller.current);
    };
  }, [runs]);

  if (!workflow) {
    return (
      <div>
        <PageHeader title="工作流编排" />
        <div className="p-7 text-sm text-muted-foreground">加载中…</div>
      </div>
    );
  }

  async function save() {
    if (steps.length === 0) {
      toast.push("至少保留一个步骤", "error");
      return;
    }
    const missingTemplate = steps.some((step) => step.type === "generate" && !step.config.template_id);
    if (missingTemplate) {
      toast.push("生成步骤需要选择模板", "error");
      return;
    }
    setSaving(true);
    try {
      const updated = await api.patch<WorkflowItem>(`/workflows/${id}`, { name, description, steps });
      setWorkflow(updated);
      setSteps(updated.steps);
      toast.push("编排已保存", "success");
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "保存失败", "error");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div>
      <PageHeader
        title={workflow.name}
        description={`${steps.length} 个步骤 · 累计运行 ${workflow.run_count} 次 · 创建于 ${formatDate(workflow.created_at)}`}
        actions={
          <>
            <Link href="/workflows">
              <Button size="sm" variant="ghost">
                <ArrowLeft className="h-3.5 w-3.5" /> 返回
              </Button>
            </Link>
            <Button size="sm" variant="outline" onClick={() => setRunOpen(true)}>
              <Play className="h-3.5 w-3.5" /> 运行
            </Button>
            <Button size="sm" onClick={() => void save()} loading={saving}>
              <Save className="h-3.5 w-3.5" /> 保存编排
            </Button>
          </>
        }
      />

      <div className="grid gap-5 p-7 xl:grid-cols-[1.1fr_1fr]">
        <div className="space-y-5">
          <Card>
            <CardHeader>
              <CardTitle>基本信息</CardTitle>
              <Badge tone={workflow.is_active ? "success" : "muted"}>{workflow.is_active ? "启用" : "停用"}</Badge>
            </CardHeader>
            <CardContent className="grid gap-3 sm:grid-cols-2">
              <Field label="名称">
                <Input value={name} onChange={(event) => setName(event.target.value)} />
              </Field>
              <Field label="说明">
                <Input value={description} onChange={(event) => setDescription(event.target.value)} />
              </Field>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>步骤编排（DW-01）</CardTitle>
              <span className="text-[11px] text-muted-foreground">执行顺序从上到下</span>
            </CardHeader>
            <CardContent>
              <StepEditor steps={steps} templates={templates} onChange={setSteps} />
            </CardContent>
          </Card>

          <SchedulePanel workflowId={id} />
        </div>

        <Card className="h-fit">
          <CardHeader>
            <CardTitle>运行监控（DW-04）</CardTitle>
            <Button size="sm" variant="ghost" onClick={() => void loadRuns()}>
              刷新
            </Button>
          </CardHeader>
          <CardContent className="space-y-2">
            {runs.length === 0 ? (
              <p className="text-xs text-muted-foreground">暂无运行记录，点击右上角「运行」选择文档开始。</p>
            ) : (
              runs.map((run) => (
                <div key={run.id} className="rounded-lg border">
                  <button
                    className="flex w-full items-center gap-2 px-3 py-2 text-left text-xs"
                    onClick={() => setExpanded(expanded === run.id ? null : run.id)}
                  >
                    <span className={`rounded-md border px-2 py-0.5 ${STATUS_TONE[run.status] || ""}`}>
                      {STATUS_LABEL[run.status] || run.status}
                    </span>
                    <span className="text-muted-foreground">{run.current_step || "—"}</span>
                    <span className="ml-auto text-muted-foreground">{formatDate(run.created_at)}</span>
                    <ChevronDown className="h-3.5 w-3.5 text-muted-foreground" />
                  </button>
                  {expanded === run.id ? (
                    <div className="space-y-1.5 border-t px-3 py-2">
                      {run.steps_state.map((step) => (
                        <div key={step.id} className="flex items-center gap-2 text-[11px]">
                          <span className={`h-1.5 w-1.5 rounded-full ${
                            step.status === "success"
                              ? "bg-emerald-500"
                              : step.status === "failed"
                                ? "bg-rose-500"
                                : step.status === "running"
                                  ? "bg-blue-500"
                                  : "bg-slate-300"
                          }`} />
                          <span className="w-16 shrink-0 font-medium">{step.name}</span>
                          <span className="text-muted-foreground">{step.message || step.status}</span>
                        </div>
                      ))}
                      {run.error_message ? <p className="text-[11px] text-rose-600">{run.error_message}</p> : null}
                      <p className="text-[11px] text-muted-foreground">
                        开始 {formatDate(run.started_at)} · 结束 {formatDate(run.finished_at)}
                      </p>
                      <WorkflowRunDetails workflowRunId={run.id} onChanged={() => void loadRuns()} />
                    </div>
                  ) : null}
                </div>
              ))
            )}
          </CardContent>
        </Card>
      </div>

      <RunWorkflowDialog workflow={workflow} open={runOpen} onClose={() => setRunOpen(false)} />
    </div>
  );
}
