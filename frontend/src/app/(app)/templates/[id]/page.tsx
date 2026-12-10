"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowLeft, Eye, Plus, Save, Sparkles, Trash2 } from "lucide-react";
import { PageHeader } from "@/components/app-shell";
import { Badge, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Field, Input, Label, Textarea } from "@/components/ui/field";
import { useToast } from "@/components/ui/toast";
import { GenerateTemplateDialog } from "@/components/template-dialogs";
import { TemplateVersionsPanel } from "@/components/template-versions";
import { ApiError, api, currentUser, downloadFile } from "@/lib/api";
import type { TemplateItem } from "@/lib/types";
import { TYPE_LABEL, formatDate } from "@/lib/utils";

type VariableRow = { name: string; label: string; required: boolean };

export default function TemplateDetailPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const toast = useToast();
  const [canRestore, setCanRestore] = useState(false);
  const [template, setTemplate] = useState<TemplateItem | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [active, setActive] = useState(true);
  const [variables, setVariables] = useState<VariableRow[]>([]);
  const [structureText, setStructureText] = useState("");
  const [saving, setSaving] = useState(false);
  const [generateOpen, setGenerateOpen] = useState(false);

  useEffect(() => {
    setCanRestore(["doc_engineer", "admin"].includes(currentUser()?.role || ""));
  }, []);

  function loadTemplate() {
    return api.get<TemplateItem>(`/templates/${id}`).then((data) => {
      setTemplate(data);
      setName(data.name);
      setDescription(data.description);
      setActive(data.is_active);
      setVariables(
        data.variables.map((variable) => ({
          name: variable.name,
          label: variable.label || variable.name,
          required: Boolean(variable.required),
        })),
      );
      setStructureText(data.structure ? JSON.stringify(data.structure, null, 2) : "");
    });
  }

  useEffect(() => {
    loadTemplate().catch((err) => toast.push(err instanceof ApiError ? err.message : "加载失败", "error"));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  if (!template) {
    return (
      <div>
        <PageHeader title="模板详情" />
        <div className="p-7 text-sm text-muted-foreground">加载中…</div>
      </div>
    );
  }

  async function save() {
    let structure: Record<string, unknown> | undefined;
    if (template && template.type === "pdf") {
      if (!structureText.trim()) {
        toast.push("PDF 模板结构不能为空", "error");
        return;
      }
      try {
        structure = JSON.parse(structureText);
      } catch {
        toast.push("PDF 结构不是合法 JSON", "error");
        return;
      }
    }
    setSaving(true);
    try {
      const updated = await api.patch<TemplateItem>(`/templates/${id}`, {
        name,
        description,
        is_active: active,
        variables: variables.filter((variable) => variable.name.trim()),
        structure,
      });
      setTemplate(updated);
      toast.push("模板已保存（版本号已更新）", "success");
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "保存失败", "error");
    } finally {
      setSaving(false);
    }
  }

  function formatJson() {
    try {
      setStructureText(JSON.stringify(JSON.parse(structureText), null, 2));
      toast.push("已格式化", "success");
    } catch {
      toast.push("JSON 解析失败", "error");
    }
  }

  return (
    <div>
      <PageHeader
        title={template.name}
        description={`${TYPE_LABEL[template.type] || template.type} · v${template.version} · 已使用 ${template.used_count} 次 · ${formatDate(template.created_at)}`}
        actions={
          <>
            <Link href="/templates">
              <Button size="sm" variant="ghost">
                <ArrowLeft className="h-3.5 w-3.5" /> 返回
              </Button>
            </Link>
            <Button size="sm" variant="outline" onClick={() => void downloadFile(`/templates/${id}/preview`, "preview")}>
              <Eye className="h-3.5 w-3.5" /> 预览
            </Button>
            <Button size="sm" variant="outline" onClick={() => setGenerateOpen(true)} disabled={!active}>
              <Sparkles className="h-3.5 w-3.5" /> 生成文档
            </Button>
            <Button size="sm" onClick={() => void save()} loading={saving}>
              <Save className="h-3.5 w-3.5" /> 保存
            </Button>
          </>
        }
      />

      <div className="grid gap-5 p-7 xl:grid-cols-[1fr_1.1fr]">
        <div className="space-y-5">
          <Card>
            <CardHeader>
              <CardTitle>基本信息</CardTitle>
              <Badge tone={active ? "success" : "muted"}>{active ? "启用中" : "已停用"}</Badge>
            </CardHeader>
            <CardContent className="space-y-3">
              <Field label="模板名称">
                <Input value={name} onChange={(e) => setName(e.target.value)} />
              </Field>
              <Field label="模板说明">
                <Input value={description} onChange={(e) => setDescription(e.target.value)} />
              </Field>
              <div className="flex items-center gap-2">
                <input
                  id="active"
                  type="checkbox"
                  checked={active}
                  onChange={(e) => setActive(e.target.checked)}
                  className="h-4 w-4"
                />
                <Label htmlFor="active" className="font-normal">
                  启用该模板（停用后不可再生成）
                </Label>
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>变量定义</CardTitle>
              <span className="text-xs text-muted-foreground">写文件时使用 ${`\${name}`}</span>
            </CardHeader>
            <CardContent className="space-y-2">
              {variables.length === 0 ? (
                <p className="text-xs text-muted-foreground">无变量，可直接生成固定版式文档。</p>
              ) : (
                variables.map((variable, index) => (
                  <div key={index} className="flex items-center gap-2">
                    <Input
                      className="w-36 font-mono text-xs"
                      value={variable.name}
                      placeholder="变量名"
                      onChange={(e) =>
                        setVariables((prev) =>
                          prev.map((item, i) => (i === index ? { ...item, name: e.target.value } : item)),
                        )
                      }
                    />
                    <Input
                      className="flex-1 text-xs"
                      value={variable.label}
                      placeholder="显示标签"
                      onChange={(e) =>
                        setVariables((prev) =>
                          prev.map((item, i) => (i === index ? { ...item, label: e.target.value } : item)),
                        )
                      }
                    />
                    <label className="flex shrink-0 items-center gap-1 text-[11px] text-muted-foreground">
                      <input
                        type="checkbox"
                        checked={variable.required}
                        onChange={(e) =>
                          setVariables((prev) =>
                            prev.map((item, i) => (i === index ? { ...item, required: e.target.checked } : item)),
                          )
                        }
                      />
                      必填
                    </label>
                    <Button
                      size="icon"
                      variant="ghost"
                      onClick={() => setVariables((prev) => prev.filter((_, i) => i !== index))}
                    >
                      <Trash2 className="h-4 w-4 text-rose-500" />
                    </Button>
                  </div>
                ))
              )}
              <Button
                size="sm"
                variant="outline"
                onClick={() => setVariables((prev) => [...prev, { name: "", label: "", required: false }])}
              >
                <Plus className="h-3.5 w-3.5" /> 添加变量
              </Button>
            </CardContent>
          </Card>
        </div>

        <Card>
          <CardHeader>
            <CardTitle>{template.type === "pdf" ? "PDF 结构" : "模板源文件"}</CardTitle>
            {template.type === "pdf" ? (
              <Button size="sm" variant="ghost" onClick={formatJson}>
                格式化
              </Button>
            ) : (
              <Button
                size="sm"
                variant="outline"
                onClick={() => void downloadFile(`/templates/${id}/download`, template.name)}
              >
                下载源文件
              </Button>
            )}
          </CardHeader>
          <CardContent>
            {template.type === "pdf" ? (
              <Textarea
                className="min-h-[520px] font-mono text-xs leading-relaxed"
                value={structureText}
                onChange={(e) => setStructureText(e.target.value)}
              />
            ) : (
              <div className="space-y-3 text-xs leading-relaxed text-muted-foreground">
                <p>变量模板由源文件渲染，编辑变量后点击右上角「保存」即可生效，版本号自动 +1。</p>
                <p>
                  Word 支持 docxtpl 语法：段落写 {"{{ var }}"} 或 {"${var}"}；表格单元格同样生效。
                </p>
                <p>Excel 在单元格内写 {"${var}"}，纯数字结果会自动还原为数值类型，便于继续计算。</p>
                <p>PDF 模板不走源文件，使用右侧结构化 blocks 直接生成（可用「预览」验证版式）。</p>
              </div>
            )}
          </CardContent>
        </Card>
      </div>

      <div className="px-7 pb-7">
        <TemplateVersionsPanel
          templateId={id}
          currentVersion={template.version}
          canRestore={canRestore}
          onRestored={() => {
            void loadTemplate();
          }}
        />
      </div>

      <GenerateTemplateDialog template={template} open={generateOpen} onClose={() => setGenerateOpen(false)} />
    </div>
  );
}
