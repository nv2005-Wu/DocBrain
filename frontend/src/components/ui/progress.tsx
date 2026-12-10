"use client";

import * as React from "react";
import { cn } from "@/lib/utils";

export function Progress({
  value,
  tone = "primary",
  showLabel = false,
  label,
  className,
}: {
  value: number;
  tone?: "primary" | "success" | "danger";
  showLabel?: boolean;
  label?: string;
  className?: string;
}) {
  const clamped = Math.max(0, Math.min(100, value));
  const tones = {
    primary: "bg-primary",
    success: "bg-emerald-500",
    danger: "bg-rose-500",
  } as const;
  return (
    <div className={cn("space-y-1", className)}>
      {showLabel ? (
        <div className="flex items-center justify-between text-xs text-muted-foreground">
          <span>{label || "进度"}</span>
          <span className="tabular-nums">{clamped}%</span>
        </div>
      ) : null}
      <div className="h-1.5 w-full overflow-hidden rounded-full bg-secondary">
        <div
          className={cn("h-full rounded-full transition-all duration-500", tones[tone])}
          style={{ width: `${clamped}%` }}
        />
      </div>
    </div>
  );
}

export function Tabs({
  value,
  onChange,
  items,
  className,
}: {
  value: string;
  onChange: (value: string) => void;
  items: Array<{ value: string; label: string; count?: number }>;
  className?: string;
}) {
  return (
    <div className={cn("flex flex-wrap items-center gap-1 rounded-lg bg-secondary/60 p-1", className)}>
      {items.map((item) => (
        <button
          key={item.value}
          onClick={() => onChange(item.value)}
          className={cn(
            "rounded-md px-3 py-1.5 text-xs font-medium transition-colors",
            value === item.value ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground",
          )}
        >
          {item.label}
          {typeof item.count === "number" ? <span className="ml-1 tabular-nums opacity-60">{item.count}</span> : null}
        </button>
      ))}
    </div>
  );
}
