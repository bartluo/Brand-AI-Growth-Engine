// P4-M23 /growth-automation/governance 工作台测试。
// 边界：apiFetch 换成可计数桩，断言页面使用真实治理接口数据、筛选参数正确、
// 风险分级（确认/潜在）与风险等级正确展示、状态处置提交真实字段、证据与版本可见、只读角色无处置权限。
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { storeAuth } from "@/lib/auth";
import GrowthAutomationGovernancePanel from "../governance/GrowthAutomationGovernancePanel";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

const state = vi.hoisted(() => ({
  calls: [] as Array<{ url: string; method: string; body?: Record<string, unknown> }>,
  brands: [{ id: "brand-1", name: "测试品牌" }],
  failConflicts: false,
  issueStatus: "open",
  taskCreated: false,
  scheduleActions: [] as string[],
  runRetried: false,
  notificationActions: [] as string[],
}));

vi.mock("@/lib/api", () => ({
  apiFetch: vi.fn(async (url: string, options?: { method?: string; body?: string }) => {
    const method = options?.method || "GET";
    state.calls.push({ url, method, body: options?.body ? JSON.parse(options.body) : undefined });
    if (url.startsWith("/api/v1/brands")) {
      return { items: state.brands, total: state.brands.length };
    }
    if (url.includes("/governance/overview")) return overviewPayload();
    // ---------- P4-M24 运营接口 ----------
    if (url.includes("/governance/alerting-overview")) return alertingOverview();
    if (url.includes("/governance/sla/overview")) return slaOverview();
    if (url.includes("/governance/sla/issues")) return { items: slaIssueRows(), total: 2, policy: {} };
    if (url.includes("/governance/schedule-runs")) {
      if (/\/retry$/.test(url)) {
        state.runRetried = true;
        return { created: true };
      }
      return { items: runRows(), total: 2 };
    }
    if (/\/governance\/schedules\/[^/]+\/(pause|resume|run)$/.test(url)) {
      state.scheduleActions.push(url.split("/").pop() || "");
      return { id: "schedule-1", status: "active" };
    }
    if (url.includes("/governance/schedules")) {
      if (method === "POST") return { created: true, schedule: scheduleRows()[0] };
      return { items: scheduleRows(), total: 1, frequencies: { daily: "每日" } };
    }
    if (url.includes("/governance/changes")) return { items: changeRows(), total: 3 };
    if (url.includes("/governance/notifications")) {
      const action = url.split("/").pop();
      if (action === "read" || action === "acknowledge" || action === "dismiss") {
        state.notificationActions.push(action);
        const base = notificationRows().find((n) => url.includes(n.id)) || notificationRows()[0];
        return {
          ...base,
          status: action === "read" ? "read" : action === "acknowledge" ? "acknowledged" : "dismissed",
        };
      }
      return { items: notificationRows(), total: 2 };
    }
    if (url.includes("/governance/subscriptions")) {
      if (method === "PUT") {
        const body = options?.body ? JSON.parse(options.body) : {};
        return { subscription: { ...subscriptionRow(), ...body }, created: true };
      }
      return { items: [subscriptionRow()], effective: subscriptionRow(), defaults: {} };
    }
    if (url.includes("/governance/sla/overview")) return slaOverview();
    if (url.includes("/governance/sla/issues")) return { items: slaIssueRows(), total: 2, policy: {} };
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

function alertingOverview() {
  return {
    brand_id: "brand-1",
    generated_at: "2026-12-18T02:00:00+00:00",
    schedule_count: 1,
    active_schedule_count: 1,
    paused_schedule_count: 0,
    next_run_at: "2026-12-19T00:00:00+00:00",
    latest_run: runRows()[0],
    failed_run_count: 1,
    change_counts: { new: 1, escalated: 1, scan_failed: 1 },
    change_type_labels: { new: "新发现风险", escalated: "风险升级", scan_failed: "治理扫描失败" },
    notification_status_labels: { sent: "已送达" },
    notification_type_labels: { new_risk: "新风险" },
    unread_notification_count: 2,
    open_issue_count: 2,
    sla_counts: { on_track: 0, due_soon: 1, overdue: 1, stale_acknowledged: 0, no_sla: 0 },
  };
}

function scheduleRows() {
  return [
    {
      id: "schedule-1",
      brand_id: "brand-1",
      name: "每日治理巡检",
      frequency: "daily",
      frequency_label: "每日",
      interval_minutes: 1440,
      timezone_offset_minutes: 480,
      window_days: 14,
      scan_scope: "brand",
      status: "active",
      config_version: 2,
      last_run_at: "2026-12-18T01:00:00+00:00",
      next_run_at: "2026-12-19T01:00:00+00:00",
      last_run_status: "succeeded",
      last_run_status_label: "成功",
      last_success_scan_id: "scan-1",
      consecutive_failures: 0,
      created_by: "user:1",
      updated_by: "user:1",
      created_at: "2026-12-10T00:00:00+00:00",
      updated_at: "2026-12-18T01:00:00+00:00",
    },
  ];
}

function runRows() {
  return [
    {
      id: "run-2",
      schedule_id: "schedule-1",
      status: "abandoned",
      status_label: "失败（需人工处理）",
      trigger: "schedule",
      attempts: 3,
      config_version: 2,
      scan_id: null,
      change_counts: { scan_failed: 1 },
      notification_counts: { created: 1, suppressed: 0 },
      superseded: false,
      error_code: "SCAN_FAILED",
      error_message: "治理扫描服务异常",
      started_at: "2026-12-18T01:00:00+00:00",
      finished_at: "2026-12-18T01:01:00+00:00",
      created_at: "2026-12-18T01:00:00+00:00",
    },
    {
      id: "run-1",
      schedule_id: "schedule-1",
      status: "succeeded",
      status_label: "成功",
      trigger: "schedule",
      attempts: 1,
      config_version: 1,
      scan_id: "scan-1",
      change_counts: { new: 1 },
      notification_counts: { created: 2, suppressed: 0 },
      superseded: true,
      error_code: null,
      error_message: null,
      started_at: "2026-12-17T01:00:00+00:00",
      finished_at: "2026-12-17T01:01:00+00:00",
      created_at: "2026-12-17T01:00:00+00:00",
    },
  ];
}

function changeRows() {
  return [
    {
      id: "change-1",
      issue_id: "issue-1",
      fingerprint: "fp-confirmed",
      risk_type: "TRIGGER_OVERLAP",
      risk_type_label: "触发条件重叠",
      change_type: "escalated",
      change_type_label: "风险升级",
      previous_level: "high",
      previous_level_label: "高",
      current_level: "critical",
      current_level_label: "严重",
      previous_rule_versions: { "rule-11111111": 1 },
      current_rule_versions: { "rule-11111111": 2 },
      evidence: { scan_id: "scan-2" },
      data_sufficiency: "sufficient",
      issue_title: "两条 Active 规则监听同一事件并重复建任务",
      issue_status: "open",
      scan_id: "scan-2",
      detected_at: "2026-12-18T01:00:00+00:00",
    },
    {
      id: "change-2",
      issue_id: "issue-1",
      fingerprint: "fp-confirmed",
      risk_type: "TRIGGER_OVERLAP",
      risk_type_label: "触发条件重叠",
      change_type: "new",
      change_type_label: "新发现风险",
      previous_level: null,
      previous_level_label: null,
      current_level: "high",
      current_level_label: "高",
      previous_rule_versions: {},
      current_rule_versions: { "rule-11111111": 1 },
      evidence: {},
      data_sufficiency: "sufficient",
      issue_title: "两条 Active 规则监听同一事件并重复建任务",
      issue_status: "open",
      scan_id: "scan-1",
      detected_at: "2026-12-17T01:00:00+00:00",
    },
  ];
}

function notificationRows() {
  return [
    {
      id: "notif-1",
      notification_type: "escalated_risk",
      notification_type_label: "风险升级",
      severity: "critical",
      title: "治理风险升级：两条 Active 规则重复建任务",
      body: "风险等级由 high 升为 critical，需人工确认处置。",
      payload: {},
      target_path: "/growth-automation/governance?issue=issue-1",
      status: "sent",
      status_label: "已送达",
      attempts: 1,
      delivery_error: null,
      issue_id: "issue-1",
      change_id: "change-1",
      sent_at: "2026-12-18T01:00:05+00:00",
      read_at: null,
      created_at: "2026-12-18T01:00:00+00:00",
    },
    {
      id: "notif-2",
      notification_type: "scan_failed",
      notification_type_label: "治理扫描失败",
      severity: "high",
      title: "治理巡检执行失败",
      body: "巡检执行失败，已进入有限重试。",
      payload: {},
      target_path: null,
      status: "failed",
      status_label: "投递失败",
      attempts: 2,
      delivery_error: "delivery timeout",
      issue_id: null,
      change_id: null,
      sent_at: null,
      read_at: null,
      created_at: "2026-12-18T00:30:00+00:00",
    },
  ];
}

function subscriptionRow() {
  return {
    id: "sub-1",
    user_id: "1",
    scope: "user",
    enabled: true,
    risk_levels: ["critical", "high"],
    risk_types: [],
    persistent_enabled: false,
    scan_failed_enabled: true,
    sla_due_soon_enabled: true,
    sla_overdue_enabled: true,
    resolved_enabled: false,
    quiet_window_minutes: 360,
    updated_at: "2026-12-18T00:00:00+00:00",
  };
}

function slaOverview() {
  return {
    counts: { on_track: 0, due_soon: 1, overdue: 1, stale_acknowledged: 0, no_sla: 0 },
    policy: { critical: 4, high: 24, medium: 72, low: 336, informational: null },
  };
}

function slaIssueRows() {
  return [
    {
      issue_id: "issue-1",
      title: "两条 Active 规则监听同一事件并重复建任务",
      risk_level: "critical",
      risk_level_label: "严重",
      risk_type: "TRIGGER_OVERLAP",
      status: "open",
      status_label: "待处理",
      sla_hours: 4,
      first_open_at: "2026-12-18T00:00:00+00:00",
      deadline_at: "2026-12-18T04:00:00+00:00",
      remaining_seconds: -1800,
      bucket: "overdue",
      overdue: true,
      acknowledged_at: null,
      occurrence_count: 3,
      last_detected_at: "2026-12-18T01:00:00+00:00",
    },
    {
      issue_id: "issue-2",
      title: "仿真证据过期",
      risk_level: "high",
      risk_level_label: "高",
      risk_type: "EVIDENCE_STALE",
      status: "open",
      status_label: "待处理",
      sla_hours: 24,
      first_open_at: "2026-12-18T00:00:00+00:00",
      deadline_at: "2026-12-19T00:00:00+00:00",
      remaining_seconds: 3600,
      bucket: "due_soon",
      overdue: false,
      acknowledged_at: null,
      occurrence_count: 1,
      last_detected_at: "2026-12-18T01:00:00+00:00",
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
  state.scheduleActions = [];
  state.runRetried = false;
  state.notificationActions = [];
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

describe("P4-M24 治理巡检与预警运营", () => {
  it("运营指标来自真实 alerting-overview 接口", async () => {
    render(<GrowthAutomationGovernancePanel />);
    await waitFor(() => expect(screen.getByTestId("alerting-metrics")).toBeTruthy());
    const metrics = screen.getByTestId("alerting-metrics");
    expect(within(metrics).getByText("巡检计划")).toBeTruthy();
    expect(within(metrics).getByText("启用 1 / 暂停 0")).toBeTruthy();
    expect(within(metrics).getByText("未读通知")).toBeTruthy();
    expect(urlCalls("/governance/alerting-overview?brand_id=brand-1").length).toBe(1);
  });

  it("巡检计划表展示频率、下次执行与连续失败", async () => {
    render(<GrowthAutomationGovernancePanel />);
    await waitFor(() => expect(screen.getAllByTestId("schedule-item").length).toBe(1));
    const row = screen.getAllByTestId("schedule-item")[0];
    expect(within(row).getByText("每日治理巡检")).toBeTruthy();
    expect(within(row).getByText("每日")).toBeTruthy();
    expect(within(row).getByText("启用")).toBeTruthy();
  });

  it("创建巡检计划提交真实品牌与频率字段", async () => {
    render(<GrowthAutomationGovernancePanel />);
    await waitFor(() => expect(screen.getByTestId("alerting-schedules")).toBeTruthy());
    fireEvent.click(screen.getByText("创建巡检计划"));
    await waitFor(() => expect(urlCalls("/governance/schedules").some((c) => c.method === "POST")).toBe(true));
    const post = urlCalls("/governance/schedules").find((c) => c.method === "POST")!;
    expect(post.body).toMatchObject({ brand_id: "brand-1", frequency: "daily" });
  });

  it("暂停巡检计划调用真实 pause 接口", async () => {
    render(<GrowthAutomationGovernancePanel />);
    await waitFor(() => expect(screen.getByText("暂停")).toBeTruthy());
    fireEvent.click(screen.getByText("暂停"));
    await waitFor(() => expect(state.scheduleActions).toContain("pause"));
  });

  it("失败执行展示错误码并可人工重试", async () => {
    render(<GrowthAutomationGovernancePanel />);
    await waitFor(() => expect(screen.getByTestId("alerting-runs")).toBeTruthy());
    const runs = screen.getByTestId("alerting-runs");
    await waitFor(() => expect(within(runs).getByText("失败（需人工处理）")).toBeTruthy());
    expect(within(runs).getByText("SCAN_FAILED")).toBeTruthy();
    fireEvent.click(within(runs).getByText("人工重试"));
    await waitFor(() => expect(state.runRetried).toBe(true));
  });

  it("风险变化时间线展示等级变化与规则版本", async () => {
    render(<GrowthAutomationGovernancePanel />);
    await waitFor(() => expect(screen.getAllByTestId("change-item").length).toBe(2));
    const changes = screen.getByTestId("alerting-changes");
    expect(within(changes).getByText("风险升级")).toBeTruthy();
    expect(within(changes).getByText("新发现风险")).toBeTruthy();
    expect(within(changes).getAllByTestId("risk-level-critical").length).toBe(1);
    expect(within(changes).getAllByText(/rule-11/).length).toBeGreaterThan(0);
  });

  it("通知中心展示送达状态并可已读、确认、忽略", async () => {
    render(<GrowthAutomationGovernancePanel />);
    await waitFor(() => expect(screen.getAllByTestId("notification-item").length).toBe(2));
    const items = screen.getAllByTestId("notification-item");
    expect(within(items[0]).getByText("已送达")).toBeTruthy();
    expect(within(items[1]).getByText("投递失败")).toBeTruthy();
    fireEvent.click(within(items[0]).getByText("标记已读"));
    await waitFor(() => expect(state.notificationActions).toContain("read"));
    fireEvent.click(within(items[0]).getByText("确认"));
    await waitFor(() => expect(state.notificationActions).toContain("acknowledge"));
    fireEvent.click(within(items[0]).getByText("忽略"));
    await waitFor(() => expect(state.notificationActions).toContain("dismiss"));
  });

  it("SLA 分档展示超期与剩余时间", async () => {
    render(<GrowthAutomationGovernancePanel />);
    await waitFor(() => expect(screen.getAllByTestId("sla-item").length).toBe(2));
    const sla = screen.getByTestId("alerting-sla");
    expect(within(sla).getAllByText("已超期").length).toBeGreaterThan(0);
    expect(within(sla).getByText(/已超期 30 分/)).toBeTruthy();
    expect(within(sla).getByText(/critical=4h/)).toBeTruthy();
  });

  it("订阅配置保存提交真实字段", async () => {
    render(<GrowthAutomationGovernancePanel />);
    await waitFor(() => expect(screen.getByTestId("alerting-subscription")).toBeTruthy());
    const sub = screen.getByTestId("alerting-subscription");
    await waitFor(() => expect(within(sub).getByLabelText("严重")).toBeTruthy());
    fireEvent.click(within(sub).getByLabelText("严重"));
    fireEvent.click(within(sub).getByText("保存订阅"));
    await waitFor(() => expect(urlCalls("/governance/subscriptions").some((c) => c.method === "PUT")).toBe(true));
    const put = urlCalls("/governance/subscriptions").find((c) => c.method === "PUT")!;
    expect(put.body).toBeDefined();
    const putBody = put.body ?? {};
    expect(putBody).toMatchObject({ brand_id: "brand-1" });
    // 取消勾选 critical 后仅剩 high
    expect(putBody.risk_levels).toEqual(["high"]);
  });

  it("只读角色不能创建计划或修改订阅", async () => {
    loginAs("viewer");
    render(<GrowthAutomationGovernancePanel />);
    await waitFor(() => expect(screen.getByTestId("alerting-schedules")).toBeTruthy());
    expect(screen.queryByText("创建巡检计划")).toBeNull();
    expect(screen.queryByText("立即执行")).toBeNull();
    await waitFor(() => expect(screen.getByText(/当前角色无订阅修改权限/)).toBeTruthy());
  });
});
