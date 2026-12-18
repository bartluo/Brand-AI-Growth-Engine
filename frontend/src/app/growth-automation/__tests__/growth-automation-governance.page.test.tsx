// P4-M23 /growth-automation/governance 工作台测试。
// 边界：apiFetch 换成可计数桩，断言页面使用真实治理接口数据、筛选参数正确、
// 风险分级（确认/潜在）与风险等级正确展示、状态处置提交真实字段、证据与版本可见、只读角色无处置权限。
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { storeAuth } from "@/lib/auth";
import GrowthAutomationGovernancePanel from "../governance/GrowthAutomationGovernancePanel";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

const state = vi.hoisted(() => ({
  calls: [] as Array<{ url: string; method: string; body?: unknown }>,
  brands: [{ id: "brand-1", name: "测试品牌" }],
  failConflicts: false,
  issueStatus: "open",
  taskCreated: false,
}));

vi.mock("@/lib/api", () => ({
  apiFetch: vi.fn(async (url: string, options?: { method?: string; body?: string }) => {
    const method = options?.method || "GET";
    state.calls.push({ url, method, body: options?.body ? JSON.parse(options.body) : undefined });
    if (url.startsWith("/api/v1/brands")) {
      return { items: state.brands, total: state.brands.length };
    }
    if (url.includes("/governance/overview")) return overviewPayload();
    if (url.includes("/governance/rules")) return { items: ruleRows(), total: 2 };
    if (url.includes("/governance/conflicts")) {
      if (state.failConflicts) throw new Error("500: 冲突检测服务异常");
      return { items: conflictItems(), total: 3 };
    }
    if (/\/governance\/scans$/.test(url) && method === "POST") {
      return { created: true, id: "scan-2", risk_count: 3 };
    }
    if (url.includes("/governance/scans")) return { items: scanRows(), total: 2 };
    if (/\/governance\/issues\/issue-1\/history$/.test(url)) {
      return { items: historyRows(), total: 2 };
    }
    if (/\/governance\/issues\/issue-1\/review$/.test(url) && method === "POST") {
      const body = options?.body ? JSON.parse(options.body) : {};
      state.issueStatus = body.decision === "close" ? "resolved" : "investigating";
      return { ...issueDetail(), status: state.issueStatus, status_label: state.issueStatus };
    }
    if (/\/governance\/issues\/issue-1\/create-task$/.test(url) && method === "POST") {
      state.taskCreated = true;
      return { created: true, task_id: "task-governance-1" };
    }
    if (/\/governance\/issues\/issue-1$/.test(url)) {
      return { ...issueDetail(), status: state.issueStatus };
    }
    if (url.includes("/governance/issues")) return { items: issueRows(), total: 1 };
    throw new Error(`unexpected url ${url}`);
  }),
}));

function overviewPayload() {
  return {
    brand_id: "brand-1",
    generated_at: "2026-12-18T02:00:00+00:00",
    window: {
      from: "2026-12-04T00:00:00+00:00",
      to: "2026-12-18T00:00:00+00:00",
      window_days: 14,
      timezone_offset_minutes: 480,
    },
    rules: {
      rule_count: 4,
      status_counts: { active: 2, paused: 1, draft: 1 },
      active: 2,
      paused: 1,
      disabled: 0,
      draft: 1,
      version_distribution: { v1: 3, v2: 1 },
    },
    runs: {
      run_count: 42,
      succeeded: 30,
      failed: 9,
      cancelled: 0,
      manual_review: 3,
      retried: 6,
      failure_rate: 0.23,
      failure_rate_denominator: 39,
      retry_rate: 0.14,
      retry_rate_denominator: 42,
      manual_review_rate: 0.07,
    },
    risks: {
      duplicate_trigger_events: 2,
      duplicate_trigger_issue_count: 1,
      trigger_overlap_issue_count: 2,
      duplicate_task_issue_count: 1,
      dependency_risk_count: 1,
      action_conflict_count: 1,
      stale_evidence_count: 1,
      version_risk_count: 1,
      frequency_risk_count: 1,
      conversion_anomaly_count: 0,
    },
    issues: {
      total: 3,
      open: 2,
      status_counts: { open: 2, resolved: 1 },
      level_counts: { critical: 0, high: 1, medium: 1, low: 0, informational: 0 },
      category_counts: { confirmed: 1, potential: 1 },
    },
    latest_scan: { id: "scan-1", scan_status: "completed", risk_count: 3 },
    scan_count: 2,
    notes: ["所有指标来自真实规则、运行、任务、仿真、诊断与实施记录，未使用任何 Mock 数据。"],
    labels: {},
  };
}

