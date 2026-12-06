// Stage 17 T4 P1 — apiFetchBlob 下载行为黑盒测试。
// 注意：parseContentDisposition 的 10 个解析细节用例继续由 Wave 2.3 node:test 独立守护，
// 本文件只验证 apiFetchBlob 对 Content-Disposition 的"接线"行为与错误路径，不重复那 10 个用例。
import { beforeEach, afterEach, describe, expect, it, vi } from "vitest";
import { apiFetchBlob } from "../api";
import { storeAuth } from "../auth";
import { clearAuthStorage, installFetchMock, makeFakeJwt, mockResponse } from "./helpers";

const PATH = "/api/v1/reports/export?format=csv";

describe("apiFetchBlob: 成功下载", () => {
  beforeEach(() => {
    clearAuthStorage();
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("返回 Blob 与 Content-Disposition 中的文件名", async () => {
    storeAuth(makeFakeJwt(), "fake-refresh-token");
    const body = new Blob(["a,b,c"], { type: "text/csv" });
    const { calls } = installFetchMock(() =>
      mockResponse({
        status: 200,
        blob: body,
        headers: { "Content-Disposition": 'attachment; filename="sales.csv"' },
      }),
    );

    const result = await apiFetchBlob(PATH);

    expect(result.filename).toBe("sales.csv");
    expect(result.blob).toBeInstanceOf(Blob);
    expect(await result.blob.text()).toBe("a,b,c");
    // 下载请求同样带鉴权头与 no-store
    expect((calls[0].options.headers as Record<string, string>).Authorization).toMatch(/^Bearer /);
    expect(calls[0].options.cache).toBe("no-store");
  });

  it("Blob 请求携带自定义头时 JWT 不丢失，文件名与 no-store 行为不变（BUG-1 回归）", async () => {
    const token = makeFakeJwt();
    storeAuth(token, "fake-refresh-token");
    const { calls } = installFetchMock(() =>
      mockResponse({
        blob: new Blob(["x"]),
        headers: { "Content-Disposition": 'attachment; filename="trace.csv"' },
      }),
    );

    const result = await apiFetchBlob(PATH, { headers: { "X-Trace": "blob-trace" } });

    const headers = calls[0].options.headers as Record<string, string>;
    expect(headers.Authorization).toBe(`Bearer ${token}`);
    expect(headers["X-Trace"]).toBe("blob-trace");
    expect(calls[0].options.cache).toBe("no-store");
    expect(result.filename).toBe("trace.csv");
  });

  it("RFC5987 filename* 优先于普通 filename（接线验证，不重复 node:test 的 10 个解析用例）", async () => {
    installFetchMock(() =>
      mockResponse({
        blob: new Blob(["x"]),
        headers: {
          "Content-Disposition":
            "attachment; filename=\"old.csv\"; filename*=UTF-8''%E6%8A%A5%E5%91%8A.csv",
        },
      }),
    );

    const result = await apiFetchBlob(PATH);
    expect(result.filename).toBe("报告.csv");
  });

  it("缺少 Content-Disposition 时按 query 中的 format 回退默认文件名", async () => {
    installFetchMock(() => mockResponse({ blob: new Blob(["x"]) }));

    const csv = await apiFetchBlob("/api/v1/reports/export?format=csv");
    expect(csv.filename).toBe("report.csv");

    const md = await apiFetchBlob("/api/v1/reports/export?format=markdown");
    expect(md.filename).toBe("report.md");

    const json = await apiFetchBlob("/api/v1/reports/export?format=json");
    expect(json.filename).toBe("report.json");
  });

  it("缺少 Content-Disposition 且无 format 参数时回退 report.download", async () => {
    installFetchMock(() => mockResponse({ blob: new Blob(["x"]) }));

    const result = await apiFetchBlob("/api/v1/reports/export");
    expect(result.filename).toBe("report.download");
  });

  it("未知 format 值回退 report.download", async () => {
    installFetchMock(() => mockResponse({ blob: new Blob(["x"]) }));

    const result = await apiFetchBlob("/api/v1/reports/export?format=wat");
    expect(result.filename).toBe("report.download");
  });
});

describe("apiFetchBlob: 错误与 401 重试", () => {
  beforeEach(() => {
    clearAuthStorage();
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("非 2xx 抛错，不会把错误响应当成 Blob 返回", async () => {
    installFetchMock(() => mockResponse({ status: 403, json: { detail: "forbidden" } }));

    await expect(apiFetchBlob(PATH)).rejects.toThrow("forbidden");
  });

  it("500 非 JSON 错误回退 HTTP 500", async () => {
    installFetchMock(() => mockResponse({ status: 500, text: "boom" }));

    await expect(apiFetchBlob(PATH)).rejects.toThrow("HTTP 500");
  });

  it("401 时复用统一刷新重试流程，重试成功后返回 Blob 与文件名", async () => {
    const oldRefresh = "fake-refresh-token";
    storeAuth(makeFakeJwt(), oldRefresh);
    const { calls } = installFetchMock((url) => {
      if (url.endsWith("/auth/refresh")) {
        return mockResponse({
          json: { access_token: makeFakeJwt({ expiresInSeconds: 1800 }), refresh_token: "rotated" },
        });
      }
      const bizCount = calls.filter((c) => !c.url.endsWith("/auth/refresh")).length;
      return bizCount === 1
        ? mockResponse({ status: 401, json: { detail: "expired" } })
        : mockResponse({
            blob: new Blob(["data"]),
            headers: { "Content-Disposition": 'attachment; filename="ok.csv"' },
          });
    });

    const result = await apiFetchBlob(PATH);

    expect(result.filename).toBe("ok.csv");
    expect(calls.filter((c) => c.url.endsWith("/auth/refresh"))).toHaveLength(1);
    expect(calls.filter((c) => !c.url.endsWith("/auth/refresh"))).toHaveLength(2);
  });
});
