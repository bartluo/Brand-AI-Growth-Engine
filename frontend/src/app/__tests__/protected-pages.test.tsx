// Stage 17 / T4 / P3 / Phase 3B — RISK-FE-1 页面接入测试。
// 目的：逐页验证 17 个业务页面确实由统一 ProtectedRoute 包裹、path 与路由首段一致，
// 且无权限（forbidden）时页面业务组件不挂载 → 业务 API 零调用、轮询定时器不创建。
//
// 测试边界（不 mock 被测授权语义）：
//   - ProtectedRoute 被替换为"测试闸门"，但其授权结论仍调用真实 canAccess()（单一事实源），
//     四态状态机本身的正确性已由 protected-route.test.tsx 的 21 个用例完整覆盖，此处不重复。
//   - @/lib/api 的 apiFetch 被替换为可计数的桩，避免触发真实网络/Token 刷新逻辑；
//     断言的是"页面业务组件是否发起请求"，而不是 apiFetch 内部实现（其测试位于 lib/__tests__）。
//   - next/link、next/navigation、echarts 等外部上下文按需 mock，使页面可脱离 App Router 挂载。
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, cleanup, waitFor } from "@testing-library/react";
import { canAccess, storeAuth } from "@/lib/auth";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

// ---- 全局可观察对象（hoisted，供被提升的 vi.mock 工厂与用例共享） ----
const testState = vi.hoisted(() => ({
  // 当前模拟登录身份（由 loginAs 写入），测试闸门据此调用真实 canAccess
  role: "viewer" as string,
  isSuper: false,
  // 记录每个页面传入 ProtectedRoute 的 path，验证接入参数与路由一致
  lastPath: "" as string,
  // apiFetch 调用计数与 URL 记录
  fetchCount: 0,
  fetchUrls: [] as string[],
  // setInterval 调用计数（forbidden 时必须为 0，证明定时器根本未创建）
  intervalCount: 0,
}));

vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: React.ReactNode }) => (
    <a href={href}>{children}</a>
  ),
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), prefetch: vi.fn(), back: vi.fn(), forward: vi.fn(), refresh: vi.fn() }),
  usePathname: () => "/",
}));

// echarts 动态组件在 jsdom/happy-dom 下无需真实渲染，替换为轻量桩。
vi.mock("echarts/react", () => ({
  default: () => <div data-testid="echarts-stub" />,
}));

// 统一守卫测试闸门：保留与生产组件相同的授权入口（真实 canAccess），
// 但去掉 loading/跳转外壳，直接按"放行则渲染 children，拒绝则渲染禁止提示且不挂载 children"。
// 注意 vi.mock 工厂会被提升，只能引用 vi.hoisted 的 testState；canAccess 在工厂内动态 require。
vi.mock("@/components/protected-route", async () => {
  const { canAccess: realCanAccess } = await import("@/lib/auth");
  return {
    default: ({ path, children }: { path: string; children: React.ReactNode }) => {
      // 授权结论完全委托真实 canAccess，禁止在测试中复制角色矩阵。
      const allowed = realCanAccess(path, testState.role, testState.isSuper);
      testState.lastPath = path;
      if (!allowed) {
        return <div data-testid="guard-forbidden">无访问权限</div>;
      }
      return <>{children}</>;
    },
  };
});

