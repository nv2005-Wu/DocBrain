"use client";

import { useEffect, useState } from "react";
import { Copy, KeyRound, Plus, ShieldOff } from "lucide-react";
import { Badge, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field, Input } from "@/components/ui/field";
import { useToast } from "@/components/ui/toast";
import { ApiError, api, currentUser } from "@/lib/api";
import type { ApiKeyItem } from "@/lib/types";
import { formatDate } from "@/lib/utils";

export function ApiKeyPanel() {
  const toast = useToast();
  const user = currentUser();
  const [keys, setKeys] = useState<ApiKeyItem[]>([]);
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [plain, setPlain] = useState("");

  const allowed = user?.role !== "user";

  async function load() {
    try {
      setKeys(await api.get<ApiKeyItem[]>("/users/api-keys"));
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "加载失败", "error");
    }
  }

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function create() {
    if (!name.trim()) {
      toast.push("请填写 Key 名称", "error");
      return;
    }
    setBusy(true);
    try {
      const created = await api.post<ApiKeyItem>("/users/api-keys", { name: name.trim() });
      setPlain(created.plain_key || "");
      setOpen(false);
      setName("");
      await load();
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "创建失败", "error");
    } finally {
      setBusy(false);
    }
  }

  async function revoke(key: ApiKeyItem) {
    if (!window.confirm(`确认禁用「${key.name}」？使用该 Key 的集成会立即失效。`)) return;
    try {
      await api.del(`/users/api-keys/${key.id}`);
      toast.push("已禁用", "success");
      await load();
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "操作失败", "error");
    }
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(plain);
      toast.push("已复制到剪贴板", "success");
    } catch {
      toast.push("复制失败，请手动选择文本", "error");
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-1.5">
          <KeyRound className="h-4 w-4 text-primary" /> API Key（UC-05）
        </CardTitle>
        <Button size="sm" variant="outline" onClick={() => setOpen(true)} disabled={!allowed}>
          <Plus className="h-3.5 w-3.5" /> 新建
        </Button>
      </CardHeader>
      <CardContent className="space-y-2">
        {!allowed ? (
          <p className="text-xs text-muted-foreground">
            普通用户暂未开放 API Key。管理员将角色升级为「文档工程师」后即可创建，用于脚本化调用。
          </p>
        ) : null}
        {keys.length === 0 ? (
          <p className="text-xs text-muted-foreground">暂无 API Key。</p>
        ) : (
          keys.map((key) => (
            <div key={key.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border px-3 py-2 text-xs">
              <span className="font-medium">{key.name}</span>
              <span className="font-mono text-muted-foreground">{key.masked}</span>
              <Badge tone={key.is_active ? "success" : "muted"}>{key.is_active ? "有效" : "已停用"}</Badge>
              <span className="text-muted-foreground">
                创建 {formatDate(key.created_at)} · 最近使用 {formatDate(key.last_used_at)}
              </span>
              {key.is_active ? (
                <Button size="sm" variant="ghost" className="ml-auto" onClick={() => void revoke(key)}>
                  <ShieldOff className="h-3.5 w-3.5" /> 禁用
                </Button>
              ) : null}
            </div>
          ))
        )}
        <p className="pt-1 text-[11px] text-muted-foreground">
          调用示例：curl -H &quot;X-API-Key: dbs_xxx&quot; http://127.0.0.1:8000/api/v1/documents
        </p>
      </CardContent>

      <Dialog
        open={open}
        onClose={() => setOpen(false)}
        title="新建 API Key"
        description="明文仅在创建时展示一次，请立即保存"
        footer={
          <>
            <Button variant="outline" onClick={() => setOpen(false)}>
              取消
            </Button>
            <Button onClick={() => void create()} loading={busy}>
              创建
            </Button>
          </>
        }
      >
        <Field label="名称" hint="建议按调用方命名，如 ci-pipeline、jira-bot">
          <Input value={name} onChange={(event) => setName(event.target.value)} placeholder="如：本地脚本" />
        </Field>
      </Dialog>

      <Dialog
        open={Boolean(plain)}
        onClose={() => setPlain("")}
        title="API Key 已创建"
        description="关闭此窗口后将无法再次查看，请立即复制保存"
        footer={
          <>
            <Button variant="outline" onClick={() => void copy()}>
              <Copy className="h-3.5 w-3.5" /> 复制
            </Button>
            <Button onClick={() => setPlain("")}>我已保存</Button>
          </>
        }
      >
        <div className="rounded-lg border bg-secondary/40 p-3 font-mono text-xs break-all">{plain}</div>
      </Dialog>
    </Card>
  );
}
