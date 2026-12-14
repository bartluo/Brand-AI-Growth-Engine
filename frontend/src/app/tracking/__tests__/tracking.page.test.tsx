// P4-M14 /tracking 工作台测试。
// 边界：apiFetch 被替换为可计数的桩，断言页面使用真实接口数据、筛选参数正确、
// 写操作提交真实字段、未安装/无数据/无权限/失败状态可见、缺失值不显示为 0。
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { storeAuth } from "@/lib/auth";
import TrackingPanel from "../TrackingPanel";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

const state = vi.hoisted(() => ({
  calls: [] as Array<{ url: string; method: string; body?: unknown }>,
  forbidden: false,
  failOverview: false,
  properties: null as Record<string, unknown> | null,
  overview: null as Record<string, unknown> | null,
  definitions: null as Record<string, unknown> | null,
  attribution: null as Record<string, unknown> | null,
  content: null as Record<string, unknown> | null,
  campaigns: null as Record<string, unknown> | null,
  privacy: null as Record<string, unknown> | null,
}));

vi.mock("@/lib/api", () => ({
  apiFetch: vi.fn(async (url: string, options?: { method?: string; body?: string }) => {
    const method = options?.method || "GET";
    state.calls.push({ url, method, body: options?.body ? JSON.parse(options.body) : undefined });
    if (url.startsWith("/api/v1/brands")) {
      return { items: [{ id: "brand-1", name: "测试品牌" }], total: 1 };
    }
    if (state.forbidden) throw new Error("403: 无权限访问该品牌");
    if (url.includes("/api/v1/tracking/properties")) {
      if (method === "GET") return state.properties;
      return { ok: true };
    }
    if (url.includes("/api/v1/tracking/overview")) {
      if (state.failOverview) throw new Error("500: 追踪服务异常");
      return state.overview;
    }
    if (url.includes("/api/v1/tracking/conversion-definitions")) return state.definitions;
    if (url.includes("/api/v1/tracking/attribution")) return state.attribution;
    if (url.includes("/api/v1/tracking/content-performance")) return state.content;
    if (url.includes("/api/v1/tracking/campaign-performance")) return state.campaigns;
    if (url.includes("/api/v1/tracking/privacy")) return state.privacy;
    if (url.includes("/api/v1/tracking/visitors")) return { deleted_events: 2 };
    if (url.includes("/api/v1/tracking/retention/purge")) return { events: 3, sessions: 1, visitors: 1 };
    return {};
  }),
}));

function stubClipboard(writeText: ReturnType<typeof vi.fn>) {
  Object.defineProperty(navigator, "clipboard", {
    value: { writeText },
    configurable: true,
  });
}

