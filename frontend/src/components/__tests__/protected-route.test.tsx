// Stage 17 / T4 / P3 / Phase 3B — ProtectedRoute 四态状态机组件测试。
// 被测组件与 auth.ts（hasToken/getCurrentPayload/canAccess/storeAuth）全部跑真实实现，不 mock 守卫逻辑本身；
// 仅 mock next/link（脱离 App Router 会抛错）。用真实 localStorage + 虚拟 JWT（前端不验签，签名由后端负责）。
import { afterEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { useEffect, useLayoutEffect, useRef } from "react";
import { render, screen, cleanup, within } from "@testing-library/react";

// React 19 要求显式声明 act 环境，否则从 "react" 导入的 act() 会抛 "not configured to support act"。
// 仅在本测试文件内声明，不修改全局 setup.ts，避免影响其他测试文件。
(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;
import ProtectedRoute from "@/components/protected-route";
import { storeAuth } from "@/lib/auth";

// ---- next/link mock（与 side-nav.test.tsx 同范式） ----
vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>{children}</a>
  ),
}));

const TOKEN_KEY = "bage.access_token";
const REFRESH_KEY = "bage.refresh_token";

function b64url(input: string): string {
  return Buffer.from(input, "utf8")
    .toString("base64")
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");
}

// 构造指定角色/超管标志/过期偏移的虚拟 JWT；expOffsetSec 为负表示已过期。
function makeToken(role_code: string | null, is_super_admin = false, expOffsetSec = 1800): string {
  const payload = {
    sub: "user-protected-route",
    type: "access",
    role_code,
    brand_ids: ["brand-1"],
    org_id: "org-1",
    org_role: null,
    is_super_admin,
    iat: Math.floor(Date.now() / 1000),
    exp: Math.floor(Date.now() / 1000) + expOffsetSec,
  };
  return `${b64url(JSON.stringify({ alg: "none", typ: "JWT" }))}.${b64url(JSON.stringify(payload))}.fake-signature`;
}

function loginAs(role_code: string | null, is_super_admin = false, expOffsetSec = 1800): void {
  storeAuth(makeToken(role_code, is_super_admin, expOffsetSec), "fake-refresh-token");
}

// 探针子组件：记录挂载/卸载次数，挂载即发一次 fetch 并创建轮询定时器（卸载清理）。
// 用于证明"未授权时 children 根本不挂载 → 无 fetch、无定时器"，而不是 CSS 隐藏。
let probeMountCount = 0;
let probeUnmountCount = 0;
function Probe({ label = "业务主体" }: { label?: string }) {
  probeMountCount += 1;
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);
  useEffect(() => {
    void fetch("/api/v1/brands?page_size=100");
    timer.current = setInterval(() => void fetch("/api/v1/brands?page_size=100"), 1000);
    return () => {
      if (timer.current) clearInterval(timer.current);
      probeUnmountCount += 1;
    };
  }, []);
  return <div data-testid="business-probe">{label}</div>;
}

function renderGuard(path: string) {
  return render(
    <ProtectedRoute path={path}>
      <Probe />
    </ProtectedRoute>,
  );
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  probeMountCount = 0;
  probeUnmountCount = 0;
  localStorage.clear();
  document.cookie = "bage_access=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT";
});

// ============ initializing ============
describe("ProtectedRoute / initializing", () => {
  it("G1：首次提交（passive effect 未刷新前）显示 loading、不渲染 children、不发请求", () => {
    loginAs("viewer");
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 200 }));

    // useLayoutEffect 在每次 DOM 提交后、passive effect（useEffect）前同步执行，
    // 因此第一次触发时捕获的就是首帧真实 DOM：此时守卫的 useEffect 尚未运行，
    // mounted=false → 必须处于 initializing。
    let firstFrameText: string | null = null;
    let firstFrameProbeCount = -1;
    function FrameProbe() {
      useLayoutEffect(() => {
        if (firstFrameText === null) {
          firstFrameText = document.body.textContent;
          firstFrameProbeCount = document.querySelectorAll('[data-testid="business-probe"]').length;
        }
      });
      return null;
    }

    // 裸 createRoot 容器独立于 RTL，finally 中显式 unmount + remove，杜绝跨用例 DOM 污染。
    const container = document.createElement("div");
    document.body.appendChild(container);
    const root = createRoot(container);
    try {
      act(() => {
        root.render(
          <>
            <FrameProbe />
            <ProtectedRoute path="/growth">
              <Probe />
            </ProtectedRoute>
          </>,
        );
      });
      // 首帧（passive effect 刷新前）：initializing loading 已渲染、children 未挂载
      expect(firstFrameText).toContain("正在校验访问权限");
      expect(firstFrameProbeCount).toBe(0);
      expect(fetchSpy).not.toHaveBeenCalled();
      // act 退出后 passive effect 刷新；viewer 无权 /growth → forbidden，仍不挂载 children
      expect(container.textContent).toContain("无访问权限");
      expect(container.querySelector('[data-testid="business-probe"]')).toBeNull();
      expect(fetchSpy).not.toHaveBeenCalled();
    } finally {
      act(() => root.unmount());
      container.remove();
    }
  });
});