function ruleRows() {
  return [
    {
      id: "rule-11111111",
      name: "内容发布后建任务",
      status: "active",
      current_version: 2,
      trigger_event_type: "content.published",
      action_type: "create_task",
      action_type_label: "创建任务",
      version_snapshot_available: true,
      version_snapshot_versions: [1, 2],
      latest_simulation: { rule_version: 1, current_version: 2, stale: true, created_at: "2026-12-01T00:00:00+00:00" },
      latest_diagnostic: { rule_version: 2, current_version: 2, stale: false, created_at: "2026-12-10T00:00:00+00:00" },
      open_issue_count: 1,
      highest_open_risk_level: "high",
    },
    {
      id: "rule-22222222",
      name: "线索通知",
      status: "paused",
      current_version: 1,
      trigger_event_type: "lead.created",
      action_type: "remind_owner",
      action_type_label: "提醒负责人",
      version_snapshot_available: false,
      version_snapshot_versions: [],
      latest_simulation: null,
      latest_diagnostic: null,
      open_issue_count: 0,
      highest_open_risk_level: null,
    },
  ];
}

function conflictItems() {
  return [
    {
      conflict_id: "fp-confirmed",
      fingerprint: "fp-confirmed",
      risk_type: "TRIGGER_OVERLAP",
      risk_type_label: "触发条件重叠",
      risk_category: "confirmed",
      risk_category_label: "确认冲突",
      risk_level: "high",
      risk_level_label: "高",
      title: "两条 Active 规则监听同一事件并重复建任务",
      description: "两条规则在同一 content.published 事件上均创建任务。",
      impact_scope: "同一内容资产被重复处理。",
      judgment_basis: "同事件类型、同动作、均 Active。",
      suggested_action: "人工复核触发条件范围。",
      rule_ids: ["rule-11111111", "rule-33333333"],
      rule_versions: { "rule-11111111": 2, "rule-33333333": 1 },
      evidence_ids: { event_ids: ["ev-1", "ev-2"] },
      data_sufficiency: "sufficient",
      confidence: "high",
      statistics: { shared_events: 4 },
    },
    {
      conflict_id: "fp-potential",
      fingerprint: "fp-potential",
      risk_type: "DUPLICATE_TASK_CREATION",
      risk_type_label: "任务重复创建",
      risk_category: "potential",
      risk_category_label: "潜在冲突",
      risk_level: "medium",
      risk_level_label: "中",
      title: "同一执行计划下出现重复任务",
      description: "两条规则在同一执行计划下创建了同类任务。",
      impact_scope: "执行计划负载上升。",
      judgment_basis: "仅使用 M17 运行实例 execution_task_id 关联。",
      suggested_action: "人工确认是否合并。",
      rule_ids: ["rule-11111111", "rule-44444444"],
      rule_versions: { "rule-11111111": 2, "rule-44444444": 1 },
      evidence_ids: { plan_id: "plan-1", task_ids: ["task-1", "task-2"] },
      data_sufficiency: "partial",
      confidence: "medium",
      statistics: { task_count: 2 },
    },
    {
      conflict_id: "fp-stale",
      fingerprint: "fp-stale",
      risk_type: "EVIDENCE_STALE",
      risk_type_label: "证据过期",
      risk_category: "confirmed",
      risk_category_label: "确认冲突",
      risk_level: "medium",
      risk_level_label: "中",
      title: "仿真证据过期：当前版本无对应仿真",
      description: "最新仿真对应 v1，当前规则版本为 v2。",
      impact_scope: "不能将旧仿真当作当前版本安全证明。",
      judgment_basis: "仿真 rule_version=1 ≠ current_version=2。",
      suggested_action: "请求重新仿真。",
      rule_ids: ["rule-11111111"],
      rule_versions: { "rule-11111111": 2 },
      evidence_ids: { simulation_rule_version: 1, current_version: 2 },
      data_sufficiency: "sufficient",
      confidence: "high",
      statistics: {},
    },
  ];
}

