"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { Eye, FileDown, LayoutTemplate, Plus, Sparkles, Trash2 } from "lucide-react";
import { PageHeader } from "@/components/app-shell";
import { Badge, Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/field";
import { EmptyState } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import { CreateTemplateDialog, GenerateTemplateDialog } from "@/components/template-dialogs";
import { ApiError, api, downloadFile } from "@/lib/api";
import type { Page, TemplateItem } from "@/lib/types";
import { TYPE_LABEL, formatDate } from "@/lib/utils";

export default function TemplatesPage() {
  const toast = useToast();
  const [items, setItems] = useState<TemplateItem[]>([]);
  const [keyword, setKeyword] = useState("");
  const [type, setType] = useState("");
  const [loading, setLoading] = useState(true);
  const [createOpen, setCreateOpen] = useState(false);
  const [generateFor, setGenerateFor] = useState<TemplateItem | null>(null);

  async function load() {
    setLoading(true);
    try {
      const params = new URLSearchParams({ size: "100" });
      if (keyword.trim()) params.set("q", keyword.trim());
      if (type) params.set("type", type);
      const data = await api.get<Page<TemplateItem>>(`/templates?${params.toString()}`);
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
  }, [keyword, type]);

  async function preview(template: TemplateItem) {
    try {
      await downloadFile(`/templates/${template.id}/preview`, `${template.name}-预览`);
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "预览失败", "error");
    }
  }

  async function deactivate(template: TemplateItem) {
    if (!window.confirm(`确认停用模板「${template.name}」？`)) return;
    try {
      await api.del(`/templates/${template.id}`);
      toast.push("模板已停用", "success");
      await load();
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "操作失败", "error");
    }
  }

  return (
    <div>
      <PageHeader
        title="模板"
        description="Word / Excel 变量模板与 PDF 结构模板，支持预览、单条与批量生成"
        actions={
          <Button size="sm" onClick={() => setCreateOpen(true)}>
            <Plus className="h-3.5 w-3.5" /> 新建模板
          </Button>
        }
      />

      <div className="space-y-5 p-7">
        <div className="flex flex-col gap-2 sm:flex-row">
          <Input
            className="sm:max-w-xs"
            placeholder="按模板名称搜索"
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
          />
          <Select className="sm:w-40" value={type} onChange={(e) => setType(e.target.value)}>
            <option value="">全部类型</option>
            <option value="word">Word</option>
            <option value="excel">Excel</option>
            <option value="pdf">PDF</option>
          </Select>
        </div>

        {loading ? (
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {[0, 1, 2].map((i) => (
              <Card key={i} className="h-48 animate-pulse" />
            ))}
          </div>
        ) : items.length === 0 ? (
          <Card>
            <EmptyState
              title="还没有模板"
              description="上传带 ${变量} 的 Word/Excel 文件，或用 JSON 结构定义 PDF 版式。"
              action={
                <Button size="sm" className="mt-2" onClick={() => setCreateOpen(true)}>
                  新建模板
                </Button>
              }
            />
          </Card>
        ) : (
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {items.map((template) => (
              <Card key={template.id} className={template.is_active ? "" : "opacity-60"}>
                <CardContent className="space-y-3 p-5">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <Link href={`/templates/${template.id}`} className="block truncate font-semibold hover:underline">
                        {template.name}
                      </Link>
                      <p className="mt-0.5 truncate text-xs text-muted-foreground">
                        {template.description || "暂无描述"}
                      </p>
                    </div>
                    <Badge tone={template.type === "word" ? "default" : template.type === "excel" ? "success" : "muted"}>
                      {TYPE_LABEL[template.type] || template.type}
                    </Badge>
                  </div>

                  <div className="flex flex-wrap gap-1">
                    {template.variables.slice(0, 6).map((variable) => (
                      <span
                        key={variable.name}
                        className="rounded bg-secondary px-1.5 py-0.5 font-mono text-[11px] text-muted-foreground"
                      >
                        {"${" + variable.name + "}"}
                      </span>
                    ))}
                    {template.variables.length > 6 ? (
                      <span className="text-[11px] text-muted-foreground">+{template.variables.length - 6}</span>
                    ) : null}
                    {template.variables.length === 0 ? (
                      <span className="text-[11px] text-muted-foreground">无变量</span>
                    ) : null}
                  </div>

                  <div className="flex items-center justify-between text-[11px] text-muted-foreground">
                    <span>
                      v{template.version} · 已用 {template.used_count} 次
                    </span>
                    <span>{formatDate(template.created_at)}</span>
                  </div>

                  <div className="flex items-center gap-1 border-t pt-3">
                    <Button size="sm" onClick={() => setGenerateFor(template)} disabled={!template.is_active}>
                      <Sparkles className="h-3.5 w-3.5" /> 生成
                    </Button>
                    <Button size="sm" variant="outline" onClick={() => void preview(template)}>
                      <Eye className="h-3.5 w-3.5" /> 预览
                    </Button>
                    <Link href={`/templates/${template.id}`}>
                      <Button size="sm" variant="ghost">
                        <LayoutTemplate className="h-3.5 w-3.5" /> 结构
                      </Button>
                    </Link>
                    {template.type !== "pdf" ? (
                      <Button
                        size="icon"
                        variant="ghost"
                        title="下载源文件"
                        onClick={() => void downloadFile(`/templates/${template.id}/download`, template.name)}
                      >
                        <FileDown className="h-4 w-4" />
                      </Button>
                    ) : null}
                    <Button
                      size="icon"
                      variant="ghost"
                      className="ml-auto"
                      title="停用"
                      onClick={() => void deactivate(template)}
                    >
                      <Trash2 className="h-4 w-4 text-rose-500" />
                    </Button>
                  </div>
                </CardContent>
              </Card>
            ))}
          </div>
        )}
      </div>

      <CreateTemplateDialog open={createOpen} onClose={() => setCreateOpen(false)} onCreated={() => void load()} />
      <GenerateTemplateDialog
        template={generateFor}
        open={Boolean(generateFor)}
        onClose={() => setGenerateFor(null)}
      />
    </div>
  );
}
