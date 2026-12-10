"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight, FileText, Gauge, Sparkles, Table2, Tags } from "lucide-react";
import { PageHeader } from "@/components/app-shell";
import { Card, CardContent, CardHeader, CardTitle, StatCard } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/card";
import { api } from "@/lib/api";
import type { UsageOverview } from "@/lib/types";
import { STATUS_LABEL, STATUS_TONE, formatBytes, relativeTime } from "@/lib/utils";

interface StatsResponse {
  counts: { total: number; pending: number; processing: number; done: number; failed: number };
  usage: UsageOverview;
  recent: Array<{ id: string; filename: string; status: string; doc_class: string; created_at: string }>;
}

const AGENTS = [
  { name: "Parser", desc: "多格式解析与版面分析", icon: FileText },
  { name: "OCR", desc: "PaddleOCR 识别与图像增强", icon: Sparkles },
  { name: "IE", desc: "实体、分类、表格与关键词", icon: Tags },
  { name: "Generator", desc: "模板变量填充与文档生成", icon: Table2 },
];

export default function DashboardPage() {
  const [stats, setStats] = useState<StatsResponse | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api
      .get<StatsResponse>("/documents/stats")
      .then(setStats)
      .finally(() => setLoading(false));
  }, []);

  const usage = stats?.usage;
  const counts = stats?.counts;

  return (
    <div>
      <PageHeader
        title="仪表盘"
        description="文档处理概览、配额消耗与最近任务"
        actions={
          <>
            <Link href="/documents">
              <Button size="sm">
                上传文档 <ArrowRight className="h-3.5 w-3.5" />
              </Button>
            </Link>
            <Link href="/workflows">
              <Button size="sm" variant="outline">
                运行工作流
              </Button>
            </Link>
          </>
        }
      />

      <div className="space-y-6 p-7">
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <StatCard label="文档总数" value={loading ? "—" : counts?.total ?? 0} hint="含处理中与失败" />
          <StatCard
            label="处理成功"
            value={loading ? "—" : counts?.done ?? 0}
            hint={`失败 ${counts?.failed ?? 0} · 排队 ${counts?.pending ?? 0}`}
          />
          <StatCard
            label="本月页数"
            value={loading ? "—" : usage?.page_count ?? 0}
            hint={`配额 ${usage?.quota_pages ?? "—"} 页`}
          />
          <StatCard
            label="本月成本"
            value={loading ? "—" : `¥${(usage?.cost ?? 0).toFixed(2)}`}
            hint="按页计价估算（6.9）"
          />
        </div>

        <div className="grid gap-5 lg:grid-cols-3">
          <Card className="lg:col-span-2">
            <CardHeader>
              <div>
                <CardTitle>最近文档</CardTitle>
                <p className="text-xs text-muted-foreground">最新上传与处理结果</p>
              </div>
              <Link href="/documents" className="text-xs text-primary hover:underline">
                查看全部
              </Link>
            </CardHeader>
            <CardContent className="p-0">
              {loading ? (
                <p className="px-5 py-10 text-center text-xs text-muted-foreground">加载中…</p>
              ) : stats?.recent?.length ? (
                <ul className="divide-y">
                  {stats.recent.map((doc) => (
                    <li key={doc.id} className="flex items-center justify-between gap-4 px-5 py-3">
                      <div className="min-w-0">
                        <Link href={`/documents/${doc.id}`} className="truncate text-sm font-medium hover:underline">
                          {doc.filename}
                        </Link>
                        <p className="text-xs text-muted-foreground">
                          {doc.doc_class || "未分类"} · {relativeTime(doc.created_at)}
                        </p>
                      </div>
                      <span
                        className={`shrink-0 rounded-md border px-2 py-0.5 text-xs ${STATUS_TONE[doc.status] || ""}`}
                      >
                        {STATUS_LABEL[doc.status] || doc.status}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="px-5 py-10 text-center text-xs text-muted-foreground">
                  还没有文档，先上传一份试跑整条流水线。
                </p>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>配额消耗</CardTitle>
              <Badge tone={usage && usage.usage_ratio >= 0.8 ? "warning" : "muted"}>
                {(usage?.usage_ratio ?? 0) * 100 > 0 ? `${Math.round((usage?.usage_ratio ?? 0) * 100)}%` : "0%"}
              </Badge>
            </CardHeader>
            <CardContent className="space-y-4">
              <Progress value={(usage?.usage_ratio ?? 0) * 100} showLabel label={`${usage?.month ?? ""} 页数`} />
              <div className="grid grid-cols-2 gap-3 text-sm">
                <div>
                  <p className="text-xs text-muted-foreground">已用文档</p>
                  <p className="font-semibold tabular-nums">{usage?.document_count ?? 0}</p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">成功率</p>
                  <p className="font-semibold tabular-nums">
                    {usage && usage.document_count
                      ? `${Math.round((usage.success_count / usage.document_count) * 100)}%`
                      : "—"}
                  </p>
                </div>
              </div>
              <div className="rounded-lg bg-secondary/70 p-3 text-xs text-muted-foreground">
                配额使用达到 80% 阈值时系统自动发出成本预警（CM-03）。
              </div>
            </CardContent>
          </Card>
        </div>

        <Card>
          <CardHeader>
            <div>
              <CardTitle>处理流水线</CardTitle>
              <p className="text-xs text-muted-foreground">静态计划编排 + 条件路由，步骤可恢复可重跑（PRD 5.2）</p>
            </div>
            <Gauge className="h-4 w-4 text-muted-foreground" />
          </CardHeader>
          <CardContent>
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              {AGENTS.map((agent, index) => (
                <div key={agent.name} className="rounded-lg border bg-secondary/30 p-4">
                  <div className="flex items-center gap-2">
                    <agent.icon className="h-4 w-4 text-primary" />
                    <p className="text-sm font-medium">{agent.name}</p>
                    <span className="ml-auto text-[11px] text-muted-foreground">#{index + 1}</span>
                  </div>
                  <p className="mt-2 text-xs text-muted-foreground">{agent.desc}</p>
                </div>
              ))}
            </div>
          </CardContent>
        </Card>

        <div className="grid gap-4 sm:grid-cols-3">
          {[
            { label: "支持格式", value: "PDF / DOCX / XLSX / 图片" },
            { label: "单文件上限", value: "50 MB" },
            { label: "软删除保留", value: "7 天" },
          ].map((item) => (
            <div key={item.label} className="rounded-lg border bg-card px-4 py-3 text-sm">
              <p className="text-xs text-muted-foreground">{item.label}</p>
              <p className="mt-1 font-medium">{item.value}</p>
            </div>
          ))}
        </div>
        {stats?.recent?.[0] ? (
          <p className="text-[11px] text-muted-foreground">
            最近上传：{stats.recent[0].filename} · 文件 AES-256 加密存储，软删除数据保留 7 天
          </p>
        ) : null}
      </div>
    </div>
  );
}
