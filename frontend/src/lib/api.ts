"use client";

import type { User } from "./types";

const BASE = "/api/v1";
const ACCESS_KEY = "docbrain.access";
const REFRESH_KEY = "docbrain.refresh";
const USER_KEY = "docbrain.user";

export class ApiError extends Error {
  status: number;
  code: string;
  detail?: unknown;

  constructor(message: string, status: number, code = "API_ERROR", detail?: unknown) {
    super(message);
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

export function saveSession(access: string, refresh: string, user: User) {
  localStorage.setItem(ACCESS_KEY, access);
  localStorage.setItem(REFRESH_KEY, refresh);
  localStorage.setItem(USER_KEY, JSON.stringify(user));
}

export function updateUser(user: User) {
  localStorage.setItem(USER_KEY, JSON.stringify(user));
}

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem(ACCESS_KEY);
}

export function getRefresh(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem(REFRESH_KEY);
}

export function currentUser(): User | null {
  if (typeof window === "undefined") return null;
  const raw = localStorage.getItem(USER_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as User;
  } catch {
    return null;
  }
}

export function clearSession() {
  localStorage.removeItem(ACCESS_KEY);
  localStorage.removeItem(REFRESH_KEY);
  localStorage.removeItem(USER_KEY);
}

export function isLoggedIn(): boolean {
  return Boolean(getToken());
}

async function tryRefresh(): Promise<boolean> {
  const refresh = getRefresh();
  if (!refresh) return false;
  try {
    const resp = await fetch(`${BASE}/auth/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: refresh }),
    });
    if (!resp.ok) return false;
    const data = await resp.json();
    saveSession(data.access_token, data.refresh_token, data.user);
    return true;
  } catch {
    return false;
  }
}

export async function request<T>(path: string, init: RequestInit = {}, retry = true): Promise<T> {
  const headers = new Headers(init.headers);
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const resp = await fetch(`${BASE}${path}`, { ...init, headers });

  if (resp.status === 401 && retry) {
    if (await tryRefresh()) {
      return request<T>(path, init, false);
    }
    clearSession();
    if (typeof window !== "undefined" && !window.location.pathname.startsWith("/login")) {
      window.location.href = `/login?next=${encodeURIComponent(window.location.pathname)}`;
    }
  }

  if (!resp.ok) {
    let message = `请求失败（${resp.status}）`;
    let code = "API_ERROR";
    let detail: unknown;
    try {
      const body = await resp.json();
      message = body.message || message;
      code = body.code || code;
      detail = body.detail;
    } catch {
      /* 非 JSON 响应 */
    }
    throw new ApiError(message, resp.status, code, detail);
  }

  if (resp.status === 204) return undefined as T;
  const text = await resp.text();
  if (!text) return undefined as T;
  return JSON.parse(text) as T;
}

export const api = {
  get: <T>(path: string) => request<T>(path),
  post: <T>(path: string, body?: unknown) =>
    request<T>(path, { method: "POST", body: body instanceof FormData ? body : JSON.stringify(body ?? {}) }),
  patch: <T>(path: string, body?: unknown) =>
    request<T>(path, { method: "PATCH", body: JSON.stringify(body ?? {}) }),
  put: <T>(path: string, body?: unknown) =>
    request<T>(path, { method: "PUT", body: JSON.stringify(body ?? {}) }),
  del: <T>(path: string) => request<T>(path, { method: "DELETE" }),
};

export async function fetchBlobUrl(path: string): Promise<string> {
  const token = getToken();
  const resp = await fetch(`${BASE}${path}`, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
  if (!resp.ok) throw new ApiError("文件加载失败", resp.status);
  const blob = await resp.blob();
  return URL.createObjectURL(blob);
}

export async function openEventStream(path: string, signal: AbortSignal): Promise<Response | null> {
  const send = (token: string | null) =>
    fetch(`${BASE}${path}`, {
      headers: {
        Accept: "text/event-stream",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      signal,
    });
  let resp = await send(getToken());
  if (resp.status === 401) {
    if (!(await tryRefresh())) return null;
    resp = await send(getToken());
  }
  return resp;
}

export async function downloadFile(path: string, fallbackName = "download") {
  const token = getToken();
  const resp = await fetch(`${BASE}${path}`, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
  if (!resp.ok) throw new ApiError("下载失败", resp.status);
  const blob = await resp.blob();
  const disposition = resp.headers.get("Content-Disposition") || "";
  const match = disposition.match(/filename\*=UTF-8''(.+)/) || disposition.match(/filename="(.+)"/);
  const name = match ? decodeURIComponent(match[1]) : fallbackName;
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

export async function login(email: string, password: string) {
  const data = await api.post<{
    access_token: string;
    refresh_token: string;
    user: User;
  }>("/auth/login", { email, password });
  saveSession(data.access_token, data.refresh_token, data.user);
  return data.user;
}

export async function register(payload: {
  email: string;
  password: string;
  nickname?: string;
  role?: string;
}) {
  const data = await api.post<{
    access_token: string;
    refresh_token: string;
    user: User;
  }>("/auth/register", payload);
  saveSession(data.access_token, data.refresh_token, data.user);
  return data.user;
}

export function logout() {
  clearSession();
  if (typeof window !== "undefined") window.location.href = "/login";
}
