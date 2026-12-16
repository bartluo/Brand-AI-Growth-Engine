// P4-M17 /growth-automation 工作台测试。
// 边界：apiFetch 换成可计数桩，断言页面使用真实接口数据、筛选参数正确、
// 写操作提交真实字段；失败处理 / 人工接管 / 全局暂停 / 无权限 / 异常 / 空状态都必须可见。
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { storeAuth } from "@/lib/auth";
import GrowthAutomationPanel from "../GrowthAutomationPanel";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

const state = vi.hoisted(() => ({
  calls: [] as Array<{ url: string; method: string; body?: unknown }>,
  forbidden: false,
  failOverview: false,
  brands: [{ id: "brand-1", name: "测试品牌" }],
  simulations: null as Array<Record<string, unknown>> | null,
}));

vi.mock("@/lib/api", () => ({
  apiFetch: vi.fn(async (url: string, options?: { method?: string; body?: string }) => {
    const method = options?.method || "GET";
    state.calls.push({ url, method, body: options?.body ? JSON.parse(options.body) : undefined });
    if (url.startsWith("/api/v1/brands")) {
      return { items: state.brands, total: state.brands.length };
    }
    if (state.forbidden) throw new Error("403: 无权限访问该品牌");
    if (url.includes("/api/v1/growth-automation/overview")) {
      if (state.failOverview) throw new Error("500: 自动化服务异常");
      return overviewPayload();
    }
    if (/\/api\/v1\/growth-automation\/rules\/rule-1\/simulate$/.test(url)) {
      return simulationRow({ simulation_status: "completed", matched_count: 1, results: [simulationResult()] });
    }
    if (/\/api\/v1\/growth-automation\/rules\/rule-1\/risk-check/.test(url)) {
      return riskResult();
    }
    if (/\/api\/v1\/growth-automation\/rules\/rule-1\/validate-release$/.test(url)) {
      return releaseEvaluation();
    }
    if (/\/api\/v1\/growth-automation\/rules\/rule-1\/publish$/.test(url)) {
      return releaseRow();
    }
    if (/\/api\/v1\/growth-automation\/rules\/rule-1\/release-history/.test(url)) {
      return { items: [releaseRow()], total: 1 };
    }
    if (url.includes("/api/v1/growth-automation/rules")) {
      if (method === "POST") return { ...ruleRow(), current_version: 1 };
      if (/\/api\/v1\/growth-automation\/rules\/rule-1$/.test(url)) {
        return method === "PATCH" ? { ...ruleRow(), current_version: 2 } : { ...ruleRow(), versions: versionRows() };
      }
      return { items: [ruleRow()], total: 1 };
    }
    if (url.includes("/api/v1/growth-automation/events")) {
      return { items: [eventRow()], total: 1 };
    }
    if (/\/api\/v1\/growth-automation\/runs\/run-1\/(retry|cancel|manual-review)/.test(url)) {
      return { ok: true };
    }
    if (/\/api\/v1\/growth-automation\/runs\/run-1$/.test(url)) {
      return { ...runRow(), history: historyRows() };
    }
    if (url.includes("/api/v1/growth-automation/runs")) {
      if (url.includes("status=failed")) return { items: [runRow({ status: "failed" })], total: 1 };
      if (url.includes("status=manual_review")) return { items: [], total: 0 };
      return { items: [runRow(), runRow({ id: "run-2", status: "succeeded" })], total: 2 };
    }
    if (url.includes("/api/v1/growth-automation/dependencies")) {
      if (method === "POST") return { ok: true };
      return { items: [dependencyRow()], total: 1 };
    }
    if (url.includes("/api/v1/growth-automation/pauses")) {
      if (method === "POST") return { id: "pause-1", message: "暂停已创建" };
      if (url.includes("scope=global")) return { items: [], total: 0 };
      return { items: [pauseRow()], total: 1 };
    }
    if (/\/api\/v1\/growth-automation\/simulations\/sim-1$/.test(url)) {
      if (state.simulations && state.simulations[0]) return state.simulations[0];
      return simulationRow({ simulation_status: "completed", matched_count: 1, results: [simulationResult()] });
    }
    if (url.includes("/api/v1/growth-automation/simulations")) {
      if (state.simulations) return { items: state.simulations, total: state.simulations.length };
      return { items: [simulationRow({ simulation_status: "completed", matched_count: 1 })], total: 1 };
    }
    return {};
  }),
}));