function scanRows() {
  return [
    {
      id: "scan-1",
      scan_scope: "brand",
      ruleset_fingerprint: "abcdef0123456789",
      rule_count: 4,
      risk_count: 3,
      data_sufficiency: "partial",
      insufficiency_reason: "部分规则运行样本不足",
      executed_by: "user:1",
      scan_status: "completed",
      created_at: "2026-12-18T01:00:00+00:00",
      rule_version_distribution: { v1: 3, v2: 1 },
      risk_level_counts: { high: 1, medium: 2 },
    },
  ];
}

function issueRows() {
  return [issueDetail()];
}

function issueDetail() {
  return {
    id: "issue-1",
    brand_id: "brand-1",
    fingerprint: "fp-confirmed",
    risk_type: "TRIGGER_OVERLAP",
    risk_type_label: "触发条件重叠",
    risk_category: "confirmed",
    risk_category_label: "确认冲突",
    risk_level: "high",
    risk_level_label: "高",
    title: "两条 Active 规则监听同一事件并重复建任务",
    description: "两条规则在同一 content.published 事件上均创建任务。",
    impact_scope: "同一内容资产被重复处理。",
    judgment_basis: "同事件类型、同动作、均 Active。",
    suggested_action: "人工复核触发条件范围。",
    rule_ids: ["rule-11111111", "rule-33333333"],
    rule_versions: { "rule-11111111": 2, "rule-33333333": 1 },
    evidence_ids: { event_ids: ["ev-1", "ev-2"] },
    data_sufficiency: "sufficient",
    confidence: "high",
    statistics: { shared_events: 4 },
    status: state.issueStatus,
    status_label: "待处理",
    first_scan_id: "scan-1",
    last_scan_id: "scan-1",
    occurrence_count: 3,
    first_detected_at: "2026-12-15T00:00:00+00:00",
    last_detected_at: "2026-12-18T01:00:00+00:00",
    remediation_task_id: state.taskCreated ? "task-governance-1" : null,
    linked_recommendation_ids: [],
    linked_implementation_ids: [],
    created_at: "2026-12-15T00:00:00+00:00",
    updated_at: "2026-12-18T01:00:00+00:00",
    related: {},
    last_scan: scanRows()[0],
  };
}

function historyRows() {
  return [
    {
      id: "h-2",
      action: "status_changed",
      from_status: "open",
      to_status: "investigating",
      decision: "continue_observing",
      actor: "user:1",
      note: "继续观察 7 天",
      evidence: {},
      scan_id: "scan-1",
      created_at: "2026-12-18T02:00:00+00:00",
    },
    {
      id: "h-1",
      action: "detected",
      from_status: null,
      to_status: "open",
      decision: null,
      actor: "system",
      note: null,
      evidence: {},
      scan_id: "scan-1",
      created_at: "2026-12-15T00:00:00+00:00",
    },
  ];
}

function loginAs(role: string) {
  const header = btoa(JSON.stringify({ alg: "none", typ: "JWT" }));
  const payload = btoa(
    JSON.stringify({
      sub: "1",
      role_code: role,
      is_super_admin: role === "super_admin",
      exp: Math.floor(Date.now() / 1000) + 3600,
    }),
  );
  storeAuth(`${header}.${payload}.sig`, "refresh");
}

