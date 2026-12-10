"use client";

import { useEffect, useState } from "react";
import { LogOut, Save, ShieldCheck } from "lucide-react";
import { PageHeader } from "@/components/app-shell";
import { Badge, Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Field, Input, Textarea } from "@/components/ui/field";
import { ApiKeyPanel } from "@/components/api-key-panel";
import { useToast } from "@/components/ui/toast";
import { ApiError, api, currentUser, logout, updateUser } from "@/lib/api";
import type { User } from "@/lib/types";
import { formatDate } from "@/lib/utils";

const ROLE_LABEL: Record<string, string> = { user: "普通用户", doc_engineer: "文档工程师", admin: "管理员" };

export default function SettingsPage() {
  const toast = useToast();
  const [user, setUser] = useState<User | null>(currentUser());
  const [nickname, setNickname] = useState(user?.nickname || "");
  const [bio, setBio] = useState(user?.bio || "");
  const [department, setDepartment] = useState(user?.department || "");
  const [avatar, setAvatar] = useState(user?.avatar_url || "");
  const [saving, setSaving] = useState(false);
  const [oldPassword, setOldPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [changing, setChanging] = useState(false);

  useEffect(() => {
    api
      .get<User>("/auth/me")
      .then((data) => {
        setUser(data);
        setNickname(data.nickname);
        setBio(data.bio);
        setDepartment(data.department);
        setAvatar(data.avatar_url);
        updateUser(data);
      })
      .catch(() => undefined);
  }, []);

  async function saveProfile() {
    setSaving(true);
    try {
      const updated = await api.patch<User>("/users/me", {
        nickname,
        bio,
        department,
        avatar_url: avatar,
      });
      setUser(updated);
      updateUser(updated);
      toast.push("个人信息已保存", "success");
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "保存失败", "error");
    } finally {
      setSaving(false);
    }
  }

  async function changePassword() {
    if (newPassword.length < 8) {
      toast.push("新密码至少 8 位，且需包含字母与数字", "error");
      return;
    }
    if (newPassword !== confirm) {
      toast.push("两次输入的新密码不一致", "error");
      return;
    }
    setChanging(true);
    try {
      await api.post("/auth/password/change", { old_password: oldPassword, new_password: newPassword });
      toast.push("密码已修改，请妥善保管", "success");
      setOldPassword("");
      setNewPassword("");
      setConfirm("");
    } catch (err) {
      toast.push(err instanceof ApiError ? err.message : "修改失败", "error");
    } finally {
      setChanging(false);
    }
  }

  return (
    <div>
      <PageHeader
        title="设置"
        description="个人资料、密码安全与开放接口凭证"
        actions={
          <Button size="sm" variant="outline" onClick={logout}>
            <LogOut className="h-3.5 w-3.5" /> 退出登录
          </Button>
        }
      />

      <div className="grid gap-5 p-7 xl:grid-cols-[1.1fr_1fr]">
        <div className="space-y-5">
          <Card>
            <CardHeader>
              <CardTitle>个人资料</CardTitle>
              <div className="flex items-center gap-2">
                <Badge tone={user?.role === "admin" ? "default" : "muted"}>
                  {ROLE_LABEL[user?.role || "user"]}
                </Badge>
                <span className="text-[11px] text-muted-foreground">注册于 {formatDate(user?.created_at)}</span>
              </div>
            </CardHeader>
            <CardContent className="space-y-3">
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label="邮箱（登录账号，不可修改）">
                  <Input value={user?.email || ""} readOnly className="bg-secondary/40" />
                </Field>
                <Field label="昵称">
                  <Input value={nickname} onChange={(event) => setNickname(event.target.value)} />
                </Field>
                <Field label="部门" hint="用于部门配额与成本归属">
                  <Input value={department} onChange={(event) => setDepartment(event.target.value)} />
                </Field>
                <Field label="头像 URL">
                  <Input value={avatar} onChange={(event) => setAvatar(event.target.value)} placeholder="https://..." />
                </Field>
              </div>
              <Field label="个人简介">
                <Textarea value={bio} onChange={(event) => setBio(event.target.value)} className="min-h-[70px]" />
              </Field>
              <Button onClick={() => void saveProfile()} loading={saving}>
                <Save className="h-3.5 w-3.5" /> 保存资料
              </Button>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-1.5">
                <ShieldCheck className="h-4 w-4 text-primary" /> 修改密码
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              <Field label="当前密码">
                <Input type="password" value={oldPassword} onChange={(event) => setOldPassword(event.target.value)} />
              </Field>
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label="新密码" hint="至少 8 位，包含字母与数字">
                  <Input type="password" value={newPassword} onChange={(event) => setNewPassword(event.target.value)} />
                </Field>
                <Field label="确认新密码">
                  <Input type="password" value={confirm} onChange={(event) => setConfirm(event.target.value)} />
                </Field>
              </div>
              <Button variant="outline" onClick={() => void changePassword()} loading={changing}>
                更新密码
              </Button>
            </CardContent>
          </Card>
        </div>

        <div className="space-y-5">
          <ApiKeyPanel />

          <Card>
            <CardHeader>
              <CardTitle>安全与合规</CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-xs leading-relaxed text-muted-foreground">
              <p>· 登录失败 5 次将锁定账号 15 分钟（UC-02 防暴力破解）。</p>
              <p>· 上传文件使用 AES-256-GCM 加密存储，删除后 7 天内可恢复。</p>
              <p>· 全部关键操作写入审计日志，管理员可在后台检索。</p>
              <p>· API Key 仅保存 SHA-256 哈希，服务端无法还原明文。</p>
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
