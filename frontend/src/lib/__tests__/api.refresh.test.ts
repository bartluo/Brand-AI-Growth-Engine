// Stage 17 T4 P1 — 主动刷新 / 401 被动刷新重试 / singleflight / 刷新失败退出 黑盒测试。
// 测试对象：src/lib/api.ts（经公共 apiFetch 驱动内部 authedFetch/doRefresh）。
// 关键：所有用例通过真实 localStorage + fetch mock 驱动，不改 api.ts/auth.ts 任何业务规则。
import { beforeEach, afterEach, describe, expect, it, vi } from "vitest";
import { apiFetch } from "../api";
import { storeAuth } from "../auth";
import { clearAuthStorage, installFetchMock, makeFakeJwt, mockResponse, type FetchCall } from "./helpers";

const PATH = "/api/v1/brands";
const REFRESH_PATH = "/api/v1/auth/refresh";

const newAccess = () => makeFakeJwt({ expiresInSeconds: 1800 });
const newRefresh = () => "fake-refresh-rotated";

// 模拟 refresh 成功响应，并断言其请求体携带旧 refresh_token
function refreshOk(calls: FetchCall[], oldRefresh: string) {
  return (url: string) => {
    if (url.endsWith(REFRESH_PATH)) {
      const body = JSON.parse((calls.at(-1)?.options.body as string) ?? "{}");
      if (body.refresh_token !== oldRefresh) {
        return mockResponse({ status: 500, json: { detail: "wrong refresh token" } });
      }
      return mockResponse({ json: { access_token: newAccess(), refresh_token: newRefresh() } });
    }
    return mockResponse({ status: 500, json: { detail: "unexpected url" } });
  };
}