vi.mock("@/lib/api", () => ({
  apiFetch: vi.fn(async (url: string) => {
    const u = String(url);
    testState.fetchCount += 1;
    testState.fetchUrls.push(u);
    // 品牌下拉是几乎所有页面的首个请求，且后续业务请求依赖 brandId 非空，
    // 因此对 brands 端点返回一条品牌，解锁页面既有的 brandId 驱动请求链（不改变页面逻辑）。
    if (u.startsWith("/api/v1/brands")) {
      return { items: [{ id: "brand-1", name: "测试品牌" }], total: 1 };
    }
    // 裸数组端点：页面直接 setX(await apiFetch<X[]>())，必须返回数组而非 { items }。
    if (u.startsWith("/api/v1/ai-tests/platforms")) return [];
    if (u.startsWith("/api/v1/ai-tests/trends")) return [];
    // 对象型端点：页面读取其固定字段，返回带空集合的最小合法对象，避免渲染期 .map 报错。
    if (u.startsWith("/api/v1/competitors/compare")) {
      return { brand_feature_count: 0, competitors: [], disclaimer: "" };
    }
    if (u.startsWith("/api/v1/growth/report")) {
      return { summary: {}, funnel: [], recommendations: [] };
    }
    // dashboard 汇总：页面直接读取多个数组字段的 .length，需返回完整空集合对象。
    if (u.startsWith("/api/v1/dashboard/summary")) {
      return {
        total_brands: 0,
        knowledge_completeness: null,
        website_score: null,
        ai_visibility: null,
        content_assets: 0,
        authority_sources: 0,
        open_tasks: 0,
        growth_trend_14d: [],
        level_distribution: [],
        platform_comparison: [],
      };
    }
    // 其余分页端点返回页面期望的最小空集合结构。
    return { items: [], total: 0 };
  }),
  apiFetchBlob: vi.fn(async () => ({ blob: new Blob(), filename: "export.bin" })),
}));

// ---- 17 个接入页面的元数据 ----
// allowedRole：一个对该页面确实有权限的合法角色（依据 ROLE_MENUS 白名单，canAccess 真实校验）。
// deniedRole：一个对该页面无权限的合法角色。
// firstApi：页面挂载后业务组件发起的首个 GET 端点前缀（forbidden 时必须 0 调用）。
// polling：该页面是否含轮询定时器（forbidden 时 setInterval 必须 0 次）。
type PageCase = {
  name: string;
  path: string;
  loader: () => Promise<{ default: React.ComponentType }>;
  allowedRole: string;
  deniedRole: string;
  firstApi: string;
  intervalOnMount: boolean;
};

