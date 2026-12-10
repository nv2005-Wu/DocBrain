"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { Ban, Download, ExternalLink, Play, RefreshCw } from "lucide-react";
import { PageHeader } from "@/components/app-shell";
import { Badge, Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { Select } from "@/components/ui/field";
import { EmptyState, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import { ApiError, api, downloadFile } from "@/lib/api";
import type { Page, PipelineRun } from "@/lib/types";
import { STATUS_LABEL, STATUS_TONE, formatDate } from "@/lib/utils";

const TASK_LABEL: Record<string, string> = {
  parse: "解析",
  ocr: "OCR",
  extract: "信息抽取",
  generate: "文档生成",
  full: "全流程",
  workflow: "工作流",
};

export default function RunsPage() {
  const toast = useToast();
  const [items, setItems] = useState<PipelineRun[]>([]);
  const [total, setTotal] = useState(0);
  const [status, setStatus] = useState("");
  const [loading, setLoading] = useState(true);
  const timer = useRef<number | null>(null);
  const busy = useRef("");

  async function load(silent = false) {
    if (!silent) setLoading(true);
    try {
      const params = new URLSearchParams({ size: "50" });
      if (status) params.set("status", status);
      const data = await api.get<Page<PipelineRun>>(`/runs?${params.toString()}`);
      setItems(data.items);
      setTotal(data.total);
    } catch (err) {
      if (!silent) toast.push(err instanceof ApiError ? err.message : "加载失败", "error");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [status]);

  useEffect(() => {
    if (timer.current) window.clearInterval(timer.current);
    const active = items.some((run) => run.status === "running" || run.status === "pending");
    if (active) timer.current = window.setInterval(() => void load(true), 4000);
    return () => {
      if (timer.current) window.clearInterval(timer.current);
    };
  }, [items]);

  async function act(run: PipelineRun, kind: "resume" | "cancel") {
    if (kind === "cancel" && !window.confirm("确认取消该执行？")) return;
    busy.current = `${kind}:${run.id}`;
    try {
      await api.post(`/runs/${run.id}/${kind}`);
      toast.push(kind === "cancel" ? "已取消" : "已恢复执行", "success");
      await load(true);
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "操作失败", "error");
    } finally {
      busy.current = "";
    }
  }

  return (
    <div>
      <PageHeader
        title="执行记录"
        description="按步骤持久化的执行状态，支持断点恢复、单步重跑与实时事件"
        actions={
          <Button size="sm" variant="outline" onClick={() => void load()}>
            <RefreshCw className="h-3.5 w-3.5" /> 刷新
          </Button>
        }
      />

      <div className="space-y-4 p-7">
        <div className="flex flex-col gap-2 sm:flex-row">
          <Select className="sm:w-40" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">全部状态</option>
            <option value="pending">排队中</option>
            <option value="running">执行中</option>
            <option value="success">成功</option>
            <option value="failed">失败</option>
            <option value="cancelled">已取消</option>
          </Select>
          <span className="self-center text-xs text-muted-foreground">共 {total} 条执行记录</span>
        </div>

        <Card className="overflow-hidden">
          {loading ? (
            <div className="p-6 text-xs text-muted-foreground">加载中…</div>
          ) : items.length === 0 ? (
            <EmptyState title="暂无执行记录" description="上传文档、提交任务或运行工作流后会生成执行计划。" />
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="w-28">类型</TableHead>
                  <TableHead className="w-24">状态</TableHead>
                  <TableHead className="w-44">进度</TableHead>
                  <TableHead>当前步骤</TableHead>
                  <TableHead className="w-28">管线版本</TableHead>
                  <TableHead className="w-40">创建时间</TableHead>
                  <TableHead className="w-44 text-right">操作</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {items.map((run) => {
                  const active = run.status === "running" || run.status === "pending";
                  return (
                    <TableRow key={run.id}>
                      <TableCell className="text-xs">{TASK_LABEL[run.task_type] || run.task_type}</TableCell>
                      <TableCell>
                        <span className={`rounded-md border px-2 py-0.5 text-xs ${STATUS_TONE[run.status] || ""}`}>
                          {STATUS_LABEL[run.status] || run.status}
                        </span>
                      </TableCell>
                      <TableCell>
                        <Progress
                          value={run.progress}
                          tone={run.status === "failed" ? "danger" : run.status === "success" ? "success" : "primary"}
                          showLabel
                        />
                      </TableCell>
                      <TableCell className="max-w-xs truncate text-xs">
                        {run.current_step || run.error_message || "—"}
                      </TableCell>
                      <TableCell>
                        <Badge tone="muted">v{run.pipeline_version}</Badge>
                      </TableCell>
                      <TableCell className="text-xs text-muted-foreground">{formatDate(run.created_at)}</TableCell>
                      <TableCell className="text-right">
                        <div className="flex items-center justify-end gap-1">
                          {run.result_file_path ? (
                            <Button
                              size="sm"
                              variant="outline"
                              onClick={() => void downloadFile(`/runs/${run.id}/result`)}
                            >
                              <Download className="h-3.5 w-3.5" /> 文件
                            </Button>
                          ) : null}
                          {active ? (
                            <Button size="sm" variant="outline" onClick={() => void act(run, "cancel")}>
                              <Ban className="h-3.5 w-3.5" /> 取消
                            </Button>
                          ) : run.status === "failed" || run.status === "cancelled" ? (
                            <Button size="sm" variant="outline" onClick={() => void act(run, "resume")}>
                              <Play className="h-3.5 w-3.5" /> 恢复
                            </Button>
                          ) : null}
                          <Link href={`/runs/${run.id}`}>
                            <Button size="sm" variant="ghost">
                              <ExternalLink className="h-3.5 w-3.5" /> 详情
                            </Button>
                          </Link>
                        </div>
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          )}
        </Card>
      </div>
    </div>
  );
}