function b64url(input: string): string {
  return Buffer.from(input, "utf8").toString("base64").replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function loginAs(role: string): void {
  const payload = {
    sub: "automation-user-id",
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

const LABELS = {
  run_status: {
    pending: "待处理",
    evaluating: "条件评估中",
    waiting: "等待前置",
    running: "执行中",
    succeeded: "已成功",
    failed: "已失败",
    cancelled: "已取消",
    manual_review: "人工接管",
  },
  event_status: {
    pending: "待投递",
    claimed: "已被领取",
    processed: "已处理",
    failed: "投递失败",
    skipped: "已跳过",
  },
  event_type: {
    "decision.approved": "决策已批准",
    "task.completed": "任务已完成",
  },
  action_type: {
    create_task: "创建执行任务",
    create_task_group: "按模板拆解任务组",
    check_dependencies: "检查前置依赖",
    remind_owner: "提醒负责人",
    route_to_manual: "转人工处理",
  },
  rule_status: { draft: "草稿", active: "已启用", paused: "已暂停", archived: "已归档" },
};

function overviewPayload() {
  return {
    brand_id: "brand-1",
    generated_at: "2026-12-16T02:00:00+00:00",
    rule_count: 3,
    active_rules: 2,
    paused_rules: 1,
    pending_runs: 4,
    failed_runs: 2,
    manual_review_runs: 1,
    succeeded_runs: 7,
    pending_events: 5,
    failed_events: 0,
    run_status_counts: { pending: 4, evaluating: 0, waiting: 1, running: 0, succeeded: 7, failed: 2, cancelled: 0, manual_review: 1 },
    event_status_counts: { pending: 5, claimed: 0, processed: 9, failed: 0, skipped: 0 },
    global_paused: true,
    global_pause: { id: "pause-g", reason: "全站维护窗口", paused_by: "ops", paused_at: "2026-12-16T01:00:00+00:00" },
    brand_paused: false,
    labels: LABELS,
    notes: ["自动化只执行白名单动作：创建执行任务、按模板拆解、依赖检查、提醒负责人、转人工。"],
  };
}

function ruleRow() {
  return {
    id: "rule-1",
    brand_id: "brand-1",
    name: "决策批准后创建执行任务",
    description: "已批准决策自动拆解执行任务",
    trigger_event_type: "decision.approved",
    trigger_conditions: { min_value: 100 },
    precondition: { type: "dependency_satisfied" },
    action_type: "create_task",
    action_params: { task_type: "content_create", title: "复核已批准决策" },
    priority: 10,
    max_retries: 3,
    retry_interval_seconds: 60,
    effective_from: null,
    effective_to: null,
    status: "active",
    current_version: 1,
    created_by: "tester",
    updated_by: null,
    created_at: "2026-12-15T01:00:00+00:00",
    updated_at: null,
  };
}

function versionRows() {
  return [
    { version: 1, snapshot: { action_type: "create_task" }, created_by: "tester", created_at: "2026-12-15T01:00:00+00:00" },
    { version: 2, snapshot: { action_type: "create_task", priority: 5 }, created_by: "tester", created_at: "2026-12-15T02:00:00+00:00" },
  ];
}

function eventRow() {
  return {
    id: "event-1",
    event_type: "decision.approved",
    brand_id: "brand-1",
    object_type: "decision",
    object_id: "decision-1",
    status: "processed",
    retry_count: 0,
    dedup_key: "decision:decision-1:approved",
    occurred_at: "2026-12-15T03:00:00+00:00",
    processed_at: "2026-12-15T03:00:10+00:00",
  };
}

function runRow(overrides: Record<string, unknown> = {}) {
  return {
    id: "run-1",
    rule_id: "rule-1",
    rule_version: 1,
    rule_snapshot: { action_type: "create_task" },
    event_id: "event-1",
    brand_id: "brand-1",
    execution_plan_id: null,
    execution_task_id: "task-9",
    status: "pending",
    precondition_result: { satisfied: true },
    planned_action: { task_type: "content_create" },
    actual_action: {},
    idempotent_key: "event-1:rule-1:1",
    retry_count: 0,
    failure_reason: null,
    failure_class: null,
    manual_review_reason: null,
    manual_review_by: null,
    manual_review_at: null,
    started_at: null,
    finished_at: null,
    created_at: "2026-12-15T03:00:00+00:00",
    updated_at: null,
    ...overrides,
  };
}

function historyRows() {
  return [
    {
      action: "created",
      from_status: null,
      to_status: "pending",
      actor: "system",
      note: "事件触发创建运行实例",
      payload: {},
      created_at: "2026-12-15T03:00:00+00:00",
    },
  ];
}

function dependencyRow() {
  return {
    run_id: "run-2",
    depends_on_run_id: "run-1",
    dependency_type: "all_completed",
    brand_id: "brand-1",
    created_at: "2026-12-15T04:00:00+00:00",
  };
}

function pauseRow() {
  return {
    id: "pause-1",
    scope: "brand",
    scope_id: "brand-1",
    brand_id: "brand-1",
    reason: "灰度暂停",
    paused_by: "ops",
    paused_at: "2026-12-15T05:00:00+00:00",
    resumed_by: null,
    resumed_at: null,
    active: true,
  };
}

function simulationResult() {
  return {
    sample_index: 1,
    event_snapshot: { event_type: "task.completed", object_id: "t1", payload: { status: "done" } },
    matched: true,
    reason_code: null,
    reason: null,
    checks: {},
    planned_action: { action_type: "create_task" },
    expected_task_count: 1,
  };
}

function simulationRow(overrides: Record<string, unknown> = {}) {
  return {
    simulation_id: "sim-1",
    brand_id: "brand-1",
    rule_id: "rule-1",
    rule_version: 1,
    simulation_status: "completed",
    failure_reason: null,
    input_snapshot: {},
    rule_snapshot: {},
    sample_count: 1,
    matched_count: 1,
    unmatched_count: 0,
    expected_action_count: 1,
    expected_task_count: 1,
    lifecycle_mode: "active",
    lifecycle_status: "active",
    candidate_matched_count: 0,
    projected_task_count: 1,
    executable_now: true,
    candidate_only: false,
    lifecycle_note: "规则处于启用状态，条件匹配即当前可执行。",
    risk_level: "low",
    risk_reasons: [],
    started_at: "2026-12-16T01:00:00+00:00",
    finished_at: "2026-12-16T01:00:05+00:00",
    created_by: "user:ops",
    created_at: "2026-12-16T01:00:05+00:00",
    is_simulation: true,
    side_effects: "none",
    ...overrides,
  };
}

function riskResult() {
  return {
    rule_id: "rule-1",
    brand_id: "brand-1",
    rule_version: 1,
    current_version: 1,
    risk_level: "medium",
    blocking: false,
    findings: [
      {
        code: "TOO_BROAD_CONDITIONS",
        level: "medium",
        reason: "匹配条件过宽，可能匹配大量事件",
        suggestion: "收紧触发条件，增加过滤维度",
        scope: "rule",
        detail: {},
      },
    ],
    reasons: ["匹配条件过宽"],
    suggestions: ["收紧触发条件"],
    pause: { global: false, brand: false, rule: false, reason: "" },
    recent_failures: { run_failed: 0, event_failed: 0 },
    checked_at: "2026-12-16T01:00:00+00:00",
  };
}

function releaseEvaluation() {
  return {
    rule_id: "rule-1",
    brand_id: "brand-1",
    current_version: 1,
    current_status: "active",
    can_release: true,
    blocking: [],
    risk_level: "low",
    risk_findings: [],
    pause: { global: false, brand: false, rule: false, reason: "" },
    latest_valid_simulation: simulationRow({ simulation_status: "completed", matched_count: 1 }),
    authorized: true,
    checked_at: "2026-12-16T01:00:00+00:00",
  };
}

function releaseRow() {
  return {
    release_id: "rel-1",
    brand_id: "brand-1",
    rule_id: "rule-1",
    rule_version: 1,
    simulation_id: "sim-1",
    simulation_rule_version: 1,
    risk_level: "low",
    risk_reasons: [],
    from_status: "draft",
    to_status: "active",
    authorized: true,
    authorization_note: "运营确认仿真通过后发布",
    release_status: "released",
    pause_snapshot: { global: false, brand: false, rule: false, reason: "" },
    released_by: "user:ops",
    created_at: "2026-12-16T01:05:00+00:00",
  };
}

function makeResponse(status: number, body: unknown): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
    text: async () => JSON.stringify(body),
  } as Response;
}

beforeEach(() => {
  state.calls.length = 0;
  state.forbidden = false;
  state.failOverview = false;
  state.simulations = null;
  vi.stubGlobal("fetch", vi.fn(async () => makeResponse(200, {})));
  loginAs("brand_manager");
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  document.cookie = "bage_access=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT";
});

function urlCalls(pattern: string): string[] {
  return state.calls.filter((call) => call.url.includes(pattern)).map((call) => call.url);
}

describe("P4-M17 增长执行自动化工作台", () => {
  it("总览使用真实 overview 接口并展示全局暂停提示", async () => {
    render(<GrowthAutomationPanel />);
    await waitFor(() => expect(screen.getByText("自动化总览")).toBeTruthy());
    await waitFor(() => expect(urlCalls("/api/v1/growth-automation/overview?brand_id=brand-1").length).toBeGreaterThan(0));
    expect(screen.getByText(/全局暂停已开启/)).toBeTruthy();
    expect(screen.getByText(/全站维护窗口/)).toBeTruthy();
    expect(screen.getByText("规则总数")).toBeTruthy();
    expect(screen.getByText("人工接管")).toBeTruthy();
  });

  it("规则列表展示真实规则并支持状态筛选参数", async () => {
    render(<GrowthAutomationPanel />);
    await waitFor(() => expect(screen.getByText("规则管理")).toBeTruthy());
    fireEvent.click(screen.getByText("规则管理"));
    await waitFor(() => expect(screen.getByText("决策批准后创建执行任务")).toBeTruthy());
    expect(urlCalls("/api/v1/growth-automation/rules?brand_id=brand-1").length).toBeGreaterThan(0);

    const filter = screen.getByLabelText("规则状态筛选");
    fireEvent.change(filter, { target: { value: "paused" } });
    await waitFor(() =>
      expect(urlCalls("/api/v1/growth-automation/rules?brand_id=brand-1&status=paused").length).toBeGreaterThan(0),
    );
  });

  it("创建规则提交真实字段并生成版本快照", async () => {
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("规则管理"));

    fireEvent.change(screen.getByPlaceholderText("规则名称"), { target: { value: "任务完成后提醒负责人" } });
    fireEvent.change(screen.getByLabelText("触发事件类型"), { target: { value: "task.completed" } });
    fireEvent.change(screen.getByLabelText("动作类型"), { target: { value: "remind_owner" } });
    fireEvent.change(
      screen.getByPlaceholderText('动作参数 JSON，如 {"task_type":"content_create","title":"复核内容"}'),
      { target: { value: '{"message":"任务已完成，请复核"}' } },
    );
    fireEvent.click(screen.getByText("创建规则（自动生成 v1 快照）"));

    await waitFor(() => {
      const created = state.calls.find(
        (call) => call.method === "POST" && call.url === "/api/v1/growth-automation/rules",
      );
      expect(created).toBeTruthy();
      expect(created?.body).toMatchObject({
        brand_id: "brand-1",
        name: "任务完成后提醒负责人",
        trigger_event_type: "task.completed",
        action_type: "remind_owner",
        action_params: { message: "任务已完成，请复核" },
      });
    });
    expect(await screen.findByText(/已创建，当前版本 v1/)).toBeTruthy();
  });

  it("规则详情展示历史版本快照，更新后生成新版本", async () => {
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("规则管理"));
    fireEvent.click(await screen.findByText("详情"));

    await waitFor(() => expect(screen.getByText("版本快照（运行实例保留触发时的规则版本）")).toBeTruthy());
    expect(urlCalls("/api/v1/growth-automation/rules/rule-1").length).toBeGreaterThan(0);

    fireEvent.click(screen.getByText("保存并生成新版本"));
    await waitFor(() => {
      const patched = state.calls.find(
        (call) => call.method === "PATCH" && call.url === "/api/v1/growth-automation/rules/rule-1",
      );
      expect(patched).toBeTruthy();
    });
    expect(await screen.findByText(/新版本 v2（历史版本保留）/)).toBeTruthy();
  });

  it("运行记录展示真实运行实例，并支持查看追加式历史", async () => {
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("运行记录"));

    await waitFor(() => expect(screen.getByText("自动化运行记录")).toBeTruthy());
    expect(urlCalls("/api/v1/growth-automation/runs?brand_id=brand-1").length).toBeGreaterThan(0);
    expect(urlCalls("/api/v1/growth-automation/events?brand_id=brand-1").length).toBeGreaterThan(0);

    const detailButtons = await screen.findAllByText("详情");
    fireEvent.click(detailButtons[0]);
    await waitFor(() => expect(screen.getByText("运行详情（追加式历史）")).toBeTruthy());
    expect(screen.getByText("事件触发创建运行实例")).toBeTruthy();
  });

  it("失败处理对失败实例可人工重执行并提交真实接口", async () => {
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("失败处理"));

    await waitFor(() => expect(urlCalls("/api/v1/growth-automation/runs?brand_id=brand-1&status=failed").length).toBeGreaterThan(0));
    expect(urlCalls("/api/v1/growth-automation/runs?brand_id=brand-1&status=manual_review").length).toBeGreaterThan(0);

    fireEvent.click(await screen.findByText("人工重执行"));
    await waitFor(() =>
      expect(
        state.calls.some(
          (call) => call.method === "POST" && call.url === "/api/v1/growth-automation/runs/run-1/retry",
        ),
      ).toBe(true),
    );
    expect(await screen.findByText("已提交人工重执行，旧执行历史保留")).toBeTruthy();
  });

  it("依赖关系页提交真实依赖并展示跨品牌/循环拒绝提示", async () => {
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("依赖关系"));

    await waitFor(() => expect(screen.getByText("依赖关系列表")).toBeTruthy());
    expect(screen.getByText(/跨品牌与循环依赖会被拒绝/)).toBeTruthy();

    fireEvent.change(screen.getByPlaceholderText("运行实例 ID"), { target: { value: "run-2" } });
    fireEvent.change(screen.getByPlaceholderText("前置运行实例 ID"), { target: { value: "run-1" } });
    fireEvent.click(screen.getByText("添加依赖"));

    await waitFor(() => {
      const created = state.calls.find(
        (call) => call.method === "POST" && call.url === "/api/v1/growth-automation/dependencies",
      );
      expect(created?.body).toMatchObject({ run_id: "run-2", depends_on_run_id: "run-1" });
    });
  });

  it("安全控制页展示固定边界并可开启/解除暂停", async () => {
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("安全控制"));

    await waitFor(() => expect(screen.getByText("安全边界（固定白名单，不可配置绕过）")).toBeTruthy());
    expect(screen.getByText(/禁止自动投放广告、禁止扣款、禁止修改预算/)).toBeTruthy();
    expect(screen.getByText(/全局暂停开启后/)).toBeTruthy();

    fireEvent.change(screen.getByLabelText("暂停范围"), { target: { value: "global" } });
    fireEvent.change(screen.getByPlaceholderText("暂停原因"), { target: { value: "应急止损" } });
    fireEvent.click(screen.getByText("开启暂停"));

    await waitFor(() => {
      const created = state.calls.find(
        (call) => call.method === "POST" && call.url === "/api/v1/growth-automation/pauses",
      );
      expect(created?.body).toMatchObject({ scope: "global", reason: "应急止损" });
    });

    fireEvent.click(await screen.findByText("解除"));
    await waitFor(() =>
      expect(
        state.calls.some(
          (call) => call.method === "POST" && call.url === "/api/v1/growth-automation/pauses/pause-1/resume",
        ),
      ).toBe(true),
    );
  });

  it("只读角色看不到规则创建与暂停操作", async () => {
    loginAs("analyst");
    render(<GrowthAutomationPanel />);

    await waitFor(() => expect(screen.getByText("规则管理")).toBeTruthy());
    fireEvent.click(screen.getByText("规则管理"));
    await waitFor(() => expect(screen.getByText("当前账号只读")).toBeTruthy());
    expect(screen.queryByText("创建规则（自动生成 v1 快照）")).toBeNull();

    fireEvent.click(screen.getByText("安全控制"));
    await waitFor(() =>
      expect(screen.getByText("需要 content.publish 权限才能开启或解除全局暂停。")).toBeTruthy(),
    );
  });

  it("403 时展示无权限提示且不再展示业务数据", async () => {
    state.forbidden = true;
    render(<GrowthAutomationPanel />);

    await waitFor(() =>
      expect(screen.getByText("无权限访问增长执行自动化（需要 content.view 权限）")).toBeTruthy(),
    );
    expect(screen.queryByText("自动化总览")).toBeNull();
  });

  it("接口异常时展示真实错误信息", async () => {
    state.failOverview = true;
    render(<GrowthAutomationPanel />);

    await waitFor(() => expect(screen.getByText(/500: 自动化服务异常/)).toBeTruthy());
  });

  // ---- P4-M18 仿真 / 风险 / 安全发布 ----

  it("仿真页执行真实仿真并展示匹配结果与预计任务数", async () => {
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("规则仿真"));

    await waitFor(() => expect(screen.getByText("规则只读仿真")).toBeTruthy());
    expect(screen.getByText(/不创建任务、不生成运行实例、不写真实回执/)).toBeTruthy();

    fireEvent.change(screen.getByLabelText("选择仿真规则"), { target: { value: "rule-1" } });
    fireEvent.click(screen.getByText("执行仿真"));

    await waitFor(() =>
      expect(
        state.calls.some(
          (call) => call.method === "POST" && call.url === "/api/v1/growth-automation/rules/rule-1/simulate",
        ),
      ).toBe(true),
    );
    expect(await screen.findByText(/仿真完成：1 匹配/)).toBeTruthy();
    expect(screen.getByText("预计任务：1")).toBeTruthy();
    expect(screen.getByText("仿真历史（独立存储，与真实执行完全隔离）")).toBeTruthy();
  });

  it("仿真详情页可查看单个仿真结果明细", async () => {
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("规则仿真"));

    await waitFor(() => expect(screen.getByText("查看详情")).toBeTruthy());
    fireEvent.click(screen.getByText("查看详情"));

    await waitFor(() =>
      expect(state.calls.some((call) => call.url === "/api/v1/growth-automation/simulations/sim-1")).toBe(true),
    );
    expect(await screen.findByText(/仿真详情（v1）/)).toBeTruthy();
  });

  it("draft 候选仿真展示候选标记、候选命中与发布后预计任务", async () => {
    state.simulations = [
      simulationRow({
        matched_count: 0,
        unmatched_count: 1,
        expected_task_count: 0,
        lifecycle_mode: "candidate",
        lifecycle_status: "draft",
        candidate_matched_count: 1,
        projected_task_count: 1,
        executable_now: false,
        candidate_only: true,
        lifecycle_note: "候选仿真：draft 规则尚未发布，条件匹配只代表发布后预计触发，当前不会真实执行。",
        results: [
          {
            ...simulationResult(),
            matched: false,
            reason_code: "CANDIDATE_ONLY",
            reason: "候选规则仿真：条件满足，但规则未启用，发布后才会真实执行",
            expected_task_count: 0,
          },
        ],
      }),
    ];
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("规则仿真"));

    await waitFor(() => expect(screen.getByText("查看详情")).toBeTruthy());
    expect(screen.getByText("draft（候选）")).toBeTruthy();

    fireEvent.click(screen.getByText("查看详情"));
    await waitFor(() =>
      expect(state.calls.some((call) => call.url === "/api/v1/growth-automation/simulations/sim-1")).toBe(true),
    );
    expect(await screen.findByText("候选命中：1")).toBeTruthy();
    expect(screen.getByText("发布后预计任务：1")).toBeTruthy();
    expect(screen.getByText("当前可执行：否")).toBeTruthy();
    expect(screen.getByText(/候选仿真：规则尚未发布/)).toBeTruthy();
  });

  it("风险检查页展示风险等级、原因与修复建议", async () => {
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("风险检查"));

    fireEvent.change(screen.getByLabelText("风险检查规则"), { target: { value: "rule-1" } });
    fireEvent.click(screen.getByText("执行风险检查"));

    await waitFor(() =>
      expect(
        state.calls.some(
          (call) => call.method === "GET" && call.url.includes("/rules/rule-1/risk-check"),
        ),
      ).toBe(true),
    );
    expect(await screen.findByText(/检查结果（v1，当前 v1）/)).toBeTruthy();
    expect(screen.getByText(/TOO_BROAD_CONDITIONS/)).toBeTruthy();
    expect(screen.getByText(/匹配条件过宽，可能匹配大量事件/)).toBeTruthy();
    expect(screen.getByText(/建议：收紧触发条件/)).toBeTruthy();
  });

  it("安全发布页执行发布前校验并展示阻塞原因或可发布状态", async () => {
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("安全发布与历史"));

    await waitFor(() => expect(screen.getByText("安全发布（人工授权）")).toBeTruthy());

    fireEvent.change(screen.getByLabelText("发布规则"), { target: { value: "rule-1" } });
    fireEvent.click(screen.getByText("发布前校验"));

    await waitFor(() =>
      expect(
        state.calls.some(
          (call) => call.method === "POST" && call.url === "/api/v1/growth-automation/rules/rule-1/validate-release",
        ),
      ).toBe(true),
    );
    expect(await screen.findByText("满足发布条件")).toBeTruthy();
    expect(screen.getByText(/最近有效仿真：v1/)).toBeTruthy();
  });

  it("人工授权发布提交真实接口并记录授权说明", async () => {
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("安全发布与历史"));

    await waitFor(() => expect(screen.getByText("安全发布（人工授权）")).toBeTruthy());
    fireEvent.change(screen.getByLabelText("发布规则"), { target: { value: "rule-1" } });
    fireEvent.change(screen.getByLabelText("发布授权说明"), { target: { value: "运营确认仿真通过" } });
    fireEvent.click(screen.getByText("人工授权发布"));

    await waitFor(() => {
      const created = state.calls.find(
        (call) => call.method === "POST" && call.url === "/api/v1/growth-automation/rules/rule-1/publish",
      );
      expect(created?.body).toMatchObject({ authorized: true, authorization_note: "运营确认仿真通过" });
    });
    expect(await screen.findByText(/发布成功：v1/)).toBeTruthy();
  });

  it("只读角色看不到发布操作但可见只读提示", async () => {
    loginAs("analyst");
    render(<GrowthAutomationPanel />);

    await waitFor(() => expect(screen.getByText("安全发布与历史")).toBeTruthy());
    fireEvent.click(screen.getByText("安全发布与历史"));
    await waitFor(() =>
      expect(screen.getByText("需要 content.publish 权限才能发起发布（后端仍强制校验）。")).toBeTruthy(),
    );
    expect(screen.queryByText("人工授权发布")).toBeNull();
  });

  it("仿真接口 403 时展示无权限提示", async () => {
    state.forbidden = true;
    render(<GrowthAutomationPanel />);

    await waitFor(() =>
      expect(screen.getByText("无权限访问增长执行自动化（需要 content.view 权限）")).toBeTruthy(),
    );
    expect(screen.queryByText("规则仿真")).toBeNull();
  });
});
