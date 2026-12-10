"use client";

import { useEffect, useState } from "react";
import { History, RotateCcw } from "lucide-react";
import { Badge, Card, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { EmptyState, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import { ApiError, api } from "@/lib/api";
import type { TemplateVersion, TemplateVersionDetail } from "@/lib/types";
import { formatDate } from "@/lib/utils";

export function TemplateVersionsPanel({
  templateId,
  currentVersion,
  canRestore,
  onRestored,
}: {
  templateId: string;
  currentVersion: number;
  canRestore: boolean;
  onRestored: () => void;
}) {
  const toast = useToast();
  const [versions, setVersions] = useState<TemplateVersion[]>([]);
  const [loading, setLoading] = useState(true);
  const [detail, setDetail] = useState<TemplateVersionDetail | null>(null);
  const [busy, setBusy] = useState("");

  async function load() {
    setLoading(true);
    try {
      setVersions(await api.get<TemplateVersion[]>(`/templates/${templateId}/versions`));
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "版本加载失败", "error");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [templateId]);

  async function openDetail(version: number) {
    try {
      setDetail(await api.get<TemplateVersionDetail>(`/templates/${templateId}/versions/${version}`));
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "版本详情加载失败", "error");
    }
  }

  async function restore(version: number) {
    if (!window.confirm(`确认恢复到 v${version}？将以该版本内容生成一个新版本。`)) return;
    setBusy(`restore:${version}`);
    try {
      await api.post(`/templates/${templateId}/versions/${version}/restore`);
      toast.push(`已恢复 v${version} 的内容`, "success");
      setDetail(null);
      await load();
      onRestored();
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "恢复失败", "error");
    } finally {
      setBusy("");
    }
  }

  return (
    <Card className="overflow-hidden">
      <CardHeader>
        <CardTitle className="flex items-center gap-1.5">
          <History className="h-4 w-4 text-primary" /> 版本历史
        </CardTitle>
        <span className="text-[11px] text-muted-foreground">当前 v{currentVersion}</span>
      </CardHeader>

      {loading ? (
        <div className="p-6 text-xs text-muted-foreground">加载中…</div>
      ) : versions.length === 0 ? (
        <EmptyState title="暂无版本快照" description="保存模板后会自动记录结构与变量快照，可随时恢复。" />
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="w-24">版本</TableHead>
              <TableHead className="w-28">变量数</TableHead>
              <TableHead>结构摘要</TableHead>
              <TableHead className="w-40">创建时间</TableHead>
              <TableHead className="w-40 text-right">操作</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {versions.map((version) => (
              <TableRow key={version.id}>
                <TableCell>
                  <Badge tone={version.version === currentVersion ? "success" : "muted"}>
                    v{version.version}
                  </Badge>
                </TableCell>
                <TableCell className="text-xs tabular-nums">{version.variables.length}</TableCell>
                <TableCell className="max-w-xs truncate text-[11px] text-muted-foreground">
                  {version.structure && Object.keys(version.structure).length
                    ? Object.keys(version.structure).join(" / ")
                    : "源文件渲染"}
                </TableCell>
                <TableCell className="text-xs text-muted-foreground">{formatDate(version.created_at)}</TableCell>
                <TableCell className="text-right">
                  <div className="flex items-center justify-end gap-1">
                    <Button size="sm" variant="ghost" onClick={() => void openDetail(version.version)}>
                      查看
                    </Button>
                    {canRestore && version.version !== currentVersion ? (
                      <Button
                        size="sm"
                        variant="outline"
                        loading={busy === `restore:${version.version}`}
                        onClick={() => void restore(version.version)}
                      >
                        <RotateCcw className="h-3.5 w-3.5" /> 恢复
                      </Button>
                    ) : null}
                  </div>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}

      <Dialog
        open={Boolean(detail)}
        onClose={() => setDetail(null)}
        title={detail ? `模板快照 v${detail.version}` : "模板快照"}
        description={detail ? `创建于 ${formatDate(detail.created_at)}` : undefined}
        width="max-w-2xl"
        footer={
          <>
            <Button variant="outline" onClick={() => setDetail(null)}>
              关闭
            </Button>
            {detail && canRestore && detail.version !== currentVersion ? (
              <Button loading={busy === `restore:${detail.version}`} onClick={() => void restore(detail.version)}>
                <RotateCcw className="h-3.5 w-3.5" /> 恢复此版本
              </Button>
            ) : null}
          </>
        }
      >
        {detail ? (
          <div className="space-y-3 text-xs">
            <div>
              <p className="font-medium text-muted-foreground">变量</p>
              <div className="mt-1.5 flex flex-wrap gap-1">
                {detail.variables.length ? (
                  detail.variables.map((variable) => (
                    <span key={variable.name} className="rounded bg-secondary px-1.5 py-0.5 font-mono text-[11px]">
                      ${"{" + variable.name + "}"}
                    </span>
                  ))
                ) : (
                  <span className="text-muted-foreground">无变量</span>
                )}
              </div>
            </div>
            <div>
              <p className="font-medium text-muted-foreground">结构</p>
              <pre className="mt-1.5 max-h-72 overflow-auto whitespace-pre-wrap break-all rounded-md border bg-secondary/30 p-3 font-mono text-[11px]">
                {detail.structure && Object.keys(detail.structure).length
                  ? JSON.stringify(detail.structure, null, 2)
                  : "（源文件渲染，无结构化定义）"}
              </pre>
            </div>
            {detail.content_base64 ? (
              <p className="text-[11px] text-muted-foreground">
                源文件快照已归档（{Math.round((detail.content_base64.length * 3) / 4 / 1024)} KB），恢复时会一并还原。
              </p>
            ) : null}
          </div>
        ) : null}
      </Dialog>
    </Card>
  );
}