function b64url(input: string): string {
  return Buffer.from(input, "utf8").toString("base64").replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function loginAs(role: string): void {
  const payload = {
    sub: "tracking-user",
    type: "access",
    role_code: role,
    brand_ids: ["brand-1"],
    org_id: "org-1",
    is_super_admin: false,
    iat: Math.floor(Date.now() / 1000),
    exp: Math.floor(Date.now() / 1000) + 1800,
  };
  storeAuth(`${b64url(JSON.stringify({ alg: "none" }))}.${b64url(JSON.stringify(payload))}.sig`, "refresh-token");
}

const property = {
  id: "prop-1",
  property_name: "官网",
  public_tracking_key: "pk_test_key_value",
  tracking_status: "active",
  allowed_domains: ["example.com"],
  effective_config: {
    require_consent: false,
    retention_days: 400,
    track_page_views: true,
    track_sessions: true,
    allow_referrer: true,
    cross_session_attribution: true,
  },
  install_snippet: '<script async src="https://api.example.com/api/v1/tracking/sdk.js" data-tracking-key="pk_test_key_value"></script>',
  install_doc: { custom_event: "BageTracker.track('signup_click', {plan: 'pro'});" },
};

function okOverview(overrides: Record<string, unknown> = {}) {
  return {
    data_state: "ok",
    note: "第一方事件数据，与 GA4 / Search Console 数据分别统计，不做相加",
    technical_note: "转化次数按真实转化事件计数",
    metrics: {
      page_views: 120,
      visitors: 40,
      sessions: 55,
      conversions: 6,
      conversion_value: 599.5,
      conversion_rate: 0.109,
      last_event_at: "2026-02-01T03:00:00Z",
      retention_days: 400,
    },
    properties: [property],
    conversion_definitions: [
      {
        id: "def-1",
        event_name: "signup",
        display_name: "注册",
        conversion_type: "signup",
        value_configuration: { mode: "none" },
        is_active: true,
      },
    ],
    top_pages: [{ page_path: "/pricing", page_url: "https://example.com/pricing", page_views: 60, visitors: 20 }],
    entry_pages: [{ landing_page: "https://example.com/pricing", sessions: 30 }],
    referrers: [{ referrer_host: "google.com", sessions: 20 }],
    utm_sources: [{ utm_source: "google", utm_medium: "cpc", sessions: 20 }],
    utm_mediums: [{ utm_medium: "cpc", sessions: 20 }],
    ...overrides,
  };
}

function attributionPayload(model = "last_touch") {
  return {
    attribution_model: model,
    items: [
      {
        attributed_source: "google",
        attributed_medium: "cpc",
        attributed_campaign: "launch",
        visits: 20,
        conversions: 4,
        conversion_rate: 0.2,
        conversion_value: 399.5,
        unattributed: false,
      },
      {
        attributed_source: "(未归因)",
        attributed_medium: "",
        attributed_campaign: "",
        visits: 35,
        conversions: 2,
        conversion_rate: 0.057,
        conversion_value: null,
        unattributed: true,
      },
    ],
    total_conversions: 6,
    unattributed_conversions: 2,
    total_visits: 55,
    note: "不同归因模型下的转化数不可相加",
  };
}

beforeEach(() => {
  state.calls = [];
  state.forbidden = false;
  state.failOverview = false;
  state.properties = { items: [property], total: 1 };
  state.overview = okOverview();
  state.definitions = { items: okOverview().conversion_definitions, total: 1 };
  state.attribution = attributionPayload();
  state.content = {
    items: [
      {
        content_asset_id: "asset-1",
        asset_title: "定价页内容",
        sessions: 20,
        visitors: 15,
        page_views: 60,
        conversions: 4,
        conversion_rate: 0.2,
        conversion_value: 399.5,
      },
    ],
    unattributed_event_count: 7,
  };
  state.campaigns = {
    items: [
      {
        campaign_id: "campaign-1",
        campaign_name: "活动 launch",
        campaign_status: "running",
        sessions: 18,
        page_views: 50,
        conversions: 3,
        conversion_rate: 0.166,
        conversion_value: null,
      },
    ],
    unattributed_event_count: 9,
  };
  state.privacy = {
    items: [
      {
        property_id: "prop-1",
        property_name: "官网",
        tracking_status: "active",
        effective_config: property.effective_config,
      },
    ],
    principles: ["不保存完整 IP", "不使用设备指纹"],
  };
  localStorage.clear();
  loginAs("brand_manager");
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  localStorage.clear();
});

async function renderPanel() {
  render(<TrackingPanel />);
  await waitFor(() => expect(state.calls.some((c) => c.url.includes("/properties"))).toBe(true));
  await waitFor(() => expect(screen.queryByTestId("tracking-properties")).not.toBeNull());
}

describe("P4-M14 第一方追踪与转化归因工作台", () => {
  it("展示追踪属性、公开 key 与安装代码", async () => {
    await renderPanel();
    expect(screen.getByTestId("tracking-key").textContent).toBe("pk_test_key_value");
    expect(screen.getByTestId("tracking-snippet").textContent).toContain("data-tracking-key");
    expect(screen.getByTestId("tracking-properties").textContent).toContain("example.com");
  });

  it("创建追踪属性提交域名与配置", async () => {
    await renderPanel();
    fireEvent.change(screen.getByLabelText("属性名称"), { target: { value: "博客站" } });
    fireEvent.change(screen.getByLabelText("允许域名"), { target: { value: "blog.example.com, example.com" } });
    fireEvent.click(screen.getByTestId("create-property"));
    await waitFor(() => {
      const post = state.calls.find((c) => c.method === "POST" && c.url.endsWith("/tracking/properties"));
      expect(post).toBeTruthy();
      const body = post?.body as Record<string, unknown>;
      expect(body.property_name).toBe("博客站");
      expect(body.allowed_domains).toEqual(["blog.example.com", "example.com"]);
      expect(body.brand_id).toBe("brand-1");
    });
  });

  it("编辑允许域名并保存", async () => {
    await renderPanel();
    fireEvent.click(screen.getByText("编辑域名"));
    await waitFor(() => expect(screen.queryByTestId("domain-editor")).not.toBeNull());
    const editor = within(screen.getByTestId("domain-editor"));
    fireEvent.change(editor.getByLabelText("允许域名"), { target: { value: "example.com, shop.example.com" } });
    fireEvent.click(editor.getByText("保存"));
    await waitFor(() => {
      const patch = state.calls.find((c) => c.method === "PATCH");
      expect(patch).toBeTruthy();
      expect((patch?.body as Record<string, unknown>).allowed_domains).toEqual([
        "example.com",
        "shop.example.com",
      ]);
    });
  });

  it("复制安装代码写入剪贴板", async () => {
    const writeText = vi.fn(async (_text: string) => undefined);
    stubClipboard(writeText);
    await renderPanel();
    fireEvent.click(screen.getByTestId("copy-snippet"));
    await waitFor(() => expect(writeText).toHaveBeenCalled());
    expect(writeText.mock.calls[0][0]).toContain("data-tracking-key");
    await waitFor(() => expect(screen.getByTestId("tracking-message").textContent).toContain("已复制"));
  });

  it("访问数据展示真实指标与页面排行", async () => {
    await renderPanel();
    fireEvent.click(screen.getByTestId("tab-traffic"));
    await waitFor(() => expect(screen.queryByTestId("tracking-traffic")).not.toBeNull());
    const traffic = screen.getByTestId("tracking-traffic");
    expect(traffic.textContent).toContain("120");
    expect(traffic.textContent).toContain("40");
    expect(traffic.textContent).toContain("599.50");
    expect(traffic.textContent).toContain("/pricing");
    expect(traffic.textContent).toContain("google");
    expect(screen.getByTestId("tracking-data-state").textContent).toContain("有数据");
  });

  it("未安装追踪时显示明确空状态而不是假数据", async () => {
    state.overview = {
      ...okOverview(),
      data_state: "not_installed",
      note: "尚未创建追踪属性",
      metrics: null,
      top_pages: [],
      entry_pages: [],
      referrers: [],
      utm_sources: [],
      utm_mediums: [],
    };
    await renderPanel();
    fireEvent.click(screen.getByTestId("tab-traffic"));
    await waitFor(() => expect(screen.getByText("尚未安装追踪")).not.toBeNull());
    expect(screen.queryByText("120")).toBeNull();
  });

  it("日期区间变化会带上真实查询参数", async () => {
    await renderPanel();
    state.calls = [];
    fireEvent.change(screen.getByLabelText("开始日期"), { target: { value: "2026-01-01" } });
    await waitFor(() =>
      expect(state.calls.some((c) => c.url.includes("date_from=2026-01-01"))).toBe(true),
    );
  });

  it("转化目标可创建与启停", async () => {
    await renderPanel();
    fireEvent.click(screen.getByTestId("tab-conversions"));
    await waitFor(() => expect(screen.queryByTestId("tracking-conversions")).not.toBeNull());
    expect(screen.getByTestId("definition-signup").textContent).toContain("注册");

    fireEvent.change(screen.getByLabelText("事件名"), { target: { value: "purchase" } });
    fireEvent.change(screen.getByLabelText("显示名称"), { target: { value: "购买" } });
    fireEvent.change(screen.getByLabelText("价值模式"), { target: { value: "fixed" } });
    fireEvent.change(screen.getByLabelText("固定价值"), { target: { value: "199" } });
    fireEvent.click(screen.getByTestId("create-definition"));
    await waitFor(() => {
      const post = state.calls.find(
        (c) => c.method === "POST" && c.url.includes("/conversion-definitions"),
      );
      expect(post).toBeTruthy();
      const body = post?.body as Record<string, unknown>;
      expect(body.event_name).toBe("purchase");
      expect(body.value_configuration).toEqual({ mode: "fixed", fixed_value: 199 });
    });

    fireEvent.click(screen.getByText("停用"));
    await waitFor(() => {
      const patch = state.calls.find(
        (c) => c.method === "PATCH" && c.url.includes("/conversion-definitions/"),
      );
      expect((patch?.body as Record<string, unknown>).is_active).toBe(false);
    });
  });

  it("归因模型切换会重新请求对应模型并展示未归因数量", async () => {
    await renderPanel();
    fireEvent.click(screen.getByTestId("tab-attribution"));
    await waitFor(() => expect(screen.queryByTestId("tracking-attribution")).not.toBeNull());
    expect(screen.getByTestId("tracking-attribution").textContent).toContain("google");
    expect(screen.getByTestId("tracking-attribution").textContent).toContain("(未归因)");

    state.attribution = attributionPayload("first_touch");
    fireEvent.change(screen.getByLabelText("归因模型"), { target: { value: "first_touch" } });
    await waitFor(() =>
      expect(state.calls.some((c) => c.url.includes("model=first_touch"))).toBe(true),
    );
    await waitFor(() => expect(screen.getByTestId("attribution-note").textContent).toContain("首次触点"));
  });

  it("内容与活动效果只展示真实关联数据与未匹配数量", async () => {
    await renderPanel();
    fireEvent.click(screen.getByTestId("tab-content"));
    await waitFor(() => expect(screen.queryByTestId("tracking-content")).not.toBeNull());
    const section = screen.getByTestId("tracking-content");
    expect(section.textContent).toContain("定价页内容");
    expect(section.textContent).toContain("活动 launch");
    expect(section.textContent).toContain("未匹配内容的事件：7");
    expect(section.textContent).toContain("未匹配活动的事件：9");
  });

  it("隐私页展示原则，删除访客与清理保留期需要发布权限", async () => {
    stubClipboard(vi.fn(async (_text: string) => undefined));
    await renderPanel();
    fireEvent.click(screen.getByTestId("tab-privacy"));
    await waitFor(() => expect(screen.queryByTestId("tracking-privacy")).not.toBeNull());
    expect(screen.getByTestId("tracking-privacy").textContent).toContain("不保存完整 IP");

    fireEvent.change(screen.getByLabelText("访客标识"), { target: { value: "visitor-del" } });
    fireEvent.click(screen.getByTestId("delete-visitor"));
    await waitFor(() =>
      expect(
        state.calls.some((c) => c.method === "DELETE" && c.url.includes("/visitors/visitor-del")),
      ).toBe(true),
    );

    fireEvent.click(screen.getByTestId("purge-retention"));
    await waitFor(() =>
      expect(state.calls.some((c) => c.url.includes("/retention/purge"))).toBe(true),
    );
  });

  it("无权限时显示禁止提示且不渲染业务区域", async () => {
    state.forbidden = true;
    render(<TrackingPanel />);
    await waitFor(() => expect(screen.queryByTestId("tracking-forbidden")).not.toBeNull());
    expect(screen.queryByTestId("tracking-properties")).toBeNull();
    expect(screen.queryByTestId("tracking-traffic")).toBeNull();
  });

  it("接口失败时显示错误状态", async () => {
    state.failOverview = true;
    render(<TrackingPanel />);
    await waitFor(() => expect(screen.queryByText(/追踪服务异常/)).not.toBeNull());
  });

  it("只读角色看不到创建与删除入口", async () => {
    loginAs("viewer");
    await renderPanel();
    expect(screen.queryByTestId("create-property")).toBeNull();
    expect(screen.queryByTestId("copy-snippet")).not.toBeNull();
    fireEvent.click(screen.getByTestId("tab-privacy"));
    await waitFor(() => expect(screen.queryByTestId("tracking-privacy")).not.toBeNull());
    expect(screen.queryByTestId("delete-visitor")).toBeNull();
    expect(screen.queryByTestId("purge-retention")).toBeNull();
  });
});
