// P4-M28 /experiments 增长实验工作台测试。
// 边界：apiFetch 换成可计数桩，断言页面使用真实实验接口数据、筛选参数、写入请求 URL/方法与 body，
// 以及证据完整度、置信区间、异常、快照、复核联动增长决策、只读/异常/403/空态表现。
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { storeAuth } from "@/lib/auth";
import ExperimentsPanel from "../ExperimentsPanel";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

const API = "/api/v1/experiments";

type Call = { url: string; method: string; body?: Record<string, unknown> };
type Row = Record<string, unknown>;

const state = vi.hoisted(() => ({
  calls: [] as Call[],
  list: [] as Row[],
  detail: {} as Row,
  assignments: [] as Row[],
  analytics: null as Row | null,
  results: [] as Row[],
  listError: "",
  listForbidden: false,
  validate: { valid: true, issues: [], status: "validated" } as Row,
  review: {
    id: "review-1",
    decision: "adopt",
    growth_decision_id: "growth-decision-1",
    growth_decision_url: "/growth-performance?decision_id=growth-decision-1",
  } as Row,
  created: null as Row | null,
  updated: null as Row | null,
  assignResult: null as Row | null,
}));

vi.mock("@/lib/api", () => ({
  apiFetch: vi.fn(async (url: string, options?: { method?: string; body?: string }) => {
    const method = options?.method || "GET";
    const body = options?.body ? (JSON.parse(options.body) as Row) : undefined;
    state.calls.push({ url, method, body });

    if (url.startsWith("/api/v1/brands")) {
      return { items: [{ id: "brand-1", name: "测试品牌" }], total: 1 };
    }
    if (url.startsWith(`${API}?`)) {
      if (state.listForbidden) throw Object.assign(new Error("无访问权限"), { status: 403 });
      if (state.listError) throw new Error(state.listError);
      return { items: state.list, total: state.list.length, page: 1, page_size: 20 };
    }
    if (url === API && method === "POST") {
      state.created = body || null;
      return { ...(body || {}), id: "exp-new", status: "draft" };
    }

    const match = url.match(/^\/api\/v1\/experiments\/([^/]+)(?:\/(variants|assignments|analytics|results|validate|start|pause|resume|complete|assign|review)(?:\/([^/]+))?)?$/);
    if (match) {
      const id = match[1];
      const resource = match[2];
      const variantId = match[3];
      if (!resource && method === "GET") return state.detail;
      if (!resource && method === "PUT") {
        state.updated = body || null;
        return { ...state.detail, ...(body || {}) };
      }
      if (resource === "variants" && method === "POST") return { ...(body || {}), id: "variant-new" };
      if (resource === "variants" && method === "PUT") return { ...(body || {}), id: variantId };
      if (resource === "assignments") return { items: state.assignments, total: state.assignments.length };
      if (resource === "analytics") return state.analytics;
      if (resource === "results") return { items: state.results };
      if (resource === "validate") return state.validate;
      if (resource === "assign") return { id: "assignment-new", ...(body || {}), ...(state.assignResult || {}) };
      if (resource === "review") return state.review;
      if (["start", "pause", "resume", "complete"].includes(resource || "")) {
        return { id, status: resource };
      }
    }
    throw new Error(`unexpected ${method} ${url}`);
  }),
}));

function loginAs(role: string) {
  const header = btoa(JSON.stringify({ alg: "none", typ: "JWT" }));
  const payload = btoa(JSON.stringify({
    sub: "1",
    role_code: role,
    is_super_admin: role === "super_admin",
    exp: Math.floor(Date.now() / 1000) + 3600,
  }));
  storeAuth(`${header}.${payload}.sig`, "refresh");
}

function urlCalls(fragment: string) {
  return state.calls.filter((call) => call.url.includes(fragment));
}

function experimentRow(overrides: Row = {}): Row {
  return {
    id: "exp-1",
    brand_id: "brand-1",
    campaign_id: null,
    name: "首页推荐位实验",
    description: "验证新推荐位",
    objective: "提升首页点击率",
    hypothesis: "新排序可以提升点击率",
    experiment_type: "ab_test",
    status: "draft",
    owner_id: "user-1",
    start_at: null,
    end_at: null,
    observation_window_minutes: 1440,
    target_sample_size: 1000,
    traffic_fraction: 0.1,
    target_metrics: ["conversion_rate"],
    guardrail_metrics: ["bounce_rate"],
    current_version: 1,
    variants: [],
    versions: [],
    ...overrides,
  };
}

