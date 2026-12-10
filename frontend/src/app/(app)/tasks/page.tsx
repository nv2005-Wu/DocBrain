"use client";

import { Fragment, useEffect, useRef, useState } from "react";
import { ChevronDown, Download, RefreshCw } from "lucide-react";
import { PageHeader } from "@/components/app-shell";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { Select } from "@/components/ui/field";
import { EmptyState, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { RunPanel } from "@/components/run-panel";
import { useToast } from "@/components/ui/toast";
import { ApiError, api, downloadFile } from "@/lib/api";
import type { Page, TaskItem } from "@/lib/types";
import { STATUS_LABEL, STATUS_TONE, formatDate } from "@/lib/utils";

export default function TasksPage() {
  const toast = useToast();
  const [items, setItems] = useState<TaskItem[]>([]);
  const [total, setTotal] = useState(0);
  const [status, setStatus] = useState("");
  const [type, setType] = useState("");
  const [loading, setLoading] = useState(true);
  const [expanded, setExpanded] = useState<string | null>(null);
  const timer = useRef<number | null>(null);

  async function load(silent = false) {
    if (!silent) setLoading(true);
    try {
      const params = new URLSearchParams({ size: "50" });
      if (status) params.set("status", status);
      if (type) params.set("task_type", type);
      const data = await api.get<Page<TaskItem>>(`/tasks?${params.toString()}`);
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
  }, [status, type]);

  useEffect(() => {
    if (timer.current) window.clearInterval(timer.current);
    const active = items.some((task) => task.status === "running" || task.status === "pending");
    if (active) timer.current = window.setInterval(() => void load(true), 1500);
    return () => {
      if (timer.current) window.clearInterval(timer.current);
    };
  }, [items]);

  async function retry(task: TaskItem) {
    try {
      await api.post(`/tasks/${task.id}/retry`);
      toast.push("已重新排队", "success");
      await load();
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "重试失败", "error");
    }
  }

  return (
    <div>
      <PageHeader
        title="任务中心"
        description="解析 / OCR / 抽取 / 生成的执行记录，进度实时刷新"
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
          </Select>
          <Select className="sm:w-40" value={type} onChange={(e) => setType(e.target.value)}>
            <option value="">全部类型</option>
            <option value="process">文档处理</option>
            <option value="ocr">OCR</option>
            <option value="extract">信息提取</option>
            <option value="generate">文档生成</option>
          </Select>
          <span className="self-center text-xs text-muted-foreground">共 {total} 个任务</span>
        </div>

        <Card className="overflow-hidden">
          {loading ? (
            <div className="p-6 text-xs text-muted-foreground">加载中…</div>
          ) : items.length === 0 ? (
            <EmptyState title="暂无任务" description="上传文档或提交模板生成后会在此显示执行记录。" />
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="w-28">类型</TableHead>
                  <TableHead className="w-24">状态</TableHead>
                  <TableHead className="w-48">进度</TableHead>
                  <TableHead className="w-20">优先级</TableHead>
                  <TableHead className="w-20">耗时</TableHead>
                  <TableHead>信息</TableHead>
                  <TableHead className="w-24">执行</TableHead>
                  <TableHead className="w-32 text-right">操作</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {items.map((task) => (
                  <Fragment key={task.id}>
                    <TableRow>
                      <TableCell className="text-xs uppercase">{task.task_type}</TableCell>
                      <TableCell>
                        <span className={`rounded-md border px-2 py-0.5 text-xs ${STATUS_TONE[task.status] || ""}`}>
                          {STATUS_LABEL[task.status] || task.status}
                        </span>
                      </TableCell>
                      <TableCell>
                        <Progress
                          value={task.progress}
                          tone={task.status === "failed" ? "danger" : task.status === "success" ? "success" : "primary"}
                          showLabel
                          label=""
                        />
                      </TableCell>
                      <TableCell className="tabular-nums text-xs">{task.priority}</TableCell>
                      <TableCell className="tabular-nums text-xs">{(task.duration_ms / 1000).toFixed(2)}s</TableCell>
                      <TableCell className="max-w-xs">
                        <span className="block truncate text-[11px] text-muted-foreground" title={task.error_message}>
                          {task.error_message ||
                            (task.result_file_path ? task.result_file_path.split("/").pop() : formatDate(task.created_at))}
                        </span>
                      </TableCell>
                      <TableCell>
                        {task.run_id ? (
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => setExpanded(expanded === task.run_id ? null : task.run_id)}
                          >
                            <ChevronDown
                              className={`h-3.5 w-3.5 transition-transform ${
                                expanded === task.run_id ? "rotate-180" : ""
                              }`}
                            />
                            步骤
                          </Button>
                        ) : (
                          <span className="text-[11px] text-muted-foreground">—</span>
                        )}
                      </TableCell>
                      <TableCell className="text-right">
                        {task.result_file_path ? (
                          <Button size="sm" variant="outline" onClick={() => void downloadFile(`/tasks/${task.id}/result`)}>
                            <Download className="h-3.5 w-3.5" /> 结果
                          </Button>
                        ) : task.status === "failed" ? (
                          <Button size="sm" variant="outline" onClick={() => void retry(task)}>
                            <RefreshCw className="h-3.5 w-3.5" /> 重试
                          </Button>
                        ) : (
                          <span className="text-[11px] text-muted-foreground">{formatDate(task.created_at)}</span>
                        )}
                      </TableCell>
                    </TableRow>
                    {task.run_id && expanded === task.run_id ? (
                      <TableRow>
                        <TableCell colSpan={8} className="bg-secondary/20 p-3">
                          <RunPanel runId={task.run_id} showEvents title="步骤执行" onChanged={() => void load(true)} />
                        </TableCell>
                      </TableRow>
                    ) : null}
                  </Fragment>
                ))}
              </TableBody>
            </Table>
          )}
        </Card>
      </div>
    </div>
  );
}
