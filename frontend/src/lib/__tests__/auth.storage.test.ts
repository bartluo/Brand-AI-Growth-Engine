// Stage 17 T4 P2 — auth.ts Token 存储（localStorage + bage_access cookie）真实行为测试。
// 不 mock 任何被测函数（storeAuth/clearAuth/getAccessToken/hasToken 均跑真实实现），
// 使用 happy-dom 提供的真实 localStorage / document.cookie；每个用例自行清理状态。
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  clearAuth,
  getAccessToken,
  getRefreshToken,
  hasToken,
  storeAuth,
} from "@/lib/auth";

const TOKEN_KEY = "bage.access_token";
const REFRESH_KEY = "bage.refresh_token";
const USER_KEY = "bage.user";
const COOKIE_NAME = "bage_access";
const ACCESS = "eyJhbGciOiJub25lIn0.fake-access-payload.sig";
const REFRESH = "eyJhbGciOiJub25lIn0.fake-refresh-payload.sig";

// 读取 document.cookie 中指定 cookie 的名值对（happy-dom 的 document.cookie 只回读名值，
// 不暴露 Secure/SameSite/max-age 等属性——这些属性在 S3-S5 通过拦截 setter 的赋值字符串单独断言）。
function readCookie(name: string): string | undefined {
  const item = document.cookie
    .split("; ")
    .find((entry) => entry.startsWith(`${name}=`));
  return item?.slice(name.length + 1);
}

// 捕获生产代码写入 document.cookie 的原始赋值字符串（含属性），用于断言浏览器回读 API 不暴露的部分。
// 返回 vi mock 本身，需在触发写入之后再读取 mock.calls。
function captureCookieWrites() {
  return vi.spyOn(document, "cookie", "set");
}

function cookieWrites(setter: ReturnType<typeof vi.spyOn>): string[] {
  return setter.mock.calls.map((entry) => entry[0] as string);
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  localStorage.clear();
  document.cookie = "bage_access=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT";
});

describe("auth.ts storeAuth 写入 localStorage", () => {
  it("S1：storeAuth 正确写入 access_token", () => {
    storeAuth(ACCESS, REFRESH);
    expect(localStorage.getItem(TOKEN_KEY)).toBe(ACCESS);
  });

  it("S2：storeAuth 正确写入 refresh_token", () => {
    storeAuth(ACCESS, REFRESH);
    expect(localStorage.getItem(REFRESH_KEY)).toBe(REFRESH);
  });

  it("S3：storeAuth 在 HTTP 源下正确设置 bage_access cookie（path/max-age/SameSite，无 Secure）", () => {
    expect(window.location.protocol).toBe("http:");
    const setter = captureCookieWrites();
    storeAuth(ACCESS, REFRESH);

    // 赋值字符串层面：验证生产代码实际下发的 cookie 指令
    const write = cookieWrites(setter).find((entry) => entry.startsWith(`${COOKIE_NAME}=`));
    expect(write).toBeDefined();
    expect(write).toContain(`${COOKIE_NAME}=${encodeURIComponent(ACCESS)}`);
    expect(write).toContain("path=/");
    expect(write).toContain("max-age=604800"); // 7 天
    expect(write).toContain("SameSite=Strict");
    expect(write).not.toContain("Secure");
    setter.mockRestore();

    // 浏览器回读层面：HTTP 源下 cookie 真实可被后续读取，值为编码后的 token
    expect(readCookie(COOKIE_NAME)).toBe(encodeURIComponent(ACCESS));
  });

  it("S4：HTTPS 环境下 cookie 赋值字符串包含 Secure 属性", () => {
    const protoSpy = vi.spyOn(window.location, "protocol", "get").mockReturnValue("https:");
    const setter = captureCookieWrites();
    storeAuth(ACCESS, REFRESH);

    const write = cookieWrites(setter).find((entry) => entry.startsWith(`${COOKIE_NAME}=`));
    expect(write).toBeDefined();
    expect(write).toContain("; Secure");
    setter.mockRestore();
    protoSpy.mockRestore();

    // 环境限制如实记录：happy-dom 的测试源（http://localhost）不是安全上下文，
    // 带 Secure 的 cookie 会被运行时丢弃，因此这里 document.cookie 回读为空，
    // Secure 行为只能以上游赋值字符串作为可观察证据，真实落地需 P6 浏览器 E2E 复核。
    expect(document.cookie).toBe("");
  });

  it("S5：HTTP 环境下 cookie 不会被错误添加 Secure 属性且真实可读", () => {
    expect(window.location.protocol).toBe("http:");
    const setter = captureCookieWrites();
    storeAuth(ACCESS, REFRESH);

    const write = cookieWrites(setter).find((entry) => entry.startsWith(`${COOKIE_NAME}=`));
    expect(write).not.toContain("Secure");
    setter.mockRestore();

    expect(readCookie(COOKIE_NAME)).toBe(encodeURIComponent(ACCESS));
  });
});

describe("auth.ts 读取与清理", () => {
  it("S6：getAccessToken 正确读取已写入的 Token", () => {
    storeAuth(ACCESS, REFRESH);
    expect(getAccessToken()).toBe(ACCESS);
  });

  it("S7：hasToken 正确反映 Token 存在 / 缺失状态", () => {
    expect(hasToken()).toBe(false);
    storeAuth(ACCESS, REFRESH);
    expect(hasToken()).toBe(true);
    localStorage.removeItem(TOKEN_KEY);
    expect(hasToken()).toBe(false);
  });

  it("S8：clearAuth 清理 access/refresh/user 三个 localStorage 键与认证 cookie", () => {
    storeAuth(ACCESS, REFRESH);
    localStorage.setItem(USER_KEY, JSON.stringify({ id: "u1" }));
    expect(hasToken()).toBe(true);
    expect(readCookie(COOKIE_NAME)).toBeDefined();

    const setter = captureCookieWrites();
    clearAuth();

    expect(localStorage.getItem(TOKEN_KEY)).toBeNull();
    expect(localStorage.getItem(REFRESH_KEY)).toBeNull();
    expect(localStorage.getItem(USER_KEY)).toBeNull();
    // clearAuth 通过把 expires 设为 1970 年使 cookie 失效
    const expireWrite = cookieWrites(setter).find((entry) => entry.startsWith(`${COOKIE_NAME}=`));
    expect(expireWrite).toContain("expires=Thu, 01 Jan 1970 00:00:00 GMT");
    setter.mockRestore();

    expect(readCookie(COOKIE_NAME)).toBeUndefined();
  });

  it("S9：在无认证状态下重复调用 clearAuth 不抛异常", () => {
    expect(() => {
      clearAuth();
      clearAuth();
      clearAuth();
    }).not.toThrow();
    expect(hasToken()).toBe(false);
    expect(getRefreshToken()).toBeNull();
  });

  it("S10：模拟页面重新加载后，localStorage 中的 Token 仍可被读取（持久化语义）", () => {
    storeAuth(ACCESS, REFRESH);
    // 重新实例化读取入口，等价于刷新后模块重新从同一 localStorage 取值；
    // happy-dom 的 localStorage 在测试用例内持久，直接重新调用读取函数验证数据未丢失。
    const reloadedAccess = getAccessToken();
    const reloadedRefresh = getRefreshToken();
    expect(reloadedAccess).toBe(ACCESS);
    expect(reloadedRefresh).toBe(REFRESH);
    expect(hasToken()).toBe(true);
  });
});