// ============ unauthenticated ============
describe("ProtectedRoute / unauthenticated", () => {
  it("G2：无 Token → 不渲染 children、显示登录入口、零业务请求", () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 200 }));
    renderGuard("/brands");
    expect(screen.queryByTestId("business-probe")).not.toBeInTheDocument();
    expect(screen.getByText("需要登录")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "前往登录" })).toHaveAttribute("href", "/login");
    expect(probeMountCount).toBe(0);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("G3：过期 Token → 判为未认证，不渲染 children、零请求", () => {
    loginAs("org_admin", false, -60);
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 200 }));
    renderGuard("/brands");
    expect(screen.getByText("需要登录")).toBeInTheDocument();
    expect(screen.queryByTestId("business-probe")).not.toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("G4：损坏/无法解析的 Token → 判为未认证，不渲染 children、零请求", () => {
    localStorage.setItem(TOKEN_KEY, "not-a-valid-jwt");
    localStorage.setItem(REFRESH_KEY, "refresh");
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 200 }));
    renderGuard("/brands");
    expect(screen.getByText("需要登录")).toBeInTheDocument();
    expect(screen.queryByTestId("business-probe")).not.toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("G5：未认证态不主动跳转（不写 window.location.href）", () => {
    const setter = vi.spyOn(window.location, "href", "set");
    renderGuard("/brands");
    expect(screen.getByText("需要登录")).toBeInTheDocument();
    expect(setter).not.toHaveBeenCalled();
    setter.mockRestore();
  });
});

// ============ forbidden ============
describe("ProtectedRoute / forbidden", () => {
  const cases: Array<[string, string, string]> = [
    ["viewer", "/growth", "viewer 无权访问 growth"],
    ["viewer", "/brands", "viewer 无权访问 brands"],
    ["content_editor", "/products", "content_editor 无权访问 products"],
    ["analyst", "/ai-tests", "analyst 无权访问 ai-tests"],
  ];

  for (const [role, path, label] of cases) {
    it(`G6：${label} → forbidden，children 不挂载、零请求、轮询不创建`, () => {
      loginAs(role);
      const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 200 }));
      const intervalSpy = vi.spyOn(globalThis, "setInterval");
      renderGuard(path);
      expect(screen.getByText("无访问权限")).toBeInTheDocument();
      expect(screen.getByText(/当前账号没有访问此页面的权限/)).toBeInTheDocument();
      expect(screen.getByRole("link", { name: "返回仪表盘" })).toHaveAttribute("href", "/dashboard");
      expect(screen.queryByTestId("business-probe")).not.toBeInTheDocument();
      expect(probeMountCount).toBe(0);
      expect(fetchSpy).not.toHaveBeenCalled();
      expect(intervalSpy).not.toHaveBeenCalled(); // 轮询定时器根本未创建
    });
  }

  it("G7：未知角色 → forbidden（fail-closed），不抛异常", () => {
    loginAs("role_that_does_not_exist");
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 200 }));
    expect(() => renderGuard("/brands")).not.toThrow();
    expect(screen.getByText("无访问权限")).toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("G8：空角色（空串/null）绝不放行，children 不挂载、零请求", () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 200 }));
    loginAs("");
    renderGuard("/brands");
    expect(screen.queryByTestId("business-probe")).not.toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
    cleanup();

    fetchSpy.mockClear();
    loginAs(null);
    renderGuard("/brands");
    expect(screen.queryByTestId("business-probe")).not.toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("G9：原型链成员名角色 → forbidden 且不抛 TypeError（承接 RISK-7）", () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 200 }));
    for (const name of ["toString", "constructor", "hasOwnProperty", "__proto__", "valueOf"]) {
      cleanup();
      fetchSpy.mockClear();
      loginAs(name);
      expect(() => renderGuard("/brands")).not.toThrow();
      expect(screen.queryByTestId("business-probe")).not.toBeInTheDocument();
      expect(fetchSpy).not.toHaveBeenCalled();
    }
  });

  it("G10：forbidden 不把已登录用户送回登录页（无 location 跳转）", () => {
    loginAs("viewer");
    const setter = vi.spyOn(window.location, "href", "set");
    renderGuard("/growth");
    expect(screen.getByText("无访问权限")).toBeInTheDocument();
    expect(screen.queryByText("需要登录")).not.toBeInTheDocument();
    expect(setter).not.toHaveBeenCalled();
    setter.mockRestore();
  });
});

