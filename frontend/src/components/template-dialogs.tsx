"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field, Input, Label, Select, Textarea } from "@/components/ui/field";
import { useToast } from "@/components/ui/toast";
import { ApiError, api } from "@/lib/api";
import type { DocumentItem, Page, TemplateItem } from "@/lib/types";

export function CreateTemplateDialog({
  open,
  onClose,
  onCreated,
}: {
  open: boolean;
  onClose: () => void;
  onCreated: () => void;
}) {
  const toast = useToast();
  const [name, setName] = useState("");
  const [type, setType] = useState("word");
  const [description, setDescription] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [structure, setStructure] = useState(
    JSON.stringify(
      {
        title: "合同通知书",
        blocks: [
          { type: "h2", text: "一、基本信息" },
          { type: "paragraph", text: "甲方：${company}，乙方：${counterparty}。" },
          { type: "paragraph", text: "签署日期：${date}" },
        ],
        footer: "本文件由 DocBrain 自动生成",
      },
      null,
      2,
    ),
  );
  const [variables, setVariables] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit() {
    if (!name.trim()) {
      toast.push("请填写模板名称", "error");
      return;
    }
    if (type !== "pdf" && !file) {
      toast.push("请上传模板文件（Word .docx / Excel .xlsx）", "error");
      return;
    }
    setBusy(true);
    try {
      const form = new FormData();
      form.append("name", name.trim());
      form.append("type", type);
      form.append("description", description);
      if (type === "pdf") {
        try {
          JSON.parse(structure);
        } catch {
          toast.push("PDF 结构不是合法 JSON", "error");
          setBusy(false);
          return;
        }
        form.append("structure", structure);
      }
      if (variables.trim()) {
        try {
          JSON.parse(variables);
        } catch {
          toast.push("变量定义不是合法 JSON", "error");
          setBusy(false);
          return;
        }
        form.append("variables", variables);
      }
      if (file) form.append("file", file);
      await api.post<TemplateItem>("/templates", form);
      toast.push("模板创建成功", "success");
      setName("");
      setDescription("");
      setFile(null);
      onCreated();
      onClose();
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "创建失败", "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="新建模板"
      description="Word / Excel 上传源文件自动识别 ${变量}；PDF 模板用结构化 blocks 描述"
      width="max-w-2xl"
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            取消
          </Button>
          <Button onClick={() => void submit()} loading={busy}>
            创建
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="模板名称">
            <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="如：采购合同模板" />
          </Field>
          <Field label="模板类型">
            <Select value={type} onChange={(e) => setType(e.target.value)}>
              <option value="word">Word（.docx）</option>
              <option value="excel">Excel（.xlsx）</option>
              <option value="pdf">PDF（结构描述）</option>
            </Select>
          </Field>
        </div>
        <Field label="模板说明">
          <Input value={description} onChange={(e) => setDescription(e.target.value)} placeholder="一句话说明用途" />
        </Field>

        {type === "pdf" ? (
          <Field label="PDF 结构（JSON）" hint="支持 title / blocks(paragraph|h2|table|spacer) / footer，变量写 ${name}">
            <Textarea
              className="min-h-[220px] font-mono text-xs"
              value={structure}
              onChange={(e) => setStructure(e.target.value)}
            />
          </Field>
        ) : (
          <div className="space-y-1.5">
            <Label>模板文件（≤10MB）</Label>
            <input
              type="file"
              accept={type === "word" ? ".docx" : ".xlsx"}
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              className="block w-full rounded-lg border bg-card px-3 py-2 text-sm"
            />
            <p className="text-[11px] text-muted-foreground">
              Word 使用 docxtpl 语法（{`{{ var }}`} 也可识别）；Excel 在单元格写 ${`\${var}`}，数字会自动还原类型。
            </p>
          </div>
        )}

        <Field label="自定义变量定义（可选，JSON 数组）" hint="留空则由系统从文件自动识别">
          <Textarea
            className="min-h-[90px] font-mono text-xs"
            placeholder='[{"name":"company","label":"公司名称","required":true}]'
            value={variables}
            onChange={(e) => setVariables(e.target.value)}
          />
        </Field>
      </div>
    </Dialog>
  );
}

export function GenerateTemplateDialog({
  template,
  open,
  onClose,
}: {
  template: TemplateItem | null;
  open: boolean;
  onClose: () => void;
}) {
  const toast = useToast();
  const [values, setValues] = useState<Record<string, string>>({});
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [documentId, setDocumentId] = useState("");
  const [filename, setFilename] = useState("");
  const [busy, setBusy] = useState(false);

  if (!template) return null;

  async function loadDocuments() {
    try {
      const data = await api.get<Page<DocumentItem>>("/documents?size=50&status=done");
      setDocuments(data.items);
    } catch {
      setDocuments([]);
    }
  }

  async function submit() {
    if (!template) return;
    setBusy(true);
    try {
      const result = await api.post<{ task_id: string }>(`/templates/${template.id}/generate`, {
        data: values,
        document_id: documentId || null,
        filename: filename || null,
      });
      toast.push("生成任务已提交，可在任务中心下载结果", "success");
      window.setTimeout(() => {
        window.location.href = `/tasks?task=${result.task_id}`;
      }, 700);
      onClose();
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "提交失败", "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={`生成文档 · ${template.name}`}
      description="填写变量后提交生成任务，结果在任务中心下载"
      width="max-w-xl"
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            取消
          </Button>
          <Button onClick={() => void submit()} loading={busy}>
            提交生成
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        {template.variables.length ? (
          <div className="grid gap-3 sm:grid-cols-2">
            {template.variables.map((variable) => (
              <Field key={variable.name} label={`${variable.label || variable.name}${variable.required ? " *" : ""}`}>
                <Input
                  value={values[variable.name] ?? ""}
                  onChange={(e) => setValues((prev) => ({ ...prev, [variable.name]: e.target.value }))}
                  placeholder={"${" + variable.name + "}"}
                />
              </Field>
            ))}
          </div>
        ) : (
          <p className="rounded-lg bg-secondary/60 px-3 py-2 text-xs text-muted-foreground">
            该模板未识别到变量，可直接生成固定版式文档。
          </p>
        )}
        <Field label="关联源文档（可选）" hint="用于任务归属与审计；不选则关联最近上传的文档">
          <Select
            value={documentId}
            onChange={(e) => setDocumentId(e.target.value)}
            onFocus={() => void loadDocuments()}
          >
            <option value="">不关联</option>
            {documents.map((doc) => (
              <option key={doc.id} value={doc.id}>
                {doc.filename}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="输出文件名（可选）">
          <Input value={filename} onChange={(e) => setFilename(e.target.value)} placeholder="如：采购合同-2026" />
        </Field>
      </div>
    </Dialog>
  );
}
