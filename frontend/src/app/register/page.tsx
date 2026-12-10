"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Brain } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Field, Input, Select } from "@/components/ui/field";
import { ApiError, register } from "@/lib/api";

export default function RegisterPage() {
  const router = useRouter();
  const [form, setForm] = useState({ email: "", password: "", nickname: "", role: "user" });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    setLoading(true);
    try {
      await register({
        email: form.email.trim(),
        password: form.password,
        nickname: form.nickname,
        role: form.role,
      });
      router.replace("/dashboard");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "注册失败，请稍后重试");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-gradient-to-br from-slate-50 via-white to-indigo-50 px-4 py-10">
      <div className="w-full max-w-sm">
        <div className="mb-8 flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-primary text-primary-foreground shadow-lg shadow-primary/25">
            <Brain className="h-6 w-6" />
          </div>
          <div>
            <h1 className="text-lg font-semibold tracking-tight">创建 DocBrain 账号</h1>
            <p className="text-xs text-muted-foreground">上传、解析、抽取、生成，一站式完成</p>
          </div>
        </div>

        <form onSubmit={onSubmit} className="surface space-y-4 p-6">
          <Field label="企业邮箱">
            <Input
              type="email"
              required
              placeholder="you@company.com"
              value={form.email}
              onChange={(e) => setForm({ ...form, email: e.target.value })}
            />
          </Field>

          <Field label="昵称">
            <Input
              placeholder="显示名称（可选）"
              value={form.nickname}
              onChange={(e) => setForm({ ...form, nickname: e.target.value })}
            />
          </Field>

          <Field label="密码" hint="至少 8 位，且包含字母、数字、特殊字符中的两种">
            <Input
              type="password"
              required
              minLength={8}
              placeholder="Passw0rd!"
              value={form.password}
              onChange={(e) => setForm({ ...form, password: e.target.value })}
            />
          </Field>

          <Field label="角色" hint="文档工程师可配置流程、模板与批量任务">
            <Select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
              <option value="user">普通用户</option>
              <option value="doc_engineer">文档工程师</option>
            </Select>
          </Field>

          {error ? <p className="rounded-md bg-rose-50 px-3 py-2 text-xs text-rose-700">{error}</p> : null}

          <Button type="submit" className="w-full" loading={loading}>
            {loading ? "创建中…" : "注册并登录"}
          </Button>

          <p className="text-center text-xs text-muted-foreground">
            已有账号？{" "}
            <Link href="/login" className="font-medium text-primary hover:underline">
              直接登录
            </Link>
          </p>
        </form>
      </div>
    </div>
  );
}
