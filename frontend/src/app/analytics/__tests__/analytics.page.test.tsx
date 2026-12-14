// P4-M12 /analytics 工作台测试。
// 边界：apiFetch 被替换为可计数的桩，断言页面"使用真实 API 数据"、
// 未连接/未匹配/无权限/失败状态可见，且写操作提交的是真实业务字段（brand_id 由页面注入）。
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { storeAuth } from "@/lib/auth";
import AnalyticsPanel from "../AnalyticsPanel";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

const state = vi.hoisted(() => ({
  calls: [] as Array<{ url: string; method: string; body?: unknown }>,
  forbidden: false,
  connections: [] as Array<Record<string, unknown>>,
  overview: null as Record<string, unknown> | null,
  queries: [] as Array<Record<string, unknown>>,
  pages: [] as Array<Record<string, unknown>>,
  content: [] as Array<Record<string, unknown>>,
  jobs: [] as Array<Record<string, unknown>>,
}));

vi.mock("@/lib/api", () => ({
  apiFetch: vi.fn(async (url: string, options?: { method?: string; body?: string }) => {
    const method = options?.method || "GET";
    state.calls.push({
      url,
      method,
      body: options?.body ? JSON.parse(options.body) : undefined,
    });
    if (state.forbidden) throw new Error("403: 无权限");
    if (url.startsWith("/api/v1/brands")) {
      return { items: [{ id: "brand-1", name: "测试品牌" }], total: 1 };
    }
    if (url.startsWith("/api/v1/content/assets")) {
      return { items: [{ id: "asset-1", title: "增长白皮书" }], total: 1 };
    }
    if (url.includes("/api/v1/analytics/connections?") || url.endsWith("/api/v1/analytics/connections")) {
      return state.connections;
    }
    if (url.includes("/api/v1/analytics/overview")) return state.overview;
    if (url.includes("/api/v1/analytics/search-performance")) {
      return { data_state: "ok", totals: {}, items: state.queries, last_sync_at: null };
    }
    if (url.includes("/api/v1/analytics/pages")) {
      return {
        items: state.pages,
        summary: { page_count: state.pages.length, matched_count: 0, unmatched_count: state.pages.length },
        data_delay_note: "",
      };
    }
    if (url.includes("/api/v1/analytics/content-performance")) {
      return { items: state.content, unmatched_page_count: 1, data_state: "ok", note: "" };
    }
    if (url.includes("/sync-jobs")) return state.jobs;
    if (url.includes("/sync")) {
      return { id: "job-1", sync_status: "queued", date_from: "2026-01-01", date_to: "2026-01-28", rows_written: 0, retry_count: 0 };
    }
    return {};
  }),
}));

