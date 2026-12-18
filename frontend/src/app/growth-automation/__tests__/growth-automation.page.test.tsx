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
  failAnalytics: false,
  forbidAnalytics: false,
  failDiagnostics: false,
  forbidDiagnostics: false,
  reviewed: false,
  acceptedRecommendations: false,
  forbidOptimization: false,
  optimization: null as null | {
    implementation: Record<string, unknown>;
    comparisons: Array<Record<string, unknown>>;
    decisions: Array<Record<string, unknown>>;
  },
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
    if (url.includes("/api/v1/growth-automation/diagnostics/overview")) {
      if (state.forbidDiagnostics) throw new Error("403: 无权访问该品牌");
      if (state.failDiagnostics) throw new Error("500: 诊断服务异常");
      return diagnosticsOverviewPayload();
    }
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
    if (/\/api\/v1\/growth-automation\/diagnostics\//.test(url)) {
      if (state.forbidDiagnostics) throw new Error("403: 无权访问该品牌");
      if (state.failDiagnostics) throw new Error("500: 诊断服务异常");
      if (/\/diagnostics\/overview/.test(url)) return diagnosticsOverviewPayload();
      if (/\/diagnostics\/(implementations|recommendations\/reco-1\/implementations)/.test(url)) {
        if (state.forbidOptimization) throw new Error("403: 无权访问该品牌");
        const current = state.optimization ?? defaultOptimizationState();
        const impl = current.implementation;
        if (method === "POST" && /\/implementations\/impl-1\/start-review$/.test(url)) {
          impl.implementation_status = "observing";
          impl.implementation_status_label = "观察中";
          return implementationDetailPayload(current);
        }
        if (method === "POST" && /\/implementations\/impl-1\/comparisons$/.test(url)) {
          const created = current.comparisons.length === 0;
          if (created) {
            current.comparisons.push(comparisonPayload());
            impl.implementation_status = "reviewed";
            impl.implementation_status_label = "已复盘";
          }
          return {
            created,
            comparison: current.comparisons[current.comparisons.length - 1],
            implementation_status: impl.implementation_status,
            implementation_status_label: impl.implementation_status_label,
          };
        }
        if (method === "POST" && /\/implementations\/impl-1\/reviews$/.test(url)) {
          const body = options?.body ? JSON.parse(options.body) : {};
          const latest = current.comparisons[current.comparisons.length - 1];
          const fromStatus = latest ? (latest.comparison_status as string) : null;
          if (body.target_status && latest && body.target_status !== fromStatus) {
            latest.comparison_status = body.target_status;
            latest.comparison_status_label = comparisonStatusLabel(body.target_status);
          }
          current.decisions.unshift({
            id: `decision-${current.decisions.length + 1}`,
            implementation_id: "impl-1",
            comparison_id: latest ? latest.id : null,
            brand_id: "brand-1",
            from_status: fromStatus,
            from_status_label: fromStatus ? comparisonStatusLabel(fromStatus) : null,
            to_status: latest ? (latest.comparison_status as string) : impl.implementation_status,
            to_status_label: latest ? comparisonStatusLabel(latest.comparison_status as string) : "—",
            decision: body.decision,
            decision_label: body.decision,
            actor: "user:1",
            note: body.note,
            evidence: body.evidence ?? {},
            created_at: "2026-12-17T03:00:00+00:00",
          });
          return implementationDetailPayload(current);
        }
        if (/\/implementations\/impl-1\/history$/.test(url)) {
          return { items: implementationHistoryRows(current), total: 3 };
        }
        if (/\/implementations\/impl-1$/.test(url)) {
          return implementationDetailPayload(current);
        }
        if (method === "POST" && /\/recommendations\/reco-1\/implementations$/.test(url)) {
          return {
            ...implementationDetailPayload(current),
            created: true,
          };
        }
        return {
          items: [impl],
          total: 1,
          page: 1,
          page_size: 50,
          status_labels: { pending_verification: "待核实", verified: "已核实", observing: "观察中", reviewed: "已复盘" },
          decision_labels: { keep: "保留", observe: "继续观察", rollback: "回退", reject: "不接受" },
          comparison_status_labels: {},
        };
      }
      if (/\/diagnostics\/recommendations\/reco-1\/review/.test(url)) {
        state.reviewed = true;
        return recommendationDetailPayload({ status: "accepted", status_label: "已接受" });
      }
      if (/\/diagnostics\/recommendations\/reco-1(\?|$)/.test(url)) {
        return state.reviewed
          ? recommendationDetailPayload({ status: "accepted", status_label: "已接受" })
          : recommendationDetailPayload();
      }
      if (/\/diagnostics\/recommendations/.test(url)) {
        return diagnosticsRecommendationsPayload(
          state.acceptedRecommendations
            ? {
                items: [
                  recommendationRow({ status: "accepted", status_label: "已接受" }),
                  recommendationRow({ id: "reco-2", title: "扩大运行样本", status: "pending_review" }),
                ],
              }
            : {},
        );
      }
      if (/\/diagnostics\/rules\/rule-1\/diagnose/.test(url)) {
        return { diagnostics_created: 0, diagnostics_skipped_idempotent: 4, recommendations_created: 0 };
      }
      if (/\/diagnostics\/rules\/rule-1(\?|$)/.test(url)) return diagnosticsRuleDetailPayload();
      if (/\/diagnostics\/rules(\?|$)/.test(url)) return diagnosticsRulesPayload();
    }
    if (/\/api\/v1\/growth-automation\/analytics\//.test(url)) {
      if (state.failAnalytics) throw new Error("500: 统计服务异常");
      if (state.forbidAnalytics) throw new Error("403: 无权访问该品牌");
      if (/\/analytics\/overview/.test(url)) return analyticsOverviewPayload();
      if (/\/analytics\/rules/.test(url)) return analyticsRulesPayload();
      if (/\/analytics\/failures/.test(url)) {
        if (url.includes("failure_kind=action_failed")) {
          return analyticsFailuresPayload({ items: [] });
        }
        if (url.includes("rule_ids=rule-1")) {
          return analyticsFailuresPayload({
            items: [],
            filters: { rule_ids: ["rule-1"], failure_kind: null },
            unavailable_reasons: [
              {
                metric: "event_level_failures",
                reason:
                  "规则筛选下无法计算事件级失败：EVENT_SKIPPED / EVENT_DELIVERY_FAILED 属于品牌级事件，现有数据模型没有事件到规则的可靠归属字段，因此已从规则筛选结果中排除。",
              },
            ],
          });
        }
        return analyticsFailuresPayload();
      }
      if (/\/analytics\/task-conversion/.test(url)) return analyticsConversionPayload();
      if (/\/analytics\/conversions\/overview/.test(url)) return conversionOverviewPayload();
      if (/\/analytics\/conversions\/rules/.test(url)) return conversionRulesPayload();
      if (/\/analytics\/conversions\/trends/.test(url)) return conversionTrendsPayload("day");
      if (/\/analytics\/conversions\/evidence/.test(url)) return conversionEvidencePayload();
      if (/\/analytics\/conversions\/unattributed/.test(url)) return conversionUnattributedPayload();
      if (/\/analytics\/conversions\/links\/build/.test(url)) return { results: [] };
      if (/\/analytics\/trends/.test(url)) {
        const granularity = /granularity=month/.test(url) ? "month" : /granularity=week/.test(url) ? "week" : "day";
        return analyticsTrendsPayload(granularity);
      }
      if (/\/analytics\/anomalies/.test(url)) return analyticsAnomaliesPayload();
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

// ---- P4-M19 运营分析桩数据（字段与后端 analytics 响应严格一致）----
const ANALYTICS_WINDOW = {
  from: "2026-11-16T16:00:00+00:00",
  to: "2026-12-16T16:00:00+00:00",
  timezone_offset_minutes: 480,
};

function analyticsOverviewPayload() {
  return {
    brand_id: "brand-1",
    generated_at: "2026-12-16T02:00:00+00:00",
    window: ANALYTICS_WINDOW,
    rules: { rule_count: 2, status_counts: { active: 1, paused: 1 } },
    events: {
      event_total: 9,
      status_counts: { processed: 6, skipped: 2, failed: 1 },
      processed: 6,
      skipped: 2,
      failed: 1,
      expired: 0,
      pending: 0,
    },
    rule_matches: { match_total: 7, definition: "命中规则的运行实例数（每条规则一个实例）" },
    runs: {
      run_total: 7,
      status_counts: { succeeded: 4, failed: 2, manual_review: 1 },
      succeeded: 4,
      failed: 2,
      manual_review: 1,
      cancelled: 0,
      completed: 6,
      success_rate: 4 / 6,
      failure_rate: 2 / 6,
      in_flight: 0,
    },
    retries: { retry_total: 3, retried_runs: 2, avg_retry_per_run: 3 / 7 },
    manual_review: { manual_review_runs: 1, manual_review_events: 1, manual_review_total: 1 },
    receipts: { receipt_total: 5, success: 4, failed: 1 },
    tasks: {
      task_total: 4,
      status_counts: { pending: 1, in_progress: 1, completed: 2 },
      pending: 1,
      in_progress: 1,
      open: 2,
      completed: 2,
      cancelled: 0,
      completion_rate: 1,
      unattributed: 1,
    },
    pauses: { global: 0, brand: 0, rule: 1 },
    unavailable_reasons: [{ metric: "events.by_rule", reason: "事件不归属规则，无法按规则拆分" }],
    notes: ["统计为只读查询，不修改任何运行记录"],
  };
}

function analyticsRulesPayload() {
  return {
    items: [
      {
        rule_id: "rule-1",
        rule_name: "决策通过→创建任务",
        current_version: 2,
        status: "active",
        trigger_event_type: "decision.approved",
        action_type: "create_task",
        event_count: 6,
        match_count: 5,
        match_rate: 5 / 6,
        run_total: 5,
        succeeded: 3,
        failed: 2,
        manual_review: 1,
        cancelled: 0,
        completed_runs: 5,
        success_rate: 3 / 5,
        failure_rate: 2 / 5,
        retried_runs: 1,
        retry_total: 2,
        task_total: 3,
        task_completed: 2,
        task_completion_rate: 2 / 3,
        last_run_at: "2026-12-15T03:00:00+00:00",
      },
      {
        rule_id: "rule-2",
        rule_name: "从未触发的规则",
        current_version: 1,
        status: "paused",
        trigger_event_type: "content.published",
        action_type: "send_notification",
        event_count: 0,
        match_count: 0,
        match_rate: null,
        run_total: 0,
        succeeded: 0,
        failed: 0,
        manual_review: 0,
        cancelled: 0,
        completed_runs: 0,
        success_rate: null,
        failure_rate: null,
        retried_runs: 0,
        retry_total: 0,
        task_total: 0,
        task_completed: 0,
        task_completion_rate: null,
        last_run_at: null,
      },
    ],
    total: 2,
    page: 1,
    page_size: 50,
    window: ANALYTICS_WINDOW,
    definitions: { match_rate: "匹配次数 / 有效规则评估次数" },
  };
}

function analyticsFailuresPayload(overrides: Record<string, unknown> = {}) {
  return {
    items: [
      {
        failure_code: "ACTION:create_task",
        failure_class: "business",
        failure_kind: "action_failed",
        reason: "动作执行被业务规则拒绝",
        rule_count: 1,
        run_count: 2,
        retry_total: 2,
        manual_review_count: 1,
        manual_review: true,
        last_occurred_at: "2026-12-15T03:00:00+00:00",
      },
      {
        failure_code: "EVENT_SKIPPED",
        failure_class: null,
        failure_kind: "business_mismatch",
        reason: "事件未命中任何规则",
        rule_count: null,
        run_count: 0,
        event_count: 2,
        retry_total: 0,
        manual_review_count: 0,
        manual_review: false,
        last_occurred_at: "2026-12-14T03:00:00+00:00",
      },
    ],
    failure_kind_counts: { action_failed: 2, business_mismatch: 2 },
    failure_kind_labels: {
      action_failed: "动作执行失败",
      business_mismatch: "业务条件不匹配",
    },
    window: ANALYTICS_WINDOW,
    filters: { rule_ids: [], failure_kind: null },
    unavailable_reasons: [],
    notes: [],
    ...overrides,
  };
}

function analyticsConversionPayload() {
  return {
    summary: {
      run_total: 5,
      runs_with_plan: 3,
      runs_with_task: 3,
      task_total: 3,
      status_counts: { pending: 1, completed: 2 },
      status_labels: { pending: "待处理", completed: "已完成" },
      pending: 1,
      in_progress: 0,
      blocked: 0,
      review_required: 0,
      open: 1,
      completed: 2,
      cancelled: 0,
      completion_rate: 1,
      avg_duration_seconds: 1800,
      duration_sample_size: 2,
    },
    items: [
      {
        task_id: "task-1",
        task_title: "自动化：发布内容",
        task_type: "content_publish",
        task_status: "completed",
        task_status_label: "已完成",
        owner_user_id: "user-9",
        plan_id: "plan-1",
        run_id: "run-1",
        external_reference: "auto:run-1:task",
        attribution: "external_reference",
        created_at: "2026-12-15T01:00:00+00:00",
        completed_at: "2026-12-15T02:00:00+00:00",
        duration_seconds: 3600,
      },
    ],
    total: 1,
    page: 1,
    page_size: 50,
    unattributed: {
      task_count: 1,
      items: [{ external_reference: "legacy:manual-import", task_count: 1 }],
      note: "外部引用不是 auto:<run_id> 格式，无法可靠归因",
    },
    window: ANALYTICS_WINDOW,
    notes: [],
  };
}

function analyticsTrendsPayload(granularity: string) {
  return {
    granularity,
    buckets: [
      {
        bucket: "2026-12-14",
        label: "2026-12-14",
        event_total: 3,
        event_processed: 2,
        event_skipped: 1,
        run_total: 2,
        run_succeeded: 1,
        run_failed: 1,
        run_cancelled: 0,
        run_manual_review: 0,
        completed_runs: 2,
        success_rate: 0.5,
        failure_rate: 0.5,
        retry_total: 1,
        task_total: 1,
        task_completed: 0,
        task_completion_rate: null,
        anomaly_count: 1,
        has_data: true,
      },
      {
        bucket: "2026-12-15",
        label: "2026-12-15",
        event_total: 0,
        event_processed: 0,
        event_skipped: 0,
        run_total: 0,
        run_succeeded: 0,
        run_failed: 0,
        run_cancelled: 0,
        run_manual_review: 0,
        completed_runs: 0,
        success_rate: null,
        failure_rate: null,
        retry_total: 0,
        task_total: 0,
        task_completed: 0,
        task_completion_rate: null,
        anomaly_count: 0,
        has_data: false,
      },
    ],
    bucket_count: 2,
    empty_bucket_count: 1,
    totals: {
      event_total: 3,
      run_total: 2,
      run_succeeded: 1,
      run_failed: 1,
      run_manual_review: 0,
      retry_total: 1,
      task_total: 1,
      task_completed: 0,
      success_rate: 0.5,
      failure_rate: 0.5,
      task_completion_rate: null,
      anomaly_count: 1,
    },
    window: ANALYTICS_WINDOW,
    notes: [],
  };
}

function analyticsAnomaliesPayload() {
  return {
    items: [
      {
        rule_id: "rule-1",
        rule_name: "决策通过→创建任务",
        current_version: 2,
        status: "active",
        trigger_event_type: "decision.approved",
        run_total: 5,
        succeeded: 3,
        failed: 2,
        manual_review: 1,
        retry_total: 2,
        task_total: 3,
        success_rate: 0.6,
        failure_rate: 0.4,
        last_run_at: "2026-12-15T03:00:00+00:00",
        last_success_at: "2026-12-12T03:00:00+00:00",
        anomalies: [
          {
            anomaly_type: "FAILURE_RATE_SPIKE",
            label: "近期失败率明显升高",
            basis: "近 14 天失败率与基准期失败率比较",
            data: { failure_rate_recent: 0.4, failure_rate_baseline: 0.1 },
            threshold: { failure_rate_recent: 0.3, failure_rate_uplift: 0.2 },
            suggestion: "复核规则条件与动作参数，先在仿真中验证。",
          },
        ],
        anomaly_count: 1,
      },
    ],
    total: 1,
    type_counts: { FAILURE_RATE_SPIKE: 1 },
    thresholds: { window_days: 14, min_runs: 5, failure_rate_recent: 0.3 },
    anomaly_types: { FAILURE_RATE_SPIKE: { label: "近期失败率明显升高", suggestion: "复核规则条件" } },
    window: ANALYTICS_WINDOW,
    baseline_window: { from: "2026-11-02T16:00:00+00:00", to: "2026-11-16T16:00:00+00:00" },
    notes: [],
  };
}

// ---- P4-M20 转化关联闭环桩数据（字段与后端 analytics.conversions 响应严格一致）----
function conversionOverviewPayload() {
  return {
    brand_id: "brand-1",
    attribution_model: "first_touch",
    automation_runs_total: 5,
    runs_with_links: 2,
    linked_tracking_events: 2,
    attributable_conversions: 2,
    total_conversions: 8,
    unattributed_conversions: 6,
    total_links: 3,
    linkage_coverage: 0.4,
    evidence_completeness: 1.0,
    task_output: { runs_with_task_output: 3 },
    unavailable_reasons: [],
    metric_notes: [
      "关联覆盖率 = 有关联运行 / 全部运行（≠ 转化率）",
      "不可归因转化 = 总转化数 − 可归因转化",
    ],
    time_axes: {
      automation_run: "运行创建时间（run.created_at）",
      conversion: "转化事件时间（event_time）",
    },
  };
}

function conversionRulesPayload() {
  return {
    items: [
      {
        rule_id: "rule-1",
        rule_name: "决策通过→创建任务",
        automation_runs_total: 3,
        runs_with_links: 1,
        linked_conversions: 1,
        linkage_coverage: 1 / 3,
      },
      {
        rule_id: "rule-2",
        rule_name: "内容发布→创建任务",
        automation_runs_total: 2,
        runs_with_links: 0,
        linked_conversions: 0,
        linkage_coverage: null,
      },
    ],
    total: 2,
    attribution_model: "first_touch",
  };
}

function conversionTrendsPayload(granularity: string) {
  return {
    granularity,
    series: [
      { bucket: "2026-12-15", attributable_conversions: 1, total_conversions: 5, unattributed_conversions: 4 },
      { bucket: "2026-12-16", attributable_conversions: 1, total_conversions: 3, unattributed_conversions: 2 },
    ],
    attribution_model: "first_touch",
  };
}

function conversionEvidencePayload() {
  return {
    items: [
      {
        link_id: "link-1",
        automation_run_id: "run-1",
        rule_id: "rule-1",
        rule_name: "决策通过→创建任务",
        run_status: "succeeded",
        conversion_attribution_id: "attr-1",
        conversion_event_id: "event-1",
        conversion_definition_id: "def-1",
        conversion_definition_name: "注册转化",
        link_type: "trigger_asset_shared",
        link_type_label: "触发资产共享",
        evidence: { trigger_asset_id: "asset-1", conversion_asset_id: "asset-1" },
        evidence_source: "automation_event.object_id;conversion.content_asset_id",
        created_by: "system",
        created_at: "2026-12-16T03:00:00+00:00",
        created_at_local: "2026-12-16 11:00:00",
      },
    ],
    total: 1,
    attribution_model: "first_touch",
  };
}

function conversionUnattributedPayload() {
  return {
    items: [
      {
        conversion_event_id: "event-2",
        event_time: "2026-12-15T03:00:00+00:00",
        event_time_local: "2026-12-15 11:00:00",
        content_asset_id: null,
        campaign_id: null,
        reason: "no_object_reference",
        reason_label: "无对象引用",
        note: "该转化无内容资产/活动引用，无法归因到任何自动化运行",
      },
    ],
    total: 1,
    reasons: [{ reason: "no_object_reference", label: "无对象引用", count: 1 }],
    attribution_model: "first_touch",
    metric_notes: ["不可归因转化已按原因分类，不猜测具体归因"],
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
  state.failAnalytics = false;
  state.forbidAnalytics = false;
  state.failDiagnostics = false;
  state.forbidDiagnostics = false;
  state.reviewed = false;
  state.acceptedRecommendations = false;
  state.forbidOptimization = false;
  state.optimization = null;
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

function diagnosticsWindow() {
  return {
    start: "2026-12-01T16:00:00+00:00",
    end: "2026-12-16T15:59:59+00:00",
    timezone_offset_minutes: 480,
  };
}

function diagnosticRow(overrides: Record<string, unknown> = {}) {
  return {
    id: "diag-1",
    brand_id: "brand-1",
    rule_id: "rule-1",
    rule_version: 1,
    diagnosis_type: "execution_reliability",
    diagnosis_type_label: "执行可靠性",
    severity: "warning",
    conclusion_status: "attention",
    conclusion_status_label: "需关注",
    conclusion: "窗口内失败率 60% 高于阈值 30%，失败原因集中于 transient。",
    evidence_summary: { run_total: 10, completed: 10, failure_rate: 0.6 },
    linked_record_ids: { failed_run_ids: ["run-9"] },
    data_sufficiency: "sufficient",
    insufficiency_reason: null,
    window: diagnosticsWindow(),
    created_by: "user:1",
    created_at: "2026-12-16T01:00:00+00:00",
    recommendations: [recommendationRow()],
    ...overrides,
  };
}

function recommendationRow(overrides: Record<string, unknown> = {}) {
  return {
    id: "reco-1",
    brand_id: "brand-1",
    diagnostic_id: "diag-1",
    rule_id: "rule-1",
    rule_version: 1,
    recommendation_type: "check_failure_reasons",
    title: "检查失败原因",
    severity: "warning",
    problem: "窗口内失败率 0.6 高于阈值 0.3。",
    evidence: { failed_run_ids: ["run-9"], failure_classes: { transient: 6 } },
    impact: "影响 6 次运行。",
    action: "人工核对失败动作回执。",
    reason: "失败集中可先人工排查。",
    risk_note: "本建议只描述统计关联，不代表已证明因果关系。",
    data_sufficiency: "sufficient",
    status: "pending_review",
    status_label: "待审核",
    created_by: "user:1",
    created_at: "2026-12-16T01:00:00+00:00",
    updated_at: null,
    rule_name: "规则 A",
    ...overrides,
  };
}

function recommendationDetailPayload(overrides: Record<string, unknown> = {}) {
  const status = (overrides.status as string) ?? "pending_review";
  return {
    ...recommendationRow(overrides),
    diagnostic: diagnosticRow(),
    reviews: [
      {
        id: "review-1",
        from_status: "pending_review",
        to_status: status,
        to_status_label: (overrides.status_label as string) ?? "待审核",
        actor: "user:1",
        note: "确认需要检查",
        payload: {},
        created_at: "2026-12-16T02:00:00+00:00",
      },
    ],
    action_labels: { accept: "接受", reject: "拒绝" },
    status_labels: { pending_review: "待审核", accepted: "已接受" },
  };
}

function diagnosticsOverviewPayload() {
  return {
    brand_id: "brand-1",
    window: diagnosticsWindow(),
    diagnostics: {
      total: 4,
      rules_diagnosed: 1,
      by_conclusion_status: { attention: 2, normal: 1, insufficient_data: 1 },
      by_severity: { warning: 2, info: 1 },
      by_type: { execution_reliability: 1 },
      conclusion_labels: {
        attention: "需关注",
        normal: "正常",
        insufficient_data: "样本不足",
      },
      type_labels: { execution_reliability: "执行可靠性" },
    },
    recommendations: {
      total: 1,
      by_status: { pending_review: 1 },
      status_labels: { pending_review: "待审核" },
    },
    recent_diagnostics: [diagnosticRow()],
    notes: ["诊断结论只描述统计关联，不构成因果结论；数据不足时不输出好坏判断。"],
  };
}

function diagnosticsRulesPayload() {
  return {
    items: [
      {
        rule_id: "rule-1",
        rule_name: "规则 A",
        current_version: 1,
        status: "active",
        diagnostics_count: 4,
        latest_conclusion_status: "attention",
        latest_conclusion_status_label: "需关注",
        latest_severity: "warning",
        latest_diagnosed_at: "2026-12-16T01:00:00+00:00",
        latest_by_type: {
          execution_reliability: {
            id: "diag-1",
            conclusion_status: "attention",
            conclusion_status_label: "需关注",
            severity: "warning",
            conclusion: "窗口内失败率 60% 高于阈值 30%。",
            data_sufficiency: "sufficient",
            created_at: "2026-12-16T01:00:00+00:00",
          },
          task_performance: {
            id: "diag-2",
            conclusion_status: "normal",
            conclusion_status_label: "正常",
            severity: "info",
            conclusion: "任务创建与完成情况正常。",
            data_sufficiency: "sufficient",
            created_at: "2026-12-16T01:00:00+00:00",
          },
          business_linkage: {
            id: "diag-3",
            conclusion_status: "normal",
            conclusion_status_label: "正常",
            severity: "info",
            conclusion: "关联覆盖率 80%。",
            data_sufficiency: "sufficient",
            created_at: "2026-12-16T01:00:00+00:00",
          },
          data_quality: {
            id: "diag-4",
            conclusion_status: "insufficient_data",
            conclusion_status_label: "样本不足",
            severity: "info",
            conclusion: "转化样本 2 < 3，不做转化结论。",
            data_sufficiency: "insufficient",
            created_at: "2026-12-16T01:00:00+00:00",
          },
        },
        recommendations: { total: 1, pending: 1 },
      },
    ],
    total: 1,
    page: 1,
    page_size: 50,
    window: diagnosticsWindow(),
  };
}

function diagnosticsRuleDetailPayload() {
  return {
    rule_id: "rule-1",
    rule_name: "规则 A",
    current_version: 1,
    status: "active",
    items: [diagnosticRow()],
    total: 1,
    page: 1,
    page_size: 20,
    window: diagnosticsWindow(),
  };
}

function diagnosticsRecommendationsPayload(overrides: Record<string, unknown> = {}) {
  return {
    items: [recommendationRow()],
    total: 1,
    page: 1,
    page_size: 50,
    window: diagnosticsWindow(),
    status_labels: { pending_review: "待审核", accepted: "已接受" },
    action_labels: { accept: "接受" },
    ...overrides,
  };
}

const COMPARISON_STATUS_LABELS_M22: Record<string, string> = {
  pending_review: "等待人工复核",
  improved: "指标改善（客观观察）",
  unchanged: "无明显变化（客观观察）",
  degraded: "指标恶化（客观观察）",
  insufficient_data: "数据不足（不做好坏结论）",
  not_computable: "不可计算",
};

function comparisonStatusLabel(status: string): string {
  return COMPARISON_STATUS_LABELS_M22[status] ?? status;
}

function optimizationWindow() {
  return {
    start: "2026-12-01T00:00:00+00:00",
    end: "2026-12-08T00:00:00+00:00",
    timezone_offset_minutes: 480,
    days: 7,
  };
}

function implementationRow(overrides: Record<string, unknown> = {}) {
  return {
    id: "impl-1",
    brand_id: "brand-1",
    recommendation_id: "reco-1",
    diagnostic_id: "diag-1",
    rule_id: "rule-1",
    rule_name: "规则 A",
    diagnosis_type: "execution_reliability",
    recommendation_type: "check_failure_reasons",
    original_rule_version: 1,
    implemented_rule_version: 2,
    version_changed: true,
    version_evidence: { status: "verified", target_version_found: true, reasons: [] },
    implementation_status: "verified",
    implementation_status_label: "已核实",
    implemented_by: "user:1",
    implemented_at: "2026-12-08T02:00:00+00:00",
    implementation_note: "已通过规则管理流程把重试次数调整为 2",
    measures: "将失败重试次数从 1 调整为 2",
    implementation_evidence: { release_history_id: "release-1" },
    review_plan: { observation_days: 7 },
    observation_days: 7,
    baseline_window: optimizationWindow(),
    after_window: optimizationWindow(),
    created_at: "2026-12-08T02:10:00+00:00",
    updated_at: "2026-12-08T02:10:00+00:00",
    ...overrides,
  };
}

function comparisonPayload(overrides: Record<string, unknown> = {}) {
  return {
    id: "cmp-1",
    brand_id: "brand-1",
    implementation_id: "impl-1",
    recommendation_id: "reco-1",
    diagnostic_id: "diag-1",
    rule_id: "rule-1",
    diagnosis_type: "execution_reliability",
    original_rule_version: 1,
    implemented_rule_version: 2,
    baseline_window: optimizationWindow(),
    after_window: optimizationWindow(),
    metric_definitions: {
      execution_reliability: {
        run_total: { unit: "count", denominator: "无（窗口内该规则版本运行总数）" },
        success_rate: { unit: "ratio", denominator: "已完成运行（succeeded+failed+cancelled）" },
        failure_rate: { unit: "ratio", denominator: "已完成运行（succeeded+failed+cancelled）" },
      },
      task_performance: {
        completion_rate: { unit: "ratio", denominator: "已完成任务 + 已取消任务" },
      },
      business_linkage: {
        linkage_coverage: { unit: "ratio", denominator: "窗口内该规则版本运行总数（同 cohort）" },
        attributable_conversions: { unit: "count", denominator: "无（按 conversion_event_id 去重）" },
      },
    },
    metrics: {
      execution_reliability: {
        before: { run_total: 8, succeeded: 4, failed: 4, success_rate: 0.5, failure_rate: 0.5 },
        after: { run_total: 9, succeeded: 8, failed: 1, success_rate: 0.8889, failure_rate: 0.1111 },
        comparisons: {
          run_total: { before: 8, after: 9, delta: 1, direction: "unchanged" },
          success_rate: { before: 0.5, after: 0.8889, delta: 0.3889, direction: "improved" },
          failure_rate: { before: 0.5, after: 0.1111, delta: -0.3889, direction: "improved" },
        },
      },
      task_performance: {
        before: { task_total: 5, completed: 4, cancelled: 1, open: 0, completion_rate: 0.8 },
        after: { task_total: 9, completed: 8, cancelled: 1, open: 0, completion_rate: 0.8889 },
        comparisons: {
          completion_rate: { before: 0.8, after: 0.8889, delta: 0.0889, direction: "improved" },
        },
      },
      business_linkage: {
        before: { per_model: {}, models: ["last_touch"], run_total: 8 },
        after: { per_model: {}, models: ["last_touch"], run_total: 9 },
        comparisons: {
          last_touch: {
            linkage_coverage: { before: 0.75, after: 0.8889, delta: 0.1389, direction: "improved" },
            attributable_conversions: { before: 3, after: 4, delta: 1, direction: "unchanged" },
          },
          first_touch: {
            linkage_coverage: { before: 0.5, after: 0.5556, delta: 0.0556, direction: "unchanged" },
            attributable_conversions: { before: 2, after: 2, delta: 0, direction: "unchanged" },
          },
        },
      },
      data_quality: {
        sample_sufficiency: { before: true, after: true },
        version_consistency: { before: true, after: true },
        window_complete: { before: true, after: true },
        evidence_valid: { before: true, after: true },
      },    },
    sample_sizes: {
      execution_reliability: { before_runs: 8, after_runs: 9 },
    },
    data_sufficiency: "sufficient",
    insufficiency_reason: null,
    linked_record_ids: {
      before_run_ids: ["run-1", "run-2"],
      after_run_ids: ["run-9"],
    },
    not_computable_reasons: {},
    comparison_status: "improved",
    comparison_status_label: "指标改善（客观观察）",
    conclusion: "客观观察：成功率提升，不代表因果结论。",
    thresholds: { min_runs: 5 },
    created_by: "user:1",
    created_at: "2026-12-16T04:00:00+00:00",
    ...overrides,
  };
}

function decisionPayload(overrides: Record<string, unknown> = {}) {
  return {
    id: "decision-1",
    implementation_id: "impl-1",
    comparison_id: "cmp-1",
    brand_id: "brand-1",
    from_status: "pending_review",
    from_status_label: "等待人工复核",
    to_status: "improved",
    to_status_label: "指标改善（客观观察）",
    decision: "keep",
    decision_label: "保留当前调整（人工决定，系统不执行规则变更）",
    actor: "user:1",
    note: "确认指标改善，保留调整",
    evidence: {},
    created_at: "2026-12-16T05:00:00+00:00",
    ...overrides,
  };
}

function implementationHistoryRows(
  current: { implementation: Record<string, unknown>; comparisons: Array<Record<string, unknown>>; decisions: Array<Record<string, unknown>> },
) {
  return [
    {
      event_type: "implementation_created",
      occurred_at: "2026-12-08T02:10:00+00:00",
      actor: "user:1",
      summary: "记录实施：v1 → v2（已核实）",
      status: current.implementation.implementation_status,
    },
    ...current.comparisons.map((cmp) => ({
      event_type: "comparison_created",
      occurred_at: cmp.created_at,
      actor: cmp.created_by,
      summary: `生成复盘快照（客观观察：${cmp.comparison_status_label}）`,
      status: cmp.comparison_status,
      id: cmp.id,
    })),
    ...current.decisions.map((d) => ({
      event_type: "review_decision",
      occurred_at: d.created_at,
      actor: d.actor,
      summary: `人工决策：${d.decision_label}`,
      status: d.to_status,
      id: d.id,
    })),
  ];
}

function defaultOptimizationState() {
  return {
    implementation: implementationRow(),
    comparisons: [] as Array<Record<string, unknown>>,
    decisions: [] as Array<Record<string, unknown>>,
  };
}

function implementationDetailPayload(
  current: { implementation: Record<string, unknown>; comparisons: Array<Record<string, unknown>>; decisions: Array<Record<string, unknown>> },
) {
  return {
    implementation: current.implementation,
    recommendation: {
      id: "reco-1",
      title: "检查失败原因",
      recommendation_type: "check_failure_reasons",
      status: "accepted",
      problem: "窗口内失败率 0.6 高于阈值 0.3。",
      evidence: { failed_run_ids: ["run-9"] },
      action: "人工核对失败动作回执。",
      risk_note: "本建议只描述统计关联，不代表已证明因果关系。",
      rule_version: 1,
    },
    rule: { id: "rule-1", name: "规则 A", status: "active", current_version: 2 },
    comparisons: current.comparisons,
    latest_comparison: current.comparisons.length > 0 ? current.comparisons[current.comparisons.length - 1] : null,
    decisions: current.decisions,
    latest_decision: current.decisions.length > 0 ? current.decisions[0] : null,
    decision_labels: { keep: "保留", observe: "继续观察", rollback: "回退", reject: "不接受" },
    status_labels: { pending_verification: "待核实", verified: "已核实", observing: "观察中", reviewed: "已复盘" },
    comparison_status_labels: COMPARISON_STATUS_LABELS_M22,
    allowed_decisions: ["keep", "observe", "rollback", "reject"],
    comparison_statuses: Object.keys(COMPARISON_STATUS_LABELS_M22),
  };
}

describe("P4-M22 优化建议实施验证与效果复盘", () => {
  async function openDiagnosticsTab() {
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("规则诊断与优化建议"));
    await waitFor(() => expect(screen.getByText("实施验证与效果复盘（人工实施 + 客观观察）")).toBeTruthy());
  }

  it("已接受建议可记录实施，提交真实接口且不修改规则", async () => {
    state.acceptedRecommendations = true; // 建议列表中出现已接受建议（accepted）
    await openDiagnosticsTab();
    await waitFor(() => expect(screen.getByText("已接受建议（可记录实施）")).toBeTruthy());
    fireEvent.click(await screen.findByText("记录实施"));
    fireEvent.change(screen.getByPlaceholderText("必须与规则版本记录一致"), { target: { value: "2" } });
    fireEvent.change(screen.getByPlaceholderText("说明由谁、在何时、通过原有规则管理流程完成了调整"), {
      target: { value: "已通过规则管理流程完成调整" },
    });
    fireEvent.change(screen.getByPlaceholderText("例如：将失败重试次数从 1 调整为 2"), {
      target: { value: "将失败重试次数从 1 调整为 2" },
    });
    fireEvent.click(screen.getByText("记录实施（不修改规则）"));
    await waitFor(() => expect(urlCalls("/recommendations/reco-1/implementations").length).toBe(1));
    const call = state.calls.find((item) => item.url.includes("/recommendations/reco-1/implementations"));
    expect(call?.method).toBe("POST");
    expect(call?.body).toMatchObject({
      implemented_rule_version: 2,
      implementation_note: "已通过规则管理流程完成调整",
      measures: "将失败重试次数从 1 调整为 2",
      observation_days: 7,
    });
    await waitFor(() => expect(screen.getByText(/实施记录已创建|已有实施记录/)).toBeTruthy());
    // 不得调用任何规则写接口（记录实施不代表系统修改规则）
    expect(state.calls.filter((item) => item.method !== "GET" && item.url.includes("/growth-automation/rules"))).toEqual([]);
  });

  it("未接受建议（只接受列表）不能直接创建实施记录", async () => {
    await openDiagnosticsTab();
    await waitFor(() => expect(screen.getByText("已接受建议（可记录实施）")).toBeTruthy());
    expect(screen.queryByText("记录实施")).toBeNull();
  });

  it("实施详情展示前后规则版本、观察窗口与证据", async () => {
    state.optimization = defaultOptimizationState();
    await openDiagnosticsTab();
    await waitFor(() => expect(screen.getByText("实施记录")).toBeTruthy());
    fireEvent.click(screen.getByText("查看实施详情"));
    await waitFor(() => expect(screen.getByText(/实施详情：规则 A/)).toBeTruthy());
    expect(screen.getByText(/原始 v1 → 实施后 v2/)).toBeTruthy();
    expect(screen.getByText("实施前统计窗口：")).toBeTruthy();
    expect(screen.getByText(/观察 7 天/)).toBeTruthy();
    expect(screen.getByText("版本变更证据")).toBeTruthy();
    expect(screen.getByText("实施证据")).toBeTruthy();
  });

  it("开始观察与生成复盘提交真实接口并展示客观指标对比", async () => {
    state.optimization = defaultOptimizationState();
    await openDiagnosticsTab();
    fireEvent.click(await screen.findByText("查看实施详情"));
    await waitFor(() => expect(screen.getByText(/实施详情：规则 A/)).toBeTruthy());

    fireEvent.click(screen.getByText("开始观察"));
    await waitFor(() => expect(urlCalls("/implementations/impl-1/start-review").length).toBe(1));
    expect(state.calls.find((c) => c.url.includes("/start-review"))?.method).toBe("POST");

    fireEvent.click(screen.getByText("生成复盘快照"));
    await waitFor(() => expect(urlCalls("/implementations/impl-1/comparisons").length).toBe(1));
    await waitFor(() => expect(screen.getAllByText("指标改善（客观观察）").length).toBeGreaterThan(0));
    expect(screen.getAllByText("执行可靠性").length).toBeGreaterThan(0);
    expect(screen.getAllByText("任务执行表现").length).toBeGreaterThan(0);
    expect(screen.getAllByText("业务关联表现").length).toBeGreaterThan(0);
    expect(screen.getByText("归因模型：last_touch（独立统计，不混合）")).toBeTruthy();
    expect(screen.getByText("归因模型：first_touch（独立统计，不混合）")).toBeTruthy();
    expect(screen.getAllByText("实施前").length).toBeGreaterThan(0);
    expect(screen.getAllByText("实施后").length).toBeGreaterThan(0);
  });

  it("样本不足时展示数据不足与不可计算原因，不显示成功结论", async () => {
    state.optimization = {
      implementation: implementationRow(),
      comparisons: [
        comparisonPayload({
          comparison_status: "insufficient_data",
          comparison_status_label: "数据不足（不做好坏结论）",
          data_sufficiency: "insufficient",
          insufficiency_reason: "实施后窗口运行数 2 < 5，不做优化成功/失败结论",
          not_computable_reasons: { sample_size: "实施后窗口运行数 2 < 5" },
        }),
      ],
      decisions: [],
    };
    await openDiagnosticsTab();
    fireEvent.click(await screen.findByText("查看实施详情"));
    await waitFor(() => expect(screen.getByText(/实施详情：规则 A/)).toBeTruthy());
    await waitFor(() => expect(screen.getByText("数据不足（不做好坏结论）")).toBeTruthy());
    expect(screen.getByText(/实施后窗口运行数 2 < 5，不做优化成功\/失败结论/)).toBeTruthy();
    expect(screen.getByText("不可计算原因")).toBeTruthy();
    // 结论区域不得出现“指标改善/指标恶化”的客观观察徽标（下拉选项中的文案不计）
    const badges = screen
      .queryAllByText(/^指标改善（客观观察）$|^指标恶化（客观观察）$/)
      .filter((node) => node.tagName !== "OPTION");
    expect(badges.length).toBe(0);
  });

  it("人工复盘决策提交真实接口并追加历史", async () => {
    const opt = defaultOptimizationState();
    opt.comparisons.push(
      comparisonPayload({ comparison_status: "pending_review", comparison_status_label: "等待人工复核" }),
    );
    state.optimization = opt;
    await openDiagnosticsTab();
    fireEvent.click(await screen.findByText("查看实施详情"));
    await waitFor(() => expect(screen.getByText("人工复盘决策（只记录决定，不执行规则变更）")).toBeTruthy());
    fireEvent.change(screen.getByLabelText("复盘状态"), { target: { value: "improved" } });
    fireEvent.change(screen.getByPlaceholderText(/说明决策依据/), { target: { value: "确认指标改善，保留调整" } });
    fireEvent.click(screen.getByText("提交人工决策"));
    await waitFor(() => expect(urlCalls("/implementations/impl-1/reviews").length).toBe(1));
    const call = state.calls.find((c) => c.url.includes("/implementations/impl-1/reviews"));
    expect(call?.body).toMatchObject({ decision: "keep", target_status: "improved", note: "确认指标改善，保留调整" });
    await waitFor(() => expect(screen.getByText("完整实施与复盘历史")).toBeTruthy());
    await waitFor(() => expect(screen.getByText("review_decision")).toBeTruthy());
  });

  it("待核实实施不能进入观察，也不能提交复盘决策", async () => {
    state.optimization = {
      implementation: implementationRow({
        implementation_status: "pending_verification",
        implementation_status_label: "待核实",
        version_evidence: { status: "pending_verification", reasons: ["规则版本记录中不存在 v2"] },
      }),
      comparisons: [],
      decisions: [],
    };
    await openDiagnosticsTab();
    fireEvent.click(await screen.findByText("查看实施详情"));
    await waitFor(() => expect(screen.getByText(/缺少可信规则版本变更证据/)).toBeTruthy());
    expect((screen.getByText("开始观察") as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByText("生成复盘快照") as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/实施待核实，暂不能提交复盘决策/)).toBeTruthy();
  });

  it("只读角色不能记录实施或提交复盘决策", async () => {
    loginAs("viewer");
    state.acceptedRecommendations = true;
    state.optimization = {
      implementation: implementationRow(),
      comparisons: [comparisonPayload({ comparison_status: "pending_review", comparison_status_label: "等待人工复核" })],
      decisions: [],
    };
    await openDiagnosticsTab();
    await waitFor(() => expect(screen.getByText("实施记录")).toBeTruthy());
    fireEvent.click(await screen.findByText("记录实施"));
    await waitFor(() => expect(screen.getByText(/当前角色无记录实施权限/)).toBeTruthy());
    expect((screen.getByText("记录实施（不修改规则）") as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByText("查看实施详情"));
    await waitFor(() => expect(screen.getByText(/实施详情：规则 A/)).toBeTruthy());
    expect(screen.getByText(/当前角色无复盘决策权限/)).toBeTruthy();
    expect((screen.getByText("提交人工决策") as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByText("开始观察") as HTMLButtonElement).disabled).toBe(true);
  });

  it("无权限时展示真实无权限提示", async () => {
    state.forbidOptimization = true;
    await openDiagnosticsTab();
    await waitFor(() => expect(screen.getByText("无权限访问该品牌的实施与复盘数据")).toBeTruthy());
  });
});

describe("P4-M21 规则效果诊断与优化建议", () => {
  it("诊断总览展示真实统计与结论分布", async () => {
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("规则诊断与优化建议"));
    await waitFor(() => expect(screen.getByText("规则效果总览")).toBeTruthy());
    expect(urlCalls("/api/v1/growth-automation/diagnostics/overview?brand_id=brand-1").length).toBe(1);
    expect(screen.getByText("诊断记录数")).toBeTruthy();
    expect(screen.getAllByText(/需关注：/).length).toBeGreaterThan(0);
    expect(screen.getByText(/诊断结论只描述统计关联/)).toBeTruthy();
  });

  it("规则维度展示四类诊断结论并区分数据不足", async () => {
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("规则诊断与优化建议"));
    await waitFor(() => expect(screen.getByText("执行可靠性 / 任务表现 / 业务关联 / 数据质量")).toBeTruthy());
    expect(screen.getByText("需关注")).toBeTruthy();
    expect(screen.getAllByText("正常").length).toBeGreaterThan(0);
    expect(screen.getByText("样本不足")).toBeTruthy();
    expect(screen.getByText(/数据充分性：insufficient/)).toBeTruthy();
  });

  it("诊断详情展示统计窗口、证据快照与建议", async () => {
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("规则诊断与优化建议"));
    await waitFor(() => expect(screen.getByText("执行可靠性 / 任务表现 / 业务关联 / 数据质量")).toBeTruthy());
    fireEvent.click(await screen.findByText("查看历史"));
    await waitFor(() => expect(screen.getByText(/诊断结果详情：规则 A/)).toBeTruthy());
    expect(screen.getByText(/历史诊断按快照保留，不会被新诊断覆盖/)).toBeTruthy();
    expect(screen.getByText("证据摘要与关联记录")).toBeTruthy();
    expect(screen.getAllByText("检查失败原因").length).toBeGreaterThan(0);
  });

  it("优化建议列表展示问题与状态，并可查看证据详情", async () => {
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("规则诊断与优化建议"));
    await waitFor(() => expect(screen.getByText("优化建议列表")).toBeTruthy());
    fireEvent.click(screen.getAllByText("查看证据")[0]);
    await waitFor(() => expect(screen.getByText("建议证据详情")).toBeTruthy());
    expect(screen.getAllByText(/窗口内失败率 0.6 高于阈值 0.3/).length).toBeGreaterThan(0);
    expect(screen.getByText(/本建议只描述统计关联/)).toBeTruthy();
    expect(screen.getByText(/真实证据/)).toBeTruthy();
  });

  it("人工审核提交真实接口并展示审核历史", async () => {
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("规则诊断与优化建议"));
    await waitFor(() => expect(screen.getByText("优化建议列表")).toBeTruthy());
    fireEvent.click(screen.getAllByText("查看证据")[0]);
    await waitFor(() => expect(screen.getByText("人工审核（不会自动修改规则）")).toBeTruthy());
    fireEvent.change(screen.getByPlaceholderText(/填写审核说明/), { target: { value: "确认需要检查" } });
    fireEvent.click(screen.getByText("接受建议"));
    await waitFor(() =>
      expect(
        urlCalls("/diagnostics/recommendations/reco-1/review?action=accept").length,
      ).toBe(1),
    );
    const call = state.calls.find((item) => item.url.includes("/review?action=accept"));
    expect(call?.method).toBe("POST");
    expect(call?.body).toEqual({ note: "确认需要检查" });
    expect(screen.getByText(/建议审核已记录；规则配置未被修改/)).toBeTruthy();
    expect(screen.getByText("建议历史记录")).toBeTruthy();
    expect(
      screen.getAllByText((_, node) => node?.textContent === "pending_review → 已接受").length,
    ).toBeGreaterThan(0);
  });

  it("立即诊断调用显式 POST 端点并提示幂等结果", async () => {
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("规则诊断与优化建议"));
    await waitFor(() => expect(screen.getByText("优化建议列表")).toBeTruthy());
    fireEvent.click(await screen.findByText("立即诊断"));
    await waitFor(() => expect(urlCalls("/diagnostics/rules/rule-1/diagnose").length).toBe(1));
    expect(
      state.calls.find((item) => item.url.includes("/diagnose"))?.method,
    ).toBe("POST");
    expect(screen.getByText(/幂等跳过 4 条/)).toBeTruthy();
  });

  it("建议状态筛选提交到真实接口", async () => {
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("规则诊断与优化建议"));
    await waitFor(() => expect(screen.getByText("优化建议列表")).toBeTruthy());
    fireEvent.change(screen.getByLabelText("建议状态"), { target: { value: "pending_review" } });
    await waitFor(() =>
      expect(urlCalls("/diagnostics/recommendations?brand_id=brand-1").some((u) => u.includes("status=pending_review"))).toBe(true),
    );
  });

  it("诊断接口异常与无权限分别展示真实错误与无权限提示", async () => {
    state.failDiagnostics = true;
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("规则诊断与优化建议"));
    await waitFor(() => expect(screen.getAllByText("500: 诊断服务异常").length).toBeGreaterThan(0));

    state.failDiagnostics = false;
    state.forbidDiagnostics = true;
    cleanup();
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("规则诊断与优化建议"));
    await waitFor(() =>
      expect(screen.getByText("无权限访问该品牌的诊断数据")).toBeTruthy(),
    );
  });
});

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

