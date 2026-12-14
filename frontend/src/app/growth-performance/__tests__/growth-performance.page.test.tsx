// P4-M15 /growth-performance 工作台测试。
// 边界：apiFetch 换成可计数桩，断言页面使用真实接口数据、筛选参数正确、
// 写操作提交真实字段；不可计算 / 多币种 / 无数据 / 无权限 / 异常状态都必须可见。
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { storeAuth } from "@/lib/auth";
import GrowthPerformancePanel from "../GrowthPerformancePanel";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

const state = vi.hoisted(() => ({
  calls: [] as Array<{ url: string; method: string; body?: unknown }>,
  forbidden: false,
  failOverview: false,
  brands: [
    { id: "brand-1", name: "测试品牌" },
    { id: "brand-2", name: "第二品牌" },
  ],
  overview: null as Record<string, unknown> | null,
  channels: null as Record<string, unknown> | null,
  campaigns: null as Record<string, unknown> | null,
  campaignDetail: null as Record<string, unknown> | null,
  contents: null as Record<string, unknown> | null,
  contentDetail: null as Record<string, unknown> | null,
  spend: null as Record<string, unknown> | null,
  decisions: null as Record<string, unknown> | null,
  decisionDetail: null as Record<string, unknown> | null,
}));

vi.mock("@/lib/api", () => ({
  apiFetch: vi.fn(async (url: string, options?: { method?: string; body?: string }) => {
    const method = options?.method || "GET";
    state.calls.push({ url, method, body: options?.body ? JSON.parse(options.body) : undefined });
    if (url.startsWith("/api/v1/brands")) {
      return { items: state.brands, total: state.brands.length };
    }
    if (state.forbidden) throw new Error("403: 无权限访问该品牌");
    if (url.includes("/api/v1/growth-performance/overview")) {
      if (state.failOverview) throw new Error("500: 增长表现服务异常");
      return state.overview;
    }
    if (url.includes("/api/v1/growth-performance/channels")) return state.channels;
    if (/\/api\/v1\/growth-performance\/campaigns\/camp-1/.test(url)) return state.campaignDetail;
    if (url.includes("/api/v1/growth-performance/campaigns")) return state.campaigns;
    if (/\/api\/v1\/growth-performance\/contents\/asset-1/.test(url)) return state.contentDetail;
    if (url.includes("/api/v1/growth-performance/contents")) return state.contents;
    if (url.includes("/api/v1/growth-performance/spend")) {
      if (method !== "GET") return { ok: true };
      return state.spend;
    }
    if (/\/api\/v1\/growth-performance\/decisions\/dec-1$/.test(url)) return state.decisionDetail;
    if (url.includes("/api/v1/growth-performance/decisions")) {
      if (method !== "GET") {
        return url.endsWith("/decisions") ? { generated: true, created: [], count: 1 } : { ok: true };
      }
      return state.decisions;
    }
    return {};
  }),
}));

