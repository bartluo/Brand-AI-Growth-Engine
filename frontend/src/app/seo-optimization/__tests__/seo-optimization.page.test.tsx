// P4-M13 /seo-optimization 工作台测试。
// 边界：apiFetch 被替换为可计数的桩，断言页面使用真实接口数据、
// 筛选/分页参数正确、写操作提交真实业务字段、缺失数据不显示为 0、无权限状态可见。
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { storeAuth } from "@/lib/auth";
import SeoOptimizationPanel from "../SeoOptimizationPanel";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

const state = vi.hoisted(() => ({
  calls: [] as Array<{ url: string; method: string; body?: unknown }>,
  forbidden: false,
  failScan: false,
  overview: null as Record<string, unknown> | null,
  opportunities: null as Record<string, unknown> | null,
  tasks: null as Record<string, unknown> | null,
  detail: null as Record<string, unknown> | null,
  diff: null as Record<string, unknown> | null,
  perf: null as Record<string, unknown> | null,
}));

vi.mock("@/lib/api", () => ({
  apiFetch: vi.fn(async (url: string, options?: { method?: string; body?: string }) => {
    const method = options?.method || "GET";
    state.calls.push({ url, method, body: options?.body ? JSON.parse(options.body) : undefined });
    if (url.startsWith("/api/v1/brands")) {
      return { items: [{ id: "brand-1", name: "测试品牌" }], total: 1 };
    }
    if (state.forbidden) throw new Error("403: 无权限访问该品牌");
    if (url.includes("/api/v1/seo-optimization/rules")) {
      return {
        rules: [
          { key: "min_impressions", value: 300, label: "最小曝光", description: "低于该曝光不参与机会识别" },
          { key: "score_high", value: 70, label: "高优先级阈值", description: "评分 >= 70 为高优先级" },
        ],
      };
    }
    if (url.includes("/opportunities/scan")) {
      if (state.failScan) throw new Error("500: 扫描失败");
      return { created: 2, skipped_duplicate: 1, insufficient_data: false };
    }
    if (url.includes("/api/v1/seo-optimization/opportunities")) return state.opportunities;
    if (url.includes("/api/v1/seo-optimization/overview")) return state.overview;
    if (url.includes("/versions/diff")) return state.diff;
    if (url.includes("/performance")) return state.perf;
    if (url.includes("/api/v1/seo-optimization/tasks")) {
      if (method === "GET" && /\/tasks\/[^/]+$/.test(url)) return state.detail;
      if (method === "GET") return state.tasks;
      if (method === "POST" && url.endsWith("/tasks")) return state.detail;
      return { ok: true };
    }
    return {};
  }),
}));