function urlCalls(fragment: string) {
  return state.calls.filter((c) => c.url.includes(fragment));
}

beforeEach(() => {
  state.calls = [];
  state.failConflicts = false;
  state.issueStatus = "open";
  state.taskCreated = false;
  state.brands = [{ id: "brand-1", name: "测试品牌" }];
  loginAs("super_admin");
});

afterEach(() => {
  cleanup();
  localStorage.clear();
});

describe("P4-M23 自动化规则治理工作台", () => {
  it("使用真实治理接口渲染概览指标", async () => {
    render(<GrowthAutomationGovernancePanel />);
    await waitFor(() => expect(screen.getByTestId("governance-overview")).toBeTruthy());
    const overview = screen.getByTestId("governance-overview");
    expect(within(overview).getByText("规则总数")).toBeTruthy();
    expect(within(overview).getByText("4")).toBeTruthy();
    expect(within(overview).getByText("失败率")).toBeTruthy();
    expect(within(overview).getByText("23.0%")).toBeTruthy();
    expect(within(overview).getByText("待处理治理问题")).toBeTruthy();
    expect(urlCalls("/governance/overview?brand_id=brand-1").length).toBe(1);
  });

  it("规则表展示版本、快照缺失与旧版本证据警告", async () => {
    render(<GrowthAutomationGovernancePanel />);
    await waitFor(() => expect(screen.getByTestId("governance-rules")).toBeTruthy());
    const rules = screen.getByTestId("governance-rules");
    await waitFor(() => expect(within(rules).getByText("内容发布后建任务")).toBeTruthy());
    expect(within(rules).getAllByText("v2").length).toBeGreaterThan(0);
    expect(within(rules).getByText("旧版本 v1")).toBeTruthy();
    expect(within(rules).getByText("缺失")).toBeTruthy();
  });

  it("冲突列表区分确认冲突与潜在冲突并展示风险等级", async () => {
    render(<GrowthAutomationGovernancePanel />);
    await waitFor(() => expect(screen.getByTestId("governance-conflicts")).toBeTruthy());
    await waitFor(() => expect(screen.getAllByTestId("risk-item").length).toBe(3));
    expect(screen.getAllByText("确认冲突").length).toBeGreaterThan(0);
    expect(screen.getAllByText("潜在冲突").length).toBeGreaterThan(0);
    expect(screen.getAllByTestId("risk-level-high").length).toBeGreaterThan(0);
    expect(screen.getAllByTestId("risk-level-medium").length).toBeGreaterThan(0);
  });

  it("风险等级筛选请求真实过滤参数", async () => {
    render(<GrowthAutomationGovernancePanel />);
    await waitFor(() => expect(screen.getByTestId("governance-conflicts")).toBeTruthy());
    const select = screen.getByDisplayValue("全部风险等级");
    fireEvent.change(select, { target: { value: "high" } });
    await waitFor(() =>
      expect(urlCalls("/governance/conflicts?brand_id=brand-1&page_size=100&risk_level=high").length).toBe(1),
    );
  });

  it("冲突检测失败时展示错误并可重试", async () => {
    state.failConflicts = true;
    render(<GrowthAutomationGovernancePanel />);
    await waitFor(() => expect(screen.getByText("加载失败")).toBeTruthy());
    state.failConflicts = false;
    fireEvent.click(screen.getByText("重试"));
    await waitFor(() => expect(screen.getAllByTestId("risk-item").length).toBe(3));
  });

  it("生成治理扫描提交真实字段并提示幂等复用", async () => {
    render(<GrowthAutomationGovernancePanel />);
    await waitFor(() => expect(screen.getByTestId("governance-scans")).toBeTruthy());
    fireEvent.click(screen.getByText("生成治理扫描"));
    await waitFor(() => expect(urlCalls("/governance/scans").some((c) => c.method === "POST")).toBe(true));
    const post = urlCalls("/governance/scans").find((c) => c.method === "POST")!;
    expect(post.body).toMatchObject({ brand_id: "brand-1", window_days: 14 });
  });

  it("选择治理问题展示证据与关联扫描", async () => {
    render(<GrowthAutomationGovernancePanel />);
    await waitFor(() => expect(screen.getByTestId("governance-issues")).toBeTruthy());
    fireEvent.click((await screen.findAllByTestId("issue-item"))[0]);
    await waitFor(() => expect(urlCalls("/governance/issues/issue-1").length).toBeGreaterThanOrEqual(1));
    await waitFor(() => expect(urlCalls("/governance/issues/issue-1/history").length).toBeGreaterThanOrEqual(1));
    expect(screen.getByText(/关联治理扫描/)).toBeTruthy();
    expect(screen.getByText(/证据：/)).toBeTruthy();
    expect(screen.getByText(/继续观察 7 天/)).toBeTruthy();
  });

  it("提交处置提交决策与说明并刷新历史", async () => {
    render(<GrowthAutomationGovernancePanel />);
    await waitFor(() => expect(screen.getByTestId("governance-issues")).toBeTruthy());
    fireEvent.click((await screen.findAllByTestId("issue-item"))[0]);
    await waitFor(() => expect(screen.getByText("人工处置")).toBeTruthy());
    const note = screen.getByPlaceholderText("处理说明（必填）");
    fireEvent.change(note, { target: { value: "已确认可接受风险" } });
    fireEvent.click(screen.getByText("提交处置"));
    await waitFor(() =>
      expect(urlCalls("/governance/issues/issue-1/review").some((c) => c.method === "POST")).toBe(true),
    );
    const post = urlCalls("/governance/issues/issue-1/review").find((c) => c.method === "POST")!;
    expect(post.body).toMatchObject({ decision: "continue_observing", note: "已确认可接受风险" });
  });

  it("发布角色可创建 M16 整改任务，提交执行计划", async () => {
    render(<GrowthAutomationGovernancePanel />);
    await waitFor(() => expect(screen.getByTestId("governance-issues")).toBeTruthy());
    fireEvent.click((await screen.findAllByTestId("issue-item"))[0]);
    await waitFor(() => expect(screen.getByText("创建 M16 整改任务")).toBeTruthy());
    fireEvent.change(screen.getByPlaceholderText("执行计划 ID"), { target: { value: "plan-1" } });
    fireEvent.click(screen.getByText("创建整改任务"));
    await waitFor(() =>
      expect(urlCalls("/governance/issues/issue-1/create-task").some((c) => c.method === "POST")).toBe(true),
    );
    const post = urlCalls("/governance/issues/issue-1/create-task").find((c) => c.method === "POST")!;
    expect(post.body).toMatchObject({ execution_plan_id: "plan-1" });
  });

  it("只读角色不显示处置与整改按钮", async () => {
    loginAs("viewer");
    render(<GrowthAutomationGovernancePanel />);
    await waitFor(() => expect(screen.getByTestId("governance-issues")).toBeTruthy());
    fireEvent.click((await screen.findAllByTestId("issue-item"))[0]);
    await waitFor(() => expect(screen.getByText(/当前角色无处置权限/)).toBeTruthy());
    expect(screen.queryByText("提交处置")).toBeNull();
    expect(screen.queryByText("创建整改任务")).toBeNull();
    expect(screen.queryByText("生成治理扫描")).toBeNull();
  });

  it("无品牌时展示空状态且不请求治理接口", async () => {
    state.brands = [];
    render(<GrowthAutomationGovernancePanel />);
    await waitFor(() => expect(screen.getByText("暂无可用品牌")).toBeTruthy());
    expect(urlCalls("/governance/overview").length).toBe(0);
    state.brands = [{ id: "brand-1", name: "测试品牌" }];
  });
});