function detailRow(): Row {
  return experimentRow({
    variants: [
      { id: "variant-a", name: "对照组 A", description: "现有排序", is_control: true, weight: 50 },
      { id: "variant-b", name: "实验组 B", description: "新排序", is_control: false, weight: 50 },
    ],
  });
}

function analyticsRow(): Row {
  return {
    experiment_id: "exp-1",
    status: "completed",
    generated_at: "2026-12-19T10:00:00Z",
    definitions: { conversion_rate: "转化率" },
    data_quality: { status: "sufficient", reasons: [] },
    overall: { assigned_visitors: 1000, exposed_visitors: 950, converted_visitors: 120, conversion_rate: 0.126 },
    variants: [
      {
        variant_id: "variant-a", name: "对照组 A", is_control: true,
        assigned_visitors: 500, exposed_visitors: 480, converted_visitors: 50, conversion_rate: 0.104,
        absolute_difference: 0, relative_lift: 0, confidence_interval_95: [0.09, 0.12], p_value: 0.5,
      },
      {
        variant_id: "variant-b", name: "实验组 B", is_control: false,
        assigned_visitors: 500, exposed_visitors: 470, converted_visitors: 70, conversion_rate: 0.149,
        absolute_difference: 0.045, relative_lift: 0.43, confidence_interval_95: { lower: 0.12, upper: 0.18 }, p_value: 0.01,
      },
    ],
    evidence: { sufficient: true, reasons: [], winner: "variant-b", conclusion: "实验组 B 显著优于对照组" },
    anomalies: [],
  };
}

function resultRow(): Row {
  return {
    id: "result-1",
    version: 1,
    status: "completed",
    analytics: analyticsRow(),
    data_quality: { status: "sufficient", reasons: [] },
    limitations: ["观察周期较短"],
    conclusion: "实验组 B 胜出",
    recommendation: "全量发布",
    created_at: "2026-12-19T11:00:00Z",
  };
}

async function waitForList() {
  await waitFor(() => expect(screen.getByTestId("experiments-list")).toBeTruthy());
}

async function openDetail() {
  fireEvent.click(screen.getByTestId("experiment-open-exp-1"));
  await waitFor(() => expect(screen.getByTestId("experiment-detail-name")).toBeTruthy());
}

function actionCall(action: string) {
  return state.calls.find((call) => call.url === `${API}/exp-1/${action}` && call.method === "POST");
}

beforeEach(() => {
  state.calls = [];
  state.list = [experimentRow()];
  state.detail = detailRow();
  state.assignments = [{
    id: "assignment-1", visitor_id: "visitor-1", variant_id: "variant-b",
    variant_name: "实验组 B", status: "assigned", assigned_at: "2026-12-19T09:00:00Z",
  }];
  state.analytics = analyticsRow();
  state.results = [resultRow()];
  state.listError = "";
  state.listForbidden = false;
  state.validate = { valid: true, issues: [], status: "validated" };
  state.review = {
    id: "review-1", decision: "adopt",
    growth_decision_id: "growth-decision-1",
    growth_decision_url: "/growth-performance?decision_id=growth-decision-1",
  };
  state.created = null;
  state.updated = null;
  localStorage.clear();
  loginAs("super_admin");
});

afterEach(() => {
  cleanup();
  localStorage.clear();
});

