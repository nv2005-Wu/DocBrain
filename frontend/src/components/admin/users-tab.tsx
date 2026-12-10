"use client";

import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Badge, Card } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/field";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useToast } from "@/components/ui/toast";
import { ApiError, api } from "@/lib/api";
import type { Page, User } from "@/lib/types";
import { formatDate } from "@/lib/utils";

const ROLE_LABEL: Record<string, string> = { user: "普通用户", doc_engineer: "文档工程师", admin: "管理员" };

export function UsersTab() {
  const toast = useToast();
  const [items, setItems] = useState<User[]>([]);
  const [total, setTotal] = useState(0);
  const [keyword, setKeyword] = useState("");
  const [role, setRole] = useState("");
  const [loading, setLoading] = useState(true);

  async function load() {
    setLoading(true);
    try {
      const params = new URLSearchParams({ size: "50" });
      if (keyword.trim()) params.set("q", keyword.trim());
      if (role) params.set("role", role);
      const data = await api.get<Page<User>>(`/admin/users?${params.toString()}`);
      setItems(data.items);
      setTotal(data.total);
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "加载失败", "error");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [keyword, role]);

  async function patch(user: User, payload: Record<string, unknown>) {
    try {
      await api.patch<User>(`/admin/users/${user.id}`, payload);
      toast.push("已更新", "success");
      await load();
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "更新失败（可能涉及管理员保护）", "error");
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-2 sm:flex-row">
        <Input className="sm:max-w-xs" placeholder="搜索邮箱/昵称" value={keyword} onChange={(e) => setKeyword(e.target.value)} />
        <Select className="sm:w-40" value={role} onChange={(e) => setRole(e.target.value)}>
          <option value="">全部角色</option>
          <option value="user">普通用户</option>
          <option value="doc_engineer">文档工程师</option>
          <option value="admin">管理员</option>
        </Select>
        <span className="self-center text-xs text-muted-foreground">共 {total} 位用户</span>
      </div>

      <Card className="overflow-hidden">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>用户</TableHead>
              <TableHead className="w-36">角色</TableHead>
              <TableHead className="w-36">部门</TableHead>
              <TableHead className="w-24">状态</TableHead>
              <TableHead className="w-44">注册时间</TableHead>
              <TableHead className="w-28 text-right">操作</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {loading ? (
              <TableRow>
                <TableCell colSpan={6} className="text-center text-xs text-muted-foreground">
                  加载中…
                </TableCell>
              </TableRow>
            ) : (
              items.map((user) => (
                <TableRow key={user.id}>
                  <TableCell>
                    <p className="text-sm font-medium">{user.nickname || user.email}</p>
                    <p className="text-[11px] text-muted-foreground">{user.email}</p>
                  </TableCell>
                  <TableCell>
                    <Select
                      className="h-7 text-xs"
                      value={user.role}
                      onChange={(e) => void patch(user, { role: e.target.value })}
                    >
                      {Object.entries(ROLE_LABEL).map(([value, label]) => (
                        <option key={value} value={value}>
                          {label}
                        </option>
                      ))}
                    </Select>
                  </TableCell>
                  <TableCell>
                    <Input
                      className="h-7 text-xs"
                      defaultValue={user.department}
                      onBlur={(e) => {
                        if (e.target.value !== user.department) void patch(user, { department: e.target.value });
                      }}
                    />
                  </TableCell>
                  <TableCell>
                    <Badge tone={user.is_active ? "success" : "danger"}>{user.is_active ? "正常" : "已禁用"}</Badge>
                  </TableCell>
                  <TableCell className="text-xs text-muted-foreground">{formatDate(user.created_at)}</TableCell>
                  <TableCell className="text-right">
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => void patch(user, { is_active: !user.is_active })}
                    >
                      {user.is_active ? "禁用" : "启用"}
                    </Button>
                  </TableCell>
                </TableRow>
              ))
            )}
          </TableBody>
        </Table>
      </Card>
    </div>
  );
}
