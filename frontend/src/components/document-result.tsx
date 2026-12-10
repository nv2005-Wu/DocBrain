"use client";

import { Download, RefreshCw, Save } from "lucide-react";
import { Badge, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Tabs } from "@/components/ui/progress";
import { EmptyState, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Textarea } from "@/components/ui/field";
import { downloadFile } from "@/lib/api";
import type { DocumentDetail, TaskItem } from "@/lib/types";
import { STATUS_LABEL, STATUS_TONE, formatDate } from "@/lib/utils";

const TABS = [
  { value: "overview", label: "概览" },
  { value: "text", label: "文本" },
  { value: "entities", label: "实体" },
  { value: "tables", label: "表格" },
  { value: "layout", label: "版面" },
  { value: "tasks", label: "任务" },
];

export function DocumentResult({
  doc,
  tasks,
  tab,
  onTabChange,
  textMode,
  onTextModeChange,
  ocrDraft,
  onOcrDraftChange,
  onSaveOcr,
  saving,
}: {
  doc: DocumentDetail;
  tasks: TaskItem[];
  tab: string;
  onTabChange: (value: string) => void;
  textMode: "parsed" | "ocr";
  onTextModeChange: (value: "parsed" | "ocr") => void;
  ocrDraft: string;
  onOcrDraftChange: (value: string) => void;
  onSaveOcr: () => void;
  saving: boolean;
}) {
  const meta = doc.meta || {};
  const keywords = (meta.keywords as Array<{ word: string; weight: number }> | undefined) || [];
  const fields = (meta.fields as Record<string, string> | undefined) || {};

  return (
    <Card>
      <CardHeader className="flex-col items-start gap-3 sm:flex-row sm:items-center sm:justify-between">
        <CardTitle>结构化结果</CardTitle>
        <Tabs value={tab} onChange={onTabChange} items={TABS} />
      </CardHeader>
      <CardContent>
        {tab === "overview" && (
          <div className="space-y-5">
            <div>
              <p className="text-xs font-medium text-muted-foreground">摘要（IE-04）</p>
              <p className="mt-1.5 text-sm leading-relaxed">{String(meta.summary || "暂无摘要")}</p>
            </div>
            <div>
              <p className="text-xs font-medium text-muted-foreground">关键词</p>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {keywords.length ? (
                  keywords.map((keyword) => (
                    <Badge key={keyword.word} tone="muted">
                      {keyword.word} · {keyword.weight}
                    </Badge>
                  ))
                ) : (
                  <span className="text-xs text-muted-foreground">无</span>
                )}
              </div>
            </div>
            <div>
              <p className="text-xs font-medium text-muted-foreground">关键字段</p>
              {Object.keys(fields).length ? (
                <div className="mt-2 grid gap-2 sm:grid-cols-2">
                  {Object.entries(fields).map(([key, value]) => (
                    <div key={key} className="rounded-lg border bg-secondary/30 px-3 py-2">
                      <p className="text-[11px] text-muted-foreground">{key}</p>
                      <p className="mt-0.5 break-all text-sm font-medium">{value}</p>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="mt-1 text-xs text-muted-foreground">未抽取到规则字段</p>
              )}
            </div>
          </div>
        )}

        {tab === "text" && (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2">
              <Tabs
                value={textMode}
                onChange={(value) => onTextModeChange(value as "parsed" | "ocr")}
                items={[
                  { value: "parsed", label: "解析文本" },
                  { value: "ocr", label: "OCR 文本" },
                ]}
              />
              {textMode === "ocr" ? (
                <Button size="sm" variant="outline" onClick={onSaveOcr} loading={saving}>
                  <Save className="h-3.5 w-3.5" /> 保存修正
                </Button>
              ) : null}
              <Button
                size="sm"
                variant="outline"
                className="ml-auto"
                onClick={() => void downloadFile(`/documents/${doc.id}/export?format=csv`, "entities.csv")}
              >
                <Download className="h-3.5 w-3.5" /> 导出 CSV
              </Button>
            </div>
            {textMode === "parsed" ? (
              <Textarea
                readOnly
                className="min-h-[420px] font-mono text-xs leading-relaxed"
                value={doc.parsed_text || "（无文本层）"}
              />
            ) : (
              <>
                <Textarea
                  className="min-h-[420px] font-mono text-xs leading-relaxed"
                  value={ocrDraft}
                  onChange={(e) => onOcrDraftChange(e.target.value)}
                  placeholder="（未执行 OCR）"
                />
                <p className="text-[11px] text-muted-foreground">
                  OCR-03：人工修正后立即保存，修改内容写入审计日志，原文保留在任务记录中。
                </p>
              </>
            )}
          </div>
        )}

        {tab === "entities" && (
          <div>
            {doc.entities.length ? (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="w-32">类型</TableHead>
                    <TableHead>值</TableHead>
                    <TableHead className="w-24">置信度</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {doc.entities.map((entity, index) => (
                    <TableRow key={`${entity.type}-${index}`}>
                      <TableCell>
                        <Badge tone="default">{entity.type}</Badge>
                      </TableCell>
                      <TableCell className="break-all">{entity.value}</TableCell>
                      <TableCell className="tabular-nums text-xs text-muted-foreground">
                        {(entity.confidence * 100).toFixed(0)}%
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            ) : (
              <EmptyState title="未抽取出实体" description="检查文档是否为扫描件或文本层过少。" />
            )}
          </div>
        )}

        {tab === "tables" && (
          <div className="space-y-6">
            {doc.tables.length ? (
              doc.tables.map((table) => (
                <div key={table.index}>
                  <div className="mb-2 flex items-center gap-2 text-xs text-muted-foreground">
                    <Badge tone="muted">表格 {table.index}</Badge>
                    第 {table.page} 页 · {table.row_count} 行 × {table.col_count} 列 · {table.source === "ocr" ? "OCR 重建" : "原生解析"}
                  </div>
                  <Table>
                    <TableHeader>
                      <TableRow>
                        {table.headers.map((header, index) => (
                          <TableHead key={index}>{header}</TableHead>
                        ))}
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {table.rows.slice(1, 61).map((row, rowIndex) => (
                        <TableRow key={rowIndex}>
                          {table.headers.map((_, cellIndex) => (
                            <TableCell key={cellIndex} className="text-xs">
                              {row[cellIndex] ?? ""}
                            </TableCell>
                          ))}
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                  {table.rows.length > 61 ? (
                    <p className="mt-1 text-[11px] text-muted-foreground">仅展示前 60 行，完整数据请导出 Excel。</p>
                  ) : null}
                </div>
              ))
            ) : (
              <EmptyState title="未识别到表格" description="PDF 表格依赖文本层结构，扫描件表格需走 OCR 重建。" />
            )}
          </div>
        )}

        {tab === "layout" && (
          <div className="space-y-1.5">
            {(doc.layout?.blocks || []).slice(0, 200).map((block, index) => {
              const record = block as Record<string, unknown>;
              return (
                <div key={index} className="flex gap-2 rounded-md border-b px-2 py-1.5 text-xs last:border-0">
                  <span className="w-16 shrink-0 text-muted-foreground">p{String(record.page ?? 1)}</span>
                  <Badge tone="muted" className="h-5 shrink-0">
                    {String(record.type ?? "")}
                  </Badge>
                  <span className="min-w-0 flex-1 truncate">{String(record.text ?? "")}</span>
                  {record.level ? <span className="shrink-0 text-muted-foreground">H{String(record.level)}</span> : null}
                </div>
              );
            })}
            {(doc.layout?.blocks || []).length === 0 ? (
              <p className="text-xs text-muted-foreground">无版面数据</p>
            ) : null}
          </div>
        )}

        {tab === "tasks" && (
          <div>
            {tasks.length ? (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="w-28">类型</TableHead>
                    <TableHead className="w-24">状态</TableHead>
                    <TableHead className="w-20">进度</TableHead>
                    <TableHead className="w-24">耗时</TableHead>
                    <TableHead>信息</TableHead>
                    <TableHead className="w-28 text-right">操作</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {tasks.map((task) => (
                    <TableRow key={task.id}>
                      <TableCell className="text-xs uppercase">{task.task_type}</TableCell>
                      <TableCell>
                        <span className={`rounded-md border px-2 py-0.5 text-xs ${STATUS_TONE[task.status] || ""}`}>
                          {STATUS_LABEL[task.status] || task.status}
                        </span>
                      </TableCell>
                      <TableCell className="tabular-nums text-xs">{task.progress}%</TableCell>
                      <TableCell className="tabular-nums text-xs">{(task.duration_ms / 1000).toFixed(2)}s</TableCell>
                      <TableCell className="max-w-xs truncate text-xs text-muted-foreground">
                        {task.error_message || task.result_file_path || "—"}
                      </TableCell>
                      <TableCell className="text-right">
                        {task.result_file_path ? (
                          <Button size="sm" variant="outline" onClick={() => void downloadFile(`/tasks/${task.id}/result`)}>
                            <Download className="h-3.5 w-3.5" /> 结果
                          </Button>
                        ) : task.status === "failed" ? (
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={async () => {
                              await fetch(`/api/v1/tasks/${task.id}/retry`, {
                                method: "POST",
                                headers: { Authorization: `Bearer ${localStorage.getItem("docbrain.access")}` },
                              });
                              window.location.reload();
                            }}
                          >
                            <RefreshCw className="h-3.5 w-3.5" /> 重试
                          </Button>
                        ) : (
                          <span className="text-xs text-muted-foreground">{formatDate(task.created_at)}</span>
                        )}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            ) : (
              <EmptyState title="暂无任务记录" />
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
