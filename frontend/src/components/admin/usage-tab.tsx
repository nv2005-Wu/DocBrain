"use client";

import { useEffect, useState } from "react";
import { Plus, RefreshCw } from "lucide-react";
import { Badge, Card, CardContent, CardHeader, CardTitle, StatCard } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field, Input, Label, Select } from "@/components/ui/field";
import { Progress } from "@/components/ui/progress";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import { ApiError, api } from "@/lib/api";
import type { CostReport, QuotaItem, UsageRow } from "@/lib/types";

export function UsageTab() {
  const toast = useToast();
  const [months, setMonths] = useState<string[]>([]);
  const [month, setMonth] = useState("");
  const [rows, setRows] = useState<UsageRow[]>([]);
  const [report, setReport] = useState<CostReport | null>(null);
  const [quotas, setQuotas] = useState<QuotaItem[]>([]);
  const [quotaOpen, setQuotaOpen] = useState(false);
  const [scope, setScope] = useState<"user" | "department">("user");
  const [subject, setSubject] = useState("");
  const [pages, setPages] = useState("2000");
  const [docs, setDocs] = useState("200");
  const [ratio, setRatio] = useState("0.8");
  const [busy, setBusy] = useState(false);

  async function load(target = month) {
    try {
      const params = target ? `?month=${target}` : "";
      const [usage, cost, quotaList] = await Promise.all([
        api.get<UsageRow[]>(`/usage/users${params}`),
        api.get<CostReport>(`/usage/report${params}`),
        api.get<QuotaItem[]>("/usage/quotas"),
      ]);
      setRows(usage);
      setReport(cost);
      setQuotas(quotaList);
      if (!target) setMonth(cost.month);
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "报表加载失败", "error");
    }
  }

  useEffect(() => {
    api
      .get<string[]>("/usage/months")
      .then((list) => {
        setMonths(list);
        setMonth(list[0] || "");
        void load(list[0] || "");
      })
      .catch(() => void load(""));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function saveQuota() {
    if (!subject.trim()) {
      toast.push("请填写用户 ID 或部门名称", "error");
      return;
    }
    setBusy(true);
    try {
      await api.put<QuotaItem>("/usage/quotas", {
        scope,
        subject_id: subject.trim(),
        monthly_pages: Number(pages) || 0,
        monthly_docs: Number(docs) || 0,
        month: "",
        alert_ratio: Number(ratio) || 0.8,
      });
      toast.push("配额已保存", "success");
      setQuotaOpen(false);
      setSubject("");
      await load();
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "保存失败", "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <Select className="w-40" value={month} onChange={(e) => {
          setMonth(e.target.value);
          void load(e.target.value);
        }}>
          {months.length === 0 ? <option value="">本月</option> : null}
          {months.map((item) => (
            <option key={item} value={item}>
              {item}
            </option>
          ))}
        </Select>
        <Button size="sm" variant="outline" onClick={() => void load()}>
          <RefreshCw className="h-3.5 w-3.5" /> 刷新
        </Button>
        <Button size="sm" className="ml-auto" onClick={() => setQuotaOpen(true)}>
          <Plus className="h-3.5 w-3.5" /> 设置配额
        </Button>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard label="总成本" value={`¥${Number(report?.total_cost ?? 0).toFixed(2)}`} hint={report?.month} />
        <StatCard label="处理页数" value={report?.total_pages ?? 0} hint="按 CM-01 计费口径" />
        <StatCard label="文档数" value={report?.total_documents ?? 0} hint="本月去重文档" />
        <StatCard
          label="预警"
          value={report?.alerts.length ?? 0}
          hint="超过 80% 配额的用户"
          accent={<Badge tone="warning">CM-03</Badge>}
        />
      </div>

      <Card className="overflow-hidden">
        <CardHeader>
          <CardTitle>用户用量</CardTitle>
          <span className="text-xs text-muted-foreground">{rows.length} 位用户本月有记录</span>
        </CardHeader>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>用户</TableHead>
              <TableHead className="w-28">部门</TableHead>
              <TableHead className="w-20">文档</TableHead>
              <TableHead className="w-20">页数</TableHead>
              <TableHead className="w-52">配额使用</TableHead>
              <TableHead className="w-24">成本</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.length === 0 ? (
              <TableRow>
                <TableCell colSpan={6} className="text-center text-xs text-muted-foreground">
                  本月暂无用量记录
                </TableCell>
              </TableRow>
            ) : (
              rows.map((row) => (
                <TableRow key={row.user_id}>
                  <TableCell className="text-sm">{row.email}</TableCell>
                  <TableCell className="text-xs text-muted-foreground">{row.department || "—"}</TableCell>
                  <TableCell className="tabular-nums">{row.document_count}</TableCell>
                  <TableCell className="tabular-nums">{row.page_count}</TableCell>
                  <TableCell>
                    <Progress
                      value={row.usage_ratio * 100}
                      tone={row.usage_ratio >= 0.8 ? "danger" : row.usage_ratio >= 0.6 ? "primary" : "success"}
                      showLabel
                      label={`${Math.round(row.usage_ratio * 100)}% / ${row.quota_pages} 页`}
                    />
                  </TableCell>
                  <TableCell className="tabular-nums">¥{row.cost.toFixed(2)}</TableCell>
                </TableRow>
              ))
            )}
          </TableBody>
        </Table>
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>部门成本分布</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            {(report?.by_department || []).length === 0 ? (
              <p className="text-xs text-muted-foreground">暂无数据</p>
            ) : (
              (report?.by_department || []).map((row, index) => {
                const dept = String(row.department ?? row.name ?? "未分配");
                const cost = Number(row.cost ?? 0);
                const pages = Number(row.pages ?? row.page_count ?? 0);
                return (
                  <div key={index} className="flex items-center justify-between text-xs">
                    <span className="font-medium">{dept}</span>
                    <span className="text-muted-foreground">
                      {pages} 页 · ¥{cost.toFixed(2)}
                    </span>
                  </div>
                );
              })
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>配额规则</CardTitle>
            <span className="text-xs text-muted-foreground">优先级：用户月度 &gt; 用户长期 &gt; 部门 &gt; 全局</span>
          </CardHeader>
          <CardContent className="space-y-2">
            {quotas.length === 0 ? (
              <p className="text-xs text-muted-foreground">使用系统默认配额（DEFAULT_MONTHLY_PAGES）</p>
            ) : (
              quotas.map((quota) => (
                <div key={quota.id} className="flex items-center justify-between rounded-lg border px-3 py-1.5 text-xs">
                  <span>
                    <Badge tone="muted">{quota.scope === "user" ? "用户" : "部门"}</Badge>{" "}
                    <span className="font-mono">{quota.subject_id}</span>
                  </span>
                  <span className="text-muted-foreground">
                    {quota.monthly_pages} 页 / {quota.monthly_docs} 篇 · 告警 {(quota.alert_ratio * 100).toFixed(0)}%
                  </span>
                </div>
              ))
            )}
          </CardContent>
        </Card>
      </div>

      <Dialog
        open={quotaOpen}
        onClose={() => setQuotaOpen(false)}
        title="设置配额"
        description="按用户 ID（UUID）或部门名称设置月度页数 / 文档数上限"
        footer={
          <>
            <Button variant="outline" onClick={() => setQuotaOpen(false)}>
              取消
            </Button>
            <Button onClick={() => void saveQuota()} loading={busy}>
              保存
            </Button>
          </>
        }
      >
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="配额范围">
            <Select value={scope} onChange={(e) => setScope(e.target.value as "user" | "department")}>
              <option value="user">用户</option>
              <option value="department">部门</option>
            </Select>
          </Field>
          <Field label={scope === "user" ? "用户 ID" : "部门名称"}>
            <Input value={subject} onChange={(e) => setSubject(e.target.value)} placeholder={scope === "user" ? "UUID" : "如：法务部"} />
          </Field>
          <Field label="月度页数上限">
            <Input type="number" value={pages} onChange={(e) => setPages(e.target.value)} />
          </Field>
          <Field label="月度文档上限">
            <Input type="number" value={docs} onChange={(e) => setDocs(e.target.value)} />
          </Field>
          <Field label="告警阈值（0.1-1.0）" className="sm:col-span-2">
            <Input type="number" step="0.05" value={ratio} onChange={(e) => setRatio(e.target.value)} />
          </Field>
        </div>
        <div className="mt-3 flex items-center gap-2">
          <Label className="text-[11px] font-normal text-muted-foreground">
            用户 ID 可在「用户管理」页从接口返回中查看，或由前端列出。
          </Label>
        </div>
      </Dialog>
    </div>
  );
}
