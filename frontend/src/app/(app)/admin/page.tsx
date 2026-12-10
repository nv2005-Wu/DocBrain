"use client";

import { useEffect, useState } from "react";
import { Database, HardDrive, Server, Trash2, Users } from "lucide-react";
import { PageHeader } from "@/components/app-shell";
import { Badge, Card, StatCard } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Tabs } from "@/components/ui/progress";
import { UsersTab } from "@/components/admin/users-tab";
import { UsageTab } from "@/components/admin/usage-tab";
import { AuditTab } from "@/components/admin/audit-tab";
import { useToast } from "@/components/ui/toast";
import { ApiError, api, currentUser } from "@/lib/api";
import type { AdminStats } from "@/lib/types";

const TABS = [
  { value: "users", label: "用户管理" },
  { value: "usage", label: "用量与配额" },
  { value: "audit", label: "审计日志" },
];

export default function AdminPage() {
  const toast = useToast();
  const [tab, setTab] = useState("users");
  const [stats, setStats] = useState<AdminStats | null>(null);
  const user = currentUser();

  useEffect(() => {
    if (user?.role !== "admin") return;
    api
      .get<AdminStats>("/admin/stats")
      .then(setStats)
      .catch((err) => toast.push(err instanceof ApiError ? err.message : "统计加载失败", "error"));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user?.role]);

  async function purge() {
    if (!window.confirm("立即清理超过软删除保留期（7 天）的文档，确认执行？")) return;
    try {
      const result = await api.post<{ purged: number }>("/admin/purge");
      toast.push(`已清理 ${result.purged} 份文档`, "success");
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "清理失败", "error");
    }
  }

  if (user?.role !== "admin") {
    return (
      <div>
        <PageHeader title="管理后台" />
        <div className="p-7">
          <Card className="p-6 text-sm text-muted-foreground">仅管理员可访问此页面。</Card>
        </div>
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        title="管理后台"
        description="用户与角色、部门配额、审计日志与平台运行状态"
        actions={
          <Button size="sm" variant="outline" onClick={() => void purge()}>
            <Trash2 className="h-3.5 w-3.5" /> 清理软删除文档
          </Button>
        }
      />

      <div className="space-y-5 p-7">
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <StatCard label="用户" value={stats?.users ?? "—"} hint="含待激活账号" accent={<Users className="h-4 w-4 text-primary" />} />
          <StatCard label="文档" value={stats?.documents ?? "—"} hint="历史累计" accent={<Database className="h-4 w-4 text-primary" />} />
          <StatCard
            label="处理任务"
            value={stats?.tasks ?? "—"}
            hint={`失败 ${stats?.failed_tasks ?? 0} 个`}
            accent={<Server className="h-4 w-4 text-primary" />}
          />
          <StatCard
            label="存储"
            value={stats?.storage_backend ?? "—"}
            hint={stats?.storage_encrypt ? "文件已 AES-256-GCM 加密" : "未开启文件加密"}
            accent={<HardDrive className="h-4 w-4 text-primary" />}
          />
        </div>

        <Card className="flex flex-wrap items-center gap-x-6 gap-y-2 px-5 py-3 text-xs text-muted-foreground">
          <span>
            OCR：<Badge tone={stats?.ocr_available ? "success" : "warning"}>{stats?.ocr_engine ?? "—"}</Badge>
          </span>
          <span>
            任务模式：<Badge tone="muted">{stats?.task_mode ?? "—"}</Badge>
          </span>
          <span className="flex items-center gap-2">
            队列深度：
            {stats?.queue_depths
              ? Object.entries(stats.queue_depths).map(([queue, depth]) => (
                  <Badge key={queue} tone={depth > 10 ? "warning" : "muted"}>
                    {queue} {depth}
                  </Badge>
                ))
              : "—"}
          </span>
        </Card>

        <Tabs value={tab} onChange={setTab} items={TABS} />

        {tab === "users" ? <UsersTab /> : null}
        {tab === "usage" ? <UsageTab /> : null}
        {tab === "audit" ? <AuditTab /> : null}
      </div>
    </div>
  );
}
