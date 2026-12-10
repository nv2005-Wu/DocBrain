"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Brain, Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/field";
import { ApiError, login } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    setLoading(true);
    try {
      await login(email.trim(), password);
      router.replace("/dashboard");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "登录失败，请检查网络");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-gradient-to-br from-slate-50 via-white to-indigo-50 px-4">
      <div className="w-full max-w-sm">
        <div className="mb-8 flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-primary text-primary-foreground shadow-lg shadow-primary/25">
            <Brain className="h-6 w-6" />
          </div>
          <div>
            <h1 className="text-lg font-semibold tracking-tight">DocBrain</h1>
            <p className="text-xs text-muted-foreground">企业级智能文档处理 Agent 平台</p>
          </div>
        </div>

        <form onSubmit={onSubmit} className="surface space-y-4 p-6">
          <div className="space-y-1">
            <h2 className="text-base font-semibold">登录</h2>
            <p className="text-xs text-muted-foreground">使用企业邮箱登录文档处理工作台</p>
          </div>

          <Field label="邮箱">
            <Input
              type="email"
              autoComplete="email"
              required
              placeholder="you@company.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </Field>

          <Field label="密码">
            <Input
              type="password"
              autoComplete="current-password"
              required
              placeholder="至少 8 位，含字母/数字/符号两种"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </Field>

          {error ? <p className="rounded-md bg-rose-50 px-3 py-2 text-xs text-rose-700">{error}</p> : null}

          <Button type="submit" className="w-full" loading={loading}>
            {loading ? "登录中…" : "登录"}
          </Button>

          <p className="text-center text-xs text-muted-foreground">
            还没有账号？{" "}
            <Link href="/register" className="font-medium text-primary hover:underline">
              注册
            </Link>
          </p>
          <p className="text-center text-[11px] text-muted-foreground">
            连续 5 次密码错误将锁定账户 15 分钟
          </p>
        </form>

        <p className="mt-6 flex items-center justify-center gap-1 text-[11px] text-muted-foreground">
          <Loader2 className="h-3 w-3" /> 首次注册的账号自动成为企业管理员
        </p>
      </div>
    </div>
  );
}
