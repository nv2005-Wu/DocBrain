"use client";

import { useEffect, useState } from "react";
import { Pencil, Plus, RefreshCw, Regex, Save, Trash2, X } from "lucide-react";
import { PageHeader } from "@/components/app-shell";
import { Badge, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Field, Input, Select } from "@/components/ui/field";
import { EmptyState, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import { ApiError, api, currentUser } from "@/lib/api";
import type { ExtractionRule } from "@/lib/types";
import { formatDate } from "@/lib/utils";

const DOC_CLASSES = ["", "合同", "发票", "简历", "报表", "报告", "其他"];

interface RuleDraft {
  name: string;
  doc_class: string;
  pattern: string;
  group_index: number;
  flags: string;
  priority: number;
  is_active: boolean;
}

const EMPTY_DRAFT: RuleDraft = {
  name: "",
  doc_class: "",
  pattern: "",
  group_index: 1,
  flags: "",
  priority: 100,
  is_active: true,
};

export default function RulesPage() {
  const toast = useToast();
  const [role, setRole] = useState<string | null>(null);
  const [rules, setRules] = useState<ExtractionRule[]>([]);
  const [loading, setLoading] = useState(true);
  const [draft, setDraft] = useState<RuleDraft>(EMPTY_DRAFT);
  const [editing, setEditing] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const canManage = role === "doc_engineer" || role === "admin";

  useEffect(() => {
    setRole(currentUser()?.role || "");
  }, []);

  async function load() {
    setLoading(true);
    try {
      setRules(await api.get<ExtractionRule[]>("/rules"));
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

  function edit(rule: ExtractionRule) {
    setEditing(rule.id);
    setDraft({
      name: rule.name,
      doc_class: rule.doc_class,
      pattern: rule.pattern,
      group_index: rule.group_index,
      flags: rule.flags,
      priority: rule.priority,
      is_active: rule.is_active,
    });
  }

  function reset() {
    setEditing(null);
    setDraft(EMPTY_DRAFT);
  }

  async function submit() {
    if (!draft.name.trim() || !draft.pattern.trim()) {
      toast.push("规则名称与正则为必填项", "error");
      return;
    }
    setSaving(true);
    try {
      if (editing) {
        await api.patch(`/rules/${editing}`, draft);
        toast.push("规则已更新", "success");
      } else {
        await api.post("/rules", draft);
        toast.push("规则已创建，后续抽取会自动应用", "success");
      }
      reset();
      await load();
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "保存失败", "error");
    } finally {
      setSaving(false);
    }
  }

  async function toggle(rule: ExtractionRule) {
    try {
      await api.patch(`/rules/${rule.id}`, { is_active: !rule.is_active });
      await load();
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "操作失败", "error");
    }
  }

  async function remove(rule: ExtractionRule) {
    if (!window.confirm(`确认删除规则「${rule.name}」？`)) return;
    try {
      await api.del(`/rules/${rule.id}`);
      toast.push("规则已删除", "success");
      if (editing === rule.id) reset();
      await load();
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "删除失败", "error");
    }
  }

  return (
    <div>
      <PageHeader
        title="抽取规则"
        description="IE-05：用正则补充领域字段，按文档类型生效，结果写入关键字段"
        actions={
          <Button size="sm" variant="outline" onClick={() => void load()}>
            <RefreshCw className="h-3.5 w-3.5" /> 刷新
          </Button>
        }
      />

      <div className="grid gap-5 p-7 xl:grid-cols-[1fr_1.2fr]">
        <Card className="h-fit">
          <CardHeader>
            <CardTitle className="flex items-center gap-1.5">
              <Regex className="h-4 w-4 text-primary" /> {editing ? "编辑规则" : "新建规则"}
            </CardTitle>
            {editing ? (
              <Button size="sm" variant="ghost" onClick={reset}>
                <X className="h-3.5 w-3.5" /> 取消编辑
              </Button>
            ) : null}
          </CardHeader>
          <CardContent className="space-y-3">
            {role !== null && !canManage ? (
              <p className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-700">
                仅文档工程师与管理员可创建或修改规则。当前页面可查看已生效规则。
              </p>
            ) : null}
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="规则名称">
                <Input
                  value={draft.name}
                  placeholder="如：合同编号"
                  onChange={(e) => setDraft({ ...draft, name: e.target.value })}
                  disabled={!canManage}
                />
              </Field>
              <Field label="适用文档类型" hint="留空表示全部类型">
                <Select
                  value={draft.doc_class}
                  onChange={(e) => setDraft({ ...draft, doc_class: e.target.value })}
                  disabled={!canManage}
                >
                  {DOC_CLASSES.map((item) => (
                    <option key={item} value={item}>
                      {item || "全部类型"}
                    </option>
                  ))}
                </Select>
              </Field>
            </div>
            <Field label="正则表达式" hint="例如 合同编号[:：]\\s*([A-Z0-9-]+)，括号为捕获组">
              <Input
                className="font-mono text-xs"
                value={draft.pattern}
                placeholder="合同编号[:：]\\s*([A-Z0-9-]+)"
                onChange={(e) => setDraft({ ...draft, pattern: e.target.value })}
                disabled={!canManage}
              />
            </Field>
            <div className="grid gap-3 sm:grid-cols-3">
              <Field label="捕获组序号" hint="0 表示整体匹配">
                <Input
                  type="number"
                  min={0}
                  max={20}
                  value={draft.group_index}
                  onChange={(e) => setDraft({ ...draft, group_index: Number(e.target.value) })}
                  disabled={!canManage}
                />
              </Field>
              <Field label="匹配标志" hint="i 忽略大小写 / m 多行 / s 跨行">
                <Input
                  className="font-mono text-xs"
                  value={draft.flags}
                  placeholder="im"
                  onChange={(e) => setDraft({ ...draft, flags: e.target.value })}
                  disabled={!canManage}
                />
              </Field>
              <Field label="优先级" hint="数值越小越先执行">
                <Input
                  type="number"
                  min={0}
                  value={draft.priority}
                  onChange={(e) => setDraft({ ...draft, priority: Number(e.target.value) })}
                  disabled={!canManage}
                />
              </Field>
            </div>
            <label className="flex items-center gap-2 text-xs text-muted-foreground">
              <input
                type="checkbox"
                checked={draft.is_active}
                onChange={(e) => setDraft({ ...draft, is_active: e.target.checked })}
                disabled={!canManage}
              />
              创建后立即启用
            </label>
            <Button onClick={() => void submit()} loading={saving} disabled={!canManage}>
              {editing ? <Save className="h-3.5 w-3.5" /> : <Plus className="h-3.5 w-3.5" />}
              {editing ? "保存修改" : "创建规则"}
            </Button>
          </CardContent>
        </Card>

        <Card className="overflow-hidden">
          <CardHeader>
            <CardTitle>我的规则</CardTitle>
            <span className="text-[11px] text-muted-foreground">共 {rules.length} 条</span>
          </CardHeader>
          {loading ? (
            <div className="p-6 text-xs text-muted-foreground">加载中…</div>
          ) : rules.length === 0 ? (
            <EmptyState title="暂无抽取规则" description="创建规则后，新提交的信息抽取任务会自动应用。" />
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>名称</TableHead>
                  <TableHead className="w-24">类型</TableHead>
                  <TableHead>正则</TableHead>
                  <TableHead className="w-16">组</TableHead>
                  <TableHead className="w-20">优先级</TableHead>
                  <TableHead className="w-20">状态</TableHead>
                  <TableHead className="w-40 text-right">操作</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {rules.map((rule) => (
                  <TableRow key={rule.id}>
                    <TableCell className="text-xs font-medium">{rule.name}</TableCell>
                    <TableCell>
                      <Badge tone="muted">{rule.doc_class || "全部"}</Badge>
                    </TableCell>
                    <TableCell className="max-w-[16rem] truncate font-mono text-[11px] text-muted-foreground" title={rule.pattern}>
                      {rule.pattern}
                    </TableCell>
                    <TableCell className="text-xs tabular-nums">{rule.group_index}</TableCell>
                    <TableCell className="text-xs tabular-nums">{rule.priority}</TableCell>
                    <TableCell>
                      <button
                        className={`rounded-md border px-2 py-0.5 text-xs ${
                          rule.is_active
                            ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                            : "border-slate-200 bg-slate-100 text-slate-500"
                        }`}
                        onClick={() => void toggle(rule)}
                        disabled={!canManage}
                      >
                        {rule.is_active ? "启用" : "停用"}
                      </button>
                    </TableCell>
                    <TableCell className="text-right">
                      <div className="flex items-center justify-end gap-1">
                        <Button
                          size="icon"
                          variant="ghost"
                          title="编辑"
                          onClick={() => edit(rule)}
                          disabled={!canManage}
                        >
                          <Pencil className="h-4 w-4" />
                        </Button>
                        <Button
                          size="icon"
                          variant="ghost"
                          title="删除"
                          onClick={() => void remove(rule)}
                          disabled={!canManage}
                        >
                          <Trash2 className="h-4 w-4 text-rose-500" />
                        </Button>
                      </div>
                      <p className="mt-0.5 text-[10px] text-muted-foreground">{formatDate(rule.updated_at)}</p>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </Card>
      </div>
    </div>
  );
}