// Stage 17 T4 P2 — auth.ts JWT 解析与过期判断的真实行为测试。
// 仅测试生产代码当前行为，不修改 auth.ts；所有 token 均为本地构造的无签名虚拟 JWT（后端才负责验签）。
import { afterEach, describe, expect, it } from "vitest";
import { decodeJwt, getCurrentPayload, type JwtPayload } from "@/lib/auth";

const TOKEN_KEY = "bage.access_token";

// 本文件私有 helper（仅测试辅助，无生产逻辑），不改动既有 helpers.ts。
function b64url(input: string): string {
  return Buffer.from(input, "utf8")
    .toString("base64")
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");
}

// 以自定义 payload 构造结构合法的三段式虚拟 JWT；header/signature 仅占位，auth.ts 不校验签名。
function makeJwt(payload: Record<string, unknown>): string {
  const header = b64url(JSON.stringify({ alg: "none", typ: "JWT" }));
  const body = b64url(JSON.stringify(payload));
  return `${header}.${body}.fake-signature`;
}

function basePayload(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    sub: "user-1234",
    type: "access",
    role_code: "analyst",
    brand_ids: ["brand-1"],
    org_id: "org-1",
    org_role: null,
    is_super_admin: false,
    iat: Math.floor(Date.now() / 1000),
    exp: Math.floor(Date.now() / 1000) + 1800,
    ...overrides,
  };
}

afterEach(() => {
  localStorage.clear();
});

describe("auth.ts JWT 解析 decodeJwt", () => {
  it("J1：结构合法的有效 JWT，payload 被正确解析为对象字段", () => {
    const token = makeJwt(basePayload({ sub: "sub-j1", role_code: "org_admin" }));
    const payload = decodeJwt(token);
    expect(payload).not.toBeNull();
    expect(payload?.sub).toBe("sub-j1");
    expect(payload?.type).toBe("access");
    expect(payload?.role_code).toBe("org_admin");
    expect(payload?.brand_ids).toEqual(["brand-1"]);
    expect(payload?.org_id).toBe("org-1");
    expect(payload?.is_super_admin).toBe(false);
    expect(typeof payload?.exp).toBe("number");
  });

  it("J2：非法 JWT 字符串（段数不对/非 token 文本）返回 null 且不抛异常", () => {
    expect(decodeJwt("not-a-jwt")).toBeNull();
    expect(decodeJwt("only.two")).toBeNull();
    expect(decodeJwt("a.b.c.d")).toBeNull();
    expect(decodeJwt("")).toBeNull();
  });

  it("J3：缺失 Token（空字符串入参 / 本地无 token）时返回安全结果 null", () => {
    // decodeJwt 对空字符串走 split 后段数不等于 3 的安全分支
    expect(decodeJwt("")).toBeNull();
    // getCurrentPayload 在本地无 token 时直接返回 null
    expect(getCurrentPayload()).toBeNull();
  });

  it("J4：payload 段不是合法 Base64URL/JSON 时，解码异常被吞掉并返回 null", () => {
    const header = b64url(JSON.stringify({ alg: "none" }));
    // "%%%" 经 URL 安全字符替换后仍无法被 atob/JSON 解析为合法 JSON
    const malformed = `${header}.%%%.sig`;
    expect(() => decodeJwt(malformed)).not.toThrow();
    expect(decodeJwt(malformed)).toBeNull();

    // 合法 base64 但内容不是 JSON 对象
    const notJson = `${header}.${b64url("this is not json")}.sig`;
    expect(() => decodeJwt(notJson)).not.toThrow();
    // JSON.parse("this is not json") 抛错 → catch 返回 null
    expect(decodeJwt(notJson)).toBeNull();
  });
});

describe("auth.ts 过期判断 getCurrentPayload（提前 30 秒判过期）", () => {
  it("J5：有效且未过期的 Token 被正确识别，返回完整 payload", () => {
    const token = makeJwt(basePayload({ exp: Math.floor(Date.now() / 1000) + 3600 }));
    localStorage.setItem(TOKEN_KEY, token);
    const payload = getCurrentPayload();
    expect(payload).not.toBeNull();
    expect(payload?.sub).toBe("user-1234");
  });

  it("J6：已过期 Token（exp 在过去）被识别为失效，返回 null", () => {
    const token = makeJwt(basePayload({ exp: Math.floor(Date.now() / 1000) - 60 }));
    localStorage.setItem(TOKEN_KEY, token);
    expect(getCurrentPayload()).toBeNull();
  });

  it("J7：距离过期不足 30 秒时，按当前实现提前判过期返回 null（30s 缓冲规则）", () => {
    // 生产规则：payload.exp * 1000 - 30000 < Date.now() 即判过期。
    // 剩余 10 秒：exp*1000 - 30000 已小于当前时间 → 判过期。
    const nearExpiry = makeJwt(basePayload({ exp: Math.floor(Date.now() / 1000) + 10 }));
    localStorage.setItem(TOKEN_KEY, nearExpiry);
    expect(getCurrentPayload()).toBeNull();

    // 对照：剩余 120 秒，落在 30 秒缓冲之外 → 仍有效
    const safe = makeJwt(basePayload({ exp: Math.floor(Date.now() / 1000) + 120 }));
    localStorage.setItem(TOKEN_KEY, safe);
    expect(getCurrentPayload()).not.toBeNull();
  });

  it("J8：缺少 exp 或 exp 类型异常时，记录当前实现的实际行为（不修复生产代码）", () => {
    // 情形 a：缺少 exp 字段 → payload.exp 为 undefined，undefined*1000=NaN，
    // NaN < Date.now() 恒为 false → 当前实现把“无 exp”视为不过期并返回 payload。
    const payloadWithoutExp = basePayload();
    delete payloadWithoutExp.exp;
    const tokenNoExp = makeJwt(payloadWithoutExp);
    localStorage.setItem(TOKEN_KEY, tokenNoExp);
    const resultNoExp = getCurrentPayload();
    // 固化当前真实行为：缺 exp 不会被判过期（技术债，报告登记，不在本阶段修改）
    expect(resultNoExp).not.toBeNull();
    expect((resultNoExp as JwtPayload).exp).toBeUndefined();

    // 情形 b：exp 为非数字字符串 → "abc"*1000=NaN，比较同样恒 false → 当前实现视为不过期
    const badExp = makeJwt(basePayload({ exp: "abc" }));
    localStorage.setItem(TOKEN_KEY, badExp);
    const resultBadExp = getCurrentPayload();
    expect(resultBadExp).not.toBeNull();
    expect(typeof (resultBadExp as JwtPayload).exp).toBe("string");
  });
});