// firstApi 统一为各页挂载后稳定发起的首个请求 —— 品牌下拉 /api/v1/brands（经源码逐页核实）。
// 它是验证"守卫接入未改动既有 API 地址"的稳定锚点；brandId 解锁后页面还会按原逻辑发起各自业务端点。
// intervalOnMount：该页是否在"组件挂载即创建"轮询定时器。
//   knowledge(4s)/content(5s) 的 setInterval 在挂载 effect 中无条件创建；
//   ai-tests(5s)/growth(4s)/audits(3s) 仅当返回数据含 queued/running 时才创建（本测试空集合 → 不创建），
//   因此这三页标记 false；它们在 forbidden 下同样 0 定时器，由 P1/P3 统一证明阻断效果。
const PAGE_CASES: PageCase[] = [
  { name: "brands", path: "/brands", loader: () => import("@/app/brands/page"), allowedRole: "brand_manager", deniedRole: "viewer", firstApi: "/api/v1/brands", intervalOnMount: false },
  { name: "products", path: "/products", loader: () => import("@/app/products/page"), allowedRole: "brand_manager", deniedRole: "content_editor", firstApi: "/api/v1/brands", intervalOnMount: false },
  { name: "facts", path: "/facts", loader: () => import("@/app/facts/page"), allowedRole: "content_editor", deniedRole: "viewer", firstApi: "/api/v1/brands", intervalOnMount: false },
  { name: "knowledge", path: "/knowledge", loader: () => import("@/app/knowledge/page"), allowedRole: "content_editor", deniedRole: "viewer", firstApi: "/api/v1/brands", intervalOnMount: true },
  { name: "questions", path: "/questions", loader: () => import("@/app/questions/page"), allowedRole: "org_admin", deniedRole: "viewer", firstApi: "/api/v1/brands", intervalOnMount: false },
  { name: "authority", path: "/authority", loader: () => import("@/app/authority/page"), allowedRole: "org_admin", deniedRole: "analyst", firstApi: "/api/v1/brands", intervalOnMount: false },
  { name: "competitors", path: "/competitors", loader: () => import("@/app/competitors/page"), allowedRole: "org_admin", deniedRole: "brand_manager", firstApi: "/api/v1/brands", intervalOnMount: false },
  { name: "audits", path: "/audits", loader: () => import("@/app/audits/page"), allowedRole: "brand_manager", deniedRole: "content_editor", firstApi: "/api/v1/brands", intervalOnMount: false },
  { name: "content", path: "/content", loader: () => import("@/app/content/page"), allowedRole: "content_editor", deniedRole: "viewer", firstApi: "/api/v1/brands", intervalOnMount: true },
  { name: "campaigns", path: "campaigns", loader: () => import("@/app/campaigns/page"), allowedRole: "content_editor", deniedRole: "viewer", firstApi: "/api/v1/brands", intervalOnMount: false },
  { name: "analytics", path: "/analytics", loader: () => import("@/app/analytics/page"), allowedRole: "analyst", deniedRole: "viewer", firstApi: "/api/v1/brands", intervalOnMount: false },
  { name: "seo-optimization", path: "/seo-optimization", loader: () => import("@/app/seo-optimization/page"), allowedRole: "brand_manager", deniedRole: "analyst", firstApi: "/api/v1/brands", intervalOnMount: false },
  { name: "tracking", path: "/tracking", loader: () => import("@/app/tracking/page"), allowedRole: "brand_manager", deniedRole: "analyst", firstApi: "/api/v1/brands", intervalOnMount: false },
  { name: "growth-performance", path: "/growth-performance", loader: () => import("@/app/growth-performance/page"), allowedRole: "brand_manager", deniedRole: "analyst", firstApi: "/api/v1/brands", intervalOnMount: false },
  { name: "growth-execution", path: "/growth-execution", loader: () => import("@/app/growth-execution/page"), allowedRole: "brand_manager", deniedRole: "analyst", firstApi: "/api/v1/brands", intervalOnMount: false },
  { name: "growth-automation", path: "/growth-automation", loader: () => import("@/app/growth-automation/page"), allowedRole: "brand_manager", deniedRole: "analyst", firstApi: "/api/v1/brands", intervalOnMount: false },
  { name: "experiments", path: "/experiments", loader: () => import("@/app/experiments/page"), allowedRole: "brand_manager", deniedRole: "analyst", firstApi: "/api/v1/brands", intervalOnMount: false },
  { name: "ai-tests", path: "/ai-tests", loader: () => import("@/app/ai-tests/page"), allowedRole: "super_admin", deniedRole: "org_admin", firstApi: "/api/v1/brands", intervalOnMount: false },
  { name: "growth", path: "/growth", loader: () => import("@/app/growth/page"), allowedRole: "super_admin", deniedRole: "org_admin", firstApi: "/api/v1/brands", intervalOnMount: false },
  { name: "search", path: "/search", loader: () => import("@/app/search/page"), allowedRole: "content_editor", deniedRole: "viewer", firstApi: "/api/v1/brands", intervalOnMount: false },
  { name: "ai-metrics", path: "/ai-metrics", loader: () => import("@/app/ai-metrics/page"), allowedRole: "analyst", deniedRole: "viewer", firstApi: "/api/v1/brands", intervalOnMount: false },
  { name: "dashboard", path: "/dashboard", loader: () => import("@/app/dashboard/page"), allowedRole: "viewer", deniedRole: "super_admin__never", firstApi: "/api/v1/brands", intervalOnMount: false },
  { name: "reports", path: "/reports", loader: () => import("@/app/reports/page"), allowedRole: "analyst", deniedRole: "viewer", firstApi: "/api/v1/brands", intervalOnMount: false },
];

function b64url(input: string): string {
  return Buffer.from(input, "utf8")
    .toString("base64")
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");
}

// 写入带角色的虚拟 JWT（真实 storeAuth），并同步测试闸门读取的当前身份。
function loginAs(role: string, isSuper = false): void {
  testState.role = role;
  testState.isSuper = isSuper;
  const payload = {
    sub: "page-guard-user",
    type: "access",
    role_code: role,
    brand_ids: ["brand-1"],
    org_id: "org-1",
    org_role: null,
    is_super_admin: isSuper,
    iat: Math.floor(Date.now() / 1000),
    exp: Math.floor(Date.now() / 1000) + 1800,
  };
  const token = `${b64url(JSON.stringify({ alg: "none", typ: "JWT" }))}.${b64url(JSON.stringify(payload))}.fake-sig`;
  storeAuth(token, "fake-refresh");
}

let realSetInterval: typeof globalThis.setInterval;