// ============ authorized ============
describe("ProtectedRoute / authorized", () => {
  it("G11：有权限角色渲染 children，子组件 effect 运行并发起业务请求", async () => {
    loginAs("org_admin");
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 200 }));
    renderGuard("/brands");
    expect(await screen.findByTestId("business-probe")).toBeInTheDocument();
    expect(probeMountCount).toBe(1);
    expect(fetchSpy).toHaveBeenCalledWith("/api/v1/brands?page_size=100");
  });

  it("G12：analyst 可访问 /ai-metrics（白名单正向用例）", async () => {
    loginAs("analyst");
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 200 }));
    renderGuard("/ai-metrics");
    expect(await screen.findByTestId("business-probe")).toBeInTheDocument();
  });

  it("G13：super_admin 按既有 canAccess 语义全路径放行", async () => {
    loginAs("org_admin", true); // is_super_admin=true，即便 role 不是 super_admin 也旁路
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 200 }));
    renderGuard("/growth");
    expect(await screen.findByTestId("business-probe")).toBeInTheDocument();
  });
});

// ============ 生命周期与状态转换 ============
describe("ProtectedRoute / 生命周期", () => {
  it("G14：组件卸载时正确移除 storage/focus 事件监听", () => {
    loginAs("viewer");
    const removeSpy = vi.spyOn(window, "removeEventListener");
    const { unmount } = renderGuard("/growth");
    unmount();
    // 仅统计守卫自身关注的两类事件，排除 React/happy-dom 内部的其他监听清理。
    const removedTypes = removeSpy.mock.calls.map((c) => c[0]);
    expect(removedTypes).toContain("storage");
    expect(removedTypes).toContain("focus");
  });

  it("G15：storage 事件触发身份重新评估（viewer 被拒 → 升级为 org_admin 后放行）", async () => {
    loginAs("viewer");
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 200 }));
    renderGuard("/brands");
    expect(screen.getByText("无访问权限")).toBeInTheDocument();
    expect(probeMountCount).toBe(0);

    // 模拟另一标签页登录为有权限角色后写入新凭据，并派发 storage 事件
    act(() => {
      storeAuth(makeToken("org_admin"), "fake-refresh-token-2");
      window.dispatchEvent(new Event("storage"));
    });
    expect(await screen.findByTestId("business-probe")).toBeInTheDocument();
    expect(probeMountCount).toBe(1);
  });

  it("G16：切换 path prop 后重新判断权限（同一组件实例）", () => {
    loginAs("analyst");
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 200 }));
    const utils = render(
      <ProtectedRoute path="/ai-metrics"><Probe /></ProtectedRoute>,
    );
    expect(screen.getByTestId("business-probe")).toBeInTheDocument();

    // analyst 无权访问 ai-tests → 切换 path 后应立即 forbidden 并卸载业务主体
    utils.rerender(
      <ProtectedRoute path="/ai-tests"><Probe /></ProtectedRoute>,
    );
    expect(screen.getByText("无访问权限")).toBeInTheDocument();
    expect(screen.queryByTestId("business-probe")).not.toBeInTheDocument();
  });

  it("G17：整个生命周期不主动写 window.location.href（无守卫自身跳转）", () => {
    loginAs("viewer");
    const setter = vi.spyOn(window.location, "href", "set");
    const { unmount } = renderGuard("/growth");
    act(() => {
      window.dispatchEvent(new Event("storage"));
      window.dispatchEvent(new Event("focus"));
    });
    expect(setter).not.toHaveBeenCalled();
    unmount();
    expect(setter).not.toHaveBeenCalled();
  });

  it("G18：无无限状态更新——重复 storage/focus 事件下状态稳定且无重复挂载", () => {
    loginAs("org_admin");
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 200 }));
    renderGuard("/brands");
    expect(screen.getByTestId("business-probe")).toBeInTheDocument();
    act(() => {
      for (let i = 0; i < 5; i++) {
        window.dispatchEvent(new Event("storage"));
        window.dispatchEvent(new Event("focus"));
      }
    });
    // 身份未变化，children 保持挂载且不重复挂载（无 remount 风暴）
    expect(probeMountCount).toBe(1);
    expect(screen.getByTestId("business-probe")).toBeInTheDocument();
  });
});
