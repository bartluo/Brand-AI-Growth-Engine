// Stage 17 T4 P1 — apiFetch 基础请求 / 鉴权头 / FormData / 错误处理 黑盒测试。
// 测试对象：src/lib/api.ts 的公共导出 apiFetch / apiBase。
// 全部请求经 fetch mock 拦截，不访问真实网络、不读取真实凭据。
import { beforeEach, afterEach, describe, expect, it, vi } from "vitest";
import { apiFetch, apiBase } from "../api";
import { storeAuth } from "../auth";
import { clearAuthStorage, installFetchMock, makeFakeJwt, mockResponse } from "./helpers";

const PATH = "/api/v1/reports";
const FULL_URL = `${apiBase}${PATH}`;

describe("apiFetch: HTTP 方法与基础请求", () => {
  beforeEach(() => {
    clearAuthStorage();
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("GET：拼接 BASE、默认 no-store 且不伪造 Authorization", async () => {
    const { calls } = installFetchMock(() => mockResponse({ json: { ok: true } }));

    const data = await apiFetch<{ ok: boolean }>(PATH);

    expect(data).toEqual({ ok: true });
    expect(calls).toHaveLength(1);
    expect(calls[0].url).toBe(FULL_URL);
    expect(calls[0].options.method ?? "GET").toBe("GET");
    expect(calls[0].options.cache).toBe("no-store");
    expect(calls[0].options.headers).not.toHaveProperty("Authorization");
    // 非 FormData 请求默认 JSON Content-Type
    expect((calls[0].options.headers as Record<string, string>)["Content-Type"]).toBe("application/json");
  });

  it.each([
    ["POST", { a: 1 }],
    ["PUT", { a: 2 }],
    ["PATCH", { a: 3 }],
    ["DELETE", undefined],
  ])("%s：method 与 body 按入参透传", async (method, body) => {
    const { calls } = installFetchMock(() => mockResponse({ json: { id: 9 } }));

    await apiFetch(PATH, { method, body: body ? JSON.stringify(body) : undefined });

    expect(calls[0].options.method).toBe(method);
    if (body) {
      expect(calls[0].options.body).toBe(JSON.stringify(body));
    } else {
      expect(calls[0].options.body).toBeUndefined();
    }
  });

  it("204 No Content 返回 undefined 且不解析 body", async () => {
    const { calls } = installFetchMock(() => mockResponse({ status: 204, text: "" }));

    const result = await apiFetch(PATH);

    expect(result).toBeUndefined();
    expect(calls).toHaveLength(1);
  });

  it("调用方自定义 headers 与默认头合并，且调用方可覆盖默认值", async () => {
    const { calls } = installFetchMock(() => mockResponse({ json: {} }));

    await apiFetch(PATH, { headers: { "X-Trace": "trace-1", "Content-Type": "application/custom" } });

    const headers = calls[0].options.headers as Record<string, string>;
    expect(headers["X-Trace"]).toBe("trace-1");
    // 真实实现中调用方 headers 在展开顺序最后，优先级最高
    expect(headers["Content-Type"]).toBe("application/custom");
  });
});

describe("apiFetch: JWT Bearer 注入", () => {
  beforeEach(() => {
    clearAuthStorage();
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("存在 access token 时注入 Authorization Bearer", async () => {
    const token = makeFakeJwt();
    storeAuth(token, "fake-refresh-token");
    const { calls } = installFetchMock(() => mockResponse({ json: {} }));

    await apiFetch(PATH);

    expect((calls[0].options.headers as Record<string, string>).Authorization).toBe(`Bearer ${token}`);
  });

  // BUG-1 修复后：内部 JWT Authorization 由 buildHeaders 收口，调用方无法通过自定义 headers 覆盖内部 Bearer。
  it("调用方自定义 Authorization 不能覆盖内部 JWT（内部鉴权头优先级最高）", async () => {
    const token = makeFakeJwt();
    storeAuth(token, "fake-refresh-token");
    const { calls } = installFetchMock(() => mockResponse({ json: {} }));

    await apiFetch(PATH, { headers: { Authorization: "Bearer caller-attempted-override" } });

    expect((calls[0].options.headers as Record<string, string>).Authorization).toBe(`Bearer ${token}`);
  });

  it("AUTH_PATHS 白名单请求不触发主动刷新（临期 token 也直接发出原请求）", async () => {
    // 临期：60s 后过期，落在 5 分钟主动刷新窗口内
    storeAuth(makeFakeJwt({ expiresInSeconds: 60 }), "fake-refresh-token");
    const { calls } = installFetchMock((url) =>
      mockResponse({ json: url.endsWith("/auth/login") ? { token: "x" } : {} }),
    );

    await apiFetch("/api/v1/auth/login", { method: "POST", body: JSON.stringify({ u: 1 }) });

    // 只有登录请求本身，没有 /auth/refresh
    expect(calls).toHaveLength(1);
    expect(calls[0].url.endsWith("/auth/login")).toBe(true);
  });
});

describe("apiFetch: FormData", () => {
  beforeEach(() => {
    clearAuthStorage();
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("FormData 请求不手动设置 Content-Type，由浏览器生成 boundary，其他头保留", async () => {
    const token = makeFakeJwt({ expiresInSeconds: 1800 });
    storeAuth(token, "fake-refresh-token");
    const { calls } = installFetchMock(() => mockResponse({ json: { uploaded: true } }));
    const form = new FormData();
    form.append("file", new Blob(["x"]), "doc.txt");

    await apiFetch("/api/v1/knowledge/upload", { method: "POST", body: form, headers: { "X-Trace": "t" } });

    const headers = calls[0].options.headers as Record<string, string>;
    // 不手动设置 multipart Content-Type，boundary 交给浏览器
    expect(headers).not.toHaveProperty("Content-Type");
    expect(calls[0].options.body).toBe(form);
    expect(headers["X-Trace"]).toBe("t");
    // BUG-1 修复后：FormData 请求的内部 Bearer 不再被自定义 headers 冲掉
    expect(headers.Authorization).toBe(`Bearer ${token}`);
  });

  // BUG-1 修复后反转（修复前此处断言为 not.toHaveProperty("Authorization")，固化缺陷行为）：
  // 调用方传入自定义 headers 时，内部 JWT Authorization 与自定义头必须同时存在。
  it("已认证请求带自定义头时 Authorization 与自定义头同时保留（BUG-1 修复验证）", async () => {
    const token = makeFakeJwt({ expiresInSeconds: 1800 });
    storeAuth(token, "fake-refresh-token");
    const { calls } = installFetchMock(() => mockResponse({ json: {} }));

    await apiFetch(PATH, { headers: { "X-Trace": "t" } });

    const headers = calls[0].options.headers as Record<string, string>;
    expect(headers.Authorization).toBe(`Bearer ${token}`);
    expect(headers["X-Trace"]).toBe("t");
    expect(headers["Content-Type"]).toBe("application/json");
  });
});

describe("apiFetch: HeadersInit 三种形态与 cache 保护（BUG-1 回归）", () => {
  beforeEach(() => {
    clearAuthStorage();
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("普通对象 headers：X-Trace 与内部 Bearer 同时存在", async () => {
    const token = makeFakeJwt();
    storeAuth(token, "fake-refresh-token");
    const { calls } = installFetchMock(() => mockResponse({ json: {} }));

    await apiFetch(PATH, { headers: { "X-Trace": "from-object" } });

    const headers = calls[0].options.headers as Record<string, string>;
    expect(headers["X-Trace"]).toBe("from-object");
    expect(headers.Authorization).toBe(`Bearer ${token}`);
  });

  it("Headers 实例 headers：自定义头与内部 Bearer 正确合并", async () => {
    const token = makeFakeJwt();
    storeAuth(token, "fake-refresh-token");
    const { calls } = installFetchMock(() => mockResponse({ json: {} }));
    const custom = new Headers();
    custom.set("X-Trace", "from-headers-instance");

    await apiFetch(PATH, { headers: custom });

    const headers = calls[0].options.headers as Record<string, string>;
    expect(headers["X-Trace"]).toBe("from-headers-instance");
    expect(headers.Authorization).toBe(`Bearer ${token}`);
  });

  it("[string,string][] 键值数组 headers：自定义头与内部 Bearer 正确合并", async () => {
    const token = makeFakeJwt();
    storeAuth(token, "fake-refresh-token");
    const { calls } = installFetchMock(() => mockResponse({ json: {} }));
    const custom: [string, string][] = [["X-Trace", "from-array"]];

    await apiFetch(PATH, { headers: custom });

    const headers = calls[0].options.headers as Record<string, string>;
    expect(headers["X-Trace"]).toBe("from-array");
    expect(headers.Authorization).toBe(`Bearer ${token}`);
  });

  it("无 token 时不伪造 Authorization，调用方自带 Authorization 原样透传", async () => {
    const { calls } = installFetchMock(() => mockResponse({ json: {} }));

    await apiFetch(PATH, { headers: { Authorization: "Bearer passthrough-no-token" } });

    const headers = calls[0].options.headers as Record<string, string>;
    expect(headers.Authorization).toBe("Bearer passthrough-no-token");
  });

  it("cache 始终强制 no-store，调用方无法通过 init.cache 覆盖安全策略", async () => {
    const { calls } = installFetchMock(() => mockResponse({ json: {} }));

    await apiFetch(PATH, { cache: "force-cache" });

    expect(calls[0].options.cache).toBe("no-store");
  });
});

describe("apiFetch: 错误处理", () => {
  beforeEach(() => {
    clearAuthStorage();
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("JSON detail 错误：抛出 detail 消息", async () => {
    installFetchMock(() => mockResponse({ status: 400, json: { detail: "参数不合法" } }));

    await expect(apiFetch(PATH)).rejects.toThrow("参数不合法");
  });

  it("JSON message 错误：抛出 message 消息", async () => {
    installFetchMock(() => mockResponse({ status: 422, json: { message: "校验失败" } }));

    await expect(apiFetch(PATH)).rejects.toThrow("校验失败");
  });

  it("非 JSON 错误响应：回退 HTTP <status> 消息", async () => {
    installFetchMock(() =>
      mockResponse({
        status: 502,
        text: "Bad Gateway",
        headers: { "Content-Type": "text/plain" },
      }),
    );

    await expect(apiFetch(PATH)).rejects.toThrow("HTTP 502");
  });

  it("空错误响应（无 body）：回退 HTTP <status>", async () => {
    installFetchMock(() => mockResponse({ status: 500, text: "" }));

    await expect(apiFetch(PATH)).rejects.toThrow("HTTP 500");
  });

  it("fetch 网络异常：原始异常向上抛出，不被吞掉", async () => {
    installFetchMock(() => {
      throw new TypeError("network down");
    });

    await expect(apiFetch(PATH)).rejects.toThrow("network down");
  });

  it("非 2xx 不会返回错误体数据，而是 reject", async () => {
    installFetchMock(() => mockResponse({ status: 403, json: { detail: "forbidden" } }));

    await expect(apiFetch(PATH)).rejects.toThrow("forbidden");
  });
});

describe("apiBase：Base URL 读取", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.restoreAllMocks();
  });

  it("无环境变量时使用编译期默认 127.0.0.1:8000，且测试不访问真实生产地址", async () => {
    expect(apiBase).toBe("http://127.0.0.1:8000");
    const { calls } = installFetchMock(() => mockResponse({ json: {} }));
    await apiFetch(PATH);
    expect(calls[0].url.startsWith("http://127.0.0.1:8000")).toBe(true);
  });

  it("设置 NEXT_PUBLIC_API_BASE 后重新加载模块，URL 按新 BASE 拼接", async () => {
    vi.stubEnv("NEXT_PUBLIC_API_BASE", "http://test-api.local:9000");
    vi.resetModules();
    const fresh = await import("../api");
    const { calls } = installFetchMock(() => mockResponse({ json: {} }));

    await fresh.apiFetch("/api/v1/brands");

    expect(fresh.apiBase).toBe("http://test-api.local:9000");
    expect(calls[0].url).toBe("http://test-api.local:9000/api/v1/brands");
  });
});