describe("P4-M19 自动化运营分析工作台", () => {
  it("运行总览使用真实统计接口，五类业务实体分开展示", async () => {
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("运营分析"));

    await waitFor(() => expect(screen.getByText("1. 运行总览（五类业务实体独立统计）")).toBeTruthy());
    expect(urlCalls("/api/v1/growth-automation/analytics/overview?brand_id=brand-1").length).toBe(1);
    expect(screen.getByText("触发事件总数")).toBeTruthy();
    expect(screen.getByText("规则匹配次数")).toBeTruthy();
    expect(screen.getByText("动作回执总数")).toBeTruthy();
    expect(screen.getByText("创建执行任务数")).toBeTruthy();
    // 分母为零时不得显示 0%
    expect(screen.queryByText("0.0%")).toBeNull();
  });

  it("规则效果展示匹配率/成功率，零分母显示不可计算", async () => {
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("运营分析"));

    await waitFor(() => expect(screen.getByText("2. 规则效果分析")).toBeTruthy());
    // 规则名同时出现在规则效果表与异常规则卡片中，必须限定在「2. 规则效果分析」卡片内
    const effectCard = screen.getByText("2. 规则效果分析").closest(".card") as HTMLElement;
    expect(within(effectCard).getByText("决策通过→创建任务")).toBeTruthy();
    expect(within(effectCard).getByText("从未触发的规则")).toBeTruthy();
    // 「不可计算」= 匹配率 + 成功率（任务列渲染的是 任务数/完成数，非比率）
    expect(within(effectCard).getAllByText("不可计算").length).toBeGreaterThanOrEqual(2);
    expect(within(effectCard).getByText("0/0")).toBeTruthy();
    expect(screen.getByText(/匹配率 = 匹配事件数 \/ 已评估事件数/)).toBeTruthy();
  });

  it("失败分析展示失败原因聚合，并支持失败类型筛选", async () => {
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("运营分析"));

    await waitFor(() => expect(screen.getByText("3. 失败原因分析")).toBeTruthy(), { timeout: 3000 });
    expect(screen.getByText("ACTION:create_task")).toBeTruthy();
    expect(screen.getByText("EVENT_SKIPPED")).toBeTruthy();
    expect(screen.getByText(/是（1）/)).toBeTruthy();

    // 筛选变化会触发真实统计接口重载（按钮「应用筛选」与依赖驱动的自动重载共用同一加载逻辑）
    expect(screen.getByRole("button", { name: "应用筛选" })).toBeTruthy();
    fireEvent.change(screen.getByLabelText("失败类型筛选"), { target: { value: "action_failed" } });
    await waitFor(() =>
      expect(
        urlCalls("/api/v1/growth-automation/analytics/failures?").some((url) =>
          url.includes("failure_kind=action_failed"),
        ),
      ).toBe(true),
    );
    await waitFor(() => expect(screen.getByText("当前筛选条件下没有可识别的失败记录")).toBeTruthy());
  });

  it("规则筛选下失败分析明确说明事件级失败无法可靠归因", async () => {
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("运营分析"));

    await waitFor(() => expect(screen.getByText("3. 失败原因分析")).toBeTruthy(), { timeout: 3000 });
    expect(screen.getByRole("button", { name: "应用筛选" })).toBeTruthy();
    fireEvent.change(screen.getByLabelText("分析规则筛选"), { target: { value: "rule-1" } });

    await waitFor(() =>
      expect(
        urlCalls("/api/v1/growth-automation/analytics/failures?").some((url) =>
          url.includes("rule_ids=rule-1"),
        ),
      ).toBe(true),
    );
    await waitFor(() => expect(screen.getByText(/无法计算事件级失败/)).toBeTruthy());
    expect(screen.queryByText("EVENT_SKIPPED")).toBeNull();
  });

  it("任务转化展示完成率与无法归因任务", async () => {
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("运营分析"));

    await waitFor(() => expect(screen.getByText("4. 自动化任务转化")).toBeTruthy());
    // 「任务完成率」同时出现在运行总览与任务转化两处，必须限定在任务转化卡片内
    const conversionCard = screen.getByText("4. 自动化任务转化").closest(".card") as HTMLElement;
    expect(within(conversionCard).getByText("生成执行计划")).toBeTruthy();
    expect(within(conversionCard).getByText("任务完成率")).toBeTruthy();
    expect(within(conversionCard).getByText("自动化：发布内容")).toBeTruthy();
    expect(screen.getByText(/无法归因任务 1 个/)).toBeTruthy();
  });

  it("趋势分析按日/周/月切换，空数据区间显示无数据", async () => {
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("运营分析"));

    await waitFor(() => expect(screen.getByText("5. 趋势分析")).toBeTruthy());
    expect(screen.getByText(/个区间无数据/)).toBeTruthy();
    expect(screen.getAllByText("无数据").length).toBeGreaterThan(0);

    fireEvent.click(screen.getByText("按月"));
    await waitFor(() =>
      expect(
        urlCalls("/api/v1/growth-automation/analytics/trends?brand_id=brand-1").some((url) =>
          url.includes("granularity=month"),
        ),
      ).toBe(true),
    );
  });

  it("异常规则展示异常类型、依据、阈值与建议", async () => {
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("运营分析"));

    await waitFor(() => expect(screen.getByText("6. 异常规则识别（只读，不自动暂停或修改规则）")).toBeTruthy());
    expect(screen.getByText("近期失败率明显升高")).toBeTruthy();
    expect(screen.getByText(/依据 近 14 天失败率与基准期失败率比较/)).toBeTruthy();
    expect(screen.getByText(/建议 复核规则条件与动作参数/)).toBeTruthy();
    expect(screen.getByText(/异常识别只生成分析结果与建议，不修改规则状态/)).toBeTruthy();
  });

  it("时间范围与规则筛选提交到真实统计接口", async () => {
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("运营分析"));
    await waitFor(() => expect(screen.getByText("1. 运行总览（五类业务实体独立统计）")).toBeTruthy());

    fireEvent.change(screen.getByLabelText("分析开始时间"), { target: { value: "2026-12-01" } });
    fireEvent.change(screen.getByLabelText("分析结束时间"), { target: { value: "2026-12-15" } });
    fireEvent.change(screen.getByLabelText("分析规则筛选"), { target: { value: "rule-1" } });

    await waitFor(() =>
      expect(
        urlCalls("/api/v1/growth-automation/analytics/overview?brand_id=brand-1").some(
          (url) => url.includes("date_from=") && url.includes("date_to=") && url.includes("rule_ids=rule-1"),
        ),
      ).toBe(true),
    );
  });

  it("点击规则可进入既有规则详情", async () => {
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("运营分析"));
    await waitFor(() => expect(screen.getByText("2. 规则效果分析")).toBeTruthy());

    const effectCard = screen.getByText("2. 规则效果分析").closest(".card") as HTMLElement;
    fireEvent.click(within(effectCard).getByText("决策通过→创建任务"));
    await waitFor(() =>
      expect(state.calls.some((call) => call.url === "/api/v1/growth-automation/rules/rule-1")).toBe(true),
    );
  });

  it("统计接口异常时展示真实错误信息并可重试", async () => {
    state.failAnalytics = true;
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("运营分析"));

    await waitFor(() =>
      expect(screen.getAllByText(/500: 统计服务异常/).length).toBeGreaterThan(0),
    );
    expect(screen.queryByText("1. 运行总览（五类业务实体独立统计）")).toBeNull();

    state.failAnalytics = false;
    const errorCard = screen
      .getAllByText(/500: 统计服务异常/)
      .map((el) => el.closest("div") as HTMLElement)
      .find((el) => within(el).queryByText("重试"));
    expect(errorCard).toBeDefined();
    fireEvent.click(within(errorCard as HTMLElement).getByText("重试"));
    await waitFor(() => expect(screen.getByText("1. 运行总览（五类业务实体独立统计）")).toBeTruthy());
  });

  it("统计接口无权限时展示无权限状态且不展示统计数据", async () => {
    state.forbidAnalytics = true;
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("运营分析"));

    await waitFor(() =>
      expect(screen.getByText("无权限查看自动化运营分析（需要 content.view 权限）")).toBeTruthy(),
    );
    expect(screen.queryByText("1. 运行总览（五类业务实体独立统计）")).toBeNull();
  });

  it("只读角色可查看运营分析但看不到任何写操作入口", async () => {
    // analyst 的菜单白名单不含 growth-automation（fail-closed），
    // 这里用可进入该页面但不具备 publish 权限的 content_editor 验证只读语义
    loginAs("content_editor");
    render(<GrowthAutomationPanel />);
    fireEvent.click(await screen.findByText("运营分析"));

    await waitFor(() => expect(screen.getByText("1. 运行总览（五类业务实体独立统计）")).toBeTruthy());
    expect(screen.getByText("6. 异常规则识别（只读，不自动暂停或修改规则）")).toBeTruthy();
    expect(screen.queryByText("开启暂停")).toBeNull();
    expect(screen.queryByText("人工重执行")).toBeNull();
  });
});
