"use client";

import { useEffect, useState } from "react";
import { CalendarClock, Plus } from "lucide-react";
import { Badge, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field, Input, Select } from "@/components/ui/field";
import { useToast } from "@/components/ui/toast";
import { ApiError, api } from "@/lib/api";
import type { ScheduledJobItem } from "@/lib/types";
import { formatDate } from "@/lib/utils";

const CRON_PRESETS = [
  { value: "0 2 * * *", label: "每天 02:00" },
  { value: "0 */6 * * *", label: "每 6 小时" },
  { value: "0 9 * * 1", label: "每周一 09:00" },
  { value: "0 0 1 * *", label: "每月 1 日 00:00" },
];

export function SchedulePanel({ workflowId }: { workflowId: string }) {
  const toast = useToast();
  const [jobs, setJobs] = useState<ScheduledJobItem[]>([]);
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [cron, setCron] = useState("0 2 * * *");
  const [customCron, setCustomCron] = useState("");
  const [watchDir, setWatchDir] = useState("");
  const [webhook, setWebhook] = useState("");
  const [busy, setBusy] = useState(false);

  async function load() {
    try {
      const list = await api.get<ScheduledJobItem[]>("/schedules");
      setJobs(list.filter((job) => job.workflow_id === workflowId));
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "定时任务加载失败", "error");
    }
  }

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workflowId]);

  async function create() {
    if (!name.trim()) {
      toast.push("请填写定时任务名称", "error");
      return;
    }
    setBusy(true);
    try {
      await api.post<ScheduledJobItem>("/schedules", {
        workflow_id: workflowId,
        name: name.trim(),
        cron: (customCron || cron).trim(),
        watch_dir: watchDir.trim(),
        webhook_url: webhook.trim(),
        is_active: true,
      });
      toast.push("定时任务已创建", "success");
      setName("");
      setWebhook("");
      setCustomCron("");
      setOpen(false);
      await load();
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "创建失败（注意 cron 与目录限制）", "error");
    } finally {
      setBusy(false);
    }
  }

  async function toggle(job: ScheduledJobItem) {
    try {
      await api.patch(`/schedules/${job.id}?is_active=${!job.is_active}`);
      await load();
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "操作失败", "error");
    }
  }

  async function pollNow() {
    try {
      const result = await api.post<{ triggered: number }>("/schedules/poll");
      toast.push(`已轮询，触发 ${result.triggered} 个任务`, "success");
      await load();
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "轮询失败", "error");
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-1.5">
          <CalendarClock className="h-4 w-4 text-primary" /> 定时任务（DW-02）
        </CardTitle>
        <div className="flex items-center gap-1">
          <Button size="sm" variant="ghost" onClick={() => void pollNow()}>
            立即轮询
          </Button>
          <Button size="sm" variant="outline" onClick={() => setOpen(true)}>
            <Plus className="h-3.5 w-3.5" /> 新建
          </Button>
        </div>
      </CardHeader>
      <CardContent className="space-y-2">
        {jobs.length === 0 ? (
          <p className="text-xs text-muted-foreground">
            未配置定时任务。可监听 LOCAL_STORAGE_DIR/inbox 目录，按 cron 自动拾取文件并运行本工作流。
          </p>
        ) : (
          jobs.map((job) => (
            <div key={job.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border px-3 py-2 text-xs">
              <span className="font-medium">{job.name}</span>
              <span className="font-mono text-muted-foreground">{job.cron}</span>
              <Badge tone={job.is_active ? "success" : "muted"}>{job.is_active ? "启用" : "停用"}</Badge>
              <span className="text-muted-foreground">下次：{formatDate(job.next_run_at)}</span>
              {job.last_status ? <span className="text-muted-foreground">上次：{job.last_status}</span> : null}
              <Button size="sm" variant="ghost" className="ml-auto" onClick={() => void toggle(job)}>
                {job.is_active ? "停用" : "启用"}
              </Button>
            </div>
          ))
        )}
      </CardContent>

      <Dialog
        open={open}
        onClose={() => setOpen(false)}
        title="新建定时任务"
        description="按 cron 到期后扫描 inbox 目录内新文件并运行本工作流"
        footer={
          <>
            <Button variant="outline" onClick={() => setOpen(false)}>
              取消
            </Button>
            <Button onClick={() => void create()} loading={busy}>
              创建
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <Field label="任务名称">
            <Input value={name} onChange={(event) => setName(event.target.value)} placeholder="如：每日合同归档" />
          </Field>
          <Field label="执行频率">
            <Select value={cron} onChange={(event) => setCron(event.target.value)}>
              {CRON_PRESETS.map((preset) => (
                <option key={preset.value} value={preset.value}>
                  {preset.label}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="自定义 cron（可选，覆盖上方）">
            <Input
              className="font-mono"
              value={customCron}
              onChange={(event) => setCustomCron(event.target.value)}
              placeholder="m h dom mon dow，如 */30 * * * *"
            />
          </Field>
          <Field label="监听目录（可选，默认 inbox）" hint="必须位于本地存储的 inbox 目录内，后端会做路径校验">
            <Input value={watchDir} onChange={(event) => setWatchDir(event.target.value)} placeholder="留空使用默认 inbox" />
          </Field>
          <Field label="失败回调 Webhook（可选）">
            <Input value={webhook} onChange={(event) => setWebhook(event.target.value)} placeholder="https://..." />
          </Field>
        </div>
      </Dialog>
    </Card>
  );
}