function b64url(input: string): string {
  return Buffer.from(input, "utf8").toString("base64").replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function loginAs(role: string): void {
  const payload = {
    sub: "analytics-user",
    type: "access",
    role_code: role,
    brand_ids: ["brand-1"],
    org_id: "org-1",
    is_super_admin: false,
    iat: Math.floor(Date.now() / 1000),
    exp: Math.floor(Date.now() / 1000) + 1800,
  };
  const token = `${b64url(JSON.stringify({ alg: "none" }))}.${b64url(JSON.stringify(payload))}.sig`;
  storeAuth(token, "refresh-token");
}

function connectedConnection(provider: string) {
  return {
    id: `conn-${provider}`,
    brand_id: "brand-1",
    provider,
    provider_label: provider === "google_search_console" ? "Google Search Console" : "Google Analytics 4",
    property_id: provider === "google_search_console" ? "https://example.com/" : "123456789",
    property_name: provider === "google_search_console" ? "官网" : "GA4 主属性",
    connection_status: "connected",
    credential_configured: true,
    last_sync_at: "2026-01-28T03:20:00Z",
    last_error: null,
  };
}

function okOverview() {
  return {
    brand_id: "brand-1",
    date_from: "2026-01-01",
    date_to: "2026-01-28",
    search: {
      data_state: "ok",
      totals: { clicks: 128, impressions: 4200, ctr: 0.0305, average_position: 6.42 },
      last_sync_at: "2026-01-28T03:20:00Z",
      data_delay_note: "延迟 2-3 天",
    },
    web: {
      data_state: "ok",
      totals: {
        sessions: 980, total_users: 760, new_users: 410, engaged_sessions: 620,
        engagement_rate: 0.6327, conversions: 12, event_count: 3300, page_views: 2410,
      },
      last_sync_at: "2026-01-28T03:20:00Z",
      conversions_note: "GA4 conversions 仅代表已配置的转化事件",
    },
    updated_at: "2026-01-28T04:00:00Z",
  };
}

beforeEach(() => {
  state.calls = [];
  state.forbidden = false;
  state.connections = [connectedConnection("google_search_console"), connectedConnection("google_analytics_4")];
  state.overview = okOverview();
  state.queries = [
    { key: "geo 优化", query: "geo 优化", clicks: 42, impressions: 900, ctr: 0.0467, average_position: 4.2 },
    { key: "brand ai", query: "brand ai", clicks: 18, impressions: 320, ctr: 0.0563, average_position: 7.1 },
  ];
  state.pages = [
    {
      key: "/blog/a",
      url: "https://example.com/blog/a",
      normalized_url: "https://example.com/blog/a",
      content_asset_id: "asset-1",
      match_status: "confirmed",
      match_source: "manual",
      search: { clicks: 88, impressions: 2000, ctr: 0.044, average_position: 5.1 },
      web: { sessions: 210, total_users: 160, new_users: 90, engaged_sessions: 130, page_views: 320 },
    },
    {
      key: "/other",
      url: "https://example.com/other",
      normalized_url: "https://example.com/other",
      content_asset_id: null,
      match_status: "unmatched",
      match_source: null,
      search: { clicks: 4, impressions: 60, ctr: 0.0667, average_position: 9.5 },
      web: null,
    },
  ];
  state.content = [
    {
      content_asset_id: "asset-1",
      asset_title: "增长白皮书",
      urls: ["https://example.com/blog/a"],
      clicks: 88,
      impressions: 2000,
      ctr: 0.044,
      average_position: 5.1,
      sessions: 210,
      total_users: 160,
      page_views: 320,
      matched_url_count: 1,
    },
  ];
  state.jobs = [];
  localStorage.clear();
  loginAs("org_admin");
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  localStorage.clear();
  document.cookie = "bage_access=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT";
});

describe("/analytics SEO/GEO 分析工作台", () => {
  it("使用真实 API 数据渲染总览、数据源标识与连接状态", async () => {
    render(<AnalyticsPanel />);

    expect(await screen.findByText("128")).toBeTruthy();
    expect(screen.getByText("4,200")).toBeTruthy();
    expect(screen.getByText("3.05%")).toBeTruthy();
    expect(screen.getByText("980")).toBeTruthy();
    expect(screen.getByText("63.27%")).toBeTruthy();
    expect(await screen.findByTestId("connection-conn-google_search_console")).toBeTruthy();
    expect(screen.getByTestId("connection-conn-google_analytics_4")).toBeTruthy();
    expect(screen.getByTestId("analytics-data-state").textContent).toContain("有数据");

    const urls = state.calls.map((call) => call.url);
    expect(urls.some((url) => url.startsWith("/api/v1/analytics/overview"))).toBe(true);
    expect(urls.some((url) => url.includes("group_by=query"))).toBe(true);
    expect(urls.some((url) => url.includes("/api/v1/analytics/pages"))).toBe(true);
    expect(urls.some((url) => url.includes("/api/v1/analytics/content-performance"))).toBe(true);
  });

  it("未连接数据源时明确提示，不用 0 代替缺失值", async () => {
    state.connections = [];
    state.overview = {
      brand_id: "brand-1",
      date_from: "2026-01-01",
      date_to: "2026-01-28",
      search: { data_state: "not_connected", totals: { clicks: null, impressions: null, ctr: null, average_position: null } },
      web: {
        data_state: "not_connected",
        totals: {
          sessions: null, total_users: null, new_users: null, engaged_sessions: null,
          engagement_rate: null, conversions: null, event_count: null, page_views: null,
        },
      },
      updated_at: "2026-01-28T04:00:00Z",
    };
    state.queries = [];
    state.pages = [];
    state.content = [];

    render(<AnalyticsPanel />);

    expect(await screen.findAllByText("尚未连接数据源")).toBeTruthy();
    const overview = await screen.findByTestId("analytics-overview");
    expect(overview.textContent).not.toMatch(/(^|\D)0(\D|$)/);
    expect(overview.textContent).toContain("—");
    expect(screen.getByTestId("analytics-data-state").textContent).toContain("尚未连接 Search Console");
  });

  it("搜索词与页面表现来自真实返回，未匹配页面不计入内容", async () => {
    render(<AnalyticsPanel />);

    expect(await screen.findByText("geo 优化")).toBeTruthy();
    expect(screen.getByText("brand ai")).toBeTruthy();
    expect(screen.getByTestId("page-/other").textContent).toContain("未匹配");
    expect(screen.getByTestId("analytics-pages").textContent).toContain("已匹配 0");
    expect(screen.getByTestId("analytics-content").textContent).toContain("增长白皮书");
    expect(
      screen.getByTestId("analytics-pages").textContent,
    ).toContain("尚未关联内容");
  });

  it("切换日期范围会用新区间重新请求真实端点", async () => {
    render(<AnalyticsPanel />);
    await screen.findByText("128");
    const before = state.calls.length;

    fireEvent.click(screen.getByRole("button", { name: "近 7 天" }));

    await waitFor(() => {
      expect(state.calls.length).toBeGreaterThan(before);
    });
    const latest = state.calls.filter((call) => call.url.includes("/api/v1/analytics/overview")).at(-1);
    expect(latest?.url).toContain("start=");
    expect(latest?.url).not.toContain("2026-01-01");
  });

  it("人工关联未匹配页面时提交真实品牌与内容资产字段", async () => {
    render(<AnalyticsPanel />);
    await screen.findByTestId("page-/other");

    await waitFor(() => {
      expect(screen.getByLabelText("选择内容资产 /other")).toBeTruthy();
    });
    fireEvent.change(screen.getByLabelText("选择内容资产 /other"), { target: { value: "asset-1" } });
    fireEvent.click(screen.getByRole("button", { name: "关联" }));

    await waitFor(() => {
      const post = state.calls.find((call) => call.url === "/api/v1/analytics/page-mappings");
      expect(post?.method).toBe("POST");
      expect(post?.body).toMatchObject({
        brand_id: "brand-1",
        content_asset_id: "asset-1",
        url: "https://example.com/other",
      });
    });
  });

  it("同步失败原因在同步记录中如实展示", async () => {
    state.jobs = [
      {
        id: "job-1",
        sync_status: "failed",
        date_from: "2026-01-01",
        date_to: "2026-01-28",
        rows_written: 0,
        error_code: "CREDENTIALS_EXPIRED",
        error_message: "OAuth 凭证已失效或被撤销，请重新授权",
        retry_count: 1,
        started_at: "2026-01-28T03:20:00Z",
        completed_at: "2026-01-28T03:21:00Z",
      },
    ];
    render(<AnalyticsPanel />);
    await screen.findByTestId("connection-conn-google_search_console");

    const buttons = screen.getAllByRole("button", { name: "同步记录" });
    fireEvent.click(buttons[0]);

    await waitFor(() => {
      expect(screen.getByTestId("sync-jobs").textContent).toContain("CREDENTIALS_EXPIRED");
    });
    expect(screen.getByTestId("sync-jobs").textContent).toContain("同步失败");
  });

  it("无权限时显示明确状态且不渲染业务数据", async () => {
    state.forbidden = true;
    render(<AnalyticsPanel />);

    expect(await screen.findByTestId("analytics-forbidden")).toBeTruthy();
    expect(screen.queryByTestId("analytics-overview")).toBeNull();
  });
});
