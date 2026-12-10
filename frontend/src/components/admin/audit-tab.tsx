"use client";

import { useEffect, useState } from "react";
import { Search } from "lucide-react";
import { Badge, Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/field";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import { ApiError, api } from "@/lib/api";
import type { AuditItem, Page } from "@/lib/types";
import { formatDate } from "@/lib/utils";

export function AuditTab() {
  const toast = useToast();
  const [items, setItems] = useState<AuditItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [action, setAction] = useState("");
  const [expanded, setExpanded] = useState<string | null>(null);
  const size = 20;

  async function load(target = page) {
    try {
      const params = new URLSearchParams({ page: String(target), size: String(size) });
      if (action.trim()) params.set("action", action.trim());
      const data = await api.get<Page<AuditItem>>(`/admin/audit-logs?${params.toString()}`);
      setItems(data.items);
      setTotal(data.total);
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "加载失败", "error");
    }
  }

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [page]);

  const pages = Math.max(1, Math.ceil(total / size));

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2">
        <div className="relative flex-1 sm:max-w-sm">
          <Search className="absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" />
          <Input
            className="pl-9"
            placeholder="按动作筛选，如 document.upload"
            value={action}
            onChange={(e) => setAction(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                setPage(1);
                void load(1);
              }
            }}
          />
        </div>
        <Button size="sm" variant="outline" onClick={() => {
          setPage(1);
          void load(1);
        }}>
          查询
        </Button>
        <span className="text-xs text-muted-foreground">共 {total} 条</span>
      </div>

      <Card className="overflow-hidden">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="w-52">动作</TableHead>
              <TableHead className="w-32">资源</TableHead>
              <TableHead className="w-32">IP</TableHead>
              <TableHead className="w-44">时间</TableHead>
              <TableHead>详情</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {items.length === 0 ? (
              <TableRow>
                <TableCell colSpan={5} className="text-center text-xs text-muted-foreground">
                  暂无日志
                </TableCell>
              </TableRow>
            ) : (
              items.map((log) => (
                <TableRow
                  key={log.id}
                  className="cursor-pointer"
                  onClick={() => setExpanded(expanded === log.id ? null : log.id)}
                >
                  <TableCell>
                    <Badge tone="muted">{log.action}</Badge>
                  </TableCell>
                  <TableCell className="text-xs text-muted-foreground">{log.resource_type}</TableCell>
                  <TableCell className="font-mono text-[11px] text-muted-foreground">{log.ip || "—"}</TableCell>
                  <TableCell className="text-xs text-muted-foreground">{formatDate(log.created_at)}</TableCell>
                  <TableCell className="max-w-md">
                    {expanded === log.id ? (
                      <pre className="whitespace-pre-wrap break-all rounded-md bg-secondary/60 p-2 text-[11px]">
                        {JSON.stringify(log.detail, null, 2)}
                      </pre>
                    ) : (
                      <span className="block truncate text-[11px] text-muted-foreground">
                        {JSON.stringify(log.detail)}
                      </span>
                    )}
                  </TableCell>
                </TableRow>
              ))
            )}
          </TableBody>
        </Table>
      </Card>

      <div className="flex items-center justify-between text-xs text-muted-foreground">
        <span>
          第 {page}/{pages} 页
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
  );
}