describe("主动 token 刷新（5 分钟窗口）", () => {
  beforeEach(() => {
    clearAuthStorage();
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("token 仍在有效期（>5 分钟）且非白名单路径：不主动刷新", async () => {
    storeAuth(makeFakeJwt({ expiresInSeconds: 3600 }), "fake-refresh-token");
    const { calls } = installFetchMock((url) =>
      url.endsWith(REFRESH_PATH)
        ? mockResponse({ status: 500, json: { detail: "should not refresh" } })
        : mockResponse({ json: { ok: 1 } }),
    );

    await apiFetch(PATH);

    expect(calls.some((c) => c.url.endsWith(REFRESH_PATH))).toBe(false);
    expect(calls).toHaveLength(1);
  });

  it("token 进入 5 分钟窗口且存在 refresh_token：先刷新再发原请求，原请求携带新 token", async () => {
    const oldAccess = makeFakeJwt({ expiresInSeconds: 60 });
    const oldRefresh = "fake-refresh-token";
    storeAuth(oldAccess, oldRefresh);
    const { calls } = installFetchMock((url) => {
      if (url.endsWith(REFRESH_PATH)) {
        return mockResponse({ json: { access_token: newAccess(), refresh_token: newRefresh() } });
      }
      return mockResponse({ json: { ok: 1 } });
    });

    await apiFetch(PATH);

    const refreshCalls = calls.filter((c) => c.url.endsWith(REFRESH_PATH));
    expect(refreshCalls).toHaveLength(1);
    // 业务请求排在 refresh 之后，且不再携带旧 token
    const bizCall = calls.find((c) => !c.url.endsWith(REFRESH_PATH))!;
    const auth = (bizCall.options.headers as Record<string, string>).Authorization;
    expect(auth).toMatch(/^Bearer /);
    expect(auth).not.toBe(`Bearer ${oldAccess}`);
    // 新 token 已落库（storeAuth 被真实调用），且业务请求携带的就是落库的新 token
    const stored = localStorage.getItem("bage.access_token");
    expect(stored).not.toBe(oldAccess);
    expect(auth).toBe(`Bearer ${stored}`);
  });

  it("临期但没有 refresh_token：不发起刷新，直接发原请求", async () => {
    storeAuth(makeFakeJwt({ expiresInSeconds: 60 }), "fake-refresh-token");
    localStorage.removeItem("bage.refresh_token");
    const { calls } = installFetchMock((url) =>
      url.endsWith(REFRESH_PATH)
        ? mockResponse({ status: 500, json: { detail: "should not refresh" } })
        : mockResponse({ json: { ok: 1 } }),
    );

    await apiFetch(PATH);

    expect(calls.some((c) => c.url.endsWith(REFRESH_PATH))).toBe(false);
    expect(calls).toHaveLength(1);
  });

  it("access token 已过期（payload 判空）：不主动刷新，由 401 被动流程处理", async () => {
    // getCurrentPayload 对过期 token 返回 null → shouldProactiveRefresh 为 false
    storeAuth(makeFakeJwt({ expiresInSeconds: -120 }), "fake-refresh-token");
    const { calls } = installFetchMock(() => mockResponse({ json: { ok: 1 } }));

    await apiFetch(PATH);

    expect(calls.some((c) => c.url.endsWith(REFRESH_PATH))).toBe(false);
  });
});

describe("401 被动刷新与单次重试", () => {
  beforeEach(() => {
    clearAuthStorage();
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("首次 401 → refresh 成功 → 原请求仅重试一次且携带新 token → 返回成功数据", async () => {
    const oldAccess = makeFakeJwt({ expiresInSeconds: 3600 });
    const oldRefresh = "fake-refresh-token";
    storeAuth(oldAccess, oldRefresh);
    const { calls } = installFetchMock((url) => {
      if (url.endsWith(REFRESH_PATH)) return refreshOk(calls, oldRefresh)(url);
      // 第一次业务请求 401，之后（重试）成功
      const bizCount = calls.filter((c) => !c.url.endsWith(REFRESH_PATH)).length;
      return bizCount === 1 ? mockResponse({ status: 401, json: { detail: "expired" } })
        : mockResponse({ json: { retried: true } });
    });

    const data = await apiFetch<{ retried: boolean }>(PATH);

    expect(data).toEqual({ retried: true });
    const refreshCalls = calls.filter((c) => c.url.endsWith(REFRESH_PATH));
    const bizCalls = calls.filter((c) => !c.url.endsWith(REFRESH_PATH));
    expect(refreshCalls).toHaveLength(1);
    expect(bizCalls).toHaveLength(2);
    const retryAuth = (bizCalls[1].options.headers as Record<string, string>).Authorization;
    expect(retryAuth).not.toBe(`Bearer ${oldAccess}`);
  });

  it("401 重试时自定义头在两次请求中均保留，Authorization 从旧 Token 切到新 Token，仅刷新一次", async () => {
    const oldAccess = makeFakeJwt({ expiresInSeconds: 3600 });
    const oldRefresh = "fake-refresh-token";
    storeAuth(oldAccess, oldRefresh);
    const { calls } = installFetchMock((url) => {
      if (url.endsWith(REFRESH_PATH)) return refreshOk(calls, oldRefresh)(url);
      const bizCount = calls.filter((c) => !c.url.endsWith(REFRESH_PATH)).length;
      return bizCount === 1
        ? mockResponse({ status: 401, json: { detail: "expired" } })
        : mockResponse({ json: { retried: true } });
    });

    await apiFetch(PATH, { headers: { "X-Trace": "retry-trace" } });

    const bizCalls = calls.filter((c) => !c.url.endsWith(REFRESH_PATH));
    expect(bizCalls).toHaveLength(2);
    expect(calls.filter((c) => c.url.endsWith(REFRESH_PATH))).toHaveLength(1);

    const firstHeaders = bizCalls[0].options.headers as Record<string, string>;
    const secondHeaders = bizCalls[1].options.headers as Record<string, string>;
    // 自定义头在首次请求与重试请求中都保留
    expect(firstHeaders["X-Trace"]).toBe("retry-trace");
    expect(secondHeaders["X-Trace"]).toBe("retry-trace");
    // 首次携带旧 Token，重试切换为刷新后的新 Token
    expect(firstHeaders.Authorization).toBe(`Bearer ${oldAccess}`);
    expect(secondHeaders.Authorization).toMatch(/^Bearer /);
    expect(secondHeaders.Authorization).not.toBe(`Bearer ${oldAccess}`);
    // 重试与主请求一样强制 no-store
    expect(bizCalls[0].options.cache).toBe("no-store");
    expect(bizCalls[1].options.cache).toBe("no-store");
  });

  it("非 401 错误（403）不触发刷新，直接抛错", async () => {
    storeAuth(makeFakeJwt(), "fake-refresh-token");
    const { calls } = installFetchMock(() => mockResponse({ status: 403, json: { detail: "forbidden" } }));

    await expect(apiFetch(PATH)).rejects.toThrow("forbidden");
    expect(calls.some((c) => c.url.endsWith(REFRESH_PATH))).toBe(false);
    expect(calls).toHaveLength(1);
  });

  it("白名单路径返回 401 不刷新、不重试，直接按错误处理", async () => {
    storeAuth(makeFakeJwt(), "fake-refresh-token");
    const { calls } = installFetchMock(() => mockResponse({ status: 401, json: { detail: "bad credentials" } }));

    await expect(apiFetch("/api/v1/auth/login", { method: "POST" })).rejects.toThrow("bad credentials");
    expect(calls.some((c) => c.url.endsWith(REFRESH_PATH))).toBe(false);
    expect(calls).toHaveLength(1);
  });

  it("无 access token 时收到 401：不刷新（token 为空不进入被动分支），直接抛错", async () => {
    // 不 storeAuth；仅放 refresh token 也不应触发，因为被动分支要求首次请求带 token
    localStorage.setItem("bage.refresh_token", "orphan-refresh");
    const { calls } = installFetchMock(() => mockResponse({ status: 401, json: { detail: "no token" } }));

    await expect(apiFetch(PATH)).rejects.toThrow("no token");
    expect(calls.some((c) => c.url.endsWith(REFRESH_PATH))).toBe(false);
  });

  it("重试后再次 401：不无限循环，清 auth 并抛登录过期错误", async () => {
    const oldRefresh = "fake-refresh-token";
    storeAuth(makeFakeJwt(), oldRefresh);
    const { calls } = installFetchMock((url) => {
      if (url.endsWith(REFRESH_PATH)) return refreshOk(calls, oldRefresh)(url);
      return mockResponse({ status: 401, json: { detail: "still expired" } });
    });

    await expect(apiFetch(PATH)).rejects.toThrow("登录已过期，请重新登录");
    // 1 次 refresh + 2 次业务请求（首次 + 单次重试），不存在第三次重试
    expect(calls.filter((c) => c.url.endsWith(REFRESH_PATH))).toHaveLength(1);
    expect(calls.filter((c) => !c.url.endsWith(REFRESH_PATH))).toHaveLength(2);
    // 凭据被清理
    expect(localStorage.getItem("bage.access_token")).toBeNull();
    expect(localStorage.getItem("bage.refresh_token")).toBeNull();
  });
});

describe("singleflight：并发 401 只刷新一次", () => {
  beforeEach(() => {
    clearAuthStorage();
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("三个并发请求同时 401：refresh 仅调用一次，所有请求最终成功且不挂起", async () => {
    const oldRefresh = "fake-refresh-token";
    storeAuth(makeFakeJwt(), oldRefresh);
    const { calls } = installFetchMock((url) => {
      if (url.endsWith(REFRESH_PATH)) return refreshOk(calls, oldRefresh)(url);
      // 每个业务 path 的第一次调用 401，后续（重试）成功
      const bizForPath = calls.filter((c) => c.url === url);
      return bizForPath.length === 1
        ? mockResponse({ status: 401, json: { detail: "expired" } })
        : mockResponse({ json: { path: url } });
    });

    const results = await Promise.all([
      apiFetch("/api/v1/brands"),
      apiFetch("/api/v1/products"),
      apiFetch("/api/v1/facts"),
    ]);

    expect(results).toHaveLength(3);
    expect(calls.filter((c) => c.url.endsWith(REFRESH_PATH))).toHaveLength(1);
    // 每个业务路径恰好两次调用（首次 401 + 重试成功）
    for (const p of ["/api/v1/brands", "/api/v1/products", "/api/v1/facts"]) {
      expect(calls.filter((c) => c.url.endsWith(p) && !c.url.endsWith(REFRESH_PATH))).toHaveLength(2);
    }
    // 无重复退出：localStorage 中仍保留刷新后的凭据
    expect(localStorage.getItem("bage.access_token")).not.toBeNull();
  });
});

describe("刷新失败与退出处理", () => {
  beforeEach(() => {
    clearAuthStorage();
    // 统一从非 /login 路径开始，保证跳转分支可触发
    window.history.pushState({}, "", "/reports");
  });
  afterEach(() => {
    vi.restoreAllMocks();
    window.history.pushState({}, "", "/");
  });

  it("refresh 接口返回失败：清理凭据并跳转登录页（next 为当前路径）", async () => {
    storeAuth(makeFakeJwt(), "fake-refresh-token");
    const { calls } = installFetchMock((url) => {
      if (url.endsWith(REFRESH_PATH)) return mockResponse({ status: 401, json: { detail: "invalid refresh" } });
      return mockResponse({ status: 401, json: { detail: "expired" } });
    });

    await expect(apiFetch(PATH)).rejects.toThrow("登录已过期，请重新登录");

    expect(calls.filter((c) => c.url.endsWith(REFRESH_PATH))).toHaveLength(1);
    expect(localStorage.getItem("bage.access_token")).toBeNull();
    expect(localStorage.getItem("bage.refresh_token")).toBeNull();
    // 真实实现写 location.href；happy-dom 同步规范化 URL，验证跳转目标含 /login 与编码后的 next
    const href = window.location.href;
    expect(href).toContain("/login");
    expect(href).toContain("next=");
    expect(decodeURIComponent(href)).toContain("/reports");
  });

  it("refresh 发生网络错误：同样走清理 + 跳登录，不无限重试", async () => {
    storeAuth(makeFakeJwt(), "fake-refresh-token");
    window.history.pushState({}, "", "/audits");
    const { calls } = installFetchMock((url) => {
      if (url.endsWith(REFRESH_PATH)) throw new TypeError("refresh network error");
      return mockResponse({ status: 401, json: { detail: "expired" } });
    });

    await expect(apiFetch(PATH)).rejects.toThrow("登录已过期，请重新登录");
    expect(calls.filter((c) => c.url.endsWith(REFRESH_PATH))).toHaveLength(1);
    expect(localStorage.getItem("bage.access_token")).toBeNull();
    expect(decodeURIComponent(window.location.href)).toContain("/audits");
  });

  it("当前已在 /login 页时刷新失败：清理凭据但不重复跳转", async () => {
    window.history.pushState({}, "", "/login");
    storeAuth(makeFakeJwt(), "fake-refresh-token");
    const hrefBefore = window.location.href;
    installFetchMock((url) => {
      if (url.endsWith(REFRESH_PATH)) return mockResponse({ status: 401, json: { detail: "x" } });
      return mockResponse({ status: 401, json: { detail: "expired" } });
    });

    await expect(apiFetch(PATH)).rejects.toThrow("登录已过期，请重新登录");
    expect(localStorage.getItem("bage.access_token")).toBeNull();
    expect(window.location.href).toBe(hrefBefore);
  });
});
