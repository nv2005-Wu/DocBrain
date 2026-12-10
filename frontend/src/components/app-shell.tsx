"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Activity,
  Brain,
  FileText,
  LayoutDashboard,
  ListChecks,
  LogOut,
  Regex,
  Settings,
  Shield,
  ShieldCheck,
  Workflow,
  type LucideIcon,
} from "lucide-react";
import { Badge } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { clearSession, currentUser, isLoggedIn } from "@/lib/api";
import type { User } from "@/lib/types";
import { cn } from "@/lib/utils";

type NavItem = {
  href: string;
  label: string;
  icon: LucideIcon;
  adminOnly?: boolean;
  engineerOnly?: boolean;
};

const NAV: NavItem[] = [
  { href: "/dashboard", label: "仪表盘", icon: LayoutDashboard },
  { href: "/documents", label: "文档", icon: FileText },
  { href: "/templates", label: "模板", icon: ShieldCheck },
  { href: "/tasks", label: "任务中心", icon: Activity },
  { href: "/runs", label: "执行记录", icon: ListChecks },
  { href: "/workflows", label: "工作流", icon: Workflow },
  { href: "/rules", label: "抽取规则", icon: Regex, engineerOnly: true },
  { href: "/admin", label: "系统管理", icon: Shield, adminOnly: true },
  { href: "/settings", label: "设置", icon: Settings },
];

const ROLE_LABEL: Record<string, string> = {
  user: "普通用户",
  doc_engineer: "文档工程师",
  admin: "企业管理员",
};

export function AppShell({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const [user, setUser] = useState<User | null>(null);

  useEffect(() => {
    if (!isLoggedIn()) {
      router.replace(`/login?next=${encodeURIComponent(window.location.pathname)}`);
      return;
    }
    setUser(currentUser());
  }, [router]);

  function onLogout() {
    clearSession();
    router.replace("/login");
  }

  return (
    <div className="flex min-h-screen bg-background">
      <aside className="fixed inset-y-0 left-0 z-30 flex w-60 flex-col border-r bg-card">
        <div className="flex items-center gap-2.5 px-5 py-5">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-primary text-primary-foreground">
            <Brain className="h-5 w-5" />
          </div>
          <div>
            <p className="text-sm font-semibold leading-tight">DocBrain</p>
            <p className="text-[11px] text-muted-foreground">文档处理工厂</p>
          </div>
        </div>

        <nav className="flex-1 space-y-1 px-3 py-2">
          {NAV.filter(
            (item) =>
              (!item.adminOnly || user?.role === "admin") &&
              (!item.engineerOnly || user?.role === "doc_engineer" || user?.role === "admin"),
          ).map((item) => {
            const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
            return (
              <Link
                key={item.href}
                href={item.href}
                className={cn(
                  "flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition-colors",
                  active
                    ? "bg-accent font-medium text-accent-foreground"
                    : "text-muted-foreground hover:bg-secondary hover:text-foreground",
                )}
              >
                <item.icon className="h-4 w-4" />
                {item.label}
              </Link>
            );
          })}
        </nav>

        <div className="border-t p-3">
          <div className="rounded-lg bg-secondary/60 p-3">
            <p className="truncate text-xs font-medium">{user?.nickname || user?.email || "未登录"}</p>
            <p className="mt-0.5 truncate text-[11px] text-muted-foreground">{user?.email}</p>
            <div className="mt-2 flex items-center justify-between">
              <Badge tone="default">{ROLE_LABEL[user?.role || "user"]}</Badge>
              <Button variant="ghost" size="sm" onClick={onLogout} className="h-7 px-2 text-xs">
                <LogOut className="mr-1 h-3.5 w-3.5" /> 退出
              </Button>
            </div>
          </div>
        </div>
      </aside>

      <main className="ml-60 flex-1">{children}</main>
    </div>
  );
}

export function PageHeader({
  title,
  description,
  actions,
}: {
  title: string;
  description?: string;
  actions?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-3 border-b bg-card px-7 py-5 sm:flex-row sm:items-center sm:justify-between">
      <div>
        <h1 className="text-lg font-semibold tracking-tight">{title}</h1>
        {description ? <p className="mt-0.5 text-xs text-muted-foreground">{description}</p> : null}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </div>
  );
}