describe("P4-M28 /experiments 增长实验工作台", () => {
  it("1. 初始加载使用真实列表接口并渲染接口返回的实验", async () => {
    render(<ExperimentsPanel />);
    expect(screen.getByTestId("experiments-loading")).toBeTruthy();
    await waitForList();
    expect(screen.getByTestId("experiment-row-exp-1")).toBeTruthy();
    expect(screen.getByText("首页推荐位实验")).toBeTruthy();
    expect(screen.getByText("提升首页点击率")).toBeTruthy();
    const call = urlCalls("/api/v1/experiments?")[0];
    expect(call?.method).toBe("GET");
    expect(call?.url).toContain("brand_id=brand-1");
    expect(call?.url).toContain("page=1");
    expect(call?.url).toContain("page_size=20");
  });

  it("2. 状态筛选向接口发送 status 查询参数并展示筛选结果", async () => {
    state.list = [experimentRow({ id: "exp-2", name: "运行中实验", status: "running" })];
    render(<ExperimentsPanel />);
    await waitForList();
    fireEvent.change(screen.getByLabelText("状态筛选"), { target: { value: "running" } });
    await waitFor(() => {
      expect(urlCalls("/api/v1/experiments?").some((call) => call.url.includes("status=running"))).toBe(true);
    });
    await waitFor(() => expect(screen.getByTestId("experiment-row-exp-2")).toBeTruthy());
    expect(screen.getByText("运行中实验")).toBeTruthy();
  });

  it("3. 创建实验提交目标、假设与指标到 POST /api/v1/experiments", async () => {
    render(<ExperimentsPanel />);
    await waitForList();
    fireEvent.click(screen.getByTestId("experiment-create-toggle"));
    const form = screen.getByTestId("experiment-create-form");
    fireEvent.change(within(form).getByLabelText("实验名称"), { target: { value: "新实验" } });
    fireEvent.change(within(form).getByLabelText("实验目标"), { target: { value: "提升注册转化" } });
    fireEvent.change(within(form).getByLabelText("实验假设"), { target: { value: "简化表单提升转化" } });
    fireEvent.change(within(form).getByLabelText("目标指标"), { target: { value: "signup_rate, purchase_rate" } });
    fireEvent.click(within(form).getByTestId("experiment-create-submit"));

    await waitFor(() => {
      const call = state.calls.find((item) => item.url === API && item.method === "POST");
      expect(call).toBeTruthy();
    });
    const call = state.calls.find((item) => item.url === API && item.method === "POST");
    expect(call?.body).toMatchObject({
      name: "新实验",
      objective: "提升注册转化",
      hypothesis: "简化表单提升转化",
      target_metrics: ["signup_rate", "purchase_rate"],
      experiment_type: "ab_test",
    });
    expect(call?.body?.brand_id).toBe("brand-1");
    await waitFor(() => expect(screen.getByTestId("experiment-detail-name")).toBeTruthy());
  });

  it("4. 编辑实验提交 PUT /api/v1/experiments/{id} 与更新后的目标假设", async () => {
    render(<ExperimentsPanel />);
    await waitForList();
    await openDetail();
    fireEvent.click(screen.getByTestId("experiment-edit-toggle"));
    const form = screen.getByTestId("experiment-edit-form");
    fireEvent.change(within(form).getByLabelText("编辑实验目标"), { target: { value: "提升复购率" } });
    fireEvent.change(within(form).getByLabelText("编辑实验假设"), { target: { value: "个性化推荐提升复购" } });
    fireEvent.click(within(form).getByTestId("experiment-edit-submit"));

    await waitFor(() => {
      expect(state.updated).not.toBeNull();
    });
    expect(urlCalls(`${API}/exp-1`).some((call) => call.method === "PUT")).toBe(true);
    expect(state.updated).toMatchObject({ objective: "提升复购率", hypothesis: "个性化推荐提升复购" });
  });

  it("5. 添加变体提交权重与对照组标记到 POST /{id}/variants", async () => {
    render(<ExperimentsPanel />);
    await waitForList();
    await openDetail();
    const form = screen.getByTestId("variant-form");
    fireEvent.change(within(form).getByLabelText("变体名称"), { target: { value: "对照组 C" } });
    fireEvent.change(within(form).getByLabelText("变体权重"), { target: { value: "25" } });
    fireEvent.click(within(form).getByLabelText("设为对照组"));
    fireEvent.click(within(form).getByTestId("variant-submit"));

    await waitFor(() => {
      expect(state.calls.some((call) => call.url === `${API}/exp-1/variants` && call.method === "POST")).toBe(true);
    });
    const call = state.calls.find((item) => item.url === `${API}/exp-1/variants` && item.method === "POST");
    expect(call?.body).toMatchObject({ name: "对照组 C", weight: 25, is_control: true });
  });

  it("6. 编辑变体调用 PUT /{id}/variants/{variant_id}", async () => {
    render(<ExperimentsPanel />);
    await waitForList();
    await openDetail();
    fireEvent.click(screen.getByTestId("variant-edit-variant-b"));
    const form = screen.getByTestId("variant-form");
    expect((within(form).getByLabelText("变体名称") as HTMLInputElement).value).toBe("实验组 B");
    fireEvent.change(within(form).getByLabelText("变体权重"), { target: { value: "60" } });
    fireEvent.click(within(form).getByTestId("variant-submit"));

    await waitFor(() => {
      expect(state.calls.some((call) => call.url === `${API}/exp-1/variants/variant-b` && call.method === "PUT")).toBe(true);
    });
    const call = state.calls.find((item) => item.url === `${API}/exp-1/variants/variant-b` && item.method === "PUT");
    expect(call?.body).toMatchObject({ name: "实验组 B", weight: 60, is_control: false });
  });

  it("7. 校验实验调用 POST /{id}/validate 并展示校验结果", async () => {
    render(<ExperimentsPanel />);
    await waitForList();
    await openDetail();
    fireEvent.click(screen.getByTestId("experiment-validate"));
    await waitFor(() => expect(actionCall("validate")).toBeTruthy());
    expect(actionCall("validate")?.body).toEqual({});
    await waitFor(() => expect(screen.getByTestId("experiment-validation-message").textContent).toContain("校验通过"));
  });

  it("8. 启动实验调用 POST /{id}/start", async () => {
    render(<ExperimentsPanel />);
    await waitForList();
    await openDetail();
    fireEvent.click(screen.getByTestId("experiment-start"));
    await waitFor(() => expect(actionCall("start")).toBeTruthy());
    expect(actionCall("start")?.method).toBe("POST");
    expect(actionCall("start")?.body).toEqual({});
  });

  it("9. 暂停实验调用 POST /{id}/pause", async () => {
    render(<ExperimentsPanel />);
    await waitForList();
    await openDetail();
    fireEvent.click(screen.getByTestId("experiment-pause"));
    await waitFor(() => expect(actionCall("pause")).toBeTruthy());
    expect(actionCall("pause")?.body).toEqual({});
  });

  it("10. 恢复实验调用 POST /{id}/resume", async () => {
    render(<ExperimentsPanel />);
    await waitForList();
    await openDetail();
    fireEvent.click(screen.getByTestId("experiment-resume"));
    await waitFor(() => expect(actionCall("resume")).toBeTruthy());
    expect(actionCall("resume")?.body).toEqual({});
  });

  it("11. 完成实验调用 POST /{id}/complete", async () => {
    render(<ExperimentsPanel />);
    await waitForList();
    await openDetail();
    fireEvent.click(screen.getByTestId("experiment-complete"));
    await waitFor(() => expect(actionCall("complete")).toBeTruthy());
    expect(actionCall("complete")?.body).toEqual({});
  });

  it("12. 展示 GET /{id}/assignments 返回的分流分配记录", async () => {
    render(<ExperimentsPanel />);
    await waitForList();
    await openDetail();
    await waitFor(() => expect(screen.getByTestId("assignment-list")).toBeTruthy());
    expect(urlCalls(`${API}/exp-1/assignments`).some((call) => call.method === "GET")).toBe(true);
    const row = screen.getByTestId("assignment-row-assignment-1");
    expect(row.textContent).toContain("visitor-1");
    expect(row.textContent).toContain("实验组 B");
  });

  it("13. 手动分配访客提交 POST /{id}/assign 且不携带 variant_id", async () => {
    render(<ExperimentsPanel />);
    await waitForList();
    await openDetail();
    const form = screen.getByTestId("assignment-form");
    fireEvent.change(within(form).getByLabelText("访客 ID"), { target: { value: "visitor-2" } });
    // 实验分组由服务端稳定计算，界面不再提供手工指定变体的入口
    expect(within(form).queryByLabelText("目标变体")).toBeNull();
    fireEvent.click(within(form).getByTestId("assignment-submit"));

    await waitFor(() => {
      expect(state.calls.some((call) => call.url === `${API}/exp-1/assign` && call.method === "POST")).toBe(true);
    });
    const call = state.calls.find((item) => item.url === `${API}/exp-1/assign` && item.method === "POST");
    expect(call?.body).toMatchObject({ visitor_id: "visitor-2" });
    expect(call?.body).not.toHaveProperty("variant_id");
  });

  it("14. 数据充分时展示曝光转化看板、置信区间与证据完整度", async () => {
    render(<ExperimentsPanel />);
    await waitForList();
    await openDetail();
    await waitFor(() => expect(screen.getByTestId("analytics-metrics")).toBeTruthy());
    expect(urlCalls(`${API}/exp-1/analytics`).some((call) => call.method === "GET")).toBe(true);
    const metrics = screen.getByTestId("analytics-metrics");
    expect(metrics.textContent).toContain("1000");
    expect(metrics.textContent).toContain("950");
    expect(metrics.textContent).toContain("12.6%");
    const comparison = screen.getByTestId("variant-comparison");
    expect(comparison.textContent).toContain("14.9%");
    expect(comparison.textContent).toContain("[12.0%, 18.0%]");
    expect(comparison.textContent).toContain("0.01");
    expect(screen.getByTestId("evidence-panel").textContent).toContain("实验组 B 显著优于对照组");
    expect(screen.getByTestId("evidence-sufficient").textContent).toContain("充分");
  });

  it("15. 数据不足时展示 EmptyState 与未采集指标", async () => {
    state.analytics = {
      ...analyticsRow(),
      data_quality: { status: "insufficient", reasons: ["样本量不足"] },
      evidence: { sufficient: false, reasons: ["置信区间尚未收敛"], winner: null, conclusion: null },
      overall: { assigned_visitors: 100, exposed_visitors: null, converted_visitors: null, conversion_rate: null },
    };
    render(<ExperimentsPanel />);
    await waitForList();
    await openDetail();
    await waitFor(() => expect(screen.getByTestId("insufficient-data")).toBeTruthy());
    expect(screen.getByTestId("insufficient-data").textContent).toContain("样本不足，暂不输出统计结论");
    expect(screen.getByTestId("insufficient-data").textContent).toContain("置信区间尚未收敛");
    expect(screen.getByTestId("analytics-data-quality").textContent).toContain("样本量不足");
    expect(within(screen.getByTestId("analytics-metrics")).getAllByText("未采集").length).toBeGreaterThan(0);
  });

  it("16. 展示接口返回的实验异常", async () => {
    state.analytics = {
      ...analyticsRow(),
      anomalies: [{ code: "SRM_DETECTED", severity: "high", message: "分流比例异常" }],
    };
    render(<ExperimentsPanel />);
    await waitForList();
    await openDetail();
    await waitFor(() => expect(screen.getByTestId("anomaly-item")).toBeTruthy());
    expect(screen.getByTestId("anomaly-item").textContent).toContain("SRM_DETECTED");
    expect(screen.getByTestId("anomaly-item").textContent).toContain("分流比例异常");
  });

  it("17. 展示 GET /{id}/results 返回的结果快照", async () => {
    render(<ExperimentsPanel />);
    await waitForList();
    await openDetail();
    await waitFor(() => expect(screen.getByTestId("result-row-result-1")).toBeTruthy());
    expect(urlCalls(`${API}/exp-1/results`).some((call) => call.method === "GET")).toBe(true);
    const snapshot = screen.getByTestId("result-row-result-1");
    expect(snapshot.textContent).toContain("实验组 B 胜出");
    expect(snapshot.textContent).toContain("全量发布");
    expect(snapshot.textContent).toContain("观察周期较短");
  });

  it("18. 复核快照提交 POST /{id}/review 并给出增长决策链接", async () => {
    render(<ExperimentsPanel />);
    await waitForList();
    await openDetail();
    await waitFor(() => expect(screen.getByTestId("result-review-result-1")).toBeTruthy());
    fireEvent.click(screen.getByTestId("result-review-result-1"));
    const form = screen.getByTestId("review-form");
    fireEvent.change(within(form).getByLabelText("复核说明"), { target: { value: "采纳实验组 B 的方案" } });
    fireEvent.click(within(form).getByTestId("review-submit"));

    await waitFor(() => {
      expect(state.calls.some((call) => call.url === `${API}/exp-1/review` && call.method === "POST")).toBe(true);
    });
    const call = state.calls.find((item) => item.url === `${API}/exp-1/review` && item.method === "POST");
    expect(call?.body).toMatchObject({
      decision: "adopt",
      note: "采纳实验组 B 的方案",
      result_id: "result-1",
      create_growth_decision: true,
    });
    await waitFor(() => expect(screen.getByTestId("growth-decision-link")).toBeTruthy());
    expect(screen.getByTestId("growth-decision-link").getAttribute("href")).toBe("/growth-performance?decision_id=growth-decision-1");
  });

  it("19. 空列表展示 EmptyState", async () => {
    state.list = [];
    render(<ExperimentsPanel />);
    await waitFor(() => expect(screen.getByTestId("experiments-empty")).toBeTruthy());
    expect(screen.getByTestId("experiments-empty").textContent).toContain("暂无实验");
  });

  it("20. 列表错误展示 ErrorState 且重试可重新拉取", async () => {
    state.listError = "500: 服务异常";
    render(<ExperimentsPanel />);
    await waitFor(() => expect(screen.getByTestId("experiments-error")).toBeTruthy());
    expect(screen.getByTestId("experiments-error").textContent).toContain("500: 服务异常");
    const before = urlCalls("/api/v1/experiments?").length;
    state.listError = "";
    fireEvent.click(within(screen.getByTestId("experiments-error")).getByText("重试"));
    await waitFor(() => expect(urlCalls("/api/v1/experiments?").length).toBeGreaterThan(before));
    await waitForList();
  });

  it("21. 403 响应展示无访问权限状态", async () => {
    state.listForbidden = true;
    render(<ExperimentsPanel />);
    await waitFor(() => expect(screen.getByTestId("experiments-forbidden")).toBeTruthy());
    expect(screen.getByTestId("experiments-forbidden").textContent).toContain("无访问权限");
  });

  it("22. 只读角色不展示任何写入操作", async () => {
    loginAs("viewer");
    render(<ExperimentsPanel />);
    await waitForList();
    expect(screen.queryByTestId("experiment-create-toggle")).toBeNull();
    await openDetail();
    expect(screen.queryByTestId("experiment-actions")).toBeNull();
    expect(screen.queryByTestId("variant-form")).toBeNull();
    expect(screen.queryByTestId("review-form")).toBeNull();
    expect(screen.getByTestId("experiment-detail-name")).toBeTruthy();
  });

  it("23. 访客未进入实验流量时提示 not_in_experiment 且不误报已分配", async () => {
    state.assignResult = { id: null, status: "excluded", reason: "not_in_experiment", variant_id: null };
    render(<ExperimentsPanel />);
    await waitForList();
    await openDetail();
    const form = screen.getByTestId("assignment-form");
    fireEvent.change(within(form).getByLabelText("访客 ID"), { target: { value: "visitor-x" } });
    fireEvent.click(within(form).getByTestId("assignment-submit"));

    await waitFor(() => {
      expect(state.calls.some((call) => call.url === `${API}/exp-1/assign` && call.method === "POST")).toBe(true);
    });
    await waitFor(() => expect(screen.getByTestId("experiment-message")).toBeTruthy());
    const message = screen.getByTestId("experiment-message").textContent || "";
    expect(message).toContain("未进入实验流量");
    expect(message).not.toContain("访客已分配");
  });

  it("24. 零转化率展示为 0.0%，无有效曝光展示为未采集", async () => {
    state.analytics = {
      ...analyticsRow(),
      overall: { assigned_visitors: 40, exposed_visitors: 40, converted_visitors: 0, conversion_rate: 0.0 },
      variants: [
        {
          variant_id: "variant-a", name: "对照组 A", is_control: true,
          assigned_visitors: 20, exposed_visitors: 20, converted_visitors: 0, conversion_rate: 0.0,
          absolute_difference: null, relative_lift: null, confidence_interval_95: null, p_value: null,
        },
        {
          variant_id: "variant-b", name: "实验组 B", is_control: false,
          assigned_visitors: 20, exposed_visitors: 0, converted_visitors: 0, conversion_rate: null,
          absolute_difference: null, relative_lift: null, confidence_interval_95: null, p_value: null,
        },
      ],
      evidence: { sufficient: true, reasons: [], winner: null, conclusion: "两组转化率均为零" },
    };
    render(<ExperimentsPanel />);
    await waitForList();
    await openDetail();
    await waitFor(() => expect(screen.getByTestId("analytics-metrics")).toBeTruthy());
    // 零转化率必须显示 0.0%，而非数据缺失
    expect(screen.getByTestId("analytics-metrics").textContent).toContain("0.0%");
    const comparison = screen.getByTestId("variant-comparison");
    const controlRow = screen.getByTestId("analytics-variant-variant-a");
    const treatmentRow = screen.getByTestId("analytics-variant-variant-b");
    // 对照组：有曝光、零转化 -> 0.0%
    expect(controlRow.textContent).toContain("0.0%");
    // 实验组：无有效曝光 -> 转化率缺失（未采集），不显示为 0.0%
    expect(treatmentRow.textContent).toContain("未采集");
    expect(treatmentRow.textContent).not.toContain("0.0%");
    expect(comparison).toBeTruthy();
  });
});
