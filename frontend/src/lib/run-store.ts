"use client";

import { useEffect, useSyncExternalStore } from "react";
import { ApiError, api, openEventStream } from "./api";
import type { PipelineRun, PipelineStep, RunEvent } from "./types";

export type RunConnection = "idle" | "connecting" | "live" | "reconnecting" | "closed" | "error";

export interface RunSnapshot {
  run: PipelineRun | null;
  events: RunEvent[];
  connection: RunConnection;
  error: string;
}

const TERMINAL_RUN = new Set(["success", "failed", "cancelled"]);
const TERMINAL_STEP = new Set(["success", "failed", "skipped", "cancelled"]);
const MAX_EVENTS = 300;

const EMPTY_SNAPSHOT: RunSnapshot = Object.freeze({
  run: null,
  events: [],
  connection: "idle",
  error: "",
});

const stores = new Map<string, RunStore>();

function noopSubscribe() {
  return () => undefined;
}

function emptySnapshot() {
  return EMPTY_SNAPSHOT;
}

class RunStore {
  private snapshot: RunSnapshot = EMPTY_SNAPSHOT;
  private listeners = new Set<() => void>();
  private refs = 0;
  private stopped = true;
  private pumpPromise: Promise<void> | null = null;
  private controller: AbortController | null = null;
  private refreshTimer: ReturnType<typeof setTimeout> | null = null;
  private refreshing = false;
  private lastSeq = 0;
  private failures = 0;

  constructor(readonly runId: string) {}

  readonly subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };

  readonly getSnapshot = () => this.snapshot;

  acquire() {
    this.refs += 1;
    if (this.refs === 1) this.start();
  }

  release() {
    this.refs = Math.max(0, this.refs - 1);
    if (this.refs === 0) this.stop();
  }

  refreshNow() {
    this.stopped = false;
    return this.refresh();
  }

  private start() {
    this.stopped = false;
    void this.refresh();
    this.ensurePump();
  }

  private stop() {
    this.stopped = true;
    this.controller?.abort();
    this.controller = null;
    if (this.refreshTimer) {
      clearTimeout(this.refreshTimer);
      this.refreshTimer = null;
    }
    if (!TERMINAL_RUN.has(this.snapshot.run?.status || "")) {
      this.patch({ connection: "idle" });
    }
  }

  private ensurePump() {
    if (this.pumpPromise || this.stopped || this.refs === 0) return;
    if (TERMINAL_RUN.has(this.snapshot.run?.status || "")) return;
    this.pumpPromise = this.pump().finally(() => {
      this.pumpPromise = null;
      if (!this.stopped && this.refs > 0 && !TERMINAL_RUN.has(this.snapshot.run?.status || "")) {
        this.ensurePump();
      }
    });
  }

  private async pump() {
    while (!this.stopped) {
      if (TERMINAL_RUN.has(this.snapshot.run?.status || "")) {
        this.patch({ connection: "closed" });
        return;
      }
      this.patch({ connection: this.failures ? "reconnecting" : "connecting" });
      const controller = new AbortController();
      this.controller = controller;
      try {
        const resp = await openEventStream(`/runs/${this.runId}/events?after=${this.lastSeq}`, controller.signal);
        if (this.stopped || controller.signal.aborted) return;
        if (!resp) {
          this.stopped = true;
          this.patch({ connection: "error", error: "登录状态已失效，请重新登录" });
          return;
        }
        if (!resp.ok || !resp.body) {
          if (resp.status === 404 || resp.status === 403) {
            this.stopped = true;
            this.patch({ connection: "error", error: "无权访问或执行记录不存在" });
            return;
          }
          throw new Error(`事件流连接失败（${resp.status}）`);
        }
        this.failures = 0;
        this.patch({ connection: "live", error: "" });
        await this.consume(resp.body);
      } catch (err) {
        if (this.stopped || controller.signal.aborted) return;
        this.failures += 1;
        this.patch({
          connection: this.failures > 2 ? "error" : "reconnecting",
          error: err instanceof Error ? err.message : "事件流已中断",
        });
        void this.refresh();
      } finally {
        if (this.controller === controller) this.controller = null;
      }
      if (this.stopped) return;
      if (TERMINAL_RUN.has(this.snapshot.run?.status || "")) {
        this.patch({ connection: "closed" });
        return;
      }
      await sleep(Math.min(Math.max(1000 * this.failures, 500), 5000));
      if (!this.stopped) void this.refresh();
    }
  }

  private async consume(stream: ReadableStream<Uint8Array>) {
    const reader = stream.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    try {
      while (!this.stopped) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
        let boundary = buffer.indexOf("\n\n");
        while (boundary >= 0) {
          this.handleBlock(buffer.slice(0, boundary));
          buffer = buffer.slice(boundary + 2);
          boundary = buffer.indexOf("\n\n");
        }
      }
    } finally {
      reader.releaseLock();
    }
  }

  private handleBlock(block: string) {
    const dataLines: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("data:")) dataLines.push(line.slice(5).trimStart());
    }
    if (!dataLines.length) return;
    let event: RunEvent;
    let raw: Partial<RunEvent> & { message?: unknown };
    try {
      raw = JSON.parse(dataLines.join("\n")) as Partial<RunEvent> & { message?: unknown };
    } catch {
      return;
    }
    if (typeof raw.seq !== "number") {
      if (typeof raw.message === "string" && raw.message) {
        this.stopped = true;
        this.controller?.abort();
        this.patch({ connection: "error", error: raw.message });
      }
      return;
    }
    event = raw as RunEvent;
    if (event.seq <= this.lastSeq) return;
    this.lastSeq = event.seq;
    this.apply(event);
    if (event.type === "run.succeeded" || event.type === "run.failed") {
      void this.refresh();
    } else {
      this.scheduleRefresh();
    }
  }

  private apply(event: RunEvent) {
    const current = this.snapshot.run;
    let run = current;
    if (current) {
      const next: PipelineRun = {
        ...current,
        status: event.run_status || current.status,
        progress: typeof event.progress === "number" ? event.progress : current.progress,
      };
      const updated = applyStepEvent(next, event);
      next.steps = updated.steps;
      next.current_step = updated.currentStep || next.current_step;
      run = next;
    }
    const events = [...this.snapshot.events, event].slice(-MAX_EVENTS);
    this.patch({ run, events });
  }

  private scheduleRefresh() {
    if (this.refreshTimer) clearTimeout(this.refreshTimer);
    this.refreshTimer = setTimeout(() => {
      this.refreshTimer = null;
      void this.refresh();
    }, 300);
  }

  private async loadHistory(runStatus: string, progress: number) {
    try {
      const rows = await api.get<
        Array<{ seq: number; event_type: string; payload: Record<string, unknown>; created_at: string }>
      >(`/runs/${this.runId}/events/history?limit=200`);
      if (!rows.length) return;
      const events: RunEvent[] = rows.map((row) => ({
        seq: row.seq,
        type: row.event_type,
        run_status: runStatus,
        progress,
        payload: row.payload,
        created_at: row.created_at,
      }));
      this.lastSeq = Math.max(this.lastSeq, ...events.map((event) => event.seq));
      this.patch({ events: [...this.snapshot.events, ...events].slice(-MAX_EVENTS) });
    } catch {
      /* 历史事件仅用于展示，失败不影响执行状态 */
    }
  }

  private async refresh() {
    if (this.refs === 0 && this.stopped) return;
    if (this.refreshing) {
      this.scheduleRefresh();
      return;
    }
    this.refreshing = true;
    try {
      const run = await api.get<PipelineRun>(`/runs/${this.runId}`);
      const terminal = TERMINAL_RUN.has(run.status);
      this.patch({
        run,
        connection: terminal ? "closed" : this.snapshot.connection,
        error: terminal ? "" : this.snapshot.error,
      });
      if (terminal) {
        this.controller?.abort();
        if (this.snapshot.events.length === 0) void this.loadHistory(run.status, run.progress);
      } else if (this.refs > 0) {
        this.stopped = false;
        this.ensurePump();
      }
    } catch (err) {
      this.patch({ error: err instanceof ApiError ? err.message : "执行记录加载失败" });
      if (err instanceof ApiError && (err.status === 403 || err.status === 404)) {
        this.stopped = true;
        this.controller?.abort();
      }
    } finally {
      this.refreshing = false;
    }
  }

  private patch(partial: Partial<RunSnapshot>) {
    this.snapshot = { ...this.snapshot, ...partial };
    for (const listener of this.listeners) listener();
  }
}

