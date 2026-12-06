// Stage 17 T4 P1 — API Client 测试公共辅助（仅测试用，不进入生产构建入口）。
// 所有 token 均为本地构造的虚拟 JWT（payload 仅含测试字段），不含任何真实凭据。
import { vi } from "vitest";

export function b64url(input: string): string {
  return Buffer.from(input, "utf8")
    .toString("base64")
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");
}

export type FakeJwtOptions = {
  /** 相对当前时间的过期偏移（秒）。正数表示未来过期，负数表示已过期。 */
  expiresInSeconds?: number;
  role_code?: string;
  is_super_admin?: boolean;
};

// 构造结构合法但无有效签名的测试 JWT；api/auth 侧只做 base64 解码，不校验签名（签名由后端负责）。
export function makeFakeJwt(opts: FakeJwtOptions = {}): string {
  const header = b64url(JSON.stringify({ alg: "none", typ: "JWT" }));
  const nowSec = Math.floor(Date.now() / 1000);
  const payload = b64url(
    JSON.stringify({
      sub: "test-user",
      type: "access",
      role_code: opts.role_code ?? "analyst",
      brand_ids: ["brand-test"],
      org_id: "org-test",
      org_role: null,
      is_super_admin: opts.is_super_admin ?? false,
      iat: nowSec,
      // 默认 30 分钟有效期，刻意落在 5 分钟主动刷新窗口之外，避免基础请求用例意外触发刷新；
      // 需要"临期"语义的用例显式传入 expiresInSeconds（如 60）。
      exp: nowSec + (opts.expiresInSeconds ?? 1800),
    }),
  );
  return `${header}.${payload}.fake-signature`;
}

export type MockResponseInit = {
  status?: number;
  ok?: boolean;
  json?: unknown;
  text?: string;
  headers?: Record<string, string>;
  blob?: Blob;
};

// 构造最小 Response 替身；ok 未显式给出时按 2xx 推导，贴近真实 fetch 响应语义。
export function mockResponse(init: MockResponseInit = {}): Response {
  const status = init.status ?? 200;
  const ok = init.ok ?? (status >= 200 && status < 300);
  const headers = new Headers(init.headers ?? {});
  const body = init.json !== undefined ? JSON.stringify(init.json) : (init.text ?? "");
  return {
    ok,
    status,
    headers,
    json: async () => (init.json !== undefined ? init.json : JSON.parse(body)),
    text: async () => body,
    blob: async () => init.blob ?? new Blob([body], { type: headers.get("Content-Type") ?? "application/octet-stream" }),
  } as unknown as Response;
}

// 记录每次 fetch 调用的入参，供断言真实 api.ts 构造的 url/options（而非只断言 mock 被调用）。
export type FetchCall = { url: string; options: RequestInit };

export function installFetchMock(handler: (url: string, options: RequestInit) => Promise<Response> | Response) {
  const calls: FetchCall[] = [];
  const spy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = typeof input === "string" ? input : String(input);
    const options = (init ?? {}) as RequestInit;
    calls.push({ url, options });
    return handler(url, options);
  });
  return { spy, calls };
}

export function clearAuthStorage(): void {
  localStorage.clear();
  document.cookie = "bage_access=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT";
}
