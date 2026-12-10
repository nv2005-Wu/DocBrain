"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field, Input, Select } from "@/components/ui/field";
import { useToast } from "@/components/ui/toast";
import { ApiError, api } from "@/lib/api";
import type { DocumentItem, Page, WorkflowItem } from "@/lib/types";

const PRESET_STEPS = [
  { id: "s1", type: "parse", name: "解析文档", config: {} },
  { id: "s2", type: "ocr", name: "OCR 识别", config: {} },
  { id: "s3", type: "extract", name: "信息提取", config: {} },
];

export function CreateWorkflowDialog({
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
  const [description, setDescription] = useState("");
  const [preset, setPreset] = useState("full");
  const [busy, setBusy] = useState(false);

  async function submit() {
    if (!name.trim()) {
      toast.push("请填写工作流名称", "error");
      return;
    }
    const steps = preset === "parse" ? PRESET_STEPS.slice(0, 1) : preset === "parse_ocr" ? PRESET_STEPS.slice(0, 2) : PRESET_STEPS;
    setBusy(true);
    try {
      const created = await api.post<WorkflowItem>("/workflows", { name: name.trim(), description, steps });
      toast.push("工作流已创建，可继续编排步骤", "success");
      onCreated();
      onClose();
      window.location.href = `/workflows/${created.id}`;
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
      title="新建工作流"
      description="创建工作流后进入编排页拖拽调整步骤顺序"
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            取消
          </Button>
          <Button onClick={() => void submit()} loading={busy}>
            创建并编排
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <Field label="工作流名称">
          <Input value={name} onChange={(event) => setName(event.target.value)} placeholder="如：合同自动归档流程" />
        </Field>
        <Field label="说明">
          <Input
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            placeholder="一句话描述用途"
          />
        </Field>
        <Field label="初始步骤">
          <Select value={preset} onChange={(event) => setPreset(event.target.value)}>
            <option value="full">解析 → OCR → 信息提取</option>
            <option value="parse_ocr">解析 → OCR</option>
            <option value="parse">仅解析</option>
          </Select>
        </Field>
      </div>
    </Dialog>
  );
}

export function RunWorkflowDialog({
  workflow,
  open,
  onClose,
}: {
  workflow: WorkflowItem | null;
  open: boolean;
  onClose: () => void;
}) {
  const toast = useToast();
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [documentId, setDocumentId] = useState("");
  const [priority, setPriority] = useState("5");
  const [busy, setBusy] = useState(false);

  if (!workflow) return null;

  async function loadDocuments() {
    try {
      const data = await api.get<Page<DocumentItem>>("/documents?size=50");
      setDocuments(data.items);
    } catch {
      setDocuments([]);
    }
  }

  async function submit() {
    if (!workflow) return;
    if (!documentId) {
      toast.push("请选择要处理的文档", "error");
      return;
    }
    setBusy(true);
    try {
      const result = await api.post<{ run_id: string; pipeline_run_id?: string }>(`/workflows/${workflow.id}/run`, {
        document_id: documentId,
        priority: Number(priority),
      });
      toast.push("工作流已开始执行", "success");
      onClose();
      window.location.href = result.pipeline_run_id
        ? `/runs/${result.pipeline_run_id}`
        : `/workflows/${workflow.id}?run=${result.run_id}`;
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "启动失败", "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={`运行 · ${workflow.name}`}
      description="选择待处理文档，按编排顺序执行"
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            取消
          </Button>
          <Button onClick={() => void submit()} loading={busy}>
            开始运行
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <Field label="待处理文档">
          <Select value={documentId} onChange={(event) => setDocumentId(event.target.value)} onFocus={() => void loadDocuments()}>
            <option value="">选择文档…</option>
            {documents.map((doc) => (
              <option key={doc.id} value={doc.id}>
                {doc.filename}（{doc.status}）
              </option>
            ))}
          </Select>
        </Field>
        <Field label="任务优先级">
          <Select value={priority} onChange={(event) => setPriority(event.target.value)}>
            <option value="2">高</option>
            <option value="5">普通</option>
            <option value="8">低</option>
          </Select>
        </Field>
      </div>
    </Dialog>
  );
}