function applyStepEvent(
  run: PipelineRun,
  event: RunEvent,
): { steps: PipelineStep[]; currentStep: string } {
  const payload = event.payload || {};
  const stepKey = typeof payload.step === "string" ? payload.step : "";
  if (!stepKey) return { steps: run.steps, currentStep: "" };

  const stepName = typeof payload.name === "string" ? payload.name : "";
  const attempt = typeof payload.attempt === "number" ? payload.attempt : null;
  let status: string | null = null;
  if (event.type === "step.started") status = "running";
  else if (event.type === "step.succeeded") status = "success";
  else if (event.type === "step.skipped") status = "skipped";
  else if (event.type === "step.failed") status = payload.will_retry ? "pending" : "failed";

  const steps = run.steps.map((step) => {
    if (step.step_key !== stepKey) return step;
    const next: PipelineStep = { ...step };
    if (status) next.status = status;
    if (attempt !== null) next.attempts = Math.max(step.attempts, attempt);
    if (event.type === "step.succeeded" || event.type === "step.skipped") {
      const message = typeof payload.message === "string" ? payload.message : "";
      if (message) next.output_data = { ...step.output_data, message };
      next.error_message = "";
    }
    if (event.type === "step.failed") {
      next.error_message = typeof payload.error === "string" ? payload.error : step.error_message;
    }
    return next;
  });
  return { steps, currentStep: stepName };
}

function sleep(ms: number) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function getStore(runId: string): RunStore {
  let store = stores.get(runId);
  if (!store) {
    store = new RunStore(runId);
    stores.set(runId, store);
  }
  return store;
}

export function refreshRun(runId?: string | null) {
  if (!runId) return;
  void getStore(runId).refreshNow();
}

export function isTerminalStep(status?: string | null): boolean {
  return Boolean(status && TERMINAL_STEP.has(status));
}

export function useRunStream(runId?: string | null): RunSnapshot {
  const store = runId ? getStore(runId) : null;
  const snapshot = useSyncExternalStore(
    store ? store.subscribe : noopSubscribe,
    store ? store.getSnapshot : emptySnapshot,
    emptySnapshot,
  );

  useEffect(() => {
    if (!store) return;
    store.acquire();
    return () => store.release();
  }, [store]);

  return snapshot;
}