function b64url(input: string): string {
  return Buffer.from(input, "utf8").toString("base64").replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function loginAs(role: string): void {
  const payload = {
    sub: "seo-user",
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

function okOverview(overrides: Record<string, unknown> = {}) {
  return {
    data_state: "ok",
    insufficient_data: false,
    unmatched_page_count: 2,
    notes: ["Search Console 数据延迟约 2-3 天"],
    new_opportunity_count: 4,
    counts_by_type: { low_ctr: 2, ranking_opportunity: 1 },
    task_counts: {
      total: 6,
      high_priority_open: 3,
      pending_review: 2,
      version_created: 1,
      published_waiting: 1,
      completed: 1,
    },
    ...overrides,
  };
}

function opportunityItems() {
  return {
    data_state: "ok",
    insufficient_data: false,
    unmatched_page_count: 2,
    notes: [],
    items: [
      {
        content_asset_id: "asset-1",
        opportunity_type: "low_ctr",
        opportunity_label: "高曝光低点击",
        priority: "high",
        score: 78.4,
        source_page_url: "https://example.com/a",
        evidence_snapshot: { reason: "曝光 2300 次、CTR 3.9%，低于品牌基准 10.0%" },
        has_open_task: false,
      },
      {
        content_asset_id: "asset-2",
        opportunity_type: "content_gap",
        opportunity_label: "内容覆盖不足",
        priority: "medium",
        score: 52.0,
        source_page_url: "https://example.com/b",
        evidence_snapshot: { reason: "搜索词「geo 优化 方法」未被内容覆盖" },
        has_open_task: true,
      },
    ],
  };
}

function taskItems() {
  return {
    items: [
      {
        id: "task-1",
        content_asset_id: "asset-1",
        asset_title: "增长白皮书",
        opportunity_type: "low_ctr",
        opportunity_label: "高曝光低点击",
        priority: "high",
        task_status: "pending_review",
        score: 78.4,
        resulting_version: null,
        created_at: "2026-01-20T02:00:00Z",
      },
    ],
    total: 12,
    page: 1,
    page_size: 10,
  };
}

function taskDetail(overrides: Record<string, unknown> = {}) {
  return {
    id: "task-1",
    content_asset_id: "asset-1",
    asset_title: "增长白皮书",
    opportunity_type: "low_ctr",
    opportunity_label: "高曝光低点击",
    priority: "high",
    task_status: "pending_review",
    score: 78.4,
    evidence_snapshot: { reason: "曝光 2300 次、CTR 3.9%，低于品牌基准 10.0%" },
    score_breakdown: { formula: "55% × CTR 差距比例 + 45% × 曝光规模" },
    recommendation: "补充搜索意图匹配的标题与摘要",
    suggested_title: "增长白皮书：可执行的 SEO 方法",
    suggested_keywords: ["增长", "seo 方法"],
    suggested_outline: ["现状", "方法"],
    suggested_body: "本文介绍品牌增长的基本方法。",
    unverified_flags: ["原文中的效果数字需要人工核实来源"],
    ai_generation_meta: { model: "doubao-pro", generated_at: "2026-01-20T03:00:00Z" },
    page_urls: ["https://example.com/a"],
    current_content: { title: "增长白皮书", body: "旧正文", status: "published", current_version: 2 },
    resulting_content_version_id: null,
    version_created_at: null,
    published_at: null,
    history: [
      { action: "created", actor: "seo-user", note: null, created_at: "2026-01-20T02:00:00Z", to_status: "suggested" },
    ],
    ...overrides,
  };
}

function perfNoData() {
  return {
    data_state: "partial",
    message: "观察区间尚无数据",
    urls: ["https://example.com/a"],
    versions: { baseline_version: 2, resulting_version: 3, published_at: "2026-01-18T00:00:00Z" },
    baseline: {
      date_from: "2026-01-01",
      date_to: "2026-01-10",
      search: { data_state: "ok", clicks: 90, impressions: 2300, ctr: 0.0391, average_position: 5.3 },
      web: { data_state: "ok", sessions: 40, page_views: 120, engagement_rate: 0.5 },
    },
    post: {
      date_from: "2026-01-19",
      date_to: "2026-01-28",
      search: { data_state: "no_data", clicks: null, impressions: null, ctr: null, average_position: null },
      web: { data_state: "not_connected", sessions: null, page_views: null, engagement_rate: null },
    },
    changes: {
      clicks: { rate: null, reason: "观察区间缺少数据" },
      impressions: { rate: null, reason: "观察区间缺少数据" },
      sessions: { rate: null, reason: "GA4 未连接" },
      page_views: { rate: null, reason: "GA4 未连接" },
    },
    caveats: ["变化不等于优化带来的因果效果"],
  };
}

beforeEach(() => {
  state.calls = [];
  state.forbidden = false;
  state.failScan = false;
  state.overview = okOverview();
  state.opportunities = opportunityItems();
  state.tasks = taskItems();
  state.detail = taskDetail();
  state.diff = {
    baseline: { version: 2, title: "增长白皮书", body: "旧正文", status: "published" },
    resulting: { version: 3, title: "增长白皮书：可执行的 SEO 方法", body: "新正文", status: "draft" },
    changed: { title: true, body: true, outline: true },
  };
  state.perf = perfNoData();
  localStorage.clear();
  loginAs("brand_manager");
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  localStorage.clear();
});

async function renderPanel() {
  render(<SeoOptimizationPanel />);
  await waitFor(() => expect(state.calls.some((c) => c.url.includes("/overview"))).toBe(true));
  await waitFor(() => expect(screen.queryByTestId("seo-overview")).not.toBeNull());
}

describe("P4-M13 SEO/GEO 优化工作台", () => {
  it("渲染总览与真实机会列表（证据、优先级、已有任务状态）", async () => {
    await renderPanel();
    const overview = screen.getByTestId("seo-overview");
    expect(overview.textContent).toContain("3");
    expect(screen.getByTestId("seo-data-state").textContent).toContain("有数据");

    await waitFor(() => expect(screen.queryByTestId("opportunity-low_ctr")).not.toBeNull());
    const lowCtr = screen.getByTestId("opportunity-low_ctr");
    expect(lowCtr.textContent).toContain("高");
    expect(lowCtr.textContent).toContain("78.4");
    expect(lowCtr.textContent).toContain("https://example.com/a");
    expect(lowCtr.textContent).toContain("低于品牌基准");

    const gap = screen.getByTestId("opportunity-content_gap");
    expect(gap.textContent).toContain("已有未完成任务");
    expect(screen.getByTestId("seo-rules").textContent).toContain("最小曝光");
  });

  it("数据源未连接时不生成伪评分并显示空状态", async () => {
    state.overview = okOverview({ data_state: "not_connected", insufficient_data: true, new_opportunity_count: 0 });
    state.opportunities = {
      data_state: "not_connected",
      insufficient_data: true,
      unmatched_page_count: 0,
      notes: [],
      items: [],
    };
    await renderPanel();
    expect(screen.getByTestId("seo-data-state").textContent).toContain("尚未连接数据源");
    await waitFor(() => expect(screen.queryByText("暂无可识别机会")).not.toBeNull());
    expect(screen.queryByTestId("opportunity-low_ctr")).toBeNull();
  });

  it("筛选与分页使用真实查询参数", async () => {
    await renderPanel();
    fireEvent.click(screen.getByTestId("tab-tasks"));
    await waitFor(() => expect(screen.queryByTestId("task-task-1")).not.toBeNull());

    fireEvent.change(screen.getByLabelText("机会类型筛选"), { target: { value: "low_ctr" } });
    await waitFor(() =>
      expect(state.calls.some((c) => c.url.includes("opportunity_type=low_ctr"))).toBe(true),
    );

    fireEvent.change(screen.getByLabelText("状态筛选"), { target: { value: "pending_review" } });
    await waitFor(() => expect(state.calls.some((c) => c.url.includes("task_status=pending_review"))).toBe(true));

    fireEvent.change(screen.getByLabelText("内容搜索"), { target: { value: "白皮书" } });
    await waitFor(() => expect(state.calls.some((c) => c.url.includes("keyword=%E7%99%BD%E7%9A%AE%E4%B9%A6"))).toBe(true));

    fireEvent.click(screen.getByText("下一页"));
    await waitFor(() => expect(state.calls.some((c) => c.url.includes("page=2"))).toBe(true));
  });

  it("编辑建议后保存草稿提交真实字段", async () => {
    await renderPanel();
    fireEvent.click(screen.getByTestId("tab-tasks"));
    await waitFor(() => expect(screen.queryByTestId("task-task-1")).not.toBeNull());
    fireEvent.click(screen.getByText("查看"));
    await waitFor(() => expect(screen.queryByTestId("seo-task-detail")).not.toBeNull());

    fireEvent.change(screen.getByLabelText("建议标题"), { target: { value: "新的标题" } });
    fireEvent.change(screen.getByLabelText("建议关键词"), { target: { value: "增长, gsc" } });
    fireEvent.click(screen.getByText("保存草稿"));

    await waitFor(() => {
      const patch = state.calls.find((c) => c.method === "PATCH");
      expect(patch).toBeTruthy();
      expect((patch?.body as Record<string, unknown>).suggested_title).toBe("新的标题");
      expect((patch?.body as Record<string, unknown>).suggested_keywords).toEqual(["增长", "gsc"]);
      expect(patch?.body).not.toHaveProperty("task_status");
    });
  });

  it("提交审批、批准与创建新版本依次调用后端状态机接口", async () => {
    await renderPanel();
    fireEvent.click(screen.getByTestId("tab-tasks"));
    await waitFor(() => expect(screen.queryByTestId("task-task-1")).not.toBeNull());
    fireEvent.click(screen.getByText("查看"));
    await waitFor(() => expect(screen.queryByTestId("seo-task-detail")).not.toBeNull());

    fireEvent.click(screen.getByText("提交审批"));
    await waitFor(() => expect(state.calls.some((c) => c.url.endsWith("/tasks/task-1/submit"))).toBe(true));

    fireEvent.click(screen.getByText("批准"));
    await waitFor(() => expect(state.calls.some((c) => c.url.endsWith("/tasks/task-1/approve"))).toBe(true));

    fireEvent.click(screen.getByText("创建新版本"));
    await waitFor(() => expect(state.calls.some((c) => c.url.endsWith("/tasks/task-1/create-version"))).toBe(true));
  });

  it("驳回必须带原因", async () => {
    await renderPanel();
    fireEvent.click(screen.getByTestId("tab-tasks"));
    await waitFor(() => expect(screen.queryByTestId("task-task-1")).not.toBeNull());
    fireEvent.click(screen.getByText("查看"));
    await waitFor(() => expect(screen.queryByTestId("seo-task-detail")).not.toBeNull());

    fireEvent.change(screen.getByLabelText("驳回原因"), { target: { value: "建议未覆盖真实搜索词" } });
    fireEvent.click(screen.getByText("驳回"));
    await waitFor(() => {
      const reject = state.calls.find((c) => c.url.endsWith("/tasks/task-1/reject"));
      expect(reject).toBeTruthy();
      expect((reject?.body as Record<string, unknown>).reason).toBe("建议未覆盖真实搜索词");
    });
  });

  it("展示版本差异与效果对比，缺失数据显示为非零占位而不是 0", async () => {
    await renderPanel();
    fireEvent.click(screen.getByTestId("tab-tasks"));
    await waitFor(() => expect(screen.queryByTestId("task-task-1")).not.toBeNull());
    fireEvent.click(screen.getByText("查看"));
    await waitFor(() => expect(screen.queryByTestId("seo-task-detail")).not.toBeNull());

    fireEvent.click(screen.getByTestId("seo-diff"));
    await waitFor(() => expect(screen.queryByTestId("seo-diff-result")).not.toBeNull());
    expect(screen.getByTestId("seo-diff-result").textContent).toContain("v2 → v3");

    fireEvent.click(screen.getByTestId("seo-perf"));
    await waitFor(() => expect(screen.queryByTestId("seo-perf-result")).not.toBeNull());
    const perf = screen.getByTestId("seo-perf-result");
    expect(perf.textContent).toContain("观察区间缺少数据");
    expect(perf.textContent).toContain("GA4 未连接");
    expect(perf.textContent).toContain("变化不等于优化带来的因果效果");
    // 观察区间无数据时不能渲染成 0
    expect(perf.textContent).not.toContain("0%");
  });

  it("扫描机会显示真实结果消息", async () => {
    await renderPanel();
    fireEvent.click(screen.getByTestId("seo-scan"));
    await waitFor(() => expect(screen.queryByTestId("seo-message")).not.toBeNull());
    expect(screen.getByTestId("seo-message").textContent).toContain("新建 2 个任务");
    const scan = state.calls.find((c) => c.url.includes("/opportunities/scan"));
    expect((scan?.body as Record<string, unknown>).brand_id).toBe("brand-1");
  });

  it("扫描失败后显示错误状态", async () => {
    state.failScan = true;
    await renderPanel();
    fireEvent.click(screen.getByTestId("seo-scan"));
    await waitFor(() => expect(screen.queryByText(/扫描失败/)).not.toBeNull());
  });

  it("无权限时显示禁止提示且不渲染业务表格", async () => {
    state.forbidden = true;
    render(<SeoOptimizationPanel />);
    await waitFor(() => expect(screen.queryByTestId("seo-forbidden")).not.toBeNull());
    expect(screen.queryByTestId("seo-opportunities")).toBeNull();
    expect(screen.queryByTestId("seo-tasks")).toBeNull();
  });

  it("只读角色看不到编辑与审批按钮", async () => {
    loginAs("viewer");
    await renderPanel();
    fireEvent.click(screen.getByTestId("tab-tasks"));
    await waitFor(() => expect(screen.queryByTestId("task-task-1")).not.toBeNull());
    fireEvent.click(screen.getByText("查看"));
    await waitFor(() => expect(screen.queryByTestId("seo-task-detail")).not.toBeNull());

    expect(screen.queryByText("保存草稿")).toBeNull();
    expect(screen.queryByText("提交审批")).toBeNull();
    expect(screen.queryByText("批准")).toBeNull();
    expect(screen.queryByText("创建新版本")).toBeNull();
    expect(screen.queryByTestId("seo-scan")).toBeNull();
    // 只读仍可查看版本差异与效果
    expect(screen.queryByTestId("seo-diff")).not.toBeNull();
  });
});
