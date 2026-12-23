// P4-M16 /growth-execution 工作台测试。
// 边界：apiFetch 换成可计数桩，断言页面使用真实接口数据、筛选参数正确、
// 写操作提交真实字段；未分派 / 逾期 / 无权限 / 异常 / 空状态都必须可见。
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { storeAuth } from "@/lib/auth";
import GrowthExecutionPanel from "../GrowthExecutionPanel";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

const state = vi.hoisted(() => ({
  calls: [] as Array<{ url: string; method: string; body?: unknown }>,
  forbidden: false,
  failOverview: false,
  brands: [
    { id: "brand-1", name: "测试品牌" },
    { id: "brand-2", name: "第二品牌" },
  ],
  // P4-M29 闭环：任务证据与效果复盘
  taskEvidence: [] as Array<Record<string, unknown>>,
  effectReview: null as Record<string, unknown> | null,
  effectReviewError: "",
}));

vi.mock("@/lib/api", () => ({
  apiFetch: vi.fn(async (url: string, options?: { method?: string; body?: string }) => {
    const method = options?.method || "GET";
    state.calls.push({ url, method, body: options?.body ? JSON.parse(options.body) : undefined });
    if (url.startsWith("/api/v1/brands")) {
      return { items: state.brands, total: state.brands.length };
    }
    if (state.forbidden) throw new Error("403: 无权限访问该品牌");
    if (url.includes("/api/v1/growth-execution/overview")) {
      if (state.failOverview) throw new Error("500: 执行服务异常");
      return overviewPayload();
    }
    if (/\/api\/v1\/growth-execution\/tasks\/[^/?]+\/links/.test(url)) return linksPayload();
    if (/\/api\/v1\/growth-experiment-effect\/tasks\/[^/]+\/evidence$/.test(url)) {
      return { items: state.taskEvidence };
    }
    if (url.includes("/api/v1/growth-experiment-effect/effect-reviews")) {
      return { items: state.effectReview ? [state.effectReview] : [] };
    }
    if (/\/api\/v1\/growth-experiment-effect\/tasks\/[^/]+\/effect-review$/.test(url)) {
      if (state.effectReviewError) throw new Error(state.effectReviewError);
      return state.effectReview;
    }
    if (/\/api\/v1\/growth-execution\/tasks\/[^/?]+\/(claim|start|assign|block|resume|complete|cancel)/.test(url)) {
      return { ok: true };
    }
    if (/\/api\/v1\/growth-execution\/tasks\/task-1$/.test(url)) return { ...taskRow("task-1"), history: historyPayload() };
    if (url.includes("/api/v1/growth-execution/tasks")) {
      if (method !== "GET") return { ok: true };
      if (url.includes("owner=me")) return { ...taskList(), items: [] };
      if (url.includes("owner=unassigned")) return taskList();
      return taskList();
    }
    if (/\/api\/v1\/growth-execution\/plans\/plan-1$/.test(url)) {
      return { ...planRow(), history: historyPayload() };
    }
    if (/\/api\/v1\/growth-execution\/plans\/[^/?]+\/(submit|start|complete|cancel)/.test(url)) {
      return { ok: true };
    }
    if (url.includes("/api/v1/growth-execution/plans")) {
      if (method === "POST") {
        return { plan: planRow(), tasks: [taskRow("task-1")], template_applied: true };
      }
      return planList();
    }
    if (url.includes("/api/v1/growth-performance/decisions")) return { items: [decisionRow()], total: 1 };
    return {};
  }),
}));