beforeEach(() => {
  testState.fetchCount = 0;
  testState.fetchUrls = [];
  testState.intervalCount = 0;
  testState.lastPath = "";
  testState.role = "viewer";
  testState.isSuper = false;
  localStorage.clear();
  // 包裹 setInterval 计数但不真正计时（返回假 id），杜绝轮询在测试中实际触发。
  realSetInterval = globalThis.setInterval;
  globalThis.setInterval = ((...args: Parameters<typeof setInterval>) => {
    testState.intervalCount += 1;
    return 0 as unknown as ReturnType<typeof setInterval>;
  }) as typeof setInterval;
});

afterEach(() => {
  globalThis.setInterval = realSetInterval;
  cleanup();
  vi.clearAllMocks();
  localStorage.clear();
  document.cookie = "bage_access=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT";
});

describe("RISK-FE-1 页面级访问守卫接入（23 页）", () => {
  // 前置：确认用例元数据中的角色假设与真实 canAccess 一致（防止测试自身角色写错导致假绿）。
  it("P0：用例角色假设与真实 canAccess 白名单一致", () => {
    for (const c of PAGE_CASES) {
      expect(canAccess(c.path, c.allowedRole, c.allowedRole === "super_admin")).toBe(true);
      if (c.deniedRole !== "super_admin__never") {
        expect(canAccess(c.path, c.deniedRole, false)).toBe(false);
      }
    }
    // dashboard 对所有六种合法角色放行，因此不存在"合法但被拒"角色，单独用未知角色验证 fail-closed。
    expect(canAccess("/dashboard", "role_that_does_not_exist", false)).toBe(false);
  });

  for (const c of PAGE_CASES) {
    describe(`${c.name} 页面`, () => {
      it(`P1：传入守卫的 path 为 ${c.path}，且无权限角色不挂载业务主体、零业务请求`, async () => {
        loginAs(c.deniedRole === "super_admin__never" ? "role_that_does_not_exist" : c.deniedRole);
        const mod = await c.loader();
        const Page = mod.default;
        const { container } = render(<Page />);

        // 守卫接收到的 path 必须与路由首段完全一致
        expect(testState.lastPath).toBe(c.path);
        // forbidden 闸门提示存在，业务主体未挂载
        expect(container.querySelector('[data-testid="guard-forbidden"]')).not.toBeNull();
        // 业务 API 零调用
        expect(testState.fetchCount).toBe(0);
        // 轮询定时器不得创建（无论该页是否轮询，forbidden 下都必须为 0）
        expect(testState.intervalCount).toBe(0);
      });

      it("P2：有权限角色挂载业务主体并发起原有初始请求（守卫不阻断正常业务）", async () => {
        loginAs(c.allowedRole, c.allowedRole === "super_admin");
        const mod = await c.loader();
        const Page = mod.default;
        render(<Page />);

        expect(testState.lastPath).toBe(c.path);
        // 等待页面 effect 发起的初始请求
        await waitFor(() => {
          expect(testState.fetchCount).toBeGreaterThan(0);
        });
        // 初始请求必须命中该页面既有业务端点前缀（证明 API 地址未被守卫改动）
        const hit = testState.fetchUrls.some((u) => u.startsWith(c.firstApi));
        expect(hit).toBe(true);

        if (c.intervalOnMount) {
          // 挂载即轮询页（knowledge/content）：授权后定时器按既有逻辑创建（与 forbidden 的 0 次形成对照）
          await waitFor(() => {
            expect(testState.intervalCount).toBeGreaterThan(0);
          });
        }
      });
    });
  }

  it("P3：五个轮询页在 forbidden 下定时器确认未创建（knowledge/growth/ai-tests/content/audits）", async () => {
    const pollingCases = PAGE_CASES.filter((c) =>
      ["ai-tests", "audits", "content", "growth", "knowledge"].includes(c.name),
    );
    expect(pollingCases).toHaveLength(5);
    for (const c of pollingCases) {
      testState.fetchCount = 0;
      testState.intervalCount = 0;
      loginAs(c.deniedRole);
      const mod = await c.loader();
      const Page = mod.default;
      const { unmount } = render(<Page />);
      expect(testState.intervalCount).toBe(0);
      expect(testState.fetchCount).toBe(0);
      unmount();
      cleanup();
      localStorage.clear();
    }
  });
});
