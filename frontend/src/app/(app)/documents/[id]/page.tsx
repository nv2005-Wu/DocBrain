"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { ArrowLeft, Download, FileSpreadsheet, FileText, RefreshCw, Trash2 } from "lucide-react";
import { PageHeader } from "@/components/app-shell";
import { Badge, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { DocumentResult } from "@/components/document-result";
import { DocumentVersionsPanel } from "@/components/document-versions";
import { RunPanel } from "@/components/run-panel";
import { useToast } from "@/components/ui/toast";
import { ApiError, api, downloadFile, fetchBlobUrl } from "@/lib/api";
import type { DocumentDetail, Page, PipelineRun, TaskItem } from "@/lib/types";
import { STATUS_LABEL, STATUS_TONE, formatBytes, formatDate } from "@/lib/utils";

export default function DocumentDetailPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const router = useRouter();
  const toast = useToast();
  const [doc, setDoc] = useState<DocumentDetail | null>(null);
  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [latestRunId, setLatestRunId] = useState<string | null>(null);
  const [tab, setTab] = useState("overview");
  const [textMode, setTextMode] = useState<"parsed" | "ocr">("parsed");
  const [previewUrl, setPreviewUrl] = useState("");
  const [ocrDraft, setOcrDraft] = useState("");
  const [saving, setSaving] = useState(false);
  const polling = useRef<number | null>(null);

  async function load() {
    try {
      const [detail, taskPage, runPage] = await Promise.all([
        api.get<DocumentDetail>(`/documents/${id}`),
        api.get<Page<TaskItem>>(`/tasks?document_id=${id}&size=20`),
        api.get<Page<PipelineRun>>(`/runs?document_id=${id}&size=1`).catch(() => null),
      ]);
      setDoc(detail);
      setTasks(taskPage.items);
      setLatestRunId(runPage?.items[0]?.id || null);
      setOcrDraft((prev) => (prev && prev !== detail.ocr_text ? prev : detail.ocr_text || ""));
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "加载失败", "error");
    }
  }

  useEffect(() => {
    void load();
    return () => {
      if (polling.current) window.clearInterval(polling.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  useEffect(() => {
    if (polling.current) {
      window.clearInterval(polling.current);
      polling.current = null;
    }
    if (doc && (doc.status === "pending" || doc.status === "processing")) {
      polling.current = window.setInterval(() => void load(), 2000);
    }
  }, [doc?.status, id]);

  useEffect(() => {
    let active = true;
    let url = "";
    if (doc && (doc.file_type === "pdf" || doc.file_type === "image")) {
      fetchBlobUrl(`/documents/${id}/content`)
        .then((objectUrl) => {
          if (!active) {
            URL.revokeObjectURL(objectUrl);
            return;
          }
          url = objectUrl;
          setPreviewUrl(objectUrl);
        })
        .catch(() => active && setPreviewUrl(""));
    } else {
      setPreviewUrl("");
    }
    return () => {
      active = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [doc?.file_type, id]);

  const runningTask = useMemo(
    () => tasks.find((task) => task.status === "running" || task.status === "pending"),
    [tasks],
  );

  if (!doc) {
    return (
      <div>
        <PageHeader title="文档详情" />
        <div className="p-7 text-sm text-muted-foreground">加载中…</div>
      </div>
    );
  }

  const meta = (doc.meta || {}) as Record<string, unknown>;
  const cost = (meta.cost || {}) as Record<string, number | string>;
  const warnings = (meta.warnings as string[] | undefined) || [];

  async function saveOcr() {
    setSaving(true);
    try {
      const updated = await api.patch<DocumentDetail>(`/documents/${id}`, { ocr_text: ocrDraft });
      setDoc((prev) => (prev ? { ...prev, ocr_text: updated.ocr_text } : updated));
      toast.push("OCR 文本已保存", "success");
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "保存失败", "error");
    } finally {
      setSaving(false);
    }
  }

  async function reprocess() {
    try {
      await api.post(`/documents/${id}/reprocess`);
      toast.push("已重新提交处理", "success");
      await load();
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "提交失败", "error");
    }
  }

  async function remove() {
    if (!window.confirm("确认删除该文档？")) return;
    try {
      await api.del(`/documents/${id}`);
      toast.push("已删除", "success");
      router.replace("/documents");
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "删除失败", "error");
    }
  }

  const infoRows: Array<[string, string]> = [
    ["文档分类", doc.doc_class || "—"],
    ["分类置信度", meta.class_confidence ? `${(Number(meta.class_confidence) * 100).toFixed(0)}%` : "—"],
    ["OCR 引擎", String(meta.ocr_engine || "未启用")],
    ["OCR 置信度", meta.ocr_confidence ? `${(Number(meta.ocr_confidence) * 100).toFixed(1)}%` : "—"],
    ["表格数量", String(doc.tables.length)],
    ["实体数量", String(doc.entities.length)],
  ];

  return (
    <div>
      <PageHeader
        title={doc.filename}
        description={`${doc.file_type.toUpperCase()} · ${doc.page_count} 页 · ${formatBytes(doc.file_size)} · 上传于 ${formatDate(doc.created_at)}`}
        actions={
          <>
            <Link href="/documents">
              <Button size="sm" variant="ghost">
                <ArrowLeft className="h-3.5 w-3.5" /> 返回
              </Button>
            </Link>
            <Button size="sm" variant="outline" onClick={() => void reprocess()}>
              <RefreshCw className="h-3.5 w-3.5" /> 重新处理
            </Button>
            <Button size="sm" variant="outline" onClick={() => void downloadFile(`/documents/${id}/download`, doc.filename)}>
              <Download className="h-3.5 w-3.5" /> 原文件
            </Button>
            <Button size="sm" variant="outline" onClick={() => void downloadFile(`/documents/${id}/export?format=json`)}>
              <FileText className="h-3.5 w-3.5" /> JSON
            </Button>
            <Button size="sm" variant="outline" onClick={() => void downloadFile(`/documents/${id}/export?format=xlsx`)}>
              <FileSpreadsheet className="h-3.5 w-3.5" /> Excel
            </Button>
            <Button size="sm" variant="destructive" onClick={() => void remove()}>
              <Trash2 className="h-3.5 w-3.5" />
            </Button>
          </>
        }
      />

      <div className="space-y-5 p-7">
        {(doc.status === "pending" || doc.status === "processing") && (
          <Card className="p-4">
            <div className="flex items-center justify-between text-xs">
              <span className="font-medium">处理中 · {STATUS_LABEL[doc.status]}</span>
              <span className="tabular-nums text-muted-foreground">{runningTask?.progress ?? 0}%</span>
            </div>
            <Progress className="mt-2" value={runningTask?.progress ?? 0} />
            {runningTask?.error_message ? (
              <p className="mt-2 text-xs text-rose-600">{runningTask.error_message}</p>
            ) : null}
          </Card>
        )}

        {latestRunId ? (
          <RunPanel
            runId={latestRunId}
            title="最近一次执行"
            showLink
            showEvents
            onChanged={() => void load()}
          />
        ) : null}

        <div className="grid gap-5 xl:grid-cols-[1.15fr_1fr]">
          <Card className="overflow-hidden">
            <CardHeader>
              <CardTitle>文档预览</CardTitle>
              <span className={`rounded-md border px-2 py-0.5 text-xs ${STATUS_TONE[doc.status] || ""}`}>
                {STATUS_LABEL[doc.status] || doc.status}
              </span>
            </CardHeader>
            <CardContent className="bg-secondary/20 p-0">
              {previewUrl ? (
                <iframe src={previewUrl} className="h-[560px] w-full" title="文档预览" />
              ) : (
                <div className="p-6 text-xs leading-relaxed text-muted-foreground">
                  该格式暂不支持在线预览（Word / Excel 请下载原文件）；结构化结果可在下方各标签页查看。
                </div>
              )}
            </CardContent>
          </Card>

          <div className="space-y-5">
            <Card>
              <CardHeader>
                <CardTitle>识别信息</CardTitle>
              </CardHeader>
              <CardContent className="grid grid-cols-2 gap-x-4 gap-y-3">
                {infoRows.map(([label, value]) => (
                  <div key={label}>
                    <p className="text-xs text-muted-foreground">{label}</p>
                    <p className="mt-0.5 text-sm font-medium">{value}</p>
                  </div>
                ))}
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle>处理成本</CardTitle>
                <span className="text-[11px] text-muted-foreground">CM-01 按页计费</span>
              </CardHeader>
              <CardContent className="space-y-2 text-sm">
                <div className="flex justify-between">
                  <span className="text-muted-foreground">总成本</span>
                  <span className="font-semibold tabular-nums">¥{Number(cost.total_cost ?? 0).toFixed(4)}</span>
                </div>
                <div className="flex justify-between text-xs">
                  <span className="text-muted-foreground">文本解析</span>
                  <span className="tabular-nums">¥{Number(cost.text_cost ?? 0).toFixed(4)}</span>
                </div>
                <div className="flex justify-between text-xs">
                  <span className="text-muted-foreground">OCR 推理</span>
                  <span className="tabular-nums">¥{Number(cost.ocr_cost ?? 0).toFixed(4)}</span>
                </div>
                <div className="flex justify-between text-xs">
                  <span className="text-muted-foreground">处理耗时</span>
                  <span className="tabular-nums">{Math.round(Number(cost.duration_ms ?? 0))} ms</span>
                </div>
                {cost.suggestion ? (
                  <p className="rounded-md bg-secondary/60 p-2 text-[11px] text-muted-foreground">{cost.suggestion}</p>
                ) : null}
              </CardContent>
            </Card>

            {warnings.length ? (
              <Card>
                <CardHeader>
                  <CardTitle>处理提示</CardTitle>
                  <Badge tone="warning">{warnings.length}</Badge>
                </CardHeader>
                <CardContent className="space-y-1 text-xs text-muted-foreground">
                  {warnings.slice(0, 8).map((warning, index) => (
                    <p key={index}>· {warning}</p>
                  ))}
                </CardContent>
              </Card>
            ) : null}
          </div>
        </div>

        <DocumentResult
          doc={doc}
          tasks={tasks}
          tab={tab}
          onTabChange={setTab}
          textMode={textMode}
          onTextModeChange={setTextMode}
          ocrDraft={ocrDraft}
          onOcrDraftChange={setOcrDraft}
          onSaveOcr={() => void saveOcr()}
          saving={saving}
        />

        <DocumentVersionsPanel key={doc.processed_at || doc.status} documentId={id} />
      </div>
    </div>
  );
}
