// 统一 API Client：JWT 自动 refresh + 401 跳登录（浏览器端仅使用 JWT Bearer，不内置静态 API Key）
import { getAccessToken, getRefreshToken, clearAuth, storeAuth, getCurrentPayload } from "./auth";

const BASE = process.env.NEXT_PUBLIC_API_BASE || "http://127.0.0.1:8000";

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

// 导出格式 → 后端无法提供文件名时的安全默认名（扩展名与后端 export_report 保持一致）
const DEFAULT_BLOB_FILENAMES: Record<string, string> = {
  markdown: "report.md",
  md: "report.md",
  txt: "report.txt",
  text: "report.txt",
  html: "report.html",
  csv: "report.csv",
  json: "report.json",
};

// 仅取文件名本身，剥除任何路径/控制字符，避免响应头内容被拼成危险路径
function sanitizeFilename(name: string): string {
  const trimmed = name.trim().replace(/^["']|["']$/g, "");
  const base = trimmed.split(/[\\/]/).pop() || "";
  const cleaned = base.replace(/[\x00-\x1f]/g, "").trim();
  return cleaned;
}

// 解析 Content-Disposition：优先 filename*（RFC 5987，含 UTF-8 编码），其次 filename；失败回退默认名
export function parseContentDisposition(disposition: string | null, fallback: string): string {
  if (!disposition) return fallback;

  const star = /filename\*\s*=\s*([^;]+)/i.exec(disposition);
  if (star) {
    const raw = star[1].trim().replace(/^["']|["']$/g, "");
    const idx = raw.indexOf("'");
    // 形如 UTF-8''%E6%8A%A5%E5%91%8A.md：跳过 charset'lang' 前缀后做 percent-decode
    const value = idx >= 0 ? raw.slice(raw.indexOf("'", idx + 1) + 1) : raw;
    try {
      const decoded = decodeURIComponent(value);
      const safe = sanitizeFilename(decoded);
      if (safe) return safe;
    } catch {
      // 解码失败则继续尝试普通 filename
    }
  }

  const plain = /filename\s*=\s*([^;]+)/i.exec(disposition);
  if (plain) {
    const safe = sanitizeFilename(plain[1]);
    if (safe) return safe;
  }

  return fallback;
}

// 把任意合法 HeadersInit（普通对象 / Headers 实例 / [key, value][] 数组）归一化为普通对象，
// 不依赖不安全的 `as Record<string, string>` 假设，避免数组/实例形态被错误展开。
function normalizeHeaders(input?: HeadersInit): Record<string, string> {
  const out: Record<string, string> = {};
  if (!input) return out;
  if (input instanceof Headers) {
    input.forEach((value, key) => {
      out[key] = value;
    });
    return out;
  }
  if (Array.isArray(input)) {
    for (const [key, value] of input) {
      out[key] = value;
    }
    return out;
  }
  for (const [key, value] of Object.entries(input)) {
    out[key] = value;
  }
  return out;
}

// 请求头合并策略（主请求与 401 重试共用）：
// 1. 非 FormData 请求先放默认 JSON Content-Type（FormData 不设置，boundary 交给浏览器）；
// 2. 再叠加调用方自定义头（调用方可覆盖默认 Content-Type、保留 X-* 等自定义头）；
// 3. 最后由内部 JWT Authorization 收口——只要本地存在 token，调用方无法覆盖或冲掉内部 Bearer；
//    无 token 时不伪造 Authorization，调用方自带的 Authorization 原样保留。
function buildHeaders(init: RequestInit | undefined, token: string | null): Record<string, string> {
  const merged: Record<string, string> = {
    ...(init?.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
    ...normalizeHeaders(init?.headers),
  };
  if (token) {
    merged.Authorization = `Bearer ${token}`;
  }
  return merged;
}

// 共享认证传输层：JSON 与 Blob 请求复用同一套 JWT 注入 / 主动刷新 / 401 被动刷新重试 / 跳登录。
// 返回原始 Response（已通过 401 重试且 resp.ok 为真，或 204）；非 2xx 由调用方按内容类型处理。
async function authedFetch(path: string, init?: RequestInit): Promise<Response> {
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

  const token = getAccessToken();
  // 经统一合并函数处理 HeadersInit 三种形态；内部 Authorization 优先级由 buildHeaders 收口。
  const headers = buildHeaders(init, token);

  // cache 固定 no-store 且放在最后，防止 init 意外覆盖安全策略；其余 init 字段（method/body/signal 等）照常透传。
  const resp = await fetch(`${BASE}${path}`, { ...init, headers, cache: "no-store" });

  if (resp.status === 401 && !isAuthPath && token) {
    // JWT 过期 → 尝试 refresh 一次
    const savedRefreshToken = getRefreshToken();
    if (savedRefreshToken) {
      try {
        if (!refreshPromise) refreshPromise = doRefresh().finally(() => { refreshPromise = null; });
        const newToken = await refreshPromise;
        // 重试原请求：与主请求完全相同的 headers 合并策略（自定义头保留 + 新 JWT 收口），cache 同样强制 no-store。
        const retryHeaders = buildHeaders(init, newToken);
        const retryResp = await fetch(`${BASE}${path}`, { ...init, headers: retryHeaders, cache: "no-store" });
        if (retryResp.ok) {
          return retryResp;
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

  return resp;
}

// 从非 2xx 响应提取可读错误（错误体通常是 JSON {detail|message}）
async function extractError(resp: Response): Promise<Error> {
  let message = `HTTP ${resp.status}`;
  try {
    const data = await resp.json();
    message = data.detail || data.message || message;
  } catch { /* 非 JSON 错误响应 */ }
  return new Error(message);
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await authedFetch(path, init);

  if (!resp.ok) {
    throw await extractError(resp);
  }
  if (resp.status === 204) return undefined as T;
  return resp.json() as Promise<T>;
}

export interface BlobResult {
  blob: Blob;
  filename: string;
}

// 带鉴权的文件下载：复用 authedFetch 的 JWT/刷新/重试；非 2xx 不会被当成文件，而是抛错由调用方提示
export async function apiFetchBlob(path: string, init?: RequestInit): Promise<BlobResult> {
  const resp = await authedFetch(path, init);

  if (!resp.ok) {
    throw await extractError(resp);
  }

  const blob = await resp.blob();
  // 后端当前总会返回 Content-Disposition；这里仅在响应头缺失/不可解析时按请求 format 兜底
  const formatMatch = /[?&]format=([a-z0-9]+)/i.exec(path);
  const fallback = (formatMatch && DEFAULT_BLOB_FILENAMES[formatMatch[1]]) || "report.download";
  const filename = parseContentDisposition(resp.headers.get("Content-Disposition"), fallback);
  return { blob, filename };
}

export const apiBase = BASE;
