"use client";

import { useEffect, useState } from "react";
import { GitCompare, RefreshCw } from "lucide-react";
import { Badge, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Select } from "@/components/ui/field";
import { EmptyState, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import { ApiError, api } from "@/lib/api";
import type { DocumentVersion, DocumentVersionCompare, DocumentVersionDetail, Page } from "@/lib/types";
import { formatDate } from "@/lib/utils";

export function DocumentVersionsPanel({ documentId }: { documentId: string }) {
  const toast = useToast();
  const [versions, setVersions] = useState<DocumentVersion[]>([]);
  const [loading, setLoading] = useState(true);
  const [left, setLeft] = useState("");
  const [right, setRight] = useState("");
  const [compare, setCompare] = useState<DocumentVersionCompare | null>(null);
  const [detail, setDetail] = useState<DocumentVersionDetail | null>(null);
  const [busy, setBusy] = useState(false);

  async function load() {
    setLoading(true);
    try {
      const data = await api.get<Page<DocumentVersion>>(`/documents/${documentId}/versions?size=50`);
      setVersions(data.items);
      if (data.items.length >= 2 && !left && !right) {
        setLeft(String(data.items[1].version));
        setRight(String(data.items[0].version));
      }
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "版本加载失败", "error");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [documentId]);

  async function runCompare() {
    if (!left || !right) {
      toast.push("请选择两个版本", "error");
      return;
    }
    setBusy(true);
    try {
      setCompare(
        await api.get<DocumentVersionCompare>(
          `/documents/${documentId}/versions/compare?left=${left}&right=${right}`,
        ),
      );
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "比较失败", "error");
    } finally {
      setBusy(false);
    }
  }

  async function openDetail(version: number) {
    try {
      setDetail(await api.get<DocumentVersionDetail>(`/documents/${documentId}/versions/${version}`));
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "版本详情加载失败", "error");
    }
  }

  const artifact = (detail?.artifact || {}) as Record<string, unknown>;
  const text = typeof artifact.text === "string" ? artifact.text : "";
  const fields = (artifact.fields || {}) as Record<string, string>;
  const entities = Array.isArray(artifact.entities) ? artifact.entities : [];
  const tables = Array.isArray(artifact.tables) ? artifact.tables : [];

  return (
    <Card className="overflow-hidden">
      <CardHeader className="flex-wrap gap-2">
        <CardTitle>结果版本（VE-02）</CardTitle>
        <div className="flex flex-wrap items-center gap-1.5">
          <Select className="h-8 w-24 text-xs" value={left} onChange={(e) => setLeft(e.target.value)}>
            <option value="">左版本</option>
            {versions.map((item) => (
              <option key={item.id} value={item.version}>
                v{item.version}
              </option>
            ))}
          </Select>
          <Select className="h-8 w-24 text-xs" value={right} onChange={(e) => setRight(e.target.value)}>
            <option value="">右版本</option>
            {versions.map((item) => (
              <option key={item.id} value={item.version}>
                v{item.version}
              </option>
            ))}
          </Select>
          <Button size="sm" variant="outline" onClick={() => void runCompare()} loading={busy}>
            <GitCompare className="h-3.5 w-3.5" /> 比较
          </Button>
          <Button size="sm" variant="ghost" onClick={() => void load()}>
            <RefreshCw className="h-3.5 w-3.5" />
          </Button>
        </div>
      </CardHeader>

      {loading ? (
        <div className="p-6 text-xs text-muted-foreground">加载中…</div>
      ) : versions.length === 0 ? (
        <EmptyState title="暂无结果版本" description="文档每次处理成功都会生成一个带管线与模型溯源信息的版本快照。" />
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="w-20">版本</TableHead>
              <TableHead className="w-24">管线</TableHead>
              <TableHead>模型</TableHead>
              <TableHead className="w-40">生成时间</TableHead>
              <TableHead className="w-24 text-right">操作</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {versions.map((version) => (
              <TableRow key={version.id}>
                <TableCell>
                  <Badge tone="default">v{version.version}</Badge>
                </TableCell>
                <TableCell className="text-xs">v{version.pipeline_version}</TableCell>
                <TableCell className="max-w-xs truncate font-mono text-[11px] text-muted-foreground">
                  {version.model_version || "—"}
                </TableCell>
                <TableCell className="text-xs text-muted-foreground">{formatDate(version.created_at)}</TableCell>
                <TableCell className="text-right">
                  <Button size="sm" variant="ghost" onClick={() => void openDetail(version.version)}>
                    查看
                  </Button>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}

      {compare ? (
        <CardContent className="space-y-3 border-t">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <Badge tone="muted">
              v{compare.left_version} → v{compare.right_version}
            </Badge>
            {compare.changed_sections.length ? (
              compare.changed_sections.map((section) => (
                <Badge key={section} tone="warning">
                  {section}
                </Badge>
              ))
            ) : (
              <span className="text-muted-foreground">结构化内容无变化</span>
            )}
          </div>
          <div className="grid gap-2 text-xs sm:grid-cols-3">
            <DiffStat label="文本长度" left={compare.text_length_left} right={compare.text_length_right} />
            <DiffStat label="实体数量" left={compare.entity_count_left} right={compare.entity_count_right} />
            <DiffStat label="表格数量" left={compare.table_count_left} right={compare.table_count_right} />
          </div>
          <div className="grid gap-3 text-xs sm:grid-cols-3">
            <FieldDiff label="新增字段" values={compare.fields_added} tone="text-emerald-600" />
            <FieldDiff label="删除字段" values={compare.fields_removed} tone="text-rose-600" />
            <FieldDiff label="修改字段" values={compare.fields_changed} tone="text-amber-600" />
          </div>
        </CardContent>
      ) : null}

      <Dialog
        open={Boolean(detail)}
        onClose={() => setDetail(null)}
        title={detail ? `结果快照 v${detail.version}` : "结果快照"}
        description={detail ? `${detail.model_version || "—"} · ${formatDate(detail.created_at)}` : undefined}
        width="max-w-3xl"
        footer={
          <Button variant="outline" onClick={() => setDetail(null)}>
            关闭
          </Button>
        }
      >
        {detail ? (
          <div className="space-y-4 text-xs">
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              <SnapshotStat label="文本长度" value={text.length} />
              <SnapshotStat label="字段" value={Object.keys(fields).length} />
              <SnapshotStat label="实体" value={entities.length} />
              <SnapshotStat label="表格" value={tables.length} />
            </div>
            {Object.keys(fields).length ? (
              <div>
                <p className="font-medium text-muted-foreground">关键字段</p>
                <div className="mt-1.5 grid gap-1.5 sm:grid-cols-2">
                  {Object.entries(fields).map(([key, value]) => (
                    <div key={key} className="rounded-md border bg-secondary/30 px-2 py-1.5">
                      <p className="text-[10px] text-muted-foreground">{key}</p>
                      <p className="break-all">{String(value)}</p>
                    </div>
                  ))}
                </div>
              </div>
            ) : null}
            <div>
              <p className="font-medium text-muted-foreground">文本快照</p>
              <pre className="mt-1.5 max-h-72 overflow-auto whitespace-pre-wrap break-all rounded-md border bg-secondary/30 p-3 font-mono text-[11px] leading-relaxed">
                {text.slice(0, 6000) || "（无文本）"}
              </pre>
            </div>
          </div>
        ) : null}
      </Dialog>
    </Card>
  );
}

function DiffStat({ label, left, right }: { label: string; left: number; right: number }) {
  const delta = right - left;
  return (
    <div className="rounded-md border bg-secondary/30 px-2.5 py-1.5">
      <p className="text-[10px] text-muted-foreground">{label}</p>
      <p className="mt-0.5 tabular-nums">
        {left} → {right}
        {delta !== 0 ? <span className={delta > 0 ? "ml-1 text-emerald-600" : "ml-1 text-rose-600"}>{delta > 0 ? `+${delta}` : delta}</span> : null}
      </p>
    </div>
  );
}

function FieldDiff({ label, values, tone }: { label: string; values: string[]; tone: string }) {
  return (
    <div>
      <p className="text-[11px] text-muted-foreground">
        {label}（{values.length}）
      </p>
      <div className="mt-1 flex flex-wrap gap-1">
        {values.length ? (
          values.map((value) => (
            <span key={value} className={`rounded bg-secondary px-1.5 py-0.5 font-mono text-[10px] ${tone}`}>
              {value}
            </span>
          ))
        ) : (
          <span className="text-[10px] text-muted-foreground">无</span>
        )}
      </div>
    </div>
  );
}

function SnapshotStat({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-md border bg-secondary/30 px-2.5 py-1.5">
      <p className="text-[10px] text-muted-foreground">{label}</p>
      <p className="mt-0.5 text-sm font-semibold tabular-nums">{value}</p>
    </div>
  );
}