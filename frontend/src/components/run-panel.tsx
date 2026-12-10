"use client";

import { useState } from "react";
import Link from "next/link";
import {
  Ban,
  CheckCircle2,
  Clock,
  Download,
  ExternalLink,
  Loader2,
  MinusCircle,
  Play,
  RotateCcw,
  XCircle,
} from "lucide-react";
import { Badge, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { EmptyState } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import { ApiError, api, downloadFile } from "@/lib/api";
import { isTerminalStep, refreshRun, useRunStream } from "@/lib/run-store";
import type { PipelineStep } from "@/lib/types";
import { STATUS_LABEL, STATUS_TONE, STEP_LABEL, cn, formatDate } from "@/lib/utils";

const EVENT_LABEL: Record<string, string> = {
  "run.started": "开始执行",
  "run.succeeded": "执行完成",
  "run.failed": "执行失败",
  "step.started": "步骤开始",
  "step.succeeded": "步骤完成",
  "step.skipped": "步骤跳过",
  "step.failed": "步骤失败",
};

const CONNECTION_LABEL: Record<string, string> = {
  idle: "未连接",
  connecting: "连接中",
  live: "实时",
  reconnecting: "重连中",
  closed: "已结束",
  error: "连接中断",
};

const CONNECTION_TONE: Record<string, string> = {
  live: "bg-emerald-500",
  connecting: "bg-amber-400",
  reconnecting: "bg-amber-400",
  error: "bg-rose-500",
  closed: "bg-slate-300",
  idle: "bg-slate-300",
};

function StepIcon({ status }: { status: string }) {
  if (status === "success") return <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />;
  if (status === "failed") return <XCircle className="h-4 w-4 shrink-0 text-rose-600" />;
  if (status === "running") return <Loader2 className="h-4 w-4 shrink-0 animate-spin text-blue-600" />;
  if (status === "skipped") return <MinusCircle className="h-4 w-4 shrink-0 text-slate-400" />;
  if (status === "cancelled") return <Ban className="h-4 w-4 shrink-0 text-slate-400" />;
  return <Clock className="h-4 w-4 shrink-0 text-amber-500" />;
}

export function RunPanel({
  runId,
  title = "执行流程",
  className,
  showEvents = false,
  showLink = false,
  onChanged,
}: {
  runId?: string | null;
  title?: string;
  className?: string;
  showEvents?: boolean;
  showLink?: boolean;
  onChanged?: () => void;
}) {
  const toast = useToast();
  const { run, events, connection, error } = useRunStream(runId);
  const [busy, setBusy] = useState("");

  if (!runId) {
    return (
      <Card className={className}>
        <CardHeader>
          <CardTitle>{title}</CardTitle>
        </CardHeader>
        <CardContent>
          <EmptyState title="暂无执行记录" description="提交任务或运行工作流后可在此查看步骤级进度。" />
        </CardContent>
      </Card>
    );
  }

  async function act(kind: "resume" | "cancel" | "retry", stepKey?: string) {
    if (!runId) return;
    if (kind === "cancel" && !window.confirm("确认取消该执行？已完成的步骤会保留，可稍后恢复。")) return;
    const key = `${kind}:${stepKey || ""}`;
    setBusy(key);
    try {
      if (kind === "retry") {
        await api.post(`/runs/${runId}/retry`, { step_key: stepKey });
        toast.push(`已从「${stepKey}」重新排队`, "success");
      } else {
        await api.post(`/runs/${runId}/${kind}`);
        toast.push(kind === "cancel" ? "已取消执行" : "已恢复执行", "success");
      }
      refreshRun(runId);
      onChanged?.();
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "操作失败", "error");
    } finally {
      setBusy("");
    }
  }

  const active = run?.status === "running" || run?.status === "pending";
  const retryable = run?.status === "failed" || run?.status === "cancelled";

  return (
    <Card className={className}>
      <CardHeader className="flex-wrap gap-2">
        <div className="min-w-0">
          <CardTitle className="flex flex-wrap items-center gap-2">
            {title}
            {run ? (
              <span className={cn("rounded-md border px-2 py-0.5 text-xs", STATUS_TONE[run.status] || "")}>
                {STATUS_LABEL[run.status] || run.status}
              </span>
            ) : null}
            <span className="inline-flex items-center gap-1 text-[11px] font-normal text-muted-foreground">
              <span className={cn("h-1.5 w-1.5 rounded-full", CONNECTION_TONE[connection] || "bg-slate-300")} />
              {CONNECTION_LABEL[connection] || connection}
            </span>
          </CardTitle>
          {run ? (
            <p className="mt-1 text-[11px] text-muted-foreground">
              {run.current_step ? `当前：${run.current_step} · ` : ""}
              管线 v{run.pipeline_version} · 创建于 {formatDate(run.created_at)}
            </p>
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {showLink && run ? (
            <Link href={`/runs/${run.id}`}>
              <Button size="sm" variant="ghost">
                <ExternalLink className="h-3.5 w-3.5" /> 详情
              </Button>
            </Link>
          ) : null}
          {run?.result_file_path ? (
            <Button
              size="sm"
              variant="outline"
              onClick={() => void downloadFile(`/runs/${run.id}/result`, run.result_file_path.split("/").pop() || "result")}
            >
              <Download className="h-3.5 w-3.5" /> 生成文件
            </Button>
          ) : null}
          {retryable ? (
            <Button size="sm" variant="outline" loading={busy === "resume:"} onClick={() => void act("resume")}>
              <Play className="h-3.5 w-3.5" /> 恢复执行
            </Button>
          ) : null}
          {active ? (
            <Button size="sm" variant="outline" loading={busy === "cancel:"} onClick={() => void act("cancel")}>
              <Ban className="h-3.5 w-3.5" /> 取消
            </Button>
          ) : null}
        </div>
      </CardHeader>

      <CardContent className="space-y-3">
        {!run ? (
          <p className="text-xs text-muted-foreground">{error || "加载执行记录…"}</p>
        ) : (
          <>
            <Progress
              value={run.progress}
              tone={run.status === "failed" ? "danger" : run.status === "success" ? "success" : "primary"}
              showLabel
            />
            {run.error_message ? (
              <p className="rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
                {run.error_message}
              </p>
            ) : null}

            <div className="space-y-1.5">
              {run.steps.map((step) => (
                <StepRow
                  key={step.id}
                  step={step}
                  canRetry={Boolean(retryable && isTerminalStep(step.status))}
                  busy={busy === `retry:${step.step_key}`}
                  onRetry={() => void act("retry", step.step_key)}
                />
              ))}
            </div>

            {showEvents ? (
              <details className="rounded-lg border bg-secondary/20 px-3 py-2">
                <summary className="cursor-pointer text-xs font-medium text-muted-foreground">
                  事件流（{events.length}）
                </summary>
                <div className="mt-2 max-h-64 space-y-1 overflow-y-auto font-mono text-[11px]">
                  {events.length === 0 ? (
                    <p className="text-muted-foreground">暂无事件</p>
                  ) : (
                    [...events].reverse().map((event) => {
                      const payload = event.payload || {};
                      const detail =
                        (typeof payload.message === "string" && payload.message) ||
                        (typeof payload.error === "string" && payload.error) ||
                        (typeof payload.step === "string" && payload.step) ||
                        "";
                      return (
                        <div key={event.seq} className="flex gap-2">
                          <span className="shrink-0 text-muted-foreground">#{event.seq}</span>
                          <span className="w-20 shrink-0 text-muted-foreground">{formatDate(event.created_at)}</span>
                          <span className="shrink-0">{EVENT_LABEL[event.type] || event.type}</span>
                          <span className="min-w-0 truncate text-muted-foreground">{detail}</span>
                        </div>
                      );
                    })
                  )}
                </div>
              </details>
            ) : null}
          </>
        )}
      </CardContent>
    </Card>
  );
}

function StepRow({
  step,
  canRetry,
  busy,
  onRetry,
}: {
  step: PipelineStep;
  canRetry: boolean;
  busy: boolean;
  onRetry: () => void;
}) {
  const message =
    typeof step.output_data?.message === "string"
      ? step.output_data.message
      : step.status === "skipped"
        ? "条件未满足，已跳过"
        : "";
  return (
    <div className="flex items-start gap-2.5 rounded-lg border px-3 py-2">
      <div className="pt-0.5">
        <StepIcon status={step.status} />
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
          <span className="font-medium">{step.name}</span>
          <Badge tone="muted">{STEP_LABEL[step.step_type] || step.step_type}</Badge>
          {step.attempts > 0 ? (
            <span className="text-muted-foreground">
              第 {step.attempts}/{step.max_attempts} 次
            </span>
          ) : null}
          {step.duration_ms ? <span className="text-muted-foreground">{(step.duration_ms / 1000).toFixed(2)}s</span> : null}
        </div>
        {message ? <p className="mt-0.5 break-all text-[11px] text-muted-foreground">{message}</p> : null}
        {step.error_message ? <p className="mt-0.5 break-all text-[11px] text-rose-600">{step.error_message}</p> : null}
      </div>
      {canRetry ? (
        <Button size="icon" variant="ghost" className="h-7 w-7" title="从该步骤重跑" onClick={onRetry} loading={busy}>
          {busy ? null : <RotateCcw className="h-3.5 w-3.5" />}
        </Button>
      ) : null}
    </div>
  );
}