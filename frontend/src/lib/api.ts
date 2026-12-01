// 统一 API Client：JWT 自动 refresh + 401 跳登录 + X-API-Key fallback
import { getAccessToken, getRefreshToken, clearAuth, storeAuth, getCurrentPayload } from "./auth";

const BASE = process.env.NEXT_PUBLIC_API_BASE || "http://127.0.0.1:8000";
const API_KEY = process.env.NEXT_PUBLIC_API_KEY || "";

// 白名单：这些路径 401 不要触发 refresh 或跳登录（认证端点自己）
const AUTH_PATHS = ["/api/v1/auth/login", "/api/v1/auth/register", "/api/v1/auth/refresh", "/ready"];

// 单飞：多个并发请求同时 401 时只 refresh 一次
let refreshPromise: Promise<string> | null = null;

async function doRefresh(): Promise<string> {
  const refreshToken = getRefreshToken();
  if (!refreshToken) throw new Error("no refresh token");

  const resp = await fetch(`${BASE}/api/v1/auth/refresh`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token: refreshToken }),
  });

  if (!resp.ok) {
    throw new Error(`refresh failed ${resp.status}`);
  }
  const data = await resp.json() as { access_token: string; refresh_token: string };
  storeAuth(data.access_token, data.refresh_token);
  return data.access_token;
}

// 调用点：token 即将过期（<30s）时主动 refresh，避免首帧 401
function shouldProactiveRefresh(): boolean {
  const p = getCurrentPayload();
  if (!p) return false;
  // 提前 5 分钟 refresh（给用户操作留缓冲）
  return p.exp * 1000 - 300_000 < Date.now();
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const isAuthPath = AUTH_PATHS.some((p) => path.startsWith(p));

  // 主动 refresh：token 快过期且有 refresh_token
  if (!isAuthPath && shouldProactiveRefresh() && getRefreshToken()) {
    try {
      if (!refreshPromise) refreshPromise = doRefresh().finally(() => { refreshPromise = null; });
      await refreshPromise;
    } catch {
      // refresh 失败不阻塞主流程，主请求发出后会被 401 处理
    }
  }

  let token = getAccessToken();

  const headers: Record<string, string> = {
    ...(init?.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...(!token && API_KEY ? { "X-API-Key": API_KEY } : {}),
    ...((init?.headers || {}) as Record<string, string>),
  };

  const resp = await fetch(`${BASE}${path}`, { headers, cache: "no-store", ...init });

  if (resp.status === 401 && !isAuthPath && token) {
    // JWT 过期 → 尝试 refresh 一次
    const savedRefreshToken = getRefreshToken();
    if (savedRefreshToken) {
      try {
        if (!refreshPromise) refreshPromise = doRefresh().finally(() => { refreshPromise = null; });
        const newToken = await refreshPromise;
        // 重试原请求
        const retryHeaders: Record<string, string> = { ...headers, Authorization: `Bearer ${newToken}` };
        const retryResp = await fetch(`${BASE}${path}`, { headers: retryHeaders, cache: "no-store", ...init });
        if (retryResp.ok) {
          if (retryResp.status === 204) return undefined as T;
          return retryResp.json() as Promise<T>;
        }
        // 重试还是 401 → refresh_token 也失效了
      } catch {
        // refresh 失败 → 继续下面的跳登录流程
      }
    }
    // 彻底失效 → 清 auth + 跳登录
    clearAuth();
    if (typeof window !== "undefined" && !window.location.pathname.startsWith("/login")) {
      const next = encodeURIComponent(window.location.pathname + window.location.search);
      window.location.href = `/login?next=${next}`;
    }
    throw new Error("登录已过期，请重新登录");
  }

  if (!resp.ok) {
    let message = `HTTP ${resp.status}`;
    try {
      const data = await resp.json();
      message = data.detail || data.message || message;
    } catch { /* 非 JSON 错误响应 */ }
    throw new Error(message);
  }
  if (resp.status === 204) return undefined as T;
  return resp.json() as Promise<T>;
}

export const apiBase = BASE;