function b64url(input: string): string {
  return Buffer.from(input, "utf8").toString("base64").replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function loginAs(role: string): void {
  const payload = {
    sub: "execution-user-id",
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

const LABELS = {
  plan_status: {
    draft: "草稿",
    pending_review: "待启动确认",
    in_progress: "进行中",
    completed: "已完成",
    cancelled: "已取消",
  },
  task_status: {
    pending: "待分派",
    assigned: "已分派",
    in_progress: "进行中",
    blocked: "阻塞",
    review_required: "待审核",
    completed: "已完成",
    cancelled: "已取消",
  },
  task_type: {
    content_research: "内容研究",
    content_create: "内容生产",
    content_revise: "内容修改",
    seo_optimize: "SEO 优化",
    geo_optimize: "GEO 优化",
    content_review: "内容审核",
    platform_adapt: "平台适配",
    publish_prepare: "发布准备",
    publish_execute: "发布执行",
    analytics_review: "数据复盘",
    other: "其他",
  },
  priority: { high: "高", medium: "中", low: "低" },
};

function countBlock(overrides: Record<string, number> = {}) {
  return {
    pending: 0,
    assigned: 0,
    in_progress: 0,
    blocked: 0,
    review_required: 0,
    completed: 0,
    cancelled: 0,
    total: 0,
    unassigned: 0,
    overdue: 0,
    ...overrides,
  };
}

function overviewPayload() {
  return {
    brand_id: "brand-1",
    generated_at: "2026-12-14T03:00:00Z",
    plans: {
      ...countBlock({ draft: 1, in_progress: 1, completed: 1, total: 3 }),
      pending_start: 2,
      pending_review: 1,
    },
    tasks: {
      ...countBlock({ pending: 2, in_progress: 1, blocked: 1, completed: 1, total: 5, unassigned: 4, overdue: 1 }),
      due_soon: 2,
    },
    linked_decision_count: 2,
    notes: ["计划计数按计划创建时间受时间筛选影响。"],
    labels: LABELS,
  };
}

function planList() {
  return { items: [planRow()], total: 1, page: 1, page_size: 10 };
}

function planRow() {
  return {
    id: "plan-1",
    brand_id: "brand-1",
    decision_id: "decision-1",
    campaign_id: null,
    campaign_name: null,
    plan_name: "内容增长执行计划",
    objective: "把已批准决策转成执行任务",
    execution_scope: "content",
    priority: "high",
    priority_label: "高",
    status: "draft",
    status_label: "草稿",
    start_at: "2026-12-14T00:00:00Z",
    due_at: "2027-01-13T00:00:00Z",
    overdue: false,
    owner_user_id: null,
    owner_name: null,
    unassigned: true,
    notes: "",
    decision_snapshot: { evidence_snapshot: { conversions: 5 } },
    decision: decisionRow(),
    created_by: "user:execution-user-id",
    approved_by: null,
    approved_at: null,
    completed_at: null,
    cancelled_at: null,
    cancel_reason: "",
    created_at: "2026-12-14T00:00:00Z",
    updated_at: "2026-12-14T00:00:00Z",
    task_counts: countBlock({ pending: 1, total: 2, unassigned: 1 }),
    progress: 0.5,
  };
}

function taskList() {
  return {
    items: [taskRow("task-1"), taskRow("task-2"), taskRow("task-3")],
    total: 3,
    page: 1,
    page_size: 30,
    status_counts: countBlock({ pending: 1, assigned: 1, in_progress: 1, total: 3, unassigned: 1 }),
  };
}

function taskRow(id: string) {
  const status = id === "task-1" ? "in_progress" : id === "task-3" ? "assigned" : "pending";
  const statusLabel = id === "task-1" ? "进行中" : id === "task-3" ? "已分派" : "待分派";
  const title =
    id === "task-1" ? "创建内容生产任务" : id === "task-3" ? "平台适配任务" : "内容审核任务";
  return {
    id,
    brand_id: "brand-1",
    execution_plan_id: "plan-1",
    plan_name: "内容增长执行计划",
    task_type: "content_create",
    task_type_label: "内容生产",
    title,
    description: "按决策创建内容",
    priority: "medium",
    priority_label: "中",
    status,
    status_label: statusLabel,
    owner_user_id: id === "task-2" ? null : "execution-user-id",
    owner_name: id === "task-2" ? null : "执行人",
    unassigned: id === "task-2",
    due_at: "2026-12-20T00:00:00Z",
    overdue: id === "task-1",
    content_asset_id: null,
    content_asset_title: null,
    content_version_id: null,
    seo_optimization_task_id: null,
    seo_task: null,
    campaign_id: null,
    campaign_name: null,
    platform_variant_id: null,
    platform: null,
    external_reference: null,
    completion_note: "",
    result_summary: "",
    blocked_reason: "",
    cancel_reason: "",
    template_key: "increase_investment:3",
    sequence: 3,
    created_by: "user:execution-user-id",
    started_at: null,
    completed_by: null,
    completed_at: null,
    cancelled_at: null,
    created_at: "2026-12-14T00:00:00Z",
    updated_at: "2026-12-14T00:00:00Z",
  };
}

function decisionRow() {
  return {
    id: "decision-1",
    decision_type: "increase_investment",
    decision_type_label: "增加投入",
    target_type: "brand",
    target_label: "测试品牌",
    recommendation: "建议继续投入内容生产。",
    priority: "high",
    confidence: "sufficient",
    status: "approved",
    decided_by: "user:approver",
    decided_at: "2026-12-13T00:00:00Z",
    evidence_snapshot: { conversions: 5, conversion_value: 500 },
  };
}

function linksPayload() {
  return {
    task_id: "task-1",
    plan: { id: "plan-1", plan_name: "内容增长执行计划", status: "in_progress", due_at: null },
    decision: {
      id: "decision-1",
      decision_type: "increase_investment",
      decision_type_label: "增加投入",
      status: "approved",
      confidence: "sufficient",
      recommendation: "建议继续投入内容生产。",
      evidence_snapshot: { conversions: 5 },
      decided_by: "user:approver",
      decided_at: "2026-12-13T00:00:00Z",
    },
    content_asset: {
      id: "asset-1",
      title: "测试内容标题",
      status: "approved",
      current_version: 2,
      canonical_url: "https://www.example.com/post-1",
      published_at: "2026-12-10T00:00:00Z",
    },
    content_version: {
      id: "version-2",
      asset_id: "asset-1",
      version: 2,
      status: "approved",
      change_note: "补充结论",
      created_at: "2026-12-10T00:00:00Z",
    },
    seo_task: {
      id: "seo-1",
      opportunity_type: "low_ctr",
      task_status: "approved",
      priority: "high",
      content_asset_id: "asset-1",
      source_page_url: "https://www.example.com/post-1",
      updated_at: "2026-12-11T00:00:00Z",
    },
    campaign: { id: "campaign-1", name: "冬季节奏", status: "active", start_at: "", end_at: "" },
    platform_variant: { id: "variant-1", platform: "wechat", current_version: 1, review_status: "approved" },
    schedules: [
      {
        id: "schedule-1",
        platform: "wordpress",
        scheduled_at: "2026-12-20T00:00:00Z",
        schedule_status: "scheduled",
        publish_mode: "publish",
        publishing_record_id: null,
        last_error_code: null,
        last_error_message: null,
      },
    ],
    publishing_records: [
      {
        id: "record-1",
        platform: "wordpress",
        publish_mode: "publish",
        publish_status: "failed",
        external_url: null,
        published_at: null,
        last_error_code: "WP_TIMEOUT",
        last_error_message: "站点响应超时",
        attempts: 2,
      },
    ],
    notes: ["排期与发布结果来自 M10 排期与 M07 发布记录，本模块只读取不写入。"],
  };
}

function historyPayload() {
  return [
    {
      id: "h1",
      action: "created",
      from_status: null,
      to_status: "draft",
      actor: "user:execution-user-id",
      note: "从已批准决策创建执行计划草稿",
      payload: {},
      created_at: "2026-12-14T00:00:00Z",
    },
    {
      id: "h2",
      action: "start",
      from_status: "pending_review",
      to_status: "in_progress",
      actor: "user:approver",
      note: "同意启动",
      payload: {},
      created_at: "2026-12-14T01:00:00Z",
    },
  ];
}

beforeEach(() => {
  state.calls.length = 0;
  state.forbidden = false;
  state.failOverview = false;
  loginAs("brand_manager");
});

afterEach(() => {
  cleanup();
});

describe("P4-M16 增长执行工作台", () => {
  it("总览区域展示真实统计与口径说明", async () => {
    render(<GrowthExecutionPanel />);
    await screen.findByText("执行计划总数");
    expect(screen.getByText("待启动计划")).toBeTruthy();
    expect(screen.getByText("逾期任务")).toBeTruthy();
    expect(screen.getByText("未分派任务")).toBeTruthy();
    expect(screen.getByText("关联决策数")).toBeTruthy();
    expect(screen.getByText(/计划计数按计划创建时间受时间筛选影响/)).toBeTruthy();
    const urls = state.calls.map((call) => call.url);
    expect(urls.some((url) => url.includes("/growth-execution/overview"))).toBe(true);
  });

  it("执行计划区域展示来源决策/未分派/进度，并能创建计划", async () => {
    render(<GrowthExecutionPanel />);
    await screen.findByText("执行计划总数");
    fireEvent.click(screen.getByText("执行计划"));

    await waitFor(() => {
      expect(screen.getAllByText("内容增长执行计划").length).toBeGreaterThan(0);
    });
    expect(screen.getByText("增加投入")).toBeTruthy();
    expect(screen.getAllByText("未分派").length).toBeGreaterThan(0);
    expect(screen.getByText("50%")).toBeTruthy();

    await waitFor(() => {
      expect(screen.getByLabelText("选择已批准决策")).toBeTruthy();
    });
    fireEvent.change(screen.getByLabelText("选择已批准决策"), { target: { value: "decision-1" } });
    fireEvent.change(screen.getByLabelText("计划名称"), { target: { value: "新执行计划" } });
    fireEvent.click(screen.getByText("创建执行计划"));

    await waitFor(() => {
      const call = state.calls.find(
        (item) => item.method === "POST" && item.url === "/api/v1/growth-execution/plans",
      );
      expect(call).toBeTruthy();
      expect(call?.body).toMatchObject({
        brand_id: "brand-1",
        decision_id: "decision-1",
        plan_name: "新执行计划",
        apply_template: true,
      });
    });
    await screen.findByText(/执行计划已创建/);
  });

  it("创建任务提交真实字段并刷新", async () => {
    render(<GrowthExecutionPanel />);
    await screen.findByText("执行计划总数");
    fireEvent.click(screen.getByText("执行计划"));
    await waitFor(() => {
      expect(screen.getAllByText("内容增长执行计划").length).toBeGreaterThan(0);
    });

    fireEvent.change(screen.getByLabelText("选择执行计划"), { target: { value: "plan-1" } });
    fireEvent.change(screen.getByLabelText("任务类型"), { target: { value: "content_review" } });
    fireEvent.change(screen.getByLabelText("任务标题"), { target: { value: "审核新内容" } });
    fireEvent.click(screen.getByText("创建任务"));

    await waitFor(() => {
      const call = state.calls.find(
        (item) => item.method === "POST" && item.url === "/api/v1/growth-execution/tasks",
      );
      expect(call?.body).toMatchObject({
        brand_id: "brand-1",
        execution_plan_id: "plan-1",
        task_type: "content_review",
        title: "审核新内容",
      });
    });
    await screen.findByText("任务已创建");
  });

  it("任务看板支持领取/开始/完成，并在缺原因时提示", async () => {
    render(<GrowthExecutionPanel />);
    await screen.findByText("执行计划总数");
    fireEvent.click(screen.getByText("任务看板"));

    await screen.findByText("创建内容生产任务");
    fireEvent.click(screen.getByText("领取"));
    await waitFor(() => {
      expect(
        state.calls.some(
          (call) => call.method === "POST" && call.url === "/api/v1/growth-execution/tasks/task-2/claim",
        ),
      ).toBe(true);
    });

    fireEvent.click(screen.getByText("开始"));
    await waitFor(() => {
      expect(
        state.calls.some(
          (call) => call.method === "POST" && call.url === "/api/v1/growth-execution/tasks/task-3/start",
        ),
      ).toBe(true);
    });

    fireEvent.click(screen.getAllByRole("button", { name: "完成" })[0]);
    const noteBox = await screen.findByLabelText("填写完成说明");
    fireEvent.change(noteBox, { target: { value: "内容已发布并核对" } });
    fireEvent.click(screen.getByText("确认"));
    await waitFor(() => {
      const call = state.calls.find(
        (item) => item.method === "POST" && item.url === "/api/v1/growth-execution/tasks/task-1/complete",
      );
      expect(call?.body).toMatchObject({ completion_note: "内容已发布并核对" });
    });
  });

  it("阻塞任务必须填写原因，填写后提交真实原因", async () => {
    render(<GrowthExecutionPanel />);
    await screen.findByText("执行计划总数");
    fireEvent.click(screen.getByText("任务看板"));
    await screen.findByText("创建内容生产任务");

    fireEvent.click(screen.getAllByRole("button", { name: "阻塞" })[0]);
    fireEvent.click(await screen.findByText("确认"));
    await screen.findByText("阻塞或取消任务必须填写原因");

    const reason = screen.getByLabelText("填写处理说明（必填）");
    fireEvent.change(reason, { target: { value: "等待客户提供资料" } });
    fireEvent.click(screen.getByText("确认"));
    await waitFor(() => {
      const call = state.calls.find(
        (item) => item.method === "POST" && item.url === "/api/v1/growth-execution/tasks/task-1/block",
      );
      expect(call?.body).toMatchObject({ note: "等待客户提供资料", hold_status: "blocked" });
    });
  });

  it("我的任务使用 owner=me，可切换待领取任务", async () => {
    render(<GrowthExecutionPanel />);
    await screen.findByText("执行计划总数");
    expect(state.calls.some((call) => call.url.includes("owner=me"))).toBe(true);

    fireEvent.click(screen.getByText("我的任务"));
    fireEvent.click(screen.getByLabelText("查看待领取任务"));
    await waitFor(() => {
      expect(state.calls.some((call) => call.url.includes("owner=unassigned"))).toBe(true);
    });
    await screen.findByText("创建内容生产任务");
  });

  it("逾期与负责人筛选会带上真实查询参数", async () => {
    render(<GrowthExecutionPanel />);
    await screen.findByText("执行计划总数");
    fireEvent.click(screen.getByText("任务看板"));
    fireEvent.click(screen.getByLabelText(/只看逾期任务/));
    await waitFor(() => {
      expect(state.calls.some((call) => call.url.includes("overdue=true"))).toBe(true);
    });

    fireEvent.change(screen.getByLabelText("任务负责人筛选"), { target: { value: "unassigned" } });
    await waitFor(() => {
      expect(state.calls.some((call) => call.url.includes("owner=unassigned"))).toBe(true);
    });
  });

  it("跨模块关联展示内容/优化任务/排期/发布失败原因与证据快照", async () => {
    render(<GrowthExecutionPanel />);
    await screen.findByText("执行计划总数");
    fireEvent.click(screen.getByText("跨模块执行关联"));

    fireEvent.change(screen.getByLabelText("选择执行任务"), { target: { value: "task-1" } });
    await screen.findByText("测试内容标题");
    expect(screen.getByText(/low_ctr/)).toBeTruthy();
    expect(screen.getByText(/站点响应超时/)).toBeTruthy();
    expect(screen.getByText(/scheduled/)).toBeTruthy();
    expect(screen.getByText(/证据快照在创建计划时固化/)).toBeTruthy();
    expect(screen.getByText(/优化任务状态由 M13 独立维护/)).toBeTruthy();
  });

  it("执行历史展示状态变化、操作人与说明", async () => {
    render(<GrowthExecutionPanel />);
    await screen.findByText("执行计划总数");
    fireEvent.click(screen.getByText("执行历史与复盘"));

    fireEvent.change(screen.getByLabelText("选择执行计划查看历史"), { target: { value: "plan-1" } });
    await screen.findByText("计划历史：内容增长执行计划");
    expect(screen.getByText(/同意启动/)).toBeTruthy();
    expect(screen.getByText(/user:approver/)).toBeTruthy();
  });

  it("无权限时显示权限空状态且不渲染业务主体", async () => {
    state.forbidden = true;
    render(<GrowthExecutionPanel />);
    await screen.findByText("无访问权限");
    expect(screen.queryByText("执行计划总数")).toBeNull();
    expect(screen.getByText(/content\.view/)).toBeTruthy();
  });

  it("接口异常显示错误状态并可重试", async () => {
    state.failOverview = true;
    render(<GrowthExecutionPanel />);
    await screen.findByText(/执行服务异常/);
    expect(screen.getByText("重试")).toBeTruthy();
  });

  it("规划期只读角色看不到创建入口，计划列表仍可见空提示", async () => {
    loginAs("analyst");
    render(<GrowthExecutionPanel />);
    await screen.findByText("执行计划总数");
    fireEvent.click(screen.getByText("执行计划"));
    await screen.findByText("内容增长执行计划");
    expect(screen.queryByText("创建执行计划")).toBeNull();
    expect(screen.getByText(/没有创建执行计划的权限/)).toBeTruthy();
  });

  it("品牌切换会重新按新品牌请求", async () => {
    render(<GrowthExecutionPanel />);
    await screen.findByText("执行计划总数");
    fireEvent.change(screen.getByLabelText("选择品牌"), { target: { value: "brand-2" } });
    await waitFor(() => {
      expect(state.calls.some((call) => call.url.includes("brand_id=brand-2"))).toBe(true);
    });
    const brandSelect = screen.getByLabelText("选择品牌") as HTMLSelectElement;
    expect(brandSelect.value).toBe("brand-2");
  });
  it("切换品牌后清理任务证据与效果复盘", async () => {
    state.taskEvidence = [evidenceRow()];
    state.effectReview = effectReviewRow();
    await openLinksTab();
    await waitFor(() => expect(screen.getByTestId("task-evidence-list")).toBeTruthy());
    fireEvent.click(screen.getByTestId("effect-review-submit"));
    await waitFor(() => expect(screen.getByTestId("effect-review-panel")).toBeTruthy());

    fireEvent.change(screen.getByLabelText("选择品牌"), { target: { value: "brand-2" } });
    await waitFor(() => expect(screen.queryByTestId("task-evidence-list")).toBeNull());
    expect(screen.queryByTestId("effect-review-panel")).toBeNull();
  });
});

// 任务看板分组标题在空列时也需要渲染（避免静默丢失状态列）
describe("任务看板分组", () => {
  it("六个状态列都会渲染标题", async () => {
    render(<GrowthExecutionPanel />);
    await screen.findByText("执行计划总数");
    fireEvent.click(screen.getByText("任务看板"));
    const board = await screen.findByText(/待分派（/);
    const card = board.closest(".card") as HTMLElement;
    expect(within(card).getByText(/待分派/)).toBeTruthy();
    expect(screen.getByText(/^进行中（/)).toBeTruthy();
    expect(screen.getByText(/^阻塞（/)).toBeTruthy();
    expect(screen.getByText(/^待审核（/)).toBeTruthy();
    expect(screen.getByText(/^已完成（/)).toBeTruthy();
  });
});

// P4-M29：执行任务 → 实验快照证据 → 效果复盘
function evidenceRow(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    id: "evidence-1",
    task_id: "task-1",
    execution_plan_id: "plan-1",
    growth_decision_id: "decision-1",
    experiment_id: "exp-1",
    result_snapshot_id: "result-1",
    snapshot_version: 1,
    experiment_version: 1,
    evidence_state: "sufficient",
    review_decision: "adopt",
    linked_by: "user:1",
    created_at: "2026-12-19T12:00:00Z",
    ...overrides,
  };
}

function effectReviewRow(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    id: "review-1",
    task_id: "task-1",
    status: "computed",
    outcome: "success",
    outcome_label: "执行后指标提升",
    baseline_metrics: { exposed_visitors: 950, converted_visitors: 120, conversion_rate: 0.1263 },
    observed_metrics: { exposed_visitors: 800, converted_visitors: 140, conversion_rate: 0.175 },
    metric_definitions: { conversion_rate: "转化访客 / 曝光访客" },
    observation_window_start: "2026-12-19T12:00:00Z",
    observation_window_end: "2026-12-26T12:00:00Z",
    data_source: "growth_experiment_event",
    causality_boundary: "观察窗口内的相关变化，不构成因果证明",
    limitations: ["窗口内无对照组"],
    conclusion: "执行后转化率高于执行前基线",
    reviewed_by: "user:1",
    created_at: "2026-12-26T12:00:00Z",
    ...overrides,
  };
}

async function openLinksTab() {
  render(<GrowthExecutionPanel />);
  await screen.findByText("执行计划总数");
  // 进入「跨模块执行关联」并选中任务，触发真实的 links + 证据 + 复盘加载
  fireEvent.click(screen.getByText("跨模块执行关联"));
  fireEvent.change(await screen.findByLabelText("选择执行任务"), { target: { value: "task-1" } });
  await screen.findByTestId("task-evidence-card");
}

describe("P4-M29 执行任务证据与效果复盘", () => {
  it("加载任务证据使用真实闭环接口并展示实验快照来源", async () => {
    state.taskEvidence = [evidenceRow()];
    state.effectReview = null;
    await openLinksTab();

    await waitFor(() => expect(screen.getByTestId("task-evidence-list")).toBeTruthy());
    expect(state.calls.some((call) => call.url === "/api/v1/growth-experiment-effect/tasks/task-1/evidence")).toBe(true);
    const text = screen.getByTestId("task-evidence-list").textContent || "";
    expect(text).toContain("result-1");
    expect(text).toContain("exp-1");
    expect(text).toContain("证据状态：充分");
  });

  it("无证据任务展示空状态且不展示复盘结果", async () => {
    state.taskEvidence = [];
    state.effectReview = null;
    await openLinksTab();
    await waitFor(() => expect(screen.getByTestId("task-evidence-card").textContent).toContain("尚未绑定实验证据"));
    expect(screen.queryByTestId("effect-review-panel")).toBeNull();
  });

  it("提交复盘请求携带观测窗口并展示计算口径与因果边界", async () => {
    state.taskEvidence = [evidenceRow()];
    state.effectReview = effectReviewRow();
    await openLinksTab();
    await waitFor(() => expect(screen.getByTestId("task-evidence-list")).toBeTruthy());

    fireEvent.change(screen.getByLabelText("观测窗口天数"), { target: { value: "14" } });
    fireEvent.click(screen.getByTestId("effect-review-submit"));

    await waitFor(() => expect(screen.getByTestId("effect-review-panel")).toBeTruthy());
    const call = state.calls.find((item) => item.url === "/api/v1/growth-experiment-effect/tasks/task-1/effect-review");
    expect(call?.method).toBe("POST");
    expect(call?.body).toEqual({ window_days: 14 });
    expect(screen.getByTestId("effect-review-causality").textContent).toContain("不构成因果证明");
    expect(screen.getByTestId("effect-review-panel").textContent).toContain("growth_experiment_event");
  });

  it("数据不可用时如实展示不可用状态", async () => {
    state.taskEvidence = [evidenceRow()];
    state.effectReview = effectReviewRow({
      status: "unavailable",
      outcome: "evidence_insufficient",
      outcome_label: "数据不可用",
      observed_metrics: null,
      conclusion: "观测窗口内没有曝光数据，无法计算效果",
    });
    await openLinksTab();
    await waitFor(() => expect(screen.getByTestId("task-evidence-list")).toBeTruthy());
    fireEvent.click(screen.getByTestId("effect-review-submit"));
    await waitFor(() => expect(screen.getByTestId("effect-review-status").textContent).toContain("数据不可用"));
    expect(screen.getByTestId("effect-review-outcome").textContent).toContain("数据不可用");
  });

  it("复盘失败展示错误提示", async () => {
    state.taskEvidence = [evidenceRow()];
    state.effectReviewError = "任务尚未完成，不能复盘";
    await openLinksTab();
    await waitFor(() => expect(screen.getByTestId("task-evidence-list")).toBeTruthy());
    fireEvent.click(screen.getByTestId("effect-review-submit"));
    await waitFor(() => expect(screen.getByTestId("effect-review-message").textContent).toContain("任务尚未完成"));
  });

  it("切换品牌清理上一品牌的任务证据与复盘数据", async () => {
    state.taskEvidence = [evidenceRow()];
    state.effectReview = effectReviewRow();
    await openLinksTab();
    await waitFor(() => expect(screen.getByTestId("effect-review-panel")).toBeTruthy());

    fireEvent.change(screen.getByLabelText("选择品牌"), { target: { value: "brand-2" } });
    await waitFor(() => expect(screen.queryByTestId("effect-review-panel")).toBeNull());
    expect(screen.queryByTestId("task-evidence-list")).toBeNull();
  });
});
