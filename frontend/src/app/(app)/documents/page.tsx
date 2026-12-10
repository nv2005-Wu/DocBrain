"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  Download,
  Eye,
  FileUp,
  RefreshCw,
  Search,
  Trash2,
  UploadCloud,
} from "lucide-react";
import { PageHeader } from "@/components/app-shell";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field, Input, Label, Select } from "@/components/ui/field";
import { EmptyState, Skeleton, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Badge } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { useToast } from "@/components/ui/toast";
import { ApiError, api, downloadFile } from "@/lib/api";
import type { DocumentItem, Page, UploadResult } from "@/lib/types";
import { STATUS_LABEL, STATUS_TONE, formatBytes, formatDate } from "@/lib/utils";

const PAGE_SIZE = 10;

export default function DocumentsPage() {
  const toast = useToast();
  const [items, setItems] = useState<DocumentItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [keyword, setKeyword] = useState("");
  const [status, setStatus] = useState("");
  const [loading, setLoading] = useState(true);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [files, setFiles] = useState<File[]>([]);
  const [autoProcess, setAutoProcess] = useState(true);
  const [priority, setPriority] = useState("5");
  const [uploading, setUploading] = useState(false);
  const [progress, setProgress] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams({ page: String(page), size: String(PAGE_SIZE) });
      if (keyword.trim()) params.set("q", keyword.trim());
      if (status) params.set("status", status);
      const data = await api.get<Page<DocumentItem>>(`/documents?${params.toString()}`);
      setItems(data.items);
      setTotal(data.total);
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "加载失败", "error");
    } finally {
      setLoading(false);
    }
  }, [page, keyword, status, toast]);

  useEffect(() => {
    void load();
  }, [load]);

  function addFiles(list: FileList | null) {
    if (!list) return;
    setFiles((prev) => [...prev, ...Array.from(list)].slice(0, 20));
  }

  async function submitUpload() {
    if (!files.length) {
      toast.push("请先选择文件", "error");
      return;
    }
    setUploading(true);
    setProgress(5);
    try {
      const form = new FormData();
      files.forEach((file) => form.append("files", file));
      form.append("auto_process", String(autoProcess));
      form.append("priority", priority);
      const timer = window.setInterval(() => setProgress((p) => Math.min(90, p + 6)), 350);
      const result = await api.post<UploadResult>("/documents/upload-batch", form);
      window.clearInterval(timer);
      setProgress(100);
      toast.push(`已接收 ${result.accepted} 个文件${result.rejected ? `，拒绝 ${result.rejected} 个` : ""}`, "success");
      result.items
        .filter((item) => item.status === "rejected")
        .forEach((item) => toast.push(`${item.filename}：${item.message}`, "error"));
      setFiles([]);
      setUploadOpen(false);
      setPage(1);
      await load();
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "上传失败", "error");
    } finally {
      setUploading(false);
      setTimeout(() => setProgress(0), 800);
    }
  }

  async function remove(id: string) {
    if (!window.confirm("确认删除该文档？软删除后 7 天自动物理清理。")) return;
    try {
      await api.del(`/documents/${id}`);
      toast.push("已删除", "success");
      await load();
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "删除失败", "error");
    }
  }

  async function reprocess(id: string) {
    try {
      await api.post(`/documents/${id}/reprocess?priority=${priority}`);
      toast.push("已重新提交处理", "success");
      await load();
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "重试失败", "error");
    }
  }

  async function exportDoc(id: string, format: string) {
    try {
      await downloadFile(`/documents/${id}/export?format=${format}`, `document.${format}`);
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "导出失败", "error");
    }
  }

  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <div>
      <PageHeader
        title="文档"
        description="上传、解析、识别与结构化导出，支持批量处理"
        actions={
          <Button size="sm" onClick={() => setUploadOpen(true)}>
            <FileUp className="h-3.5 w-3.5" /> 上传文档
          </Button>
        }
      />

      <div className="space-y-4 p-7">
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
          <div className="relative flex-1">
            <Search className="absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
            <Input
              className="pl-9"
              placeholder="按文件名搜索"
              value={keyword}
              onChange={(e) => {
                setKeyword(e.target.value);
                setPage(1);
              }}
            />
          </div>
          <Select
            className="sm:w-40"
            value={status}
            onChange={(e) => {
              setStatus(e.target.value);
              setPage(1);
            }}
          >
            <option value="">全部状态</option>
            <option value="pending">排队中</option>
            <option value="processing">处理中</option>
            <option value="done">已完成</option>
            <option value="failed">失败</option>
          </Select>
          <Button variant="outline" size="sm" onClick={() => void load()}>
            <RefreshCw className="h-3.5 w-3.5" /> 刷新
          </Button>
        </div>

        <Card className="overflow-hidden">
          {loading ? (
            <div className="space-y-2 p-5">
              {[0, 1, 2, 3].map((i) => (
                <Skeleton key={i} className="h-10 w-full" />
              ))}
            </div>
          ) : items.length === 0 ? (
            <EmptyState
              title="暂无文档"
              description="支持 PDF / DOCX / XLSX / JPG / PNG / BMP / TIFF，单文件不超过 50MB。"
              action={
                <Button size="sm" className="mt-2" onClick={() => setUploadOpen(true)}>
                  上传第一份文档
                </Button>
              }
            />
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>文件名</TableHead>
                  <TableHead className="w-24">类型</TableHead>
                  <TableHead className="w-20">页数</TableHead>
                  <TableHead className="w-28">分类</TableHead>
                  <TableHead className="w-24">大小</TableHead>
                  <TableHead className="w-28">状态</TableHead>
                  <TableHead className="w-44">创建时间</TableHead>
                  <TableHead className="w-40 text-right">操作</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {items.map((doc) => (
                  <TableRow key={doc.id}>
                    <TableCell>
                      <Link href={`/documents/${doc.id}`} className="font-medium hover:underline">
                        {doc.filename}
                      </Link>
                      {doc.tags.length ? (
                        <div className="mt-1 flex flex-wrap gap-1">
                          {doc.tags.map((tag) => (
                            <Badge key={tag} tone="muted">
                              {tag}
                            </Badge>
                          ))}
                        </div>
                      ) : null}
                    </TableCell>
                    <TableCell className="text-xs uppercase text-muted-foreground">{doc.file_type}</TableCell>
                    <TableCell className="tabular-nums">{doc.page_count}</TableCell>
                    <TableCell className="text-xs">{doc.doc_class || "—"}</TableCell>
                    <TableCell className="text-xs tabular-nums">{formatBytes(doc.file_size)}</TableCell>
                    <TableCell>
                      <span className={`rounded-md border px-2 py-0.5 text-xs ${STATUS_TONE[doc.status] || ""}`}>
                        {STATUS_LABEL[doc.status] || doc.status}
                      </span>
                    </TableCell>
                    <TableCell className="text-xs text-muted-foreground">{formatDate(doc.created_at)}</TableCell>
                    <TableCell>
                      <div className="flex items-center justify-end gap-1">
                        <Button
                          variant="ghost"
                          size="icon"
                          title="详情"
                          onClick={() => (window.location.href = `/documents/${doc.id}`)}
                        >
                          <Eye className="h-4 w-4" />
                        </Button>
                        <Button variant="ghost" size="icon" title="重试" onClick={() => void reprocess(doc.id)}>
                          <RefreshCw className="h-4 w-4" />
                        </Button>
                        <Button variant="ghost" size="icon" title="导出 JSON" onClick={() => void exportDoc(doc.id, "json")}>
                          <Download className="h-4 w-4" />
                        </Button>
                        <Button variant="ghost" size="icon" title="删除" onClick={() => void remove(doc.id)}>
                          <Trash2 className="h-4 w-4 text-rose-500" />
                        </Button>
                      </div>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </Card>

        <div className="flex items-center justify-between text-xs text-muted-foreground">
          <span>
            共 {total} 条 · 第 {page}/{pages} 页
          </span>
          <div className="flex gap-2">
            <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
              上一页
            </Button>
            <Button variant="outline" size="sm" disabled={page >= pages} onClick={() => setPage((p) => p + 1)}>
              下一页
            </Button>
          </div>
        </div>
      </div>

      <Dialog
        open={uploadOpen}
        onClose={() => setUploadOpen(false)}
        title="上传文档"
        description="支持多选批量上传，自动触发解析 / OCR / 抽取流水线"
        width="max-w-2xl"
        footer={
          <>
            <Button variant="outline" onClick={() => setUploadOpen(false)}>
              取消
            </Button>
            <Button onClick={() => void submitUpload()} loading={uploading}>
              开始上传
            </Button>
          </>
        }
      >
        <div className="space-y-4">
          <div
            className="flex cursor-pointer flex-col items-center gap-2 rounded-xl border-2 border-dashed bg-secondary/30 px-6 py-8 text-center transition-colors hover:border-primary/60"
            onClick={() => inputRef.current?.click()}
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              addFiles(e.dataTransfer.files);
            }}
          >
            <UploadCloud className="h-7 w-7 text-primary" />
            <p className="text-sm font-medium">点击或拖拽文件到此处</p>
            <p className="text-xs text-muted-foreground">
              PDF / DOCX / XLSX / JPG / PNG / BMP / TIFF，单文件 ≤ 50MB，最多 20 个
            </p>
            <input
              ref={inputRef}
              type="file"
              multiple
              className="hidden"
              accept=".pdf,.docx,.xlsx,.jpg,.jpeg,.png,.bmp,.tif,.tiff"
              onChange={(e) => addFiles(e.target.files)}
            />
          </div>

          {files.length ? (
            <ul className="divide-y rounded-lg border">
              {files.map((file, index) => (
                <li key={`${file.name}-${index}`} className="flex items-center justify-between px-3 py-2 text-sm">
                  <span className="truncate">{file.name}</span>
                  <span className="ml-3 shrink-0 text-xs text-muted-foreground">{formatBytes(file.size)}</span>
                  <button
                    className="ml-2 text-xs text-rose-500 hover:underline"
                    onClick={() => setFiles((prev) => prev.filter((_, i) => i !== index))}
                  >
                    移除
                  </button>
                </li>
              ))}
            </ul>
          ) : null}

          {progress > 0 ? <Progress value={progress} showLabel label="上传中" /> : null}

          <div className="grid gap-3 sm:grid-cols-2">
            <div className="flex items-center gap-2 rounded-lg border px-3 py-2">
              <input
                id="auto"
                type="checkbox"
                checked={autoProcess}
                onChange={(e) => setAutoProcess(e.target.checked)}
                className="h-4 w-4"
              />
              <Label htmlFor="auto" className="text-xs font-normal">
                上传后立即处理
              </Label>
            </div>
            <Field label="任务优先级">
              <Select value={priority} onChange={(e) => setPriority(e.target.value)}>
                <option value="2">高（P0-P3）</option>
                <option value="5">普通（P4-P6）</option>
                <option value="8">低（P7-P9）</option>
              </Select>
            </Field>
          </div>
        </div>
      </Dialog>
    </div>
  );
}
