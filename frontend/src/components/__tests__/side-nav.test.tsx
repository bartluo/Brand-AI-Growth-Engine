// Stage 17 T4 P2 — SideNav 组件测试：认证状态、角色菜单、canAccess 真实权限行为与登出交互。
// 被测组件与 auth.ts 全部跑真实实现（不 mock 组件自身逻辑 / canAccess / logout / storeAuth）；
// 仅 mock Next 的 navigation/link 外部上下文（脱离 App Router 会抛错）。
// 注意：SideNav 在 useEffect 内才 setPayload(getCurrentPayload())，首帧 payload 为 null，
// 因此涉及角色菜单的断言用 findBy* 等待 effect 提交后的真实状态。
import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, fireEvent, cleanup, waitFor, act } from "@testing-library/react";
import type { JwtPayload } from "@/lib/auth";

// ---- Next 外部上下文 mock（vi.hoisted 保证 mock 工厂提升后仍可引用） ----
const navMocks = vi.hoisted(() => ({
  push: vi.fn(),
  pathname: "/dashboard",
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({
    push: navMocks.push,
    replace: vi.fn(),
    prefetch: vi.fn(),
    back: vi.fn(),
    forward: vi.fn(),
    refresh: vi.fn(),
  }),
  usePathname: () => navMocks.pathname,
}));

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));

import SideNav from "@/components/side-nav";
import { canAccess, getCurrentPayload, hasToken, storeAuth } from "@/lib/auth";

const TOKEN_KEY = "bage.access_token";
const REFRESH_KEY = "bage.refresh_token";
const COOKIE_NAME = "bage_access";

function b64url(input: string): string {
  return Buffer.from(input, "utf8")
    .toString("base64")
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");
}

// 构造带指定角色/超管标志的虚拟 JWT，经真实 storeAuth 写入 localStorage + cookie。
function loginAs(role_code: string | null, is_super_admin = false): void {
  const payload = {
    sub: "user-side-nav",
    type: "access",
    role_code,
    brand_ids: ["brand-1"],
    org_id: "org-1",
    org_role: null,
    is_super_admin,
    iat: Math.floor(Date.now() / 1000),
    exp: Math.floor(Date.now() / 1000) + 1800,
  };
  const token = `${b64url(JSON.stringify({ alg: "none", typ: "JWT" }))}.${b64url(
    JSON.stringify(payload),
  )}.fake-signature`;
  storeAuth(token, "fake-refresh-token");
}

function readCookie(name: string): string | undefined {
  const item = document.cookie
    .split("; ")
    .find((entry) => entry.startsWith(`${name}=`));
  return item?.slice(name.length + 1);
}

// 等待 SideNav 的 useEffect 提交 payload（角色徽标出现即代表 effect 已运行）。
async function waitForEffect() {
  await waitFor(() => {
    expect(screen.getByText("退出登录")).toBeInTheDocument();
  });
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  navMocks.push.mockClear();
  navMocks.pathname = "/dashboard";
  localStorage.clear();
  document.cookie = "bage_access=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT";
});

describe("SideNav 认证状态", () => {
  it("N1：已登录渲染且 effect 提交后，组件读取到真实 payload，用户菜单与角色徽标正确", async () => {
    loginAs("analyst");
    expect(hasToken()).toBe(true);
    const payload = getCurrentPayload() as JwtPayload;
    expect(payload.role_code).toBe("analyst");

    render(<SideNav />);
    await waitForEffect();

    // 受保护的用户菜单：退出按钮 + 真实角色标签（ROLE_LABELS.analyst = 数据分析师）
    expect(screen.getByText("退出登录")).toBeInTheDocument();
    expect(screen.getByText("数据分析师")).toBeInTheDocument();
  });

  it("N2：未登录状态不显示受保护的用户菜单（角色徽标与退出按钮均缺失）", () => {
    expect(hasToken()).toBe(false);
    render(<SideNav />);
    expect(screen.queryByText("退出登录")).not.toBeInTheDocument();
    expect(
      screen.queryByText(/超级管理员|组织管理员|品牌管理员|内容编辑|数据分析师|只读访客|超管/),
    ).not.toBeInTheDocument();
  });
});