function b64url(input: string): string {
  return Buffer.from(input, "utf8").toString("base64").replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function loginAs(role: string): void {
  const payload = {
    sub: "growth-performance-user",
    type: "access",
    role_code: role,
    brand_ids: ["brand-1", "brand-2"],
    org_id: "org-1",
    is_super_admin: false,
    iat: Math.floor(Date.now() / 1000),
    exp: Math.floor(Date.now() / 1000) + 1800,
  };
  storeAuth(`${b64url(JSON.stringify({ alg: "none" }))}.${b64url(JSON.stringify(payload))}.sig`, "refresh-token");
}

function overviewPayload(overrides: Record<string, unknown> = {}) {
  return {
    brand_id: "brand-1",
    date_from: "2026-02-01",
    date_to: "2026-02-28",
    attribution_model: "last_touch",
    generated_at: "2026-02-28T03:00:00Z",
    data_state: {
      overall: "partial",
      tracking: "available",
      spend: "available",
      search_console: "not_connected",
      ga4: "no_data",
    },
    metrics: {
      first_party_visitors: 30,
      first_party_sessions: 40,
      first_party_page_views: 120,
      first_party_conversions: 5,
      attributed_conversions: 4,
      unattributed_conversions: 1,
      conversion_value: 400,
      conversion_value_currency: "CNY",
      actual_spend: 300,
      actual_spend_currency: "CNY",
      planned_budget: 5000,
      planned_budget_currency: "CNY",
      campaign_count: 2,
      completed_campaign_count: 1,
      content_with_data_count: 3,
      cpa: 75,
      roi: 0.3333,
      roas: 1.3333,
      unavailable_reasons: [],
      spend_completion: 0.06,
    },
    spend_breakdown: [{ currency: "CNY", amount: 300, records: 2 }],
    planned_budget_breakdown: [{ currency: "CNY", amount: 5000 }],
    ga4: { sessions: 0, users: 0, page_views: 0, conversions: 0, data_state: "no_data" },
    search_console: { clicks: 0, impressions: 0, ctr: null, average_position: null, page_count: 0, data_state: "not_connected" },
    metric_definitions: {
      actual_spend: "真实投入记录金额合计",
      roi: "(转化价值 - 实际投入) / 实际投入",
    },
    notes: ["实际投入来自真实投入记录，与活动计划预算严格分开。"],
    ...overrides,
  };
}

function channelsPayload() {
  return {
    items: [
      {
        attributed_source: "google",
        attributed_medium: "cpc",
        attributed_campaign: "spring",
        unattributed: false,
        visits: 20,
        conversions: 3,
        conversion_rate: 0.15,
        conversion_value: 300,
        actual_spend: 150,
        actual_spend_currency: "CNY",
        spend_breakdown: [{ currency: "CNY", amount: 150, records: 1 }],
        spend_data_state: "available",
        cpa: 50,
        roi: 1,
        roas: 2,
        unavailable_reasons: [],
      },
      {
        attributed_source: "(未归因)",
        attributed_medium: "",
        attributed_campaign: "",
        unattributed: true,
        visits: 5,
        conversions: 1,
        conversion_rate: 0.2,
        conversion_value: 100,
        actual_spend: null,
        actual_spend_currency: null,
        spend_breakdown: [],
        spend_data_state: "no_data",
        cpa: null,
        roi: null,
        roas: null,
        unavailable_reasons: ["NO_SPEND_DATA"],
      },
    ],
    total: 2,
    summary: {
      total_visits: 25,
      total_conversions: 4,
      unattributed_conversions: 1,
      unattributed_visits: 5,
      channel_spend_currencies: ["CNY"],
    },
    notes: ["渠道的实际投入只统计显式填写了渠道字段的投入记录。"],
  };
}

function campaignsPayload() {
  return {
    total: 1,
    notes: ["活动归因只使用真实关联的 campaign_id。"],
    items: [
      {
        campaign_id: "camp-1",
        campaign_name: "春季获客",
        status: "active",
        campaign_type: "lead_conversion",
        start_at: "2026-02-01T00:00:00Z",
        end_at: "2026-02-28T00:00:00Z",
        currency: "CNY",
        planned_budget: 5000,
        planned_budget_currency: "CNY",
        actual_spend: 300,
        actual_spend_currency: "CNY",
        spend_breakdown: [{ currency: "CNY", amount: 300, records: 1 }],
        spend_records: 1,
        spend_completion: 0.06,
        content_count: 2,
        published_content_count: 1,
        first_party: { events: 10, visitors: 8, sessions: 9, page_views: 12, conversions: 3 },
        attributed: { conversions: 2, conversion_value: 200, conversion_value_currency: "CNY", unattributed_conversions: 1 },
        conversion_rate: 0.22,
        cpa: 150,
        roi: -0.33,
        roas: 0.67,
        unavailable_reasons: [],
        ga4: { sessions: 20, users: 18, page_views: 30 },
        gsc: { clicks: 11, impressions: 400, ctr: 0.0275, average_position: 8.2 },
        data_state: { tracking: "available", spend: "available", search_console: "available", ga4: "available" },
      },
    ],
  };
}

function campaignDetailPayload() {
  return {
    ...campaignsPayload().items[0],
    attribution_model: "last_touch",
    objective: "获取线索",
    contents: [
      {
        campaign_content_id: "cc-1",
        content_asset_id: "asset-1",
        asset_title: "定价页内容",
        content_status: "published",
        content_role: "primary",
        status: "published",
      },
    ],
    spend_records: [
      {
        id: "spend-1",
        campaign_id: "camp-1",
        campaign_name: "春季获客",
        content_asset_id: null,
        spend_category: "paid_media",
        spend_category_label: "付费推广",
        amount: 300,
        currency: "CNY",
        occurred_at: "2026-02-10T00:00:00Z",
        source_kind: "manual",
        source_reference: "",
        description: "搜索投放",
        evidence_reference: null,
        channel_source: null,
        channel_medium: null,
        channel_campaign: null,
        recorded_by: "user:1",
        created_at: "2026-02-10T00:00:00Z",
        updated_at: "2026-02-10T00:00:00Z",
      },
    ],
    decisions: [],
  };
}

function contentsPayload() {
  return {
    total: 1,
    unmatched_search_count: 4,
    unmatched_web_count: 2,
    notes: ["只统计已确认页面映射的内容资产。"],
    items: [
      {
        content_asset_id: "asset-1",
        asset_title: "定价页内容",
        content_status: "published",
        content_version: 2,
        published_at: "2026-02-05T00:00:00Z",
        canonical_url: "https://www.example.com/pricing",
        published_urls: ["https://www.example.com/pricing"],
        mapping_count: 1,
        first_party: { events: 6, visitors: 5, sessions: 5, page_views: 7, conversions: 2 },
        attributed: { conversions: 2, conversion_value: 200, conversion_value_currency: "CNY" },
        conversion_rate: 0.4,
        actual_spend: null,
        actual_spend_currency: null,
        spend_breakdown: [],
        cpa: null,
        roi: null,
        roas: null,
        unavailable_reasons: ["NO_SPEND_DATA"],
        gsc: { clicks: 11, impressions: 400, ctr: 0.0275, average_position: 8.2 },
        ga4: { sessions: 20, users: 18, page_views: 30 },
        campaigns: [{ campaign_id: "camp-1", campaign_name: "春季获客", status: "active" }],
        performance_status: "strong",
        performance_reason: "转化率 40.00% 高于 2.00% 阈值",
        data_state: { tracking: "available", spend: "no_data", search_console: "available", ga4: "available" },
      },
    ],
  };
}

function contentDetailPayload() {
  return {
    ...contentsPayload().items[0],
    optimization_tasks: [
      {
        task_id: "task-1",
        opportunity_type: "low_ctr",
        task_status: "monitoring",
        priority: "medium",
        date_from: "2026-02-01",
        date_to: "2026-02-28",
        baseline_metrics: { clicks: 5 },
      },
    ],
    spend_records: [],
    decisions: [],
    optimization_note: "优化任务的指标变化需在 M13 任务详情中核对。",
  };
}

function spendPayload(overrides: Record<string, unknown> = {}) {
  return {
    total: 1,
    note: "实际投入来自真实投入记录；活动计划预算不计入实际成本",
    totals: {
      amount: 300,
      currency: "CNY",
      by_currency: [{ currency: "CNY", amount: 300, records: 1 }],
      record_count: 1,
      data_state: "available",
    },
    items: [
      {
        id: "spend-1",
        campaign_id: "camp-1",
        campaign_name: "春季获客",
        content_asset_id: null,
        spend_category: "paid_media",
        spend_category_label: "付费推广",
        amount: 300,
        currency: "CNY",
        occurred_at: "2026-02-10T00:00:00Z",
        source_kind: "manual",
        source_reference: "",
        description: "搜索投放",
        evidence_reference: null,
        channel_source: "google",
        channel_medium: "cpc",
        channel_campaign: "spring",
        recorded_by: "user:1",
        created_at: "2026-02-10T00:00:00Z",
        updated_at: "2026-02-10T00:00:00Z",
      },
    ],
    ...overrides,
  };
}

function decisionsPayload() {
  return {
    total: 1,
    items: [
      {
        id: "dec-1",
        brand_id: "brand-1",
        decision_type: "increase_investment",
        decision_type_label: "增加投入",
        target_type: "campaign",
        target_id: "camp-1",
        target_label: "春季获客",
        recommendation: "该活动投入产出为正，可逐步增加投入。",
        priority: "high",
        confidence: "sufficient",
        evidence_snapshot: { metrics: { roi: 0.4 }, date_from: "2026-02-01" },
        reasoning: "ROI 0.40 且转化样本充足。",
        proposed_budget_change: null,
        proposed_budget_currency: null,
        status: "pending_review",
        status_label: "待审核",
        created_by: "system",
        decided_by: null,
        decision_note: "",
        decided_at: null,
        created_at: "2026-02-28T00:00:00Z",
        updated_at: "2026-02-28T00:00:00Z",
      },
    ],
  };
}

beforeEach(() => {
  state.calls = [];
  state.forbidden = false;
  state.failOverview = false;
  localStorage.clear();
  state.overview = overviewPayload();
  state.channels = channelsPayload();
  state.campaigns = campaignsPayload();
  state.campaignDetail = campaignDetailPayload();
  state.contents = contentsPayload();
  state.contentDetail = contentDetailPayload();
  state.spend = spendPayload();
  state.decisions = decisionsPayload();
  state.decisionDetail = {
    ...decisionsPayload().items[0],
    history: [
      { action: "created", from_status: null, to_status: "draft", actor: "system", note: "" },
      { action: "submit", from_status: "draft", to_status: "pending_review", actor: "user:1", note: "" },
    ],
  };
  loginAs("brand_manager");
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  localStorage.clear();
});

describe("P4-M15 增长表现工作台", () => {
  it("展示总览指标、数据状态与口径说明", async () => {
    render(<GrowthPerformancePanel />);
    await waitFor(() => expect(screen.getByText("增长表现与资源投入决策")).toBeTruthy());
    await waitFor(() => expect(screen.getByText("第一方会话")).toBeTruthy());
    expect(screen.getByText("40")).toBeTruthy();
    expect(screen.getByText("300.00 CNY")).toBeTruthy();
    expect(screen.getByText("5,000.00 CNY")).toBeTruthy();
    expect(screen.getByText("未归因转化")).toBeTruthy();
    expect(screen.getByText(/第一方追踪：数据可用/)).toBeTruthy();
    expect(screen.getByText(/Search Console：未连接/)).toBeTruthy();
    expect(screen.getByText(/实际投入来自真实投入记录/)).toBeTruthy();
  });

  it("品牌切换会带上新的 brand_id 重新请求", async () => {
    render(<GrowthPerformancePanel />);
    await waitFor(() => expect(screen.getByText("增长表现与资源投入决策")).toBeTruthy());
    fireEvent.change(screen.getByLabelText("选择品牌"), { target: { value: "brand-2" } });
    await waitFor(() => {
      const hit = state.calls.some(
        (call) => call.url.includes("/growth-performance/overview") && call.url.includes("brand_id=brand-2"),
      );
      expect(hit).toBe(true);
    });
  });

  it("时间范围与归因模型切换会进入查询参数", async () => {
    render(<GrowthPerformancePanel />);
    await waitFor(() => expect(screen.getByText("增长表现与资源投入决策")).toBeTruthy());
    fireEvent.change(screen.getByLabelText("归因模型"), { target: { value: "first_touch" } });
    await waitFor(() => {
      const hit = state.calls.some(
        (call) =>
          call.url.includes("/growth-performance/channels") &&
          call.url.includes("attribution_model=first_touch"),
      );
      expect(hit).toBe(true);
    });
    fireEvent.change(screen.getByLabelText("开始日期"), { target: { value: "2026-01-01" } });
    await waitFor(() => {
      const hit = state.calls.some(
        (call) =>
          call.url.includes("/growth-performance/overview") && call.url.includes("date_from=2026-01-01"),
      );
      expect(hit).toBe(true);
    });
  });

  it("渠道表现包含未归因行与渠道投入", async () => {
    render(<GrowthPerformancePanel />);
    await waitFor(() => expect(screen.getByText("增长表现与资源投入决策")).toBeTruthy());
    fireEvent.click(screen.getByText("渠道表现"));
    await waitFor(() => expect(screen.getByText("未归因")).toBeTruthy());
    expect(screen.getByText("google / cpc / spring")).toBeTruthy();
    expect(screen.getByText("150.00 CNY")).toBeTruthy();
    expect(screen.getByText(/渠道投入币种：CNY/)).toBeTruthy();
  });

  it("活动表现可查看详情（含关联内容与投入记录）", async () => {
    render(<GrowthPerformancePanel />);
    await waitFor(() => expect(screen.getByText("增长表现与资源投入决策")).toBeTruthy());
    fireEvent.click(screen.getByText("活动表现"));
    await waitFor(() => expect(screen.getByText("春季获客")).toBeTruthy());
    fireEvent.click(screen.getByText("详情"));
    await waitFor(() => expect(screen.getByText(/活动详情：春季获客/)).toBeTruthy());
    expect(screen.getByText(/定价页内容/)).toBeTruthy();
    expect(screen.getByText(/搜索投放/)).toBeTruthy();
    expect(
      state.calls.some((call) => call.url.includes("/growth-performance/campaigns/camp-1")),
    ).toBe(true);
  });

  it("内容表现展示已确认映射、表现标签与未匹配计数", async () => {
    render(<GrowthPerformancePanel />);
    await waitFor(() => expect(screen.getByText("增长表现与资源投入决策")).toBeTruthy());
    fireEvent.click(screen.getByText("内容表现"));
    await waitFor(() => expect(screen.getByText("定价页内容")).toBeTruthy());
    expect(screen.getAllByText("表现较好").length).toBeGreaterThan(0);
    expect(screen.getByText(/未匹配搜索页面 4 个/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("内容表现筛选"), { target: { value: "weak" } });
    await waitFor(() => {
      const hit = state.calls.some(
        (call) => call.url.includes("/growth-performance/contents") && call.url.includes("performance=weak"),
      );
      expect(hit).toBe(true);
    });
  });

  it("投入记录支持新增、编辑、删除并提交真实字段", async () => {
    render(<GrowthPerformancePanel />);
    await waitFor(() => expect(screen.getByText("增长表现与资源投入决策")).toBeTruthy());
    fireEvent.click(screen.getByText("投入管理"));
    await waitFor(() => expect(screen.getByText("新增投入记录")).toBeTruthy());

    fireEvent.change(screen.getByLabelText("投入金额"), { target: { value: "1200" } });
    fireEvent.change(screen.getByLabelText("投入说明"), { target: { value: "二月投放" } });
    fireEvent.click(screen.getByText("保存投入记录"));
    await waitFor(() => {
      const post = state.calls.find(
        (call) => call.method === "POST" && call.url.endsWith("/growth-performance/spend"),
      );
      expect(post).toBeTruthy();
      expect((post?.body as Record<string, unknown>).amount).toBe(1200);
      expect((post?.body as Record<string, unknown>).brand_id).toBe("brand-1");
      expect((post?.body as Record<string, unknown>).currency).toBe("CNY");
    });

    await waitFor(() => expect(screen.getAllByText("编辑").length).toBeGreaterThan(0));
    fireEvent.click(screen.getAllByText("编辑")[0]);
    const editAmount = screen.getByLabelText("编辑投入金额");
    fireEvent.change(editAmount, { target: { value: "350" } });
    fireEvent.click(screen.getByText("保存"));
    await waitFor(() => {
      const patch = state.calls.find((call) => call.method === "PATCH");
      expect(patch).toBeTruthy();
      expect((patch?.body as Record<string, unknown>).amount).toBe(350);
    });

    fireEvent.click(screen.getAllByText("删除")[0]);
    await waitFor(() => {
      expect(state.calls.some((call) => call.method === "DELETE")).toBe(true);
    });
  });

  it("多币种投入显示无法合并，不做相加", async () => {
    state.spend = spendPayload({
      totals: {
        amount: null,
        currency: null,
        by_currency: [
          { currency: "CNY", amount: 300, records: 1 },
          { currency: "USD", amount: 100, records: 1 },
        ],
        record_count: 2,
        data_state: "multi_currency",
      },
    });
    state.overview = overviewPayload({
      metrics: {
        ...(overviewPayload().metrics as Record<string, unknown>),
        actual_spend: null,
        actual_spend_currency: null,
        cpa: null,
        roi: null,
        roas: null,
        unavailable_reasons: ["NO_SPEND_DATA", "MULTI_CURRENCY_SPEND"],
      },
      spend_breakdown: [
        { currency: "CNY", amount: 300, records: 1 },
        { currency: "USD", amount: 100, records: 1 },
      ],
    });
    render(<GrowthPerformancePanel />);
    await waitFor(() => expect(screen.getByText(/投入记录存在多币种/)).toBeTruthy());
    expect(screen.getByText(/不可计算原因：/)).toBeTruthy();
    fireEvent.click(screen.getByText("投入管理"));
    await waitFor(() => expect(screen.getByText(/多币种，无法合并/)).toBeTruthy());
  });

  it("不可计算指标显示原因而不是 0", async () => {
    state.overview = overviewPayload({
      metrics: {
        ...(overviewPayload().metrics as Record<string, unknown>),
        cpa: null,
        roi: null,
        roas: null,
        unavailable_reasons: ["NO_CONVERSION_VALUE"],
        conversion_value: null,
        conversion_value_currency: null,
      },
    });
    render(<GrowthPerformancePanel />);
    await waitFor(() => expect(screen.getByText(/不可计算原因：转化目标未配置价值/)).toBeTruthy());
    expect(screen.getAllByText(/不可计算/).length).toBeGreaterThan(0);
  });

  it("资源决策支持生成建议、查看证据与批准", async () => {
    render(<GrowthPerformancePanel />);
    await waitFor(() => expect(screen.getByText("增长表现与资源投入决策")).toBeTruthy());
    fireEvent.click(screen.getByText("资源决策"));
    await waitFor(() => expect(screen.getByText("根据真实数据生成建议")).toBeTruthy());
    fireEvent.click(screen.getByText("根据真实数据生成建议"));
    await waitFor(() => {
      const post = state.calls.find(
        (call) => call.method === "POST" && call.url.endsWith("/growth-performance/decisions"),
      );
      expect(post).toBeTruthy();
      expect((post?.body as Record<string, unknown>).generate).toBe(true);
      expect((post?.body as Record<string, unknown>).attribution_model).toBe("last_touch");
    });

    await waitFor(() => expect(screen.getByText("增加投入")).toBeTruthy());
    fireEvent.click(screen.getByText("证据"));
    await waitFor(() => expect(screen.getByText("决策证据快照")).toBeTruthy());
    expect(screen.getByText(/状态历史/)).toBeTruthy();

    fireEvent.click(screen.getByText("批准"));
    await waitFor(() => {
      expect(
        state.calls.some(
          (call) => call.method === "POST" && call.url.includes("/decisions/dec-1/approve"),
        ),
      ).toBe(true);
    });
  });

  it("无数据时显示明确空状态而不是伪造趋势", async () => {
    state.overview = overviewPayload({
      metrics: {
        ...(overviewPayload().metrics as Record<string, unknown>),
        first_party_visitors: 0,
        first_party_sessions: 0,
        actual_spend: null,
        actual_spend_currency: null,
        planned_budget: null,
        planned_budget_currency: null,
        conversion_value: null,
        conversion_value_currency: null,
        cpa: null,
        roi: null,
        roas: null,
        unavailable_reasons: ["NO_SPEND_DATA"],
      },
      data_state: {
        overall: "no_data",
        tracking: "not_connected",
        spend: "no_data",
        search_console: "not_connected",
        ga4: "not_connected",
      },
    });
    state.campaigns = { items: [], total: 0, notes: [] };
    state.spend = {
      total: 0,
      note: "实际投入来自真实投入记录",
      totals: { amount: null, currency: null, by_currency: [], record_count: 0, data_state: "no_data" },
      items: [],
    };
    render(<GrowthPerformancePanel />);
    await waitFor(() => expect(screen.getByText(/无投入记录/)).toBeTruthy());
    fireEvent.click(screen.getByText("活动表现"));
    await waitFor(() => expect(screen.getByText("该时间范围内没有增长活动")).toBeTruthy());
    fireEvent.click(screen.getByText("投入管理"));
    await waitFor(() => expect(screen.getByText("该时间范围没有投入记录")).toBeTruthy());
  });

  it("无权限时显示权限不足状态且不渲染业务数据", async () => {
    state.forbidden = true;
    render(<GrowthPerformancePanel />);
    await waitFor(() => expect(screen.getByText("无访问权限")).toBeTruthy());
    expect(screen.queryByText("增长表现与资源投入决策")).toBeNull();
  });

  it("接口异常时显示错误状态并支持重试", async () => {
    state.failOverview = true;
    render(<GrowthPerformancePanel />);
    await waitFor(() => expect(screen.getByText("加载失败")).toBeTruthy());
    expect(screen.getByText(/增长表现服务异常/)).toBeTruthy();
    state.failOverview = false;
    fireEvent.click(screen.getByText("重试"));
    await waitFor(() => expect(screen.getByText("增长表现与资源投入决策")).toBeTruthy());
  });
});
