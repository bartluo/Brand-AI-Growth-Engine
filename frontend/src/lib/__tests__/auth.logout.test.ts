// Stage 17 T4 P2 — 登出/清理（clearAuth、logout）与 SSR 守卫的真实行为测试。
// 项目无独立后端登出端点：logout 是 clearAuth + 本地跳转的薄封装，本测试不声称等价于服务端 JWT 吊销。
// 被测函数一律跑真实实现，不 mock；仅在 L5 拦截全局 fetch 观察 apiFetch 的真实鉴权头。
import { afterEach, describe, expect, it, vi } from "vitest";
import { apiFetch } from "@/lib/api";
import { clearAuth, getAccessToken, getRefreshToken, hasToken, logout, storeAuth } from "@/lib/auth";

const TOKEN_KEY = "bage.access_token";
const REFRESH_KEY = "bage.refresh_token";
const USER_KEY = "bage.user";
const COOKIE_NAME = "bage_access";
const ACCESS = "eyJhbGciOiJub25lIn0.fake-access-for-logout.sig";
const REFRESH = "eyJhbGciOiJub25lIn0.fake-refresh-for-logout.sig";

function readCookie(name: string): string | undefined {
  const item = document.cookie
    .split("; ")
    .find((entry) => entry.startsWith(`${name}=`));
  return item?.slice(name.length + 1);
}

function seedAuth() {
  storeAuth(ACCESS, REFRESH);
  localStorage.setItem(USER_KEY, JSON.stringify({ id: "u-logout" }));
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  localStorage.clear();
  document.cookie = "bage_access=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT";
});

describe("auth.ts 登出清理 clearAuth / logout", () => {
  it("L1：登出后 access_token 被清除", () => {
    seedAuth();
    expect(getAccessToken()).toBe(ACCESS);
    clearAuth();
    expect(localStorage.getItem(TOKEN_KEY)).toBeNull();
    expect(getAccessToken()).toBeNull();
  });

  it("L2：登出后 refresh_token 被清除", () => {
    seedAuth();
    expect(getRefreshToken()).toBe(REFRESH);
    clearAuth();
    expect(localStorage.getItem(REFRESH_KEY)).toBeNull();
    expect(getRefreshToken()).toBeNull();
  });

  it("L3：登出后认证 cookie bage_access 被清除", () => {
    seedAuth();
    expect(readCookie(COOKIE_NAME)).toBe(encodeURIComponent(ACCESS));
    clearAuth();
    expect(readCookie(COOKIE_NAME)).toBeUndefined();
    expect(document.cookie).toBe("");
  });

  it("L4：重复执行清理操作不会抛出异常，且保持已登出状态", () => {
    seedAuth();
    expect(() => {
      clearAuth();
      clearAuth();
      logout();
      logout();
    }).not.toThrow();
    expect(hasToken()).toBe(false);
    expect(localStorage.getItem(USER_KEY)).toBeNull();
  });

  it("L5：清理认证信息后，后续 API 请求不会继续注入旧 Token", async () => {
    seedAuth();
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      return new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });
    vi.stubGlobal("fetch", fetchMock);

    // 清理前：apiFetch 经真实 buildHeaders 注入内部 JWT
    await apiFetch("/api/v1/brands");
    const beforeHeaders = new Headers(fetchMock.mock.calls[0]?.[1]?.headers);
    expect(beforeHeaders.get("Authorization")).toBe(`Bearer ${ACCESS}`);

    // 执行登出清理
    clearAuth();
    expect(hasToken()).toBe(false);

    // 清理后：再次发起请求，Authorization 头不得再携带旧 token
    await apiFetch("/api/v1/brands");
    const afterInit = fetchMock.mock.calls[1]?.[1];
    const afterHeaders = new Headers(afterInit?.headers);
    expect(afterHeaders.get("Authorization")).toBeNull();
    // 兜底：序列化后的请求头中也不应出现旧 token 字面值
    expect(JSON.stringify(afterInit?.headers ?? {})).not.toContain(ACCESS);
    expect(afterInit?.cache).toBe("no-store");
  });

  it("L6：SSR 环境（window 不存在）调用认证工具不崩溃，全部走守卫返回安全值", () => {
    // happy-dom 下用 stubGlobal 模拟 SSR：typeof window === "undefined"
    vi.stubGlobal("window", undefined);
    expect(() => {
      expect(storeAuth(ACCESS, REFRESH)).toBeUndefined();
      expect(getAccessToken()).toBeNull();
      expect(getRefreshToken()).toBeNull();
      expect(hasToken()).toBe(false);
      expect(clearAuth()).toBeUndefined();
      expect(logout()).toBeUndefined();
    }).not.toThrow();
  });
});