describe("SideNav 角色菜单（canAccess 真实白名单行为）", () => {
  it("N3a：org_admin 可见管理类菜单（权威信源/报告中心），且看不到仅超管的审计日志", async () => {
    loginAs("org_admin");
    render(<SideNav />);
    await waitForEffect();

    // org_admin 白名单含 authority、reports
    expect(await screen.findByRole("link", { name: "权威信源" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "报告中心" })).toBeInTheDocument();
    // audit-logs 仅在 super_admin 白名单 → org_admin 被过滤
    expect(screen.queryByRole("link", { name: "审计日志" })).not.toBeInTheDocument();
    // growth 仅 super_admin → org_admin 被过滤
    expect(screen.queryByRole("link", { name: "增长主控" })).not.toBeInTheDocument();
  });

  it("N3b：viewer 仅可见仪表盘与系统总览，报告中心/权威信源被过滤", async () => {
    loginAs("viewer");
    render(<SideNav />);
    await waitForEffect();

    expect(await screen.findByRole("link", { name: "仪表盘" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "系统总览" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "报告中心" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "权威信源" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "品牌档案" })).not.toBeInTheDocument();
  });

  it("N3c：super_admin 经 is_super 旁路看到全部菜单（含审计日志、增长主控）", async () => {
    loginAs("org_admin", true);
    render(<SideNav />);
    await waitForEffect();

    expect(await screen.findByRole("link", { name: "审计日志" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "增长主控" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "权威信源" })).toBeInTheDocument();
    // is_super_admin 时徽标按组件真实分支渲染“超级管理员”
    expect(screen.getByText("超级管理员")).toBeInTheDocument();
  });

  it("N4：RISK-7 修复后 — 未知角色/空角色 canAccess 默认拒绝（fail-closed）", async () => {
    // 修复前行为（本文件历史版本）：canAccess 对空角色/未知角色默认放行（fail-open）。
    // 修复后目标态（auth.ts canAccess L140-154）：
    //   - role_code 为空（null/undefined/空串/纯空白） → false
    //   - role_code 不在 ROLE_MENUS 六种合法角色中 → false
    //   - 已知合法角色仍严格按 ROLE_MENUS 白名单匹配（不变）
    const unknownRole = "role_that_does_not_exist";
    // 未知角色 → fail-closed
    expect(canAccess("/authority", unknownRole, false)).toBe(false);
    expect(canAccess("/reports", unknownRole, false)).toBe(false);
    // 空角色 → fail-closed
    expect(canAccess("/reports", undefined, false)).toBe(false);
    expect(canAccess("/dashboard", null as unknown as string, false)).toBe(false);
    // 对照：已知角色仍按白名单严格收敛（修复不影响合法角色行为）
    expect(canAccess("/reports", "viewer", false)).toBe(false);
    expect(canAccess("/dashboard", "viewer", false)).toBe(true);
    expect(canAccess("/authority", "org_admin", false)).toBe(true);

    // 未知角色登录后，SideNav 因 fail-closed 而"任何菜单都不渲染"（无合法 role_code → 空 allowList → 全被过滤）
    loginAs(unknownRole);
    render(<SideNav />);
    await waitForEffect();
    // 之前依赖 fail-open 而出现的超管/受限菜单（权威信源、审计日志）现在必须被过滤
    expect(screen.queryByRole("link", { name: "权威信源" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "审计日志" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "增长主控" })).not.toBeInTheDocument();
    // 未知角色无 ROLE_LABELS → 徽标回退显示原始 role_code（组件渲染逻辑，不在本阶段修改）
    expect(screen.getByText(unknownRole)).toBeInTheDocument();
  });
});

describe("SideNav 登出交互", () => {
  it("N5：点击退出登录后，经真实 logout 清理 localStorage Token 与认证 cookie", async () => {
    loginAs("analyst");
    expect(hasToken()).toBe(true);
    expect(readCookie(COOKIE_NAME)).toBeDefined();

    render(<SideNav />);
    await waitForEffect();
    // logout 内 clearAuth 会令组件重渲染为“未登录”外壳并卸载按钮，用 act 同步刷新该更新
    act(() => {
      fireEvent.click(screen.getByText("退出登录"));
    });

    expect(localStorage.getItem(TOKEN_KEY)).toBeNull();
    expect(localStorage.getItem(REFRESH_KEY)).toBeNull();
    expect(hasToken()).toBe(false);
    expect(readCookie(COOKIE_NAME)).toBeUndefined();
  });

  it("N6：登出后执行组件真实的整页跳转 window.location.href = '/login'", async () => {
    loginAs("analyst");
    render(<SideNav />);
    await waitForEffect();

    // 真实 logout()（auth.ts）使用 window.location.href 整页跳转而非 router.push，
    // happy-dom 下直接赋值会触发真实导航，这里拦截 location.href 的 setter 捕获赋值。
    const hrefSetter = vi.spyOn(window.location, "href", "set");
    act(() => {
      fireEvent.click(screen.getByText("退出登录"));
    });

    // 断言真实跳转目标参数，而非仅断言发生了赋值
    expect(hrefSetter).toHaveBeenCalledTimes(1);
    expect(hrefSetter).toHaveBeenCalledWith("/login");
    hrefSetter.mockRestore();
    // router.push 在该真实实现中不应被用于登出跳转
    expect(navMocks.push).not.toHaveBeenCalled();
  });
});
