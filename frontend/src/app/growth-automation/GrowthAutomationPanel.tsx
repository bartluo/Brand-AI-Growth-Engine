"use client";

// P4-M17 增长执行自动化与触发编排工作台。
// 所有数据来自真实接口：规则、版本快照、事件、运行实例、依赖关系、暂停控制。
// 不使用 mock 数据；不提供广告投放、扣款、预算修改、自动批准决策/内容或任意代码执行入口。
import { useCallback, useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";
import { payloadCanAction } from "@/lib/auth";
import { useBrands } from "@/components/use-brands";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";

// ============================================================
// 类型（严格对齐后端真实响应字段）
// ============================================================

type Labels = {
  run_status: Record<string, string>;
  event_status: Record<string, string>;
  event_type: Record<string, string>;
  action_type: Record<string, string>;
  rule_status: Record<string, string>;
};

type Overview = {
  brand_id: string;
  generated_at: string;
  rule_count: number;
  active_rules: number;
  paused_rules: number;
  pending_runs: number;
  failed_runs: number;
  manual_review_runs: number;
  succeeded_runs: number;
  pending_events: number;
  failed_events: number;
  run_status_counts: Record<string, number>;
  event_status_counts: Record<string, number>;
  global_paused: boolean;
  global_pause: { id: string; reason: string; paused_by: string; paused_at: string | null } | null;
  brand_paused: boolean;
  labels: Labels;
  notes: string[];
};

type RuleVersion = {
  version: number;
  snapshot: Record<string, unknown>;
  created_by: string;
  created_at: string | null;
};

type RuleRow = {
  id: string;
  brand_id: string;
  name: string;
  description: string;
  trigger_event_type: string;
  trigger_conditions: Record<string, unknown>;
  precondition: Record<string, unknown>;
  action_type: string;
  action_params: Record<string, unknown>;
  priority: number;
  max_retries: number;
  retry_interval_seconds: number;
  effective_from: string | null;
  effective_to: string | null;
  status: string;
  current_version: number;
  created_by: string;
  updated_by: string | null;
  created_at: string | null;
  updated_at: string | null;
  versions?: RuleVersion[];
};

type EventRow = {
  id: string;
  event_type: string;
  brand_id: string;
  object_type: string;
  object_id: string;
  status: string;
  retry_count: number;
  dedup_key: string | null;
  occurred_at: string | null;
  processed_at: string | null;
};

type RunHistory = {
  action: string;
  from_status: string | null;
  to_status: string | null;
  actor: string;
  note: string;
  payload: Record<string, unknown>;
  created_at: string | null;
};

type RunRow = {
  id: string;
  rule_id: string;
  rule_version: number;
  rule_snapshot: Record<string, unknown>;
  event_id: string | null;
  brand_id: string;
  execution_plan_id: string | null;
  execution_task_id: string | null;
  status: string;
  precondition_result: Record<string, unknown>;
  planned_action: Record<string, unknown>;
  actual_action: Record<string, unknown>;
  idempotent_key: string;
  retry_count: number;
  lease_expires_at: string | null;
  lease_active: boolean;
  receipts?: Array<{
    action_type: string;
    success: boolean;
    idempotent_key: string;
    result: Record<string, unknown>;
    error_message: string | null;
    created_at: string | null;
  }>;
  failure_reason: string | null;
  failure_class: string | null;
  manual_review_reason: string | null;
  manual_review_by: string | null;
  manual_review_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string | null;
  updated_at: string | null;
  history?: RunHistory[];
};

type DependencyRow = {
  run_id: string;
  depends_on_run_id: string;
  dependency_type: string;
  brand_id: string;
  created_at: string | null;
};

type PauseRow = {
  id: string;
  scope: string;
  scope_id: string | null;
  brand_id: string | null;
  reason: string;
  paused_by: string;
  paused_at: string | null;
  resumed_by: string | null;
  resumed_at: string | null;
  active: boolean;
};

// ---- P4-M18 仿真 / 风险 / 发布 ----

type PauseFlags = { global: boolean; brand: boolean; rule: boolean; reason: string };

type RiskFinding = {
  code: string;
  level: string;
  reason: string;
  suggestion: string;
  scope: string;
  detail: Record<string, unknown>;
};

type RiskResult = {
  rule_id: string;
  brand_id: string;
  rule_version: number;
  current_version: number;
  risk_level: string;
  blocking: boolean;
  findings?: RiskFinding[];
  reasons?: string[];
  suggestions?: string[];
  pause?: PauseFlags;
  recent_failures?: Record<string, number>;
  checked_at: string;
};

type SimulationCheck = { passed?: boolean; [key: string]: unknown };

type SimulationResultRow = {
  sample_index: number;
  event_snapshot: Record<string, unknown>;
  matched: boolean;
  reason_code: string | null;
  reason: string | null;
  checks: Record<string, SimulationCheck>;
  planned_action: Record<string, unknown>;
  expected_task_count: number;
};

type SimulationRow = {
  simulation_id: string;
  brand_id: string;
  rule_id: string;
  rule_version: number;
  simulation_status: string;
  failure_reason: string | null;
  input_snapshot: Record<string, unknown>;
  rule_snapshot: Record<string, unknown>;
  sample_count: number;
  matched_count: number;
  unmatched_count: number;
  expected_action_count: number;
  expected_task_count: number;
  lifecycle_mode?: string;
  lifecycle_status?: string;
  candidate_matched_count?: number;
  projected_task_count?: number;
  executable_now?: boolean;
  candidate_only?: boolean;
  lifecycle_note?: string;
  risk_level: string;
  risk_reasons?: RiskFinding[];
  started_at: string | null;
  finished_at: string | null;
  created_by: string;
  created_at: string | null;
  is_simulation: boolean;
  side_effects: string;
  results?: SimulationResultRow[];
};

type ReleaseEvaluation = {
  rule_id: string;
  brand_id: string;
  current_version: number;
  current_status: string;
  can_release: boolean;
  blocking?: Array<{ code: string; reason: string; suggestion: string }>;
  risk_level: string;
  risk_findings?: RiskFinding[];
  pause?: PauseFlags;
  latest_valid_simulation?: SimulationRow | null;
  authorized: boolean;
  checked_at: string;
};

type ReleaseRow = {
  release_id: string;
  brand_id: string;
  rule_id: string;
  rule_version: number;
  simulation_id: string | null;
  simulation_rule_version: number | null;
  risk_level: string;
  risk_reasons?: RiskFinding[];
  from_status: string;
  to_status: string;
  authorized: boolean;
  authorization_note: string;
  release_status: string;
  pause_snapshot?: PauseFlags;
  released_by: string;
  created_at: string | null;
};

type ListPayload<T> = { items: T[]; total?: number; page?: number; page_size?: number };

// ---- P4-M19 自动化运营分析（只读统计，字段严格对齐后端 analytics 响应）----

type AnalyticsWindow = { from: string | null; to: string | null; timezone_offset_minutes: number };

type AnalyticsOverview = {
  brand_id: string;
  generated_at: string;
  window: AnalyticsWindow;
  rules: { rule_count: number; status_counts: Record<string, number> };
  events: {
    event_total: number;
    status_counts: Record<string, number>;
    processed: number;
    skipped: number;
    failed: number;
    expired: number;
    pending: number;
  };
  rule_matches: { match_total: number; definition: string };
  runs: {
    run_total: number;
    status_counts: Record<string, number>;
    succeeded: number;
    failed: number;
    manual_review: number;
    cancelled: number;
    completed: number;
    success_rate: number | null;
    failure_rate: number | null;
    in_flight: number;
  };
  retries: { retry_total: number; retried_runs: number; avg_retry_per_run: number | null };
  manual_review: { manual_review_runs: number; manual_review_events: number; manual_review_total: number };
  receipts: { receipt_total: number; success: number; failed: number };
  tasks: {
    task_total: number;
    status_counts: Record<string, number>;
    pending: number;
    in_progress: number;
    open: number;
    completed: number;
    cancelled: number;
    completion_rate: number | null;
    unattributed: number;
  };
  pauses: Record<string, number>;
  unavailable_reasons: Array<{ metric: string; reason: string }>;
  notes: string[];
};

type AnalyticsRuleRow = {
  rule_id: string;
  rule_name: string;
  current_version: number;
  status: string;
  trigger_event_type: string;
  action_type: string;
  event_count: number;
  match_count: number;
  match_rate: number | null;
  run_total: number;
  succeeded: number;
  failed: number;
  manual_review: number;
  cancelled: number;
  completed_runs: number;
  success_rate: number | null;
  failure_rate: number | null;
  retried_runs: number;
  retry_total: number;
  task_total: number;
  task_completed: number;
  task_completion_rate: number | null;
  last_run_at: string | null;
};

type AnalyticsRulePayload = {
  items: AnalyticsRuleRow[];
  total: number;
  page: number;
  page_size: number;
  window: AnalyticsWindow;
  definitions: Record<string, string>;
};

type FailureRow = {
  failure_code: string;
  failure_class: string | null;
  failure_kind: string;
  reason: string;
  rule_count: number | null;
  run_count: number;
  event_count?: number;
  retry_total: number;
  manual_review_count: number;
  manual_review: boolean;
  last_occurred_at: string | null;
};

type FailurePayload = {
  items: FailureRow[];
  failure_kind_counts: Record<string, number>;
  failure_kind_labels: Record<string, string>;
  window: AnalyticsWindow;
  filters: { rule_ids: string[]; failure_kind: string | null };
  unavailable_reasons: Array<{ metric: string; reason: string }>;
  notes: string[];
};

type TaskConversionItem = {
  task_id: string;
  task_title: string;
  task_type: string;
  task_status: string;
  task_status_label: string;
  owner_user_id: string | null;
  plan_id: string | null;
  run_id: string;
  external_reference: string | null;
  attribution: string;
  created_at: string | null;
  completed_at: string | null;
  duration_seconds: number | null;
};

type TaskConversionPayload = {
  summary: {
    run_total: number;
    runs_with_plan: number;
    runs_with_task: number;
    task_total: number;
    status_counts: Record<string, number>;
    status_labels: Record<string, string>;
    pending: number;
    in_progress: number;
    blocked: number;
    review_required: number;
    open: number;
    completed: number;
    cancelled: number;
    completion_rate: number | null;
    avg_duration_seconds: number | null;
    duration_sample_size: number;
  };
  items: TaskConversionItem[];
  total: number;
  page: number;
  page_size: number;
  unattributed: {
    task_count: number;
    items: Array<{ external_reference: string | null; task_count: number }>;
    note: string;
  };
  window: AnalyticsWindow;
  notes: string[];
};

type TrendBucket = {
  bucket: string;
  label: string;
  event_total: number;
  event_processed: number;
  event_skipped: number;
  run_total: number;
  run_succeeded: number;
  run_failed: number;
  run_cancelled: number;
  run_manual_review: number;
  completed_runs: number;
  success_rate: number | null;
  failure_rate: number | null;
  retry_total: number;
  task_total: number;
  task_completed: number;
  task_completion_rate: number | null;
  anomaly_count: number;
  has_data: boolean;
};

type TrendPayload = {
  granularity: string;
  buckets: TrendBucket[];
  bucket_count: number;
  empty_bucket_count: number;
  totals: {
    event_total: number;
    run_total: number;
    run_succeeded: number;
    run_failed: number;
    run_manual_review: number;
    retry_total: number;
    task_total: number;
    task_completed: number;
    success_rate: number | null;
    failure_rate: number | null;
    task_completion_rate: number | null;
    anomaly_count: number;
  };
  window: AnalyticsWindow;
  notes: string[];
};

type AnomalyFinding = {
  anomaly_type: string;
  label: string;
  basis: string;
  data: Record<string, unknown>;
  threshold: Record<string, unknown>;
  suggestion: string;
};

type AnomalyRow = {
  rule_id: string;
  rule_name: string;
  current_version: number;
  status: string;
  trigger_event_type: string;
  run_total: number;
  succeeded: number;
  failed: number;
  manual_review: number;
  retry_total: number;
  task_total: number;
  success_rate: number | null;
  failure_rate: number | null;
  last_run_at: string | null;
  last_success_at: string | null;
  anomalies: AnomalyFinding[];
  anomaly_count: number;
};

type AnomalyPayload = {
  items: AnomalyRow[];
  total: number;
  type_counts: Record<string, number>;
  thresholds: Record<string, number>;
  anomaly_types: Record<string, { label: string; suggestion: string }>;
  window: AnalyticsWindow;
  baseline_window: { from: string | null; to: string | null };
  notes: string[];
};

// ---- P4-M20 自动化×转化关联闭环类型（仅来自真实统计接口）----
type ConversionOverview = {
  brand_id: string;
  attribution_model: string;
  automation_runs_total: number;
  runs_with_links: number;
  linked_tracking_events: number;
  attributable_conversions: number;
  total_conversions: number;
  unattributed_conversions: number;
  total_links: number;
  linkage_coverage: number | null;
  evidence_completeness: number | null;
  task_output: { runs_with_task_output: number };
  unavailable_reasons: { metric: string; reason: string }[];
  metric_notes: string[];
  time_axes: { automation_run: string; conversion: string };
};

type ConversionRuleRow = {
  rule_id: string;
  rule_name: string;
  automation_runs_total: number;
  runs_with_links: number;
  linked_conversions: number;
  linkage_coverage: number | null;
};

type ConversionRulesPayload = {
  items: ConversionRuleRow[];
  total: number;
  attribution_model: string;
};

type ConversionTrendPoint = {
  bucket: string;
  attributable_conversions: number;
  total_conversions: number;
  unattributed_conversions: number;
};

type ConversionTrendsPayload = {
  granularity: string;
  series: ConversionTrendPoint[];
  attribution_model: string;
};

type ConversionEvidenceItem = {
  link_id: string;
  automation_run_id: string;
  rule_id: string;
  rule_name: string;
  run_status: string;
  conversion_attribution_id: string;
  conversion_event_id: string;
  conversion_definition_id: string | null;
  conversion_definition_name: string | null;
  link_type: string;
  link_type_label: string;
  evidence: Record<string, unknown>;
  evidence_source: string;
  created_by: string;
  created_at: string;
  created_at_local: string;
};

type ConversionEvidencePayload = {
  items: ConversionEvidenceItem[];
  total: number;
  attribution_model: string;
};

type ConversionUnattributedItem = {
  conversion_event_id: string;
  event_time: string;
  event_time_local: string;
  content_asset_id: string | null;
  campaign_id: string | null;
  reason: string;
  reason_label: string;
  note: string;
};

type ConversionUnattributedPayload = {
  items: ConversionUnattributedItem[];
  total: number;
  reasons: { reason: string; label: string; count: number }[];
  attribution_model: string;
  metric_notes: string[];
};

const ATTRIBUTION_MODELS = [
  { key: "first_touch", label: "首次触达" },
  { key: "last_non_direct", label: "最后非直接" },
  { key: "last_touch", label: "最后触达" },
  { key: "direct", label: "直接访问" },
];

const LINK_TYPE_LABELS: Record<string, string> = {
  trigger_asset_shared: "触发事件共享内容资产",
  task_asset_shared: "执行任务共享内容资产",
  task_campaign_shared: "执行任务共享活动",
};

const UNATTRIBUTED_REASON_LABELS: Record<string, string> = {
  no_object_reference: "转化无对象引用",
  no_matching_automation_run: "无匹配自动化运行",
  time_order_insufficient: "时间顺序不成立",
  unknown: "对象级候选但证据不足",
};

type TabKey =
  | "overview"
  | "rules"
  | "rule-detail"
  | "runs"
  | "failures"
  | "dependencies"
  | "simulation"
  | "risk"
  | "release"
  | "analytics"
  | "diagnostics"
  | "security";

const TABS: Array<{ key: TabKey; label: string }> = [
  { key: "overview", label: "自动化总览" },
  { key: "rules", label: "规则管理" },
  { key: "rule-detail", label: "规则详情与版本" },
  { key: "runs", label: "运行记录" },
  { key: "failures", label: "失败处理" },
  { key: "dependencies", label: "依赖关系" },
  { key: "simulation", label: "规则仿真" },
  { key: "risk", label: "风险检查" },
  { key: "release", label: "安全发布与历史" },
  { key: "analytics", label: "运营分析" },
  { key: "diagnostics", label: "规则诊断与优化建议" },
  { key: "security", label: "安全控制" },
];

// ---- P4-M21 规则效果诊断与优化建议 ----
// 所有结论来自后端基于 M17-M20 真实记录生成并持久化的诊断快照；
// 前端只展示与提交人工审核，绝不自动修改规则、触发条件、动作参数或规则状态。
type DiagWindow = { start: string | null; end: string | null; timezone_offset_minutes?: number };

type DiagnosticRow = {
  id: string;
  brand_id: string;
  rule_id: string;
  rule_version: number;
  diagnosis_type: string;
  diagnosis_type_label: string;
  severity: string;
  conclusion_status: string;
  conclusion_status_label: string;
  conclusion: string;
  evidence_summary: Record<string, unknown>;
  linked_record_ids: Record<string, unknown>;
  data_sufficiency: string;
  insufficiency_reason: string | null;
  window: DiagWindow;
  created_by: string;
  created_at: string | null;
  recommendations?: RecommendationRow[];
};

type RecommendationRow = {
  id: string;
  brand_id: string;
  diagnostic_id: string;
  rule_id: string;
  rule_version: number;
  recommendation_type: string;
  title: string;
  severity: string;
  problem: string;
  evidence: Record<string, unknown>;
  impact: string;
  action: string;
  reason: string;
  risk_note: string;
  data_sufficiency: string;
  status: string;
  status_label: string;
  created_by: string;
  created_at: string | null;
  updated_at: string | null;
  rule_name?: string;
};

type ReviewRow = {
  id: string;
  from_status: string;
  to_status: string;
  to_status_label: string;
  actor: string;
  note: string;
  payload: Record<string, unknown>;
  created_at: string | null;
};

type RecommendationDetail = RecommendationRow & {
  diagnostic: DiagnosticRow | null;
  reviews: ReviewRow[];
  action_labels: Record<string, string>;
  status_labels: Record<string, string>;
};

type DiagnosticsOverview = {
  brand_id: string;
  window: DiagWindow;
  diagnostics: {
    total: number;
    rules_diagnosed: number;
    by_conclusion_status: Record<string, number>;
    by_severity: Record<string, number>;
    by_type: Record<string, number>;
    conclusion_labels: Record<string, string>;
    type_labels: Record<string, string>;
  };
  recommendations: {
    total: number;
    by_status: Record<string, number>;
    status_labels: Record<string, string>;
  };
  recent_diagnostics: DiagnosticRow[];
  notes: string[];
};

type DiagnosticsRuleRow = {
  rule_id: string;
  rule_name: string;
  current_version: number;
  status: string;
  diagnostics_count: number;
  latest_conclusion_status: string | null;
  latest_conclusion_status_label: string | null;
  latest_severity: string | null;
  latest_diagnosed_at: string | null;
  latest_by_type: Record<
    string,
    {
      id: string;
      conclusion_status: string;
      conclusion_status_label: string | null;
      severity: string;
      conclusion: string;
      data_sufficiency: string;
      created_at: string | null;
    }
  >;
  recommendations: { total: number; pending: number };
};

type DiagnosticsRulesPayload = {
  items: DiagnosticsRuleRow[];
  total: number;
  page: number;
  page_size: number;
  window: DiagWindow;
};

type DiagnosticsRuleDetail = {
  rule_id: string;
  rule_name: string;
  current_version: number;
  status: string;
  items: DiagnosticRow[];
  total: number;
  page: number;
  page_size: number;
  window: DiagWindow;
};

type DiagnosticsRecommendationsPayload = {
  items: RecommendationRow[];
  total: number;
  page: number;
  page_size: number;
  window: DiagWindow;
  status_labels: Record<string, string>;
  action_labels: Record<string, string>;
};

type DiagnosticsState = {
  overview: DiagnosticsOverview | null;
  rules: DiagnosticsRulesPayload | null;
  detail: DiagnosticsRuleDetail | null;
  recommendations: DiagnosticsRecommendationsPayload | null;
  recommendation: RecommendationDetail | null;
};

const DIAGNOSIS_TYPE_ORDER = [
  "execution_reliability",
  "task_performance",
  "business_linkage",
  "data_quality",
];

// ---- P4-M22 优化建议实施验证与效果复盘 ----
// 边界：前端只展示后端基于 M17-M20 真实记录计算的复盘快照，并在浏览器里做原始 JSON
// 展示；不伪造统计结果、不做相关性→因果推断、不提供任何自动修改规则或自动回退入口。
type OptWindow = {
  start: string;
  end: string;
  timezone_offset_minutes?: number;
  days?: number;
};

type ImplementationRow = {
  id: string;
  brand_id: string;
  recommendation_id: string;
  diagnostic_id: string;
  rule_id: string;
  rule_name: string | null;
  diagnosis_type: string;
  recommendation_type: string;
  original_rule_version: number;
  implemented_rule_version: number;
  version_changed: boolean;
  version_evidence: Record<string, unknown>;
  implementation_status: string;
  implementation_status_label: string;
  implemented_by: string;
  implemented_at: string | null;
  implementation_note: string;
  measures: string;
  implementation_evidence: Record<string, unknown>;
  review_plan: Record<string, unknown>;
  observation_days: number;
  baseline_window: OptWindow;
  after_window: OptWindow;
  created_at: string | null;
  updated_at: string | null;
};

type ImplementationListPayload = {
  items: ImplementationRow[];
  total: number;
  page: number;
  page_size: number;
  status_labels: Record<string, string>;
  decision_labels: Record<string, string>;
  comparison_status_labels: Record<string, string>;
};

type MetricCompare = {
  before: number | null;
  after: number | null;
  delta?: number;
  direction?: string;
};

type ComparisonRow = {
  id: string;
  brand_id: string;
  implementation_id: string;
  recommendation_id: string;
  diagnostic_id: string;
  rule_id: string;
  diagnosis_type: string;
  original_rule_version: number;
  implemented_rule_version: number;
  baseline_window: OptWindow;
  after_window: OptWindow;
  metric_definitions: Record<string, Record<string, { unit: string; denominator: string }>>;
  metrics: Record<string, Record<string, unknown>>;
  sample_sizes: Record<string, unknown>;
  data_sufficiency: string;
  insufficiency_reason: string | null;
  linked_record_ids: Record<string, unknown>;
  not_computable_reasons: Record<string, unknown>;
  comparison_status: string;
  comparison_status_label: string;
  conclusion: string;
  thresholds: Record<string, unknown>;
  created_by: string;
  created_at: string | null;
};

type DecisionRow = {
  id: string;
  implementation_id: string;
  comparison_id: string | null;
  brand_id: string;
  from_status: string | null;
  from_status_label: string | null;
  to_status: string;
  to_status_label: string;
  decision: string;
  decision_label: string;
  actor: string;
  note: string;
  evidence: Record<string, unknown>;
  created_at: string | null;
};

type ImplementationDetail = {
  implementation: ImplementationRow;
  recommendation: {
    id: string;
    title: string;
    recommendation_type: string;
    status: string;
    problem: string;
    evidence: Record<string, unknown>;
    action: string;
    risk_note: string;
    rule_version: number;
  } | null;
  rule: { id: string; name: string; status: string; current_version: number } | null;
  comparisons: ComparisonRow[];
  latest_comparison: ComparisonRow | null;
  decisions: DecisionRow[];
  latest_decision: DecisionRow | null;
  decision_labels: Record<string, string>;
  status_labels: Record<string, string>;
  comparison_status_labels: Record<string, string>;
  allowed_decisions: string[];
  comparison_statuses: string[];
};

type ImplementationHistoryPayload = {
  items: Array<{
    event_type: string;
    occurred_at: string | null;
    actor: string;
    summary: string;
    status: string;
    id?: string;
  }>;
  total: number;
};

type OptimizationState = {
  implementations: ImplementationListPayload | null;
  detail: ImplementationDetail | null;
  history: ImplementationHistoryPayload | null;
};

const IMPLEMENTATION_STATUS_FILTERS = [
  { key: "", label: "全部实施状态" },
  { key: "pending_verification", label: "待核实（缺少可信版本证据）" },
  { key: "verified", label: "已核实" },
  { key: "observing", label: "观察中" },
  { key: "reviewed", label: "已复盘" },
];

const REVIEW_DECISION_OPTIONS = [
  { key: "keep", label: "保留当前调整" },
  { key: "observe", label: "继续观察" },
  { key: "rollback", label: "人工决定回退（需人工走原流程）" },
  { key: "reject", label: "不接受本次实施结果" },
];

const COMPARISON_STATUS_OPTIONS = [
  { key: "pending_review", label: "等待人工复核" },
  { key: "improved", label: "指标改善（客观观察）" },
  { key: "unchanged", label: "无明显变化（客观观察）" },
  { key: "degraded", label: "指标恶化（客观观察）" },
  { key: "insufficient_data", label: "数据不足" },
  { key: "not_computable", label: "不可计算" },
];

const METRIC_LABELS: Record<string, string> = {
  run_total: "运行数量",
  succeeded: "成功数量",
  failed: "失败数量",
  cancelled: "取消运行数",
  completed: "已完成运行数",
  success_rate: "成功率",
  failure_rate: "失败率",
  retry_total: "重试次数",
  retried_runs: "发生重试的运行数",
  retry_rate: "重试率",
  task_total: "可归因任务数量",
  open: "未完成任务数量",
  completion_rate: "任务完成率",
  long_unfinished_count: "长期未完成任务数量",
  linkage_coverage: "运行关联覆盖率",
  linked_runs: "有效关联运行数",
  attributable_conversions: "可归因转化数量",
  unattributed_conversions: "不可归因转化数量",
  total_conversions: "转化总数",
  total_links: "关联记录数",
  evidence_completeness: "证据完整度",
};

const DIMENSION_TITLES: Record<string, string> = {
  execution_reliability: "执行可靠性",
  task_performance: "任务执行表现",
  business_linkage: "业务关联表现",
  data_quality: "数据质量",
};

function comparisonBadge(status: string | null | undefined): string {
  switch (status) {
    case "improved":
      return "bg-emerald-50 text-emerald-700 border-emerald-200";
    case "degraded":
      return "bg-red-50 text-red-700 border-red-200";
    case "unchanged":
      return "bg-slate-50 text-slate-600 border-slate-200";
    case "pending_review":
      return "bg-amber-50 text-amber-700 border-amber-200";
    case "insufficient_data":
      return "bg-slate-100 text-slate-600 border-slate-300";
    case "not_computable":
      return "bg-slate-100 text-slate-500 border-dashed border-slate-300";
    default:
      return "bg-slate-50 text-slate-500 border-slate-200";
  }
}

function implementationBadge(status: string | null | undefined): string {
  switch (status) {
    case "verified":
      return "bg-sky-50 text-sky-700 border-sky-200";
    case "observing":
      return "bg-indigo-50 text-indigo-700 border-indigo-200";
    case "reviewed":
      return "bg-emerald-50 text-emerald-700 border-emerald-200";
    case "pending_verification":
      return "bg-amber-50 text-amber-700 border-amber-200";
    default:
      return "bg-slate-100 text-slate-600 border-slate-300";
  }
}

function directionText(direction: string | null | undefined): string {
  switch (direction) {
    case "improved":
      return "改善";
    case "degraded":
      return "恶化";
    case "unchanged":
      return "无明显变化";
    case "not_computable":
      return "不可计算";
    default:
      return "—";
  }
}

function metricValueText(value: number | null | undefined, unit: string | undefined): string {
  if (value === null || value === undefined) return "不可计算";
  if (unit === "ratio") return `${(value * 100).toFixed(1)}%`;
  return String(value);
}

const DIAGNOSIS_TYPE_TITLES: Record<string, string> = {
  execution_reliability: "执行可靠性",
  task_performance: "任务执行表现",
  business_linkage: "业务关联表现",
  data_quality: "数据质量",
};

const REVIEW_ACTIONS: Array<{ key: string; label: string; hint: string }> = [
  { key: "accept", label: "接受建议", hint: "仅记录人工结论，不会修改规则配置" },
  { key: "reject", label: "拒绝建议", hint: "记录拒绝原因" },
  { key: "dismiss", label: "忽略建议", hint: "暂时不处理" },
  { key: "implement", label: "标记已实施", hint: "需记录实际操作人与对应规则版本" },
  { key: "reopen", label: "恢复待审核", hint: "重新评估该建议" },
];

const RECOMMENDATION_STATUS_FILTERS = [
  { key: "", label: "全部状态" },
  { key: "pending_review", label: "待审核" },
  { key: "accepted", label: "已接受" },
  { key: "rejected", label: "已拒绝" },
  { key: "implemented", label: "已实施" },
  { key: "dismissed", label: "已忽略" },
];

// 诊断结论统一着色：正常 / 需关注 / 严重 / 数据不足 / 不可计算 必须可区分
function conclusionBadge(status: string | null | undefined): string {
  switch (status) {
    case "normal":
      return "bg-emerald-50 text-emerald-700 border-emerald-200";
    case "attention":
      return "bg-amber-50 text-amber-700 border-amber-200";
    case "critical":
      return "bg-red-50 text-red-700 border-red-200";
    case "insufficient_data":
      return "bg-slate-100 text-slate-600 border-slate-300";
    case "not_computable":
      return "bg-slate-100 text-slate-500 border-dashed border-slate-300";
    default:
      return "bg-slate-50 text-slate-500 border-slate-200";
  }
}

function recommendationStatusBadge(status: string | null | undefined): string {
  switch (status) {
    case "pending_review":
      return "bg-amber-50 text-amber-700 border-amber-200";
    case "accepted":
      return "bg-sky-50 text-sky-700 border-sky-200";
    case "implemented":
      return "bg-emerald-50 text-emerald-700 border-emerald-200";
    case "rejected":
      return "bg-red-50 text-red-700 border-red-200";
    default:
      return "bg-slate-100 text-slate-600 border-slate-300";
  }
}

const TREND_GRANULARITIES = [
  { key: "day", label: "按日" },
  { key: "week", label: "按周" },
  { key: "month", label: "按月" },
];

const FAILURE_KIND_FILTERS = [
  { key: "", label: "全部失败类型" },
  { key: "business_mismatch", label: "业务条件不匹配" },
  { key: "precondition_unsatisfied", label: "前置条件不满足" },
  { key: "action_failed", label: "动作执行失败" },
  { key: "worker_error", label: "Worker 执行异常" },
  { key: "retry_exhausted", label: "重试耗尽" },
  { key: "manual_review", label: "人工接管" },
  { key: "other", label: "其他可识别异常" },
];

// 分母为零时后端返回 null：显示「不可计算」，绝不显示 0%
function rateText(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "不可计算";
  return `${(value * 100).toFixed(1)}%`;
}

function durationText(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  if (seconds < 60) return `${seconds.toFixed(1)} 秒`;
  if (seconds < 3600) return `${(seconds / 60).toFixed(1)} 分钟`;
  return `${(seconds / 3600).toFixed(1)} 小时`;
}

const SIMULATION_STATUSES = ["running", "completed", "failed"];

const RISK_LEVEL_LABELS: Record<string, string> = {
  low: "低风险",
  medium: "中风险",
  high: "高风险",
  critical: "严重风险",
};

const RISK_LEVEL_STYLES: Record<string, string> = {
  low: "bg-emerald-50 text-emerald-700",
  medium: "bg-amber-50 text-amber-700",
  high: "bg-orange-50 text-orange-700",
  critical: "bg-red-50 text-red-700",
};

const SIMULATION_STATUS_LABELS: Record<string, string> = {
  running: "仿真中",
  completed: "已完成",
  failed: "已失败",
};

const REASON_LABELS: Record<string, string> = {
  EVENT_TYPE_MISMATCH: "事件类型不匹配",
  OBJECT_TYPE_MISMATCH: "对象类型不匹配",
  OBJECT_ID_MISMATCH: "对象 ID 不匹配",
  PAYLOAD_EQUALS_MISMATCH: "payload 字段不相等",
  PAYLOAD_IN_MISMATCH: "payload 取值不在允许集合",
  PAYLOAD_NOT_IN_MISMATCH: "payload 取值在排除集合内",
  OUTSIDE_EFFECTIVE_WINDOW: "不在规则生效窗口内",
  RULE_NOT_ACTIVE: "规则未处于启用状态",
  CANDIDATE_ONLY: "候选规则仿真：条件满足，但规则未启用，发布后才会真实执行",
  GLOBALLY_PAUSED: "全局暂停生效",
  BRAND_PAUSED: "品牌暂停生效",
  RULE_PAUSED: "规则暂停生效",
  PRECONDITION_NOT_SATISFIED: "前置条件不满足",
  UNKNOWN_PRECONDITION: "前置条件类型未知",
  ACTION_NOT_ALLOWED: "动作类型不在白名单",
  ACTION_PARAMS_INVALID: "动作参数不合法",
  SAMPLE_INVALID: "样本格式不合法",
};

function reasonLabel(code: string | null | undefined): string {
  if (!code) return "—";
  return REASON_LABELS[code] ?? code;
}

function riskBadge(level: string | null | undefined) {
  const key = level || "low";
  return (
    <span className={`rounded px-1.5 py-0.5 text-[11px] ${RISK_LEVEL_STYLES[key] ?? "bg-slate-100 text-slate-600"}`}>
      {RISK_LEVEL_LABELS[key] ?? key}
    </span>
  );
}

function pauseText(pause: PauseFlags | null | undefined): string {
  if (!pause) return "—";
  if (pause.global) return pause.reason || "全局暂停";
  if (pause.brand) return pause.reason || "品牌暂停";
  if (pause.rule) return pause.reason || "规则暂停";
  return "无暂停";
}

function toIsoOrUndefined(value: string): string | undefined {
  const trimmed = value.trim();
  if (!trimmed) return undefined;
  const parsed = new Date(trimmed);
  if (Number.isNaN(parsed.getTime())) throw new Error(`时间格式无效：${trimmed}`);
  return parsed.toISOString();
}

const RUN_STATUSES = [
  "pending",
  "evaluating",
  "waiting",
  "running",
  "succeeded",
  "failed",
  "cancelled",
  "manual_review",
];

const EVENT_STATUSES = ["pending", "claimed", "processed", "failed", "skipped"];

const ACTION_TYPES = [
  "create_task",
  "create_task_group",
  "check_dependencies",
  "remind_owner",
  "route_to_manual",
];

const RULE_STATUSES = ["draft", "active", "paused", "archived"];

const PRECONDITION_TYPES = [
  "",
  "task_completed",
  "all_tasks_completed",
  "no_blocked_tasks",
  "dependency_satisfied",
];

const FALLBACK_LABELS: Labels = {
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
  event_type: {},
  action_type: {
    create_task: "创建执行任务",
    create_task_group: "按模板拆解任务组",
    check_dependencies: "检查前置依赖",
    remind_owner: "提醒负责人",
    route_to_manual: "转人工处理",
  },
  rule_status: { draft: "草稿", active: "已启用", paused: "已暂停", archived: "已归档" },
};

function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  return new Date(value).toLocaleString("zh-CN");
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function isForbidden(error: unknown): boolean {
  const message = errorMessage(error);
  return message.includes("403") || message.includes("无权限") || message.includes("RBAC");
}

function jsonText(value: Record<string, unknown> | null | undefined): string {
  if (!value || Object.keys(value).length === 0) return "—";
  return JSON.stringify(value);
}

function toJsonInput(value: string): Record<string, unknown> {
  const trimmed = value.trim();
  if (!trimmed) return {};
  const parsed = JSON.parse(trimmed);
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    throw new Error("必须是 JSON 对象，例如 {\"min_value\": 100}");
  }
  return parsed as Record<string, unknown>;
}

export default function GrowthAutomationPanel() {
  const { brands, brandId, setBrandId, loading: brandsLoading, error: brandsError } = useBrands();
  const [tab, setTab] = useState<TabKey>("overview");

  const [overview, setOverview] = useState<Overview | null>(null);
  const [rules, setRules] = useState<RuleRow[]>([]);
  const [events, setEvents] = useState<EventRow[]>([]);
  const [runs, setRuns] = useState<RunRow[]>([]);
  const [failures, setFailures] = useState<RunRow[]>([]);
  const [dependencies, setDependencies] = useState<DependencyRow[]>([]);
  const [pauses, setPauses] = useState<PauseRow[]>([]);
  const [selectedRule, setSelectedRule] = useState<RuleRow | null>(null);
  const [selectedRun, setSelectedRun] = useState<RunRow | null>(null);

  const [ruleStatusFilter, setRuleStatusFilter] = useState("");
  const [runStatusFilter, setRunStatusFilter] = useState("");
  const [eventStatusFilter, setEventStatusFilter] = useState("");

  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [forbidden, setForbidden] = useState(false);
  const [loading, setLoading] = useState(false);
  const [actionBusy, setActionBusy] = useState(false);

  const canEdit = payloadCanAction("generate_content");
  const canAdmin = payloadCanAction("publish_content");

  const labels = overview?.labels ?? FALLBACK_LABELS;

  // ---- 规则创建表单 ----
  const [ruleForm, setRuleForm] = useState({
    name: "",
    description: "",
    trigger_event_type: "",
    trigger_conditions: "",
    precondition_type: "",
    action_type: "create_task",
    action_params: "",
    priority: "100",
    max_retries: "3",
    retry_interval_seconds: "60",
  });
  const [ruleEditForm, setRuleEditForm] = useState({
    name: "",
    description: "",
    status: "active",
    trigger_conditions: "",
    precondition_type: "",
    action_params: "",
    priority: "100",
    max_retries: "3",
  });

  // ---- 依赖 / 暂停 / 人工接管表单 ----
  const [depForm, setDepForm] = useState({ run_id: "", depends_on_run_id: "", dependency_type: "all_completed" });
  const [pauseForm, setPauseForm] = useState({ scope: "brand", rule_id: "", reason: "" });
  const [manualReason, setManualReason] = useState("");

  // ---- P4-M18 仿真 / 风险 / 发布 ----
  const [simulations, setSimulations] = useState<SimulationRow[]>([]);
  const [simulationDetail, setSimulationDetail] = useState<SimulationRow | null>(null);
  const [riskResult, setRiskResult] = useState<RiskResult | null>(null);
  const [releaseEval, setReleaseEval] = useState<ReleaseEvaluation | null>(null);
  const [releases, setReleases] = useState<ReleaseRow[]>([]);
  const [simForm, setSimForm] = useState({ rule_id: "", rule_version: "", window_start: "", window_end: "", samples: "" });
  const [releaseForm, setReleaseForm] = useState({ rule_id: "", simulation_id: "", authorization_note: "" });
  const [simStatusFilter, setSimStatusFilter] = useState("");

  // ---- P4-M19 运营分析：时间范围 / 规则 / 失败类型 / 粒度筛选 ----
  const [analyticsFrom, setAnalyticsFrom] = useState("");
  const [analyticsTo, setAnalyticsTo] = useState("");
  const [analyticsRuleId, setAnalyticsRuleId] = useState("");
  const [analyticsFailureKind, setAnalyticsFailureKind] = useState("");
  const [analyticsGranularity, setAnalyticsGranularity] = useState("day");
  const [analytics, setAnalytics] = useState<{
    overview: AnalyticsOverview | null;
    rules: AnalyticsRulePayload | null;
    failures: FailurePayload | null;
    conversion: TaskConversionPayload | null;
    trends: TrendPayload | null;
    anomalies: AnomalyPayload | null;
  }>({ overview: null, rules: null, failures: null, conversion: null, trends: null, anomalies: null });
  const [analyticsLoading, setAnalyticsLoading] = useState(false);
  const [analyticsError, setAnalyticsError] = useState("");
  const [analyticsForbidden, setAnalyticsForbidden] = useState(false);

  // ---- P4-M20 转化关联分析：归因模型选择与独立载荷 ----
  const [attributionModel, setAttributionModel] = useState("first_touch");
  const [conversion, setConversion] = useState<{
    overview: ConversionOverview | null;
    rules: ConversionRulesPayload | null;
    trends: ConversionTrendsPayload | null;
    evidence: ConversionEvidencePayload | null;
    unattributed: ConversionUnattributedPayload | null;
  }>({ overview: null, rules: null, trends: null, evidence: null, unattributed: null });
  const [conversionBusy, setConversionBusy] = useState(false);
  const [conversionMessage, setConversionMessage] = useState("");
  const [conversionError, setConversionError] = useState("");

  const resetFeedback = useCallback(() => {
    setMessage("");
    setError("");
    setForbidden(false);
  }, []);

  const loadOverview = useCallback(async () => {
    if (!brandId) return;
    const data = await apiFetch<Overview>(`/api/v1/growth-automation/overview?brand_id=${brandId}`);
    setOverview(data);
  }, [brandId]);

  const loadRules = useCallback(async () => {
    if (!brandId) return;
    const query = new URLSearchParams({ brand_id: brandId });
    if (ruleStatusFilter) query.set("status", ruleStatusFilter);
    const data = await apiFetch<ListPayload<RuleRow>>(`/api/v1/growth-automation/rules?${query.toString()}`);
    setRules(data.items);
  }, [brandId, ruleStatusFilter]);

  const loadEvents = useCallback(async () => {
    if (!brandId) return;
    const query = new URLSearchParams({ brand_id: brandId, page: "1", page_size: "50" });
    if (eventStatusFilter) query.set("status", eventStatusFilter);
    const data = await apiFetch<ListPayload<EventRow>>(`/api/v1/growth-automation/events?${query.toString()}`);
    setEvents(data.items);
  }, [brandId, eventStatusFilter]);

  const loadRuns = useCallback(async () => {
    if (!brandId) return;
    const query = new URLSearchParams({ brand_id: brandId, page: "1", page_size: "50" });
    if (runStatusFilter) query.set("status", runStatusFilter);
    const data = await apiFetch<ListPayload<RunRow>>(`/api/v1/growth-automation/runs?${query.toString()}`);
    setRuns(data.items);
  }, [brandId, runStatusFilter]);

  const loadFailures = useCallback(async () => {
    if (!brandId) return;
    const [failed, manual] = await Promise.all([
      apiFetch<ListPayload<RunRow>>(`/api/v1/growth-automation/runs?brand_id=${brandId}&status=failed&page=1&page_size=50`),
      apiFetch<ListPayload<RunRow>>(
        `/api/v1/growth-automation/runs?brand_id=${brandId}&status=manual_review&page=1&page_size=50`,
      ),
    ]);
    setFailures([...failed.items, ...manual.items]);
  }, [brandId]);

  const loadDependencies = useCallback(async () => {
    if (!brandId) return;
    const data = await apiFetch<ListPayload<DependencyRow>>(`/api/v1/growth-automation/dependencies?brand_id=${brandId}`);
    setDependencies(data.items);
  }, [brandId]);

  const loadPauses = useCallback(async () => {
    if (!brandId) return;
    const [brandRows, globalRows] = await Promise.all([
      apiFetch<ListPayload<PauseRow>>(`/api/v1/growth-automation/pauses?brand_id=${brandId}`),
      apiFetch<ListPayload<PauseRow>>("/api/v1/growth-automation/pauses?scope=global"),
    ]);
    const merged = [...brandRows.items, ...globalRows.items];
    const seen = new Set<string>();
    setPauses(merged.filter((row) => (seen.has(row.id) ? false : (seen.add(row.id), true))));
  }, [brandId]);

  // ---- P4-M18 仿真 / 发布数据加载 ----
  const loadSimulations = useCallback(async () => {
    if (!brandId) return;
    const query = new URLSearchParams({ brand_id: brandId, limit: "50" });
    if (simStatusFilter) query.set("status", simStatusFilter);
    const data = await apiFetch<ListPayload<SimulationRow>>(`/api/v1/growth-automation/simulations?${query.toString()}`);
    setSimulations(data.items ?? []);
  }, [brandId, simStatusFilter]);

  const loadReleases = useCallback(async () => {
    if (!brandId) return;
    if (!releaseForm.rule_id) {
      setReleases([]);
      return;
    }
    const data = await apiFetch<ListPayload<ReleaseRow>>(
      `/api/v1/growth-automation/rules/${releaseForm.rule_id}/release-history`,
    );
    setReleases(data.items ?? []);
  }, [brandId, releaseForm.rule_id]);

  const runLoaders = useCallback(async () => {
    resetFeedback();
    setLoading(true);
    try {
      await Promise.all([loadOverview(), loadRules(), loadEvents(), loadRuns(), loadPauses(), loadSimulations()]);
    } catch (err) {
      if (isForbidden(err)) setForbidden(true);
      else setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [loadOverview, loadRules, loadEvents, loadRuns, loadPauses, loadSimulations, resetFeedback]);

  useEffect(() => {
    void runLoaders();
  }, [runLoaders]);

  // ---- P4-M19 运营分析数据加载（全部来自真实统计接口，不含任何 mock 数据）----
  const analyticsQuery = useCallback(
    (extra: Record<string, string> = {}) => {
      const query = new URLSearchParams({ brand_id: brandId, timezone_offset_minutes: "480" });
      if (analyticsFrom) query.set("date_from", new Date(analyticsFrom).toISOString());
      if (analyticsTo) query.set("date_to", new Date(analyticsTo).toISOString());
      if (analyticsRuleId) query.set("rule_ids", analyticsRuleId);
      Object.entries(extra).forEach(([key, value]) => {
        if (value) query.set(key, value);
      });
      return query.toString();
    },
    [brandId, analyticsFrom, analyticsTo, analyticsRuleId],
  );

  const loadAnalytics = useCallback(async () => {
    if (!brandId) return;
    setAnalyticsLoading(true);
    setAnalyticsError("");
    setAnalyticsForbidden(false);
    try {
      const [ov, rl, fa, cv, tr, an] = await Promise.all([
        apiFetch<AnalyticsOverview>(`/api/v1/growth-automation/analytics/overview?${analyticsQuery()}`),
        apiFetch<AnalyticsRulePayload>(
          `/api/v1/growth-automation/analytics/rules?${analyticsQuery({ page: "1", page_size: "50" })}`,
        ),
        apiFetch<FailurePayload>(
          `/api/v1/growth-automation/analytics/failures?${analyticsQuery({ failure_kind: analyticsFailureKind })}`,
        ),
        apiFetch<TaskConversionPayload>(
          `/api/v1/growth-automation/analytics/task-conversion?${analyticsQuery({ page: "1", page_size: "50" })}`,
        ),
        apiFetch<TrendPayload>(
          `/api/v1/growth-automation/analytics/trends?${analyticsQuery({ granularity: analyticsGranularity })}`,
        ),
        apiFetch<AnomalyPayload>(`/api/v1/growth-automation/analytics/anomalies?${analyticsQuery()}`),
      ]);
      setAnalytics({ overview: ov, rules: rl, failures: fa, conversion: cv, trends: tr, anomalies: an });
    } catch (err) {
      if (isForbidden(err)) setAnalyticsForbidden(true);
      else setAnalyticsError(errorMessage(err));
    } finally {
      setAnalyticsLoading(false);
    }
  }, [brandId, analyticsQuery, analyticsFailureKind, analyticsGranularity]);

  useEffect(() => {
    if (tab !== "analytics") return;
    void loadAnalytics();
  }, [tab, loadAnalytics]);

  // ---- P4-M20 转化关联分析加载（模型切换时重新加载全部 5 个只读端点）----
  const loadConversion = useCallback(async () => {
    if (!brandId) return;
    setConversionBusy(true);
    setConversionError("");
    try {
      const q = (extra: Record<string, string> = {}) =>
        analyticsQuery({ attribution_model: attributionModel, page: "1", page_size: "50", ...extra });
      const [ov, rl, tr, ev, un] = await Promise.all([
        apiFetch<ConversionOverview>(`/api/v1/growth-automation/analytics/conversions/overview?${q()}`),
        apiFetch<ConversionRulesPayload>(`/api/v1/growth-automation/analytics/conversions/rules?${q()}`),
        apiFetch<ConversionTrendsPayload>(
          `/api/v1/growth-automation/analytics/conversions/trends?${q({ granularity: analyticsGranularity })}`,
        ),
        apiFetch<ConversionEvidencePayload>(
          `/api/v1/growth-automation/analytics/conversions/evidence?${q()}`,
        ),
        apiFetch<ConversionUnattributedPayload>(
          `/api/v1/growth-automation/analytics/conversions/unattributed?${q()}`,
        ),
      ]);
      setConversion({ overview: ov, rules: rl, trends: tr, evidence: ev, unattributed: un });
    } catch (err) {
      if (isForbidden(err)) setAnalyticsForbidden(true);
      else setConversionError(errorMessage(err));
    } finally {
      setConversionBusy(false);
    }
  }, [brandId, analyticsQuery, attributionModel, analyticsGranularity]);

  useEffect(() => {
    if (tab !== "analytics") return;
    void loadConversion();
  }, [tab, loadConversion]);

  // ---- P4-M21 诊断与建议：筛选条件、状态与加载（全部只读 GET）----
  const [diagFrom, setDiagFrom] = useState("");
  const [diagTo, setDiagTo] = useState("");
  const [diagRuleId, setDiagRuleId] = useState("");
  const [diagStatusFilter, setDiagStatusFilter] = useState("");
  const [diagDetailRuleId, setDiagDetailRuleId] = useState("");
  const [selectedRecommendationId, setSelectedRecommendationId] = useState("");
  const [reviewNote, setReviewNote] = useState("");
  const [diagnostics, setDiagnostics] = useState<DiagnosticsState>({
    overview: null,
    rules: null,
    detail: null,
    recommendations: null,
    recommendation: null,
  });
  const [diagBusy, setDiagBusy] = useState(false);
  const [diagMessage, setDiagMessage] = useState("");
  const [diagError, setDiagError] = useState("");
  const [diagForbidden, setDiagForbidden] = useState(false);

  const diagQuery = useCallback(
    (extra: Record<string, string> = {}) => {
      const query = new URLSearchParams({ brand_id: brandId, timezone_offset_minutes: "480" });
      if (diagFrom) query.set("date_from", new Date(diagFrom).toISOString());
      if (diagTo) query.set("date_to", new Date(diagTo).toISOString());
      if (diagRuleId) query.set("rule_ids", diagRuleId);
      Object.entries(extra).forEach(([key, value]) => {
        if (value) query.set(key, value);
      });
      return query.toString();
    },
    [brandId, diagFrom, diagTo, diagRuleId],
  );

  const loadDiagnostics = useCallback(async () => {
    if (!brandId) return;
    setDiagBusy(true);
    setDiagError("");
    setDiagForbidden(false);
    try {
      const [ov, rl, rc] = await Promise.all([
        apiFetch<DiagnosticsOverview>(
          `/api/v1/growth-automation/diagnostics/overview?${diagQuery()}`,
        ),
        apiFetch<DiagnosticsRulesPayload>(
          `/api/v1/growth-automation/diagnostics/rules?${diagQuery({ page: "1", page_size: "50" })}`,
        ),
        apiFetch<DiagnosticsRecommendationsPayload>(
          `/api/v1/growth-automation/diagnostics/recommendations?${diagQuery({
            status: diagStatusFilter,
            page: "1",
            page_size: "50",
          })}`,
        ),
      ]);
      setDiagnostics((prev) => ({ ...prev, overview: ov, rules: rl, recommendations: rc }));
    } catch (err) {
      if (isForbidden(err)) setDiagForbidden(true);
      else setDiagError(errorMessage(err));
    } finally {
      setDiagBusy(false);
    }
  }, [brandId, diagQuery, diagStatusFilter]);

  useEffect(() => {
    if (tab !== "diagnostics") return;
    void loadDiagnostics();
  }, [tab, loadDiagnostics]);

  const loadDiagnosticsDetail = useCallback(async () => {
    if (!brandId || !diagDetailRuleId) {
      setDiagnostics((prev) => ({ ...prev, detail: null }));
      return;
    }
    setDiagBusy(true);
    setDiagError("");
    try {
      const detail = await apiFetch<DiagnosticsRuleDetail>(
        `/api/v1/growth-automation/diagnostics/rules/${diagDetailRuleId}?${diagQuery({
          page: "1",
          page_size: "20",
        })}`,
      );
      setDiagnostics((prev) => ({ ...prev, detail }));
    } catch (err) {
      if (isForbidden(err)) setDiagForbidden(true);
      else setDiagError(errorMessage(err));
    } finally {
      setDiagBusy(false);
    }
  }, [brandId, diagDetailRuleId, diagQuery]);

  useEffect(() => {
    if (tab !== "diagnostics") return;
    void loadDiagnosticsDetail();
  }, [tab, loadDiagnosticsDetail]);

  const loadRecommendationDetail = useCallback(async () => {
    if (!selectedRecommendationId) {
      setDiagnostics((prev) => ({ ...prev, recommendation: null }));
      return;
    }
    setDiagBusy(true);
    setDiagError("");
    try {
      const item = await apiFetch<RecommendationDetail>(
        `/api/v1/growth-automation/diagnostics/recommendations/${selectedRecommendationId}`,
      );
      setDiagnostics((prev) => ({ ...prev, recommendation: item }));
    } catch (err) {
      if (isForbidden(err)) setDiagForbidden(true);
      else setDiagError(errorMessage(err));
    } finally {
      setDiagBusy(false);
    }
  }, [selectedRecommendationId]);

  useEffect(() => {
    if (tab !== "diagnostics") return;
    void loadRecommendationDetail();
  }, [tab, loadRecommendationDetail]);

  // 人工审核：只写入建议状态与审核历史，绝不修改规则配置（后端同样禁止）
  async function submitRecommendationReview(action: string) {
    if (!selectedRecommendationId) return;
    setDiagBusy(true);
    setDiagMessage("");
    setDiagError("");
    try {
      await apiFetch<RecommendationDetail>(
        `/api/v1/growth-automation/diagnostics/recommendations/${selectedRecommendationId}/review?action=${action}`,
        { method: "POST", body: JSON.stringify({ note: reviewNote }) },
      );
      setDiagMessage("建议审核已记录；规则配置未被修改，如需调整请走 M18 仿真与安全发布流程。");
      setReviewNote("");
      await Promise.all([loadRecommendationDetail(), loadDiagnostics(), loadDiagnosticsDetail()]);
    } catch (err) {
      if (isForbidden(err)) setDiagForbidden(true);
      else setDiagError(errorMessage(err));
    } finally {
      setDiagBusy(false);
    }
  }

  // ---- P4-M22 实施验证与效果复盘：只读 M21 建议、人工记录实施、人工复核复盘 ----
  const [implStatusFilter, setImplStatusFilter] = useState("");
  const [selectedImplementationId, setSelectedImplementationId] = useState("");
  const [optimization, setOptimization] = useState<OptimizationState>({
    implementations: null,
    detail: null,
    history: null,
  });
  const [optBusy, setOptBusy] = useState(false);
  const [optMessage, setOptMessage] = useState("");
  const [optError, setOptError] = useState("");
  const [optForbidden, setOptForbidden] = useState(false);
  const [implForm, setImplForm] = useState({
    recommendation_id: "",
    rule_id: "",
    implemented_rule_version: "",
    implemented_at: "",
    implementation_note: "",
    measures: "",
    observation_days: "7",
    evidence_text: "",
  });
  const [comparisonForm, setComparisonForm] = useState({
    baseline_window_start: "",
    baseline_window_end: "",
    after_window_start: "",
    after_window_end: "",
  });
  const [decisionForm, setDecisionForm] = useState({
    decision: "keep",
    target_status: "",
    comparison_id: "",
    note: "",
    evidence_text: "",
  });
  const [reviewNoteInput, setReviewNoteInput] = useState("");

  const optQuery = useCallback(
    (extra: Record<string, string> = {}) => {
      const query = new URLSearchParams({ brand_id: brandId });
      Object.entries(extra).forEach(([key, value]) => {
        if (value) query.set(key, value);
      });
      return query.toString();
    },
    [brandId],
  );

  const loadImplementations = useCallback(async () => {
    if (!brandId) return;
    setOptBusy(true);
    setOptError("");
    setOptForbidden(false);
    try {
      const payload = await apiFetch<ImplementationListPayload>(
        `/api/v1/growth-automation/diagnostics/implementations?${optQuery({
          status: implStatusFilter,
          page: "1",
          page_size: "50",
        })}`,
      );
      setOptimization((prev) => ({ ...prev, implementations: payload }));
    } catch (err) {
      if (isForbidden(err)) setOptForbidden(true);
      else setOptError(errorMessage(err));
    } finally {
      setOptBusy(false);
    }
  }, [brandId, optQuery, implStatusFilter]);

  useEffect(() => {
    if (tab !== "diagnostics") return;
    void loadImplementations();
  }, [tab, loadImplementations]);

  const loadImplementationDetail = useCallback(async () => {
    if (!selectedImplementationId) {
      setOptimization((prev) => ({ ...prev, detail: null, history: null }));
      return;
    }
    setOptBusy(true);
    setOptError("");
    try {
      const [detail, history] = await Promise.all([
        apiFetch<ImplementationDetail>(
          `/api/v1/growth-automation/diagnostics/implementations/${selectedImplementationId}`,
        ),
        apiFetch<ImplementationHistoryPayload>(
          `/api/v1/growth-automation/diagnostics/implementations/${selectedImplementationId}/history`,
        ),
      ]);
      setOptimization((prev) => ({ ...prev, detail, history }));
    } catch (err) {
      if (isForbidden(err)) setOptForbidden(true);
      else setOptError(errorMessage(err));
    } finally {
      setOptBusy(false);
    }
  }, [selectedImplementationId]);

  useEffect(() => {
    if (tab !== "diagnostics") return;
    void loadImplementationDetail();
  }, [tab, loadImplementationDetail]);

  // 记录实施：只写入实施事实与可信版本证据，不修改规则（后端同样硬约束）
  async function submitImplementation() {
    const recommendationId = implForm.recommendation_id.trim();
    if (!recommendationId) {
      setOptError("请选择已接受建议");
      return;
    }
    const versionText = implForm.implemented_rule_version.trim();
    if (!/^\d+$/.test(versionText)) {
      setOptError("实施后规则版本必须为正整数");
      return;
    }
    let evidence: Record<string, unknown> = {};
    try {
      evidence = toJsonInput(implForm.evidence_text);
    } catch (err) {
      setOptError(errorMessage(err));
      return;
    }
    setOptBusy(true);
    setOptMessage("");
    setOptError("");
    try {
      const body: Record<string, unknown> = {
        implemented_rule_version: Number(versionText),
        implementation_note: implForm.implementation_note.trim(),
        measures: implForm.measures.trim(),
        observation_days: Number(implForm.observation_days || "7"),
        implementation_evidence: evidence,
      };
      if (implForm.rule_id.trim()) body.rule_id = implForm.rule_id.trim();
      if (implForm.implemented_at.trim()) body.implemented_at = new Date(implForm.implemented_at).toISOString();
      const result = await apiFetch<ImplementationDetail & { created: boolean }>(
        `/api/v1/growth-automation/diagnostics/recommendations/${recommendationId}/implementations`,
        { method: "POST", body: JSON.stringify(body) },
      );
      setOptMessage(
        result.created
          ? "实施记录已创建（系统未修改任何规则，如需调整请人工走规则管理与安全发布流程）。"
          : "该建议已有实施记录，已返回既有记录（幂等）。",
      );
      setSelectedImplementationId(result.implementation.id);
      await Promise.all([loadImplementations(), loadImplementationDetail()]);
    } catch (err) {
      if (isForbidden(err)) setOptForbidden(true);
      else setOptError(errorMessage(err));
    } finally {
      setOptBusy(false);
    }
  }

  // 开始观察：仅 verified → observing 的人工推进；待核实实施不允许进入观察
  async function startReview() {
    if (!selectedImplementationId) return;
    setOptBusy(true);
    setOptMessage("");
    setOptError("");
    try {
      await apiFetch<ImplementationDetail>(
        `/api/v1/growth-automation/diagnostics/implementations/${selectedImplementationId}/start-review`,
        { method: "POST", body: JSON.stringify({ note: reviewNoteInput }) },
      );
      setOptMessage("已进入观察中；系统不会修改或暂停任何规则。");
      setReviewNoteInput("");
      await Promise.all([loadImplementationDetail(), loadImplementations()]);
    } catch (err) {
      if (isForbidden(err)) setOptForbidden(true);
      else setOptError(errorMessage(err));
    } finally {
      setOptBusy(false);
    }
  }

  // 生成复盘快照：后端只读 M17-M20 真实数据，样本不足返回 insufficient_data
  async function createComparison() {
    if (!selectedImplementationId) return;
    setOptBusy(true);
    setOptMessage("");
    setOptError("");
    try {
      const body: Record<string, unknown> = {};
      Object.entries(comparisonForm).forEach(([key, value]) => {
        if (value) body[key] = new Date(value).toISOString();
      });
      const result = await apiFetch<{
        created: boolean;
        comparison: ComparisonRow;
        implementation_status: string;
        implementation_status_label: string | null;
      }>(
        `/api/v1/growth-automation/diagnostics/implementations/${selectedImplementationId}/comparisons`,
        { method: "POST", body: JSON.stringify(body) },
      );
      setOptMessage(
        result.created
          ? `复盘快照已生成：${result.comparison.comparison_status_label}（客观观察，不代表因果结论）。`
          : "该统计窗口已有复盘快照，已返回既有快照（幂等，不覆盖历史）。",
      );
      await Promise.all([loadImplementationDetail(), loadImplementations()]);
    } catch (err) {
      if (isForbidden(err)) setOptForbidden(true);
      else setOptError(errorMessage(err));
    } finally {
      setOptBusy(false);
    }
  }

  // 人工复盘决策：只记录人的决定，系统不执行回退，回退需人工走原流程
  async function submitDecision() {
    if (!selectedImplementationId) return;
    let evidence: Record<string, unknown> = {};
    try {
      evidence = toJsonInput(decisionForm.evidence_text);
    } catch (err) {
      setOptError(errorMessage(err));
      return;
    }
    setOptBusy(true);
    setOptMessage("");
    setOptError("");
    try {
      const body: Record<string, unknown> = {
        decision: decisionForm.decision,
        note: decisionForm.note.trim(),
        evidence,
      };
      if (decisionForm.comparison_id) body.comparison_id = decisionForm.comparison_id;
      if (decisionForm.target_status) body.target_status = decisionForm.target_status;
      await apiFetch<ImplementationDetail>(
        `/api/v1/growth-automation/diagnostics/implementations/${selectedImplementationId}/reviews`,
        { method: "POST", body: JSON.stringify(body) },
      );
      setOptMessage("人工决策已追加记录；系统未执行任何规则修改或回退。");
      setDecisionForm((prev) => ({ ...prev, note: "", evidence_text: "", target_status: "" }));
      await Promise.all([loadImplementationDetail(), loadImplementations()]);
    } catch (err) {
      if (isForbidden(err)) setOptForbidden(true);
      else setOptError(errorMessage(err));
    } finally {
      setOptBusy(false);
    }
  }

  // 触发诊断：调用显式 POST 端点，GET 查询不会产生任何写入
  async function triggerDiagnosis(ruleId: string) {
    if (!brandId || !ruleId) return;
    setDiagBusy(true);
    setDiagMessage("");
    setDiagError("");
    try {
      const result = await apiFetch<{
        diagnostics_created: number;
        diagnostics_skipped_idempotent: number;
        recommendations_created: number;
      }>(`/api/v1/growth-automation/diagnostics/rules/${ruleId}/diagnose?${diagQuery()}`, {
        method: "POST",
        body: JSON.stringify({}),
      });
      setDiagMessage(
        `诊断完成：新增 ${result.diagnostics_created} 条，幂等跳过 ${result.diagnostics_skipped_idempotent} 条，新增建议 ${result.recommendations_created} 条。`,
      );
      await Promise.all([loadDiagnostics(), loadDiagnosticsDetail()]);
    } catch (err) {
      if (isForbidden(err)) setDiagForbidden(true);
      else setDiagError(errorMessage(err));
    } finally {
      setDiagBusy(false);
    }
  }

  // ---- P4-M20 维护端点：只在证据链成立时建立关联（分析 GET 不写库）----
  async function buildConversionLinks() {
    if (!brandId) return;
    setConversionBusy(true);
    setConversionMessage("");
    setConversionError("");
    try {
      const result = await apiFetch<{ results: { attribution_model: string; total_runs_scanned: number; runs_with_links: number; total_links_created: number }[] }>(
        `/api/v1/growth-automation/analytics/conversions/links/build?${analyticsQuery({ attribution_model: attributionModel })}`,
        { method: "POST" },
      );
      const summary = result.results
        .map(
          (r) =>
            `${r.attribution_model}：扫描 ${r.total_runs_scanned} 运行，建立 ${r.total_links_created} 条关联`,
        )
        .join("；");
      setConversionMessage(`关联构建完成：${summary}`);
      await loadConversion();
    } catch (err) {
      if (isForbidden(err)) setAnalyticsForbidden(true);
      else setConversionError(errorMessage(err));
    } finally {
      setConversionBusy(false);
    }
  }

  useEffect(() => {
    if (tab !== "failures") return;
    resetFeedback();
    void loadFailures().catch((err) => setError(errorMessage(err)));
  }, [tab, loadFailures, resetFeedback]);

  useEffect(() => {
    if (tab !== "dependencies") return;
    resetFeedback();
    void loadDependencies().catch((err) => setError(errorMessage(err)));
  }, [tab, loadDependencies, resetFeedback]);

  useEffect(() => {
    if (tab !== "simulation") return;
    resetFeedback();
    void loadSimulations().catch((err) => setError(errorMessage(err)));
  }, [tab, loadSimulations, resetFeedback]);

  useEffect(() => {
    if (tab !== "release") return;
    resetFeedback();
    void Promise.all([loadSimulations(), loadReleases()]).catch((err) => setError(errorMessage(err)));
  }, [tab, loadSimulations, loadReleases, resetFeedback]);

  // ============================================================
  // 规则
  // ============================================================

  async function submitCreateRule() {
    if (!brandId) return;
    resetFeedback();
    setActionBusy(true);
    try {
      const body: Record<string, unknown> = {
        brand_id: brandId,
        name: ruleForm.name,
        description: ruleForm.description,
        trigger_event_type: ruleForm.trigger_event_type,
        trigger_conditions: toJsonInput(ruleForm.trigger_conditions),
        action_type: ruleForm.action_type,
        action_params: toJsonInput(ruleForm.action_params),
        priority: Number(ruleForm.priority),
        max_retries: Number(ruleForm.max_retries),
        retry_interval_seconds: Number(ruleForm.retry_interval_seconds),
      };
      if (ruleForm.precondition_type) body.precondition = { type: ruleForm.precondition_type };
      const created = await apiFetch<RuleRow>("/api/v1/growth-automation/rules", {
        method: "POST",
        body: JSON.stringify(body),
      });
      setMessage(`规则「${created.name}」已创建，当前版本 v${created.current_version}`);
      setRuleForm((prev) => ({ ...prev, name: "", description: "", trigger_conditions: "", action_params: "" }));
      await Promise.all([loadRules(), loadOverview()]);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setActionBusy(false);
    }
  }

  // keepFeedback：更新后刷新详情时保留"新版本已生成"提示，避免覆盖成功反馈
  async function openRuleDetail(ruleId: string, keepFeedback = false) {
    if (!keepFeedback) resetFeedback();
    setLoading(true);
    try {
      const detail = await apiFetch<RuleRow>(`/api/v1/growth-automation/rules/${ruleId}`);
      setSelectedRule(detail);
      setRuleEditForm({
        name: detail.name,
        description: detail.description,
        status: detail.status,
        trigger_conditions: Object.keys(detail.trigger_conditions).length
          ? JSON.stringify(detail.trigger_conditions)
          : "",
        precondition_type: String((detail.precondition || {}).type ?? ""),
        action_params: Object.keys(detail.action_params).length ? JSON.stringify(detail.action_params) : "",
        priority: String(detail.priority),
        max_retries: String(detail.max_retries),
      });
      setTab("rule-detail");
    } catch (err) {
      if (isForbidden(err)) setForbidden(true);
      else setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }

  async function submitUpdateRule() {
    if (!selectedRule) return;
    resetFeedback();
    setActionBusy(true);
    try {
      const body: Record<string, unknown> = {
        name: ruleEditForm.name,
        description: ruleEditForm.description,
        status: ruleEditForm.status,
        trigger_conditions: toJsonInput(ruleEditForm.trigger_conditions),
        action_params: toJsonInput(ruleEditForm.action_params),
        priority: Number(ruleEditForm.priority),
        max_retries: Number(ruleEditForm.max_retries),
        precondition: ruleEditForm.precondition_type ? { type: ruleEditForm.precondition_type } : {},
      };
      const updated = await apiFetch<RuleRow>(`/api/v1/growth-automation/rules/${selectedRule.id}`, {
        method: "PATCH",
        body: JSON.stringify(body),
      });
      setMessage(`规则已更新，新版本 v${updated.current_version}（历史版本保留）`);
      await openRuleDetail(selectedRule.id, true);
      await loadRules();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setActionBusy(false);
    }
  }

  async function toggleRuleStatus(rule: RuleRow) {
    resetFeedback();
    setActionBusy(true);
    try {
      const nextStatus = rule.status === "active" ? "paused" : "active";
      await apiFetch<RuleRow>(`/api/v1/growth-automation/rules/${rule.id}`, {
        method: "PATCH",
        body: JSON.stringify({ status: nextStatus }),
      });
      setMessage(`规则「${rule.name}」已切换为 ${labels.rule_status[nextStatus] ?? nextStatus}`);
      await Promise.all([loadRules(), loadOverview()]);
      if (selectedRule && selectedRule.id === rule.id) await openRuleDetail(rule.id, true);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setActionBusy(false);
    }
  }

  // ============================================================
  // 运行实例
  // ============================================================

  async function openRunDetail(runId: string) {
    resetFeedback();
    try {
      const detail = await apiFetch<RunRow>(`/api/v1/growth-automation/runs/${runId}`);
      setSelectedRun(detail);
      setManualReason("");
    } catch (err) {
      setError(errorMessage(err));
    }
  }

  async function retryRun(run: RunRow) {
    resetFeedback();
    setActionBusy(true);
    try {
      await apiFetch<RunRow>(`/api/v1/growth-automation/runs/${run.id}/retry`, { method: "POST" });
      setMessage("已提交人工重执行，旧执行历史保留");
      await Promise.all([loadRuns(), loadFailures(), loadOverview()]);
      if (selectedRun && selectedRun.id === run.id) await openRunDetail(run.id);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setActionBusy(false);
    }
  }

  async function cancelRun(run: RunRow) {
    resetFeedback();
    setActionBusy(true);
    try {
      await apiFetch<RunRow>(`/api/v1/growth-automation/runs/${run.id}/cancel`, {
        method: "POST",
        body: JSON.stringify({ reason: "人工取消" }),
      });
      setMessage("运行实例已取消");
      await Promise.all([loadRuns(), loadFailures(), loadOverview()]);
      if (selectedRun && selectedRun.id === run.id) await openRunDetail(run.id);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setActionBusy(false);
    }
  }

  async function assignManual(run: RunRow) {
    resetFeedback();
    setActionBusy(true);
    try {
      await apiFetch<RunRow>(`/api/v1/growth-automation/runs/${run.id}/manual-review`, {
        method: "POST",
        body: JSON.stringify({ reason: manualReason || "人工接管" }),
      });
      setMessage("已转人工接管，系统不再自动重试该实例");
      await Promise.all([loadRuns(), loadFailures(), loadOverview()]);
      if (selectedRun && selectedRun.id === run.id) await openRunDetail(run.id);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setActionBusy(false);
    }
  }

  // ============================================================
  // 依赖 / 暂停
  // ============================================================

  async function submitDependency() {
    resetFeedback();
    setActionBusy(true);
    try {
      await apiFetch("/api/v1/growth-automation/dependencies", {
        method: "POST",
        body: JSON.stringify(depForm),
      });
      setMessage("依赖关系已创建（跨品牌与循环依赖会被拒绝）");
      setDepForm((prev) => ({ ...prev, run_id: "", depends_on_run_id: "" }));
      await loadDependencies();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setActionBusy(false);
    }
  }

  async function submitPause() {
    resetFeedback();
    setActionBusy(true);
    try {
      const body: Record<string, unknown> = { scope: pauseForm.scope, reason: pauseForm.reason };
      if (pauseForm.scope === "brand") body.brand_id = brandId;
      if (pauseForm.scope === "rule") body.rule_id = pauseForm.rule_id;
      const result = await apiFetch<{ id: string; message: string }>("/api/v1/growth-automation/pauses", {
        method: "POST",
        body: JSON.stringify(body),
      });
      setMessage(result.message);
      setPauseForm((prev) => ({ ...prev, reason: "" }));
      await Promise.all([loadPauses(), loadOverview()]);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setActionBusy(false);
    }
  }

  async function resumePause(row: PauseRow) {
    resetFeedback();
    setActionBusy(true);
    try {
      await apiFetch(`/api/v1/growth-automation/pauses/${row.id}/resume`, { method: "POST" });
      setMessage("暂停已解除");
      await Promise.all([loadPauses(), loadOverview()]);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setActionBusy(false);
    }
  }

  // ============================================================
  // P4-M18 仿真 / 风险 / 发布
  // ============================================================

  async function submitSimulation() {
    if (!brandId) return;
    resetFeedback();
    setActionBusy(true);
    try {
      const body: Record<string, unknown> = {};
      if (simForm.rule_version.trim()) body.rule_version = Number(simForm.rule_version);
      const windowStart = toIsoOrUndefined(simForm.window_start);
      const windowEnd = toIsoOrUndefined(simForm.window_end);
      if (windowStart) body.window_start = windowStart;
      if (windowEnd) body.window_end = windowEnd;
      if (simForm.samples.trim()) {
        const parsed = JSON.parse(simForm.samples);
        if (!Array.isArray(parsed)) throw new Error("仿真样本必须是 JSON 数组");
        body.samples = parsed;
      }
      const result = await apiFetch<SimulationRow>(
        `/api/v1/growth-automation/rules/${simForm.rule_id}/simulate`,
        { method: "POST", body: JSON.stringify(body) },
      );
      setSimulationDetail(result);
      setMessage(`仿真完成：${result.matched_count} 匹配 / ${result.unmatched_count} 未匹配，预计创建任务 ${result.expected_task_count} 个${result.candidate_only ? `，候选命中 ${result.candidate_matched_count ?? 0} 个（规则未发布，当前不会真实执行）` : ""}（风险 ${RISK_LEVEL_LABELS[result.risk_level] ?? result.risk_level}）`);
      setSimForm((prev) => ({ ...prev, samples: "" }));
      await Promise.all([loadSimulations(), loadOverview()]);
    } catch (err) {
      if (isForbidden(err)) setForbidden(true);
      else setError(errorMessage(err));
    } finally {
      setActionBusy(false);
    }
  }

  async function openSimulationDetail(simulationId: string) {
    resetFeedback();
    setLoading(true);
    try {
      const detail = await apiFetch<SimulationRow>(`/api/v1/growth-automation/simulations/${simulationId}`);
      setSimulationDetail(detail);
      setSimForm((prev) => ({ ...prev, rule_id: detail.rule_id, rule_version: String(detail.rule_version) }));
    } catch (err) {
      if (isForbidden(err)) setForbidden(true);
      else setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }

  async function runRiskCheck() {
    if (!brandId || !simForm.rule_id) return;
    resetFeedback();
    setActionBusy(true);
    try {
      const query = new URLSearchParams({ brand_id: brandId });
      if (simForm.rule_version.trim()) query.set("rule_version", simForm.rule_version.trim());
      const result = await apiFetch<RiskResult>(
        `/api/v1/growth-automation/rules/${simForm.rule_id}/risk-check?${query.toString()}`,
      );
      setRiskResult(result);
      setMessage(`风险检查完成：${RISK_LEVEL_LABELS[result.risk_level] ?? result.risk_level}${result.blocking ? "（阻断发布）" : "（可发布）"}`);
    } catch (err) {
      if (isForbidden(err)) setForbidden(true);
      else setError(errorMessage(err));
    } finally {
      setActionBusy(false);
    }
  }

  async function runReleaseValidation(silent = false) {
    if (!brandId || !releaseForm.rule_id) return;
    if (!silent) resetFeedback();
    if (!silent) setActionBusy(true);
    try {
      const result = await apiFetch<ReleaseEvaluation>(
        `/api/v1/growth-automation/rules/${releaseForm.rule_id}/validate-release`,
        { method: "POST" },
      );
      setReleaseEval(result);
      if (!silent) {
        setMessage(result.can_release ? "满足发布条件，可进行人工授权发布" : "当前不满足发布条件");
      }
      await loadReleases();
    } catch (err) {
      if (isForbidden(err)) setForbidden(true);
      else setError(errorMessage(err));
    } finally {
      if (!silent) setActionBusy(false);
    }
  }

  async function submitRelease() {
    if (!brandId || !releaseForm.rule_id) return;
    resetFeedback();
    setActionBusy(true);
    try {
      const result = await apiFetch<ReleaseRow>(
        `/api/v1/growth-automation/rules/${releaseForm.rule_id}/publish`,
        {
          method: "POST",
          body: JSON.stringify({
            authorized: true,
            authorization_note: releaseForm.authorization_note,
            rule_version: releaseEval?.current_version,
            simulation_id: releaseForm.simulation_id || undefined,
          }),
        },
      );
      const successMessage = `发布成功：v${result.rule_version} ${result.from_status} → ${result.to_status}`;
      setReleaseForm((prev) => ({ ...prev, authorization_note: "", simulation_id: "" }));
      await Promise.all([loadReleases(), loadRules(), loadOverview(), loadSimulations()]);
      await runReleaseValidation(true);
      setMessage(successMessage);
    } catch (err) {
      if (isForbidden(err)) setForbidden(true);
      else setError(errorMessage(err));
    } finally {
      setActionBusy(false);
    }
  }

  // ============================================================
  // 渲染
  // ============================================================

  if (brandsLoading) {
    return <LoadingState label="品牌加载中…" />;
  }
  if (brandsError) {
    return <ErrorState message={brandsError} />;
  }
  if (forbidden) {
    return <ErrorState message="无权限访问增长执行自动化（需要 content.view 权限）" />;
  }
  if (brands.length === 0) {
    return <EmptyState label="暂无可用品牌" hint="请先创建品牌后再配置自动化规则" />;
  }

  const activeEventTypes = Object.keys(labels.event_type).sort();

  return (
    <div className="space-y-4">
      <header className="card">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-xl font-bold">增长执行自动化与触发编排</h1>
            <p className="text-xs text-slate-500 mt-1">
              业务事件 → 规则匹配 → 前置条件 → 运行实例 → 白名单动作 → 幂等回执 → 执行任务更新 → 执行历史；
              不自动投放、不扣款、不改预算、不自动批准决策或内容。
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <select
              className="input w-48"
              value={brandId}
              onChange={(event) => setBrandId(event.target.value)}
              aria-label="选择品牌"
            >
              {brands.map((brand) => (
                <option key={brand.id} value={brand.id}>
                  {brand.name}
                </option>
              ))}
            </select>
            <button className="btn-ghost" onClick={() => void runLoaders()} disabled={loading || actionBusy}>
              刷新
            </button>
          </div>
        </div>
        {overview?.global_paused && (
          <p className="mt-2 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-700">
            全局暂停已开启：所有品牌的所有规则停止触发。原因：{overview.global_pause?.reason || "未填写"}
          </p>
        )}
        {message && <p className="mt-2 text-xs text-brand break-all">{message}</p>}
        {error && <p className="mt-2 text-xs text-red-600 break-all">{error}</p>}
      </header>

      <nav className="flex flex-wrap gap-2">
        {TABS.map((item) => (
          <button
            key={item.key}
            onClick={() => setTab(item.key)}
            className={`rounded-lg px-3 py-1.5 text-sm border ${
              tab === item.key
                ? "bg-brand text-white border-brand"
                : "bg-white text-slate-600 border-slate-300 hover:bg-slate-100"
            }`}
          >
            {item.label}
          </button>
        ))}
      </nav>

      {loading && <LoadingState label="自动化数据加载中…" />}

      {/* 1. 总览 */}
      {!loading && tab === "overview" && (
        <section className="space-y-3">
          {!overview ? (
            <EmptyState label="暂无自动化总览数据" hint="创建规则后这里会显示真实统计" />
          ) : (
            <>
              <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                {[
                  { label: "规则总数", value: overview.rule_count },
                  { label: "已启用规则", value: overview.active_rules },
                  { label: "已暂停规则", value: overview.paused_rules },
                  { label: "待处理运行", value: overview.pending_runs },
                  { label: "失败运行", value: overview.failed_runs },
                  { label: "人工接管", value: overview.manual_review_runs },
                  { label: "成功运行", value: overview.succeeded_runs },
                  { label: "待投递事件", value: overview.pending_events },
                ].map((item) => (
                  <div key={item.label} className="card">
                    <div className="text-xs text-slate-500">{item.label}</div>
                    <div className="text-2xl font-bold">{item.value}</div>
                  </div>
                ))}
              </div>
              <div className="grid gap-3 md:grid-cols-2">
                <div className="card">
                  <h2 className="text-sm font-semibold">运行实例状态分布</h2>
                  <div className="mt-2 flex flex-wrap gap-3 text-xs text-slate-600">
                    {RUN_STATUSES.map((key) => (
                      <span key={key}>
                        {labels.run_status[key] ?? key}：{overview.run_status_counts[key] ?? 0}
                      </span>
                    ))}
                  </div>
                </div>
                <div className="card">
                  <h2 className="text-sm font-semibold">事件投递状态分布</h2>
                  <div className="mt-2 flex flex-wrap gap-3 text-xs text-slate-600">
                    {EVENT_STATUSES.map((key) => (
                      <span key={key}>
                        {labels.event_status[key] ?? key}：{overview.event_status_counts[key] ?? 0}
                      </span>
                    ))}
                  </div>
                  <p className="mt-2 text-[11px] text-slate-400">数据更新时间：{formatDate(overview.generated_at)}</p>
                </div>
              </div>
              <div className="card">
                <h2 className="text-sm font-semibold">安全边界</h2>
                <ul className="mt-2 list-disc pl-5 text-[11px] text-slate-500">
                  {overview.notes.map((note) => (
                    <li key={note}>{note}</li>
                  ))}
                </ul>
              </div>
              <div className="card">
                <h2 className="text-sm font-semibold">最近事件</h2>
                <table className="mt-2 w-full text-xs">
                  <thead>
                    <tr className="text-left text-slate-500">
                      <th className="py-1">事件类型</th>
                      <th>状态</th>
                      <th>重试</th>
                      <th>发生时间</th>
                    </tr>
                  </thead>
                  <tbody>
                    {events.slice(0, 10).map((row) => (
                      <tr key={row.id} className="border-t border-slate-100">
                        <td className="py-1">{labels.event_type[row.event_type] ?? row.event_type}</td>
                        <td>{labels.event_status[row.status] ?? row.status}</td>
                        <td>{row.retry_count}</td>
                        <td>{formatDate(row.occurred_at)}</td>
                      </tr>
                    ))}
                    {events.length === 0 && (
                      <tr>
                        <td colSpan={4} className="py-2 text-slate-400">
                          暂无事件
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </section>
      )}

      {/* 2. 规则管理 */}
      {!loading && tab === "rules" && (
        <section className="space-y-3">
          {canEdit ? (
            <div className="card space-y-2">
              <h2 className="text-sm font-semibold">创建自动化规则</h2>
              <div className="grid gap-2 md:grid-cols-2">
                <input
                  className="input"
                  placeholder="规则名称"
                  value={ruleForm.name}
                  onChange={(event) => setRuleForm((prev) => ({ ...prev, name: event.target.value }))}
                />
                <input
                  className="input"
                  placeholder="规则说明（可选）"
                  value={ruleForm.description}
                  onChange={(event) => setRuleForm((prev) => ({ ...prev, description: event.target.value }))}
                />
                <select
                  className="input"
                  aria-label="触发事件类型"
                  value={ruleForm.trigger_event_type}
                  onChange={(event) => setRuleForm((prev) => ({ ...prev, trigger_event_type: event.target.value }))}
                >
                  <option value="">选择触发事件类型</option>
                  {activeEventTypes.map((key) => (
                    <option key={key} value={key}>
                      {labels.event_type[key] ?? key}
                    </option>
                  ))}
                </select>
                <select
                  className="input"
                  aria-label="动作类型"
                  value={ruleForm.action_type}
                  onChange={(event) => setRuleForm((prev) => ({ ...prev, action_type: event.target.value }))}
                >
                  {ACTION_TYPES.map((key) => (
                    <option key={key} value={key}>
                      {labels.action_type[key] ?? key}
                    </option>
                  ))}
                </select>
                <select
                  className="input"
                  aria-label="前置条件"
                  value={ruleForm.precondition_type}
                  onChange={(event) => setRuleForm((prev) => ({ ...prev, precondition_type: event.target.value }))}
                >
                  {PRECONDITION_TYPES.map((key) => (
                    <option key={key || "none"} value={key}>
                      {key ? `前置条件：${key}` : "无前置条件"}
                    </option>
                  ))}
                </select>
                <input
                  className="input"
                  placeholder='动作参数 JSON，如 {"task_type":"content_create","title":"复核内容"}'
                  value={ruleForm.action_params}
                  onChange={(event) => setRuleForm((prev) => ({ ...prev, action_params: event.target.value }))}
                />
                <input
                  className="input"
                  placeholder='触发条件 JSON（结构化过滤，禁止任意代码），如 {"min_value":100}'
                  value={ruleForm.trigger_conditions}
                  onChange={(event) => setRuleForm((prev) => ({ ...prev, trigger_conditions: event.target.value }))}
                />
                <div className="flex gap-2">
                  <input
                    className="input"
                    placeholder="优先级"
                    value={ruleForm.priority}
                    onChange={(event) => setRuleForm((prev) => ({ ...prev, priority: event.target.value }))}
                  />
                  <input
                    className="input"
                    placeholder="最大重试"
                    value={ruleForm.max_retries}
                    onChange={(event) => setRuleForm((prev) => ({ ...prev, max_retries: event.target.value }))}
                  />
                  <input
                    className="input"
                    placeholder="重试间隔(秒)"
                    value={ruleForm.retry_interval_seconds}
                    onChange={(event) =>
                      setRuleForm((prev) => ({ ...prev, retry_interval_seconds: event.target.value }))
                    }
                  />
                </div>
              </div>
              <button
                className="btn"
                onClick={() => void submitCreateRule()}
                disabled={actionBusy || !ruleForm.name || !ruleForm.trigger_event_type}
              >
                创建规则（自动生成 v1 快照）
              </button>
            </div>
          ) : (
            <EmptyState label="当前账号只读" hint="需要 content.edit 权限才能创建或修改规则" />
          )}

          <div className="card space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-semibold">规则列表</h2>
              <select
                className="input w-40"
                aria-label="规则状态筛选"
                value={ruleStatusFilter}
                onChange={(event) => setRuleStatusFilter(event.target.value)}
              >
                <option value="">全部状态</option>
                {RULE_STATUSES.map((key) => (
                  <option key={key} value={key}>
                    {labels.rule_status[key] ?? key}
                  </option>
                ))}
              </select>
            </div>
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-slate-500">
                  <th className="py-1">名称</th>
                  <th>触发事件</th>
                  <th>动作</th>
                  <th>优先级</th>
                  <th>版本</th>
                  <th>状态</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {rules.map((rule) => (
                  <tr key={rule.id} className="border-t border-slate-100">
                    <td className="py-1">{rule.name}</td>
                    <td>{labels.event_type[rule.trigger_event_type] ?? rule.trigger_event_type}</td>
                    <td>{labels.action_type[rule.action_type] ?? rule.action_type}</td>
                    <td>{rule.priority}</td>
                    <td>v{rule.current_version}</td>
                    <td>{labels.rule_status[rule.status] ?? rule.status}</td>
                    <td className="space-x-2">
                      <button className="btn-ghost" onClick={() => void openRuleDetail(rule.id)}>
                        详情
                      </button>
                      {canEdit && (
                        <button className="btn-ghost" onClick={() => void toggleRuleStatus(rule)} disabled={actionBusy}>
                          {rule.status === "active" ? "暂停" : "启用"}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
                {rules.length === 0 && (
                  <tr>
                    <td colSpan={7} className="py-2 text-slate-400">
                      暂无规则
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* 3. 规则详情与版本 */}
      {!loading && tab === "rule-detail" && (
        <section className="space-y-3">
          {!selectedRule ? (
            <EmptyState label="未选择规则" hint="请在规则管理页点击「详情」" />
          ) : (
            <>
              <div className="card space-y-2">
                <h2 className="text-sm font-semibold">规则详情：{selectedRule.name}</h2>
                <div className="grid gap-2 text-xs md:grid-cols-2">
                  <div>触发事件：{labels.event_type[selectedRule.trigger_event_type] ?? selectedRule.trigger_event_type}</div>
                  <div>动作：{labels.action_type[selectedRule.action_type] ?? selectedRule.action_type}</div>
                  <div>触发条件：{jsonText(selectedRule.trigger_conditions)}</div>
                  <div>前置条件：{jsonText(selectedRule.precondition)}</div>
                  <div>动作参数：{jsonText(selectedRule.action_params)}</div>
                  <div>当前版本：v{selectedRule.current_version}</div>
                  <div>状态：{labels.rule_status[selectedRule.status] ?? selectedRule.status}</div>
                  <div>生效窗口：{formatDate(selectedRule.effective_from)} ~ {formatDate(selectedRule.effective_to)}</div>
                </div>
                <div className="flex flex-wrap gap-2 pt-1">
                  <button
                    className="btn-ghost"
                    onClick={() => {
                      setSimForm((prev) => ({ ...prev, rule_id: selectedRule.id, rule_version: String(selectedRule.current_version) }));
                      setTab("simulation");
                    }}
                  >
                    仿真此规则
                  </button>
                  <button
                    className="btn-ghost"
                    onClick={() => {
                      setSimForm((prev) => ({ ...prev, rule_id: selectedRule.id, rule_version: String(selectedRule.current_version) }));
                      setTab("risk");
                    }}
                  >
                    风险检查
                  </button>
                  {canAdmin && (
                    <button
                      className="btn-ghost"
                      onClick={() => {
                        setReleaseForm((prev) => ({ ...prev, rule_id: selectedRule.id }));
                        setTab("release");
                      }}
                    >
                      安全发布
                    </button>
                  )}
                </div>
              </div>

              {canEdit && (
                <div className="card space-y-2">
                  <h2 className="text-sm font-semibold">更新规则（保存后生成新版本快照，历史不可覆盖）</h2>
                  <div className="grid gap-2 md:grid-cols-2">
                    <input
                      className="input"
                      value={ruleEditForm.name}
                      onChange={(event) => setRuleEditForm((prev) => ({ ...prev, name: event.target.value }))}
                      aria-label="规则名称"
                    />
                    <select
                      className="input"
                      aria-label="规则状态"
                      value={ruleEditForm.status}
                      onChange={(event) => setRuleEditForm((prev) => ({ ...prev, status: event.target.value }))}
                    >
                      {RULE_STATUSES.map((key) => (
                        <option key={key} value={key}>
                          {labels.rule_status[key] ?? key}
                        </option>
                      ))}
                    </select>
                    <input
                      className="input"
                      value={ruleEditForm.trigger_conditions}
                      onChange={(event) =>
                        setRuleEditForm((prev) => ({ ...prev, trigger_conditions: event.target.value }))
                      }
                      placeholder="触发条件 JSON"
                    />
                    <input
                      className="input"
                      value={ruleEditForm.action_params}
                      onChange={(event) => setRuleEditForm((prev) => ({ ...prev, action_params: event.target.value }))}
                      placeholder="动作参数 JSON"
                    />
                    <select
                      className="input"
                      aria-label="前置条件"
                      value={ruleEditForm.precondition_type}
                      onChange={(event) =>
                        setRuleEditForm((prev) => ({ ...prev, precondition_type: event.target.value }))
                      }
                    >
                      {PRECONDITION_TYPES.map((key) => (
                        <option key={key || "none"} value={key}>
                          {key ? `前置条件：${key}` : "无前置条件"}
                        </option>
                      ))}
                    </select>
                    <div className="flex gap-2">
                      <input
                        className="input"
                        value={ruleEditForm.priority}
                        onChange={(event) => setRuleEditForm((prev) => ({ ...prev, priority: event.target.value }))}
                        placeholder="优先级"
                      />
                      <input
                        className="input"
                        value={ruleEditForm.max_retries}
                        onChange={(event) => setRuleEditForm((prev) => ({ ...prev, max_retries: event.target.value }))}
                        placeholder="最大重试"
                      />
                    </div>
                  </div>
                  <button className="btn" onClick={() => void submitUpdateRule()} disabled={actionBusy}>
                    保存并生成新版本
                  </button>
                </div>
              )}

              <div className="card">
                <h2 className="text-sm font-semibold">版本快照（运行实例保留触发时的规则版本）</h2>
                <table className="mt-2 w-full text-xs">
                  <thead>
                    <tr className="text-left text-slate-500">
                      <th className="py-1">版本</th>
                      <th>快照</th>
                      <th>创建人</th>
                      <th>创建时间</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(selectedRule.versions ?? []).map((row) => (
                      <tr key={row.version} className="border-t border-slate-100">
                        <td className="py-1">v{row.version}</td>
                        <td className="break-all">{jsonText(row.snapshot)}</td>
                        <td>{row.created_by}</td>
                        <td>{formatDate(row.created_at)}</td>
                      </tr>
                    ))}
                    {(selectedRule.versions ?? []).length === 0 && (
                      <tr>
                        <td colSpan={4} className="py-2 text-slate-400">
                          暂无版本记录
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </section>
      )}

      {/* 4. 运行记录 */}
      {!loading && tab === "runs" && (
        <section className="space-y-3">
          <div className="card space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-semibold">自动化运行记录</h2>
              <div className="flex gap-2">
                <select
                  className="input w-40"
                  aria-label="运行状态筛选"
                  value={runStatusFilter}
                  onChange={(event) => setRunStatusFilter(event.target.value)}
                >
                  <option value="">全部状态</option>
                  {RUN_STATUSES.map((key) => (
                    <option key={key} value={key}>
                      {labels.run_status[key] ?? key}
                    </option>
                  ))}
                </select>
                <select
                  className="input w-40"
                  aria-label="事件状态筛选"
                  value={eventStatusFilter}
                  onChange={(event) => setEventStatusFilter(event.target.value)}
                >
                  <option value="">全部事件状态</option>
                  {EVENT_STATUSES.map((key) => (
                    <option key={key} value={key}>
                      {labels.event_status[key] ?? key}
                    </option>
                  ))}
                </select>
              </div>
            </div>
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-slate-500">
                  <th className="py-1">创建时间</th>
                  <th>规则版本</th>
                  <th>状态</th>
                  <th>重试</th>
                  <th>失败原因</th>
                  <th>执行任务</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((run) => (
                  <tr key={run.id} className="border-t border-slate-100">
                    <td className="py-1">{formatDate(run.created_at)}</td>
                    <td>v{run.rule_version}</td>
                    <td>{labels.run_status[run.status] ?? run.status}</td>
                    <td>{run.retry_count}</td>
                    <td className="break-all">{run.failure_reason ?? "—"}</td>
                    <td className="break-all">{run.execution_task_id ?? "—"}</td>
                    <td>
                      <button className="btn-ghost" onClick={() => void openRunDetail(run.id)}>
                        详情
                      </button>
                    </td>
                  </tr>
                ))}
                {runs.length === 0 && (
                  <tr>
                    <td colSpan={7} className="py-2 text-slate-400">
                      暂无运行记录
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>

          <div className="card">
            <h2 className="text-sm font-semibold">事件记录</h2>
            <table className="mt-2 w-full text-xs">
              <thead>
                <tr className="text-left text-slate-500">
                  <th className="py-1">事件类型</th>
                  <th>对象</th>
                  <th>状态</th>
                  <th>重试</th>
                  <th>去重键</th>
                  <th>处理时间</th>
                </tr>
              </thead>
              <tbody>
                {events.map((row) => (
                  <tr key={row.id} className="border-t border-slate-100">
                    <td className="py-1">{labels.event_type[row.event_type] ?? row.event_type}</td>
                    <td>{row.object_type}</td>
                    <td>{labels.event_status[row.status] ?? row.status}</td>
                    <td>{row.retry_count}</td>
                    <td className="break-all">{row.dedup_key ?? "—"}</td>
                    <td>{formatDate(row.processed_at)}</td>
                  </tr>
                ))}
                {events.length === 0 && (
                  <tr>
                    <td colSpan={6} className="py-2 text-slate-400">
                      暂无事件
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>

          {selectedRun && (
            <div className="card space-y-2">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold">运行详情（追加式历史）</h2>
                <button className="btn-ghost" onClick={() => setSelectedRun(null)}>
                  关闭
                </button>
              </div>
              <div className="grid gap-2 text-xs md:grid-cols-2">
                <div>状态：{labels.run_status[selectedRun.status] ?? selectedRun.status}</div>
                <div>规则版本：v{selectedRun.rule_version}</div>
                <div>幂等键：{selectedRun.idempotent_key}</div>
                <div>前置条件结果：{jsonText(selectedRun.precondition_result)}</div>
                <div>计划动作：{jsonText(selectedRun.planned_action)}</div>
                <div>实际动作：{jsonText(selectedRun.actual_action)}</div>
                <div>失败分类：{selectedRun.failure_class ?? "—"}</div>
                <div>失败原因：{selectedRun.failure_reason ?? "—"}</div>
                <div>重试次数：{selectedRun.retry_count}</div>
                <div>租约状态：{selectedRun.lease_active ? "执行中（已锁定）" : "未持有"}</div>
                <div>租约到期：{formatDate(selectedRun.lease_expires_at)}</div>
                <div>最近执行：{formatDate(selectedRun.started_at ?? selectedRun.finished_at)}</div>
                <div>人工接管：{selectedRun.manual_review_reason ?? "—"}</div>
                <div>接管人：{selectedRun.manual_review_by ?? "—"}</div>
                <div className="md:col-span-2">等待原因：{
                  String((selectedRun.precondition_result ?? {}).reason ?? "—")
                }</div>
              </div>
              {(selectedRun.receipts ?? []).length > 0 && (
                <table className="w-full text-xs">
                  <thead>
                    <tr className="text-left text-slate-500">
                      <th className="py-1">动作回执</th>
                      <th>结果</th>
                      <th>幂等键</th>
                      <th>错误</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(selectedRun.receipts ?? []).map((row, index) => (
                      <tr key={`${row.idempotent_key}-${index}`} className="border-t border-slate-100">
                        <td className="py-1">{row.action_type}</td>
                        <td>{row.success ? "成功" : "失败"} {jsonText(row.result)}</td>
                        <td className="break-all">{row.idempotent_key}</td>
                        <td>{row.error_message ?? "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              <table className="w-full text-xs">
                <thead>
                  <tr className="text-left text-slate-500">
                    <th className="py-1">时间</th>
                    <th>动作</th>
                    <th>状态变化</th>
                    <th>执行人</th>
                    <th>备注</th>
                  </tr>
                </thead>
                <tbody>
                  {(selectedRun.history ?? []).map((row, index) => (
                    <tr key={`${row.action}-${index}`} className="border-t border-slate-100">
                      <td className="py-1">{formatDate(row.created_at)}</td>
                      <td>{row.action}</td>
                      <td>
                        {row.from_status ?? "—"} → {row.to_status ?? "—"}
                      </td>
                      <td>{row.actor}</td>
                      <td>{row.note}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {/* 5. 失败处理 */}
      {!loading && tab === "failures" && (
        <section className="space-y-3">
          <div className="card">
            <h2 className="text-sm font-semibold">失败与人工接管运行实例</h2>
            <p className="mt-1 text-[11px] text-slate-400">
              失败实例可人工重执行（保留旧历史）；人工接管后系统不再自动重试，避免无限重试。
            </p>
            <table className="mt-2 w-full text-xs">
              <thead>
                <tr className="text-left text-slate-500">
                  <th className="py-1">创建时间</th>
                  <th>状态</th>
                  <th>重试</th>
                  <th>失败原因</th>
                  <th>失败分类</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {failures.map((run) => (
                  <tr key={run.id} className="border-t border-slate-100">
                    <td className="py-1">{formatDate(run.created_at)}</td>
                    <td>{labels.run_status[run.status] ?? run.status}</td>
                    <td>{run.retry_count}</td>
                    <td className="break-all">{run.failure_reason ?? "—"}</td>
                    <td>{run.failure_class ?? "—"}</td>
                    <td className="space-x-2">
                      {canEdit && run.status === "failed" && (
                        <button className="btn-ghost" onClick={() => void retryRun(run)} disabled={actionBusy}>
                          人工重执行
                        </button>
                      )}
                      {canEdit && (run.status === "failed" || run.status === "manual_review") && (
                        <button className="btn-ghost" onClick={() => void cancelRun(run)} disabled={actionBusy}>
                          取消
                        </button>
                      )}
                      {canAdmin && run.status !== "manual_review" && (
                        <button className="btn-ghost" onClick={() => void assignManual(run)} disabled={actionBusy}>
                          转人工
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
                {failures.length === 0 && (
                  <tr>
                    <td colSpan={6} className="py-2 text-slate-400">
                      暂无失败或人工接管实例
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
            <input
              className="input mt-2"
              placeholder="人工接管原因（可选）"
              value={manualReason}
              onChange={(event) => setManualReason(event.target.value)}
            />
          </div>
        </section>
      )}

      {/* 6. 依赖关系 */}
      {!loading && tab === "dependencies" && (
        <section className="space-y-3">
          {canEdit && (
            <div className="card space-y-2">
              <h2 className="text-sm font-semibold">创建运行实例依赖（跨品牌与循环依赖会被拒绝）</h2>
              <div className="grid gap-2 md:grid-cols-3">
                <input
                  className="input"
                  placeholder="运行实例 ID"
                  value={depForm.run_id}
                  onChange={(event) => setDepForm((prev) => ({ ...prev, run_id: event.target.value }))}
                />
                <input
                  className="input"
                  placeholder="前置运行实例 ID"
                  value={depForm.depends_on_run_id}
                  onChange={(event) => setDepForm((prev) => ({ ...prev, depends_on_run_id: event.target.value }))}
                />
                <select
                  className="input"
                  aria-label="依赖类型"
                  value={depForm.dependency_type}
                  onChange={(event) => setDepForm((prev) => ({ ...prev, dependency_type: event.target.value }))}
                >
                  <option value="all_completed">全部前置完成</option>
                  <option value="any_completed">任一前置完成</option>
                </select>
              </div>
              <button
                className="btn"
                onClick={() => void submitDependency()}
                disabled={actionBusy || !depForm.run_id || !depForm.depends_on_run_id}
              >
                添加依赖
              </button>
            </div>
          )}
          <div className="card">
            <h2 className="text-sm font-semibold">依赖关系列表</h2>
            <table className="mt-2 w-full text-xs">
              <thead>
                <tr className="text-left text-slate-500">
                  <th className="py-1">运行实例</th>
                  <th>依赖前置</th>
                  <th>类型</th>
                  <th>创建时间</th>
                </tr>
              </thead>
              <tbody>
                {dependencies.map((row) => (
                  <tr key={`${row.run_id}-${row.depends_on_run_id}`} className="border-t border-slate-100">
                    <td className="py-1 break-all">{row.run_id}</td>
                    <td className="break-all">{row.depends_on_run_id}</td>
                    <td>{row.dependency_type}</td>
                    <td>{formatDate(row.created_at)}</td>
                  </tr>
                ))}
                {dependencies.length === 0 && (
                  <tr>
                    <td colSpan={4} className="py-2 text-slate-400">
                      暂无依赖关系
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* 8. 规则仿真（只读，不产生真实副作用） */}
      {!loading && tab === "simulation" && (
        <section className="space-y-3">
          <div className="card space-y-2">
            <h2 className="text-sm font-semibold">规则只读仿真</h2>
            <p className="text-xs text-slate-500">
              使用指定版本的规则快照与真实业务数据做只读推演，不创建任务、不生成运行实例、不写真实回执、不调用动作执行器。
            </p>
            {canEdit ? (
              <>
                <div className="grid gap-2 md:grid-cols-2">
                  <select
                    className="input"
                    aria-label="选择仿真规则"
                    value={simForm.rule_id}
                    onChange={(event) => setSimForm((prev) => ({ ...prev, rule_id: event.target.value }))}
                  >
                    <option value="">选择规则</option>
                    {rules.map((rule) => (
                      <option key={rule.id} value={rule.id}>
                        {rule.name}（v{rule.current_version}）
                      </option>
                    ))}
                  </select>
                  <input
                    className="input"
                    aria-label="仿真规则版本"
                    placeholder="规则版本（留空 = 当前版本）"
                    value={simForm.rule_version}
                    onChange={(event) => setSimForm((prev) => ({ ...prev, rule_version: event.target.value }))}
                  />
                  <input
                    className="input"
                    aria-label="仿真开始时间"
                    type="datetime-local"
                    value={simForm.window_start}
                    onChange={(event) => setSimForm((prev) => ({ ...prev, window_start: event.target.value }))}
                  />
                  <input
                    className="input"
                    aria-label="仿真结束时间"
                    type="datetime-local"
                    value={simForm.window_end}
                    onChange={(event) => setSimForm((prev) => ({ ...prev, window_end: event.target.value }))}
                  />
                </div>
                <textarea
                  className="input min-h-24 font-mono text-xs"
                  aria-label="仿真样本 JSON 数组"
                  placeholder={'可选：仿真事件样本 JSON 数组，如 [{"event_type":"task.completed","object_type":"task","object_id":"t1","payload":{"status":"done"}}]'}
                  value={simForm.samples}
                  onChange={(event) => setSimForm((prev) => ({ ...prev, samples: event.target.value }))}
                />
                <div className="flex flex-wrap gap-2">
                  <button
                    className="btn"
                    onClick={() => void submitSimulation()}
                    disabled={actionBusy || !simForm.rule_id}
                  >
                    执行仿真
                  </button>
                  <button
                    className="btn-ghost"
                    onClick={() => void runRiskCheck()}
                    disabled={actionBusy || !simForm.rule_id}
                  >
                    检查此规则风险
                  </button>
                </div>
              </>
            ) : (
              <p className="text-xs text-slate-400">需要 content.edit 权限才能执行仿真（只读角色可查看历史仿真结果）。</p>
            )}
          </div>

          {simulationDetail && (
            <div className="card space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-sm font-semibold">仿真详情（v{simulationDetail.rule_version}）</h2>
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  {riskBadge(simulationDetail.risk_level)}
                  <span className="text-slate-500">{SIMULATION_STATUS_LABELS[simulationDetail.simulation_status] ?? simulationDetail.simulation_status}</span>
                </div>
              </div>
              <div className="grid grid-cols-2 gap-2 text-xs md:grid-cols-4">
                <div>样本：{simulationDetail.sample_count}</div>
                <div>匹配：{simulationDetail.matched_count}</div>
                <div>未匹配：{simulationDetail.unmatched_count}</div>
                <div>预计任务：{simulationDetail.expected_task_count}</div>
                <div>预计动作：{simulationDetail.expected_action_count}</div>
                <div>候选命中：{simulationDetail.candidate_matched_count ?? 0}</div>
                <div>发布后预计任务：{simulationDetail.projected_task_count ?? simulationDetail.expected_task_count}</div>
                <div>规则状态：{simulationDetail.lifecycle_status ?? "—"}</div>
                <div>当前可执行：{simulationDetail.executable_now ? "是" : "否"}</div>
                <div>创建人：{simulationDetail.created_by}</div>
                <div>开始：{formatDate(simulationDetail.started_at)}</div>
                <div>结束：{formatDate(simulationDetail.finished_at)}</div>
              </div>
              {simulationDetail.lifecycle_note && (
                <p className="rounded bg-slate-50 px-3 py-2 text-xs text-slate-600">{simulationDetail.lifecycle_note}</p>
              )}
              {simulationDetail.candidate_only && (
                <p className="rounded bg-amber-50 px-3 py-2 text-xs text-amber-700">
                  候选仿真：规则尚未发布，条件匹配只代表发布后预计触发，当前不会真实执行。
                </p>
              )}
              {simulationDetail.failure_reason && (
                <p className="rounded bg-red-50 px-3 py-2 text-xs text-red-700">失败原因：{simulationDetail.failure_reason}</p>
              )}
              {(simulationDetail.risk_reasons ?? []).length > 0 && (
                <div className="space-y-1">
                  <h3 className="text-xs font-semibold text-slate-500">风险提示</h3>
                  {(simulationDetail.risk_reasons ?? []).map((finding, index) => (
                    <p key={`${finding.code}-${index}`} className="text-xs text-slate-600">
                      · [{finding.level}] {finding.reason} — {finding.suggestion}
                    </p>
                  ))}
                </div>
              )}
              <div className="max-h-96 overflow-auto rounded border border-slate-200">
                <table className="w-full text-xs">
                  <thead className="sticky top-0 bg-slate-50">
                    <tr className="text-left text-slate-500">
                      <th className="py-1 pl-2">#</th>
                      <th>事件</th>
                      <th>匹配</th>
                      <th>未匹配原因</th>
                      <th>预计动作</th>
                      <th>预计任务</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(simulationDetail.results ?? []).map((row) => (
                      <tr key={row.sample_index} className="border-t border-slate-100">
                        <td className="py-1 pl-2">{row.sample_index}</td>
                        <td className="break-all">{jsonText(row.event_snapshot)}</td>
                        <td>{row.matched ? "是" : "否"}</td>
                        <td className="break-all">{row.matched ? "—" : `${reasonLabel(row.reason_code)}${row.reason ? `：${row.reason}` : ""}`}</td>
                        <td className="break-all">{row.matched ? jsonText(row.planned_action) : "—"}</td>
                        <td>{row.matched ? row.expected_task_count : "—"}</td>
                      </tr>
                    ))}
                    {(simulationDetail.results ?? []).length === 0 && (
                      <tr>
                        <td colSpan={6} className="py-2 pl-2 text-slate-400">无样本结果</td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          <div className="card">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-semibold">仿真历史（独立存储，与真实执行完全隔离）</h2>
              <select
                className="input w-40"
                aria-label="仿真状态筛选"
                value={simStatusFilter}
                onChange={(event) => setSimStatusFilter(event.target.value)}
              >
                <option value="">全部状态</option>
                {SIMULATION_STATUSES.map((key) => (
                  <option key={key} value={key}>
                    {SIMULATION_STATUS_LABELS[key] ?? key}
                  </option>
                ))}
              </select>
            </div>
            <table className="mt-2 w-full text-xs">
              <thead>
                <tr className="text-left text-slate-500">
                  <th className="py-1">时间</th>
                  <th>规则版本</th>
                  <th>状态</th>
                  <th>规则状态</th>
                  <th>匹配</th>
                  <th>候选命中</th>
                  <th>预计任务</th>
                  <th>风险</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {simulations.map((sim) => (
                  <tr key={sim.simulation_id} className="border-t border-slate-100">
                    <td className="py-1">{formatDate(sim.created_at)}</td>
                    <td>v{sim.rule_version}</td>
                    <td>{SIMULATION_STATUS_LABELS[sim.simulation_status] ?? sim.simulation_status}</td>
                    <td>{`${sim.lifecycle_status ?? "—"}${sim.candidate_only ? "（候选）" : ""}`}</td>
                    <td>{sim.matched_count}</td>
                    <td>{sim.candidate_matched_count ?? 0}</td>
                    <td>{sim.expected_task_count}</td>
                    <td>{riskBadge(sim.risk_level)}</td>
                    <td>
                      <button className="btn-ghost" onClick={() => void openSimulationDetail(sim.simulation_id)}>
                        查看详情
                      </button>
                    </td>
                  </tr>
                ))}
                {simulations.length === 0 && (
                  <tr>
                    <td colSpan={9} className="py-2 text-slate-400">暂无仿真记录</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* 9. 风险检查 */}
      {!loading && tab === "risk" && (
        <section className="space-y-3">
          <div className="card space-y-2">
            <h2 className="text-sm font-semibold">规则静态风险检查</h2>
            <div className="grid gap-2 md:grid-cols-2">
              <select
                className="input"
                aria-label="风险检查规则"
                value={simForm.rule_id}
                onChange={(event) => setSimForm((prev) => ({ ...prev, rule_id: event.target.value }))}
              >
                <option value="">选择规则</option>
                {rules.map((rule) => (
                  <option key={rule.id} value={rule.id}>
                    {rule.name}（v{rule.current_version}）
                  </option>
                ))}
              </select>
              <input
                className="input"
                aria-label="风险检查规则版本"
                placeholder="规则版本（留空 = 当前版本）"
                value={simForm.rule_version}
                onChange={(event) => setSimForm((prev) => ({ ...prev, rule_version: event.target.value }))}
              />
            </div>
            <button className="btn" onClick={() => void runRiskCheck()} disabled={actionBusy || !simForm.rule_id}>
              执行风险检查
            </button>
          </div>

          {riskResult && (
            <div className="card space-y-2">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-sm font-semibold">检查结果（v{riskResult.rule_version}，当前 v{riskResult.current_version}）</h2>
                {riskBadge(riskResult.risk_level)}
                {riskResult.blocking && <span className="rounded bg-red-50 px-1.5 py-0.5 text-[11px] text-red-700">阻断发布</span>}
              </div>
              <p className="text-xs text-slate-500">
                暂停：{pauseText(riskResult.pause)}；近 24h 失败运行：{riskResult.recent_failures?.run_failed ?? 0}，失败事件：{riskResult.recent_failures?.event_failed ?? 0}
              </p>
              {(riskResult.findings ?? []).length === 0 ? (
                <p className="text-xs text-emerald-700">未发现风险项。</p>
              ) : (
                <ul className="space-y-2">
                  {(riskResult.findings ?? []).map((finding, index) => (
                    <li key={`${finding.code}-${index}`} className="rounded border border-slate-200 p-2">
                      <div className="flex flex-wrap items-center gap-2 text-xs">
                        <span className="font-mono">{finding.code}</span>
                        {riskBadge(finding.level)}
                        <span className="text-slate-400">影响范围：{finding.scope || "规则"}</span>
                      </div>
                      <p className="mt-1 text-xs text-slate-600">{finding.reason}</p>
                      <p className="mt-0.5 text-xs text-slate-500">建议：{finding.suggestion}</p>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </section>
      )}

      {/* 10. 安全发布与历史 */}
      {!loading && tab === "release" && (
        <section className="space-y-3">
          <div className="card space-y-2">
            <h2 className="text-sm font-semibold">安全发布（人工授权）</h2>
            <div className="grid gap-2 md:grid-cols-2">
              <select
                className="input"
                aria-label="发布规则"
                value={releaseForm.rule_id}
                onChange={(event) => setReleaseForm((prev) => ({ ...prev, rule_id: event.target.value }))}
              >
                <option value="">选择规则</option>
                {rules.map((rule) => (
                  <option key={rule.id} value={rule.id}>
                    {rule.name}（v{rule.current_version}）
                  </option>
                ))}
              </select>
              <select
                className="input"
                aria-label="发布仿真凭据"
                value={releaseForm.simulation_id}
                onChange={(event) => setReleaseForm((prev) => ({ ...prev, simulation_id: event.target.value }))}
              >
                <option value="">选择成功仿真记录（留空 = 自动取当前版本最近一次）</option>
                {simulations
                  .filter((sim) => sim.simulation_status === "completed")
                  .map((sim) => (
                    <option key={sim.simulation_id} value={sim.simulation_id}>
                      v{sim.rule_version}（匹配 {sim.matched_count}，{RISK_LEVEL_LABELS[sim.risk_level] ?? sim.risk_level}）
                    </option>
                  ))}
              </select>
            </div>
            {canAdmin ? (
              <input
                className="input"
                aria-label="发布授权说明"
                placeholder="人工授权说明（必填，至少 2 字，用于审计记录）"
                value={releaseForm.authorization_note}
                onChange={(event) => setReleaseForm((prev) => ({ ...prev, authorization_note: event.target.value }))}
              />
            ) : (
              <p className="text-xs text-slate-400">需要 content.publish 权限才能发起发布（后端仍强制校验）。</p>
            )}
            <div className="flex flex-wrap gap-2">
              <button
                className="btn-ghost"
                onClick={() => void runReleaseValidation()}
                disabled={actionBusy || !releaseForm.rule_id}
              >
                发布前校验
              </button>
              {canAdmin && (
                <button
                  className="btn"
                  onClick={() => void submitRelease()}
                  disabled={
                    actionBusy ||
                    !releaseForm.rule_id ||
                    releaseForm.authorization_note.trim().length < 2 ||
                    (releaseEval !== null && !releaseEval.can_release)
                  }
                >
                  人工授权发布
                </button>
              )}
            </div>
          </div>

          {releaseEval && (
            <div className="card space-y-2">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-sm font-semibold">发布条件评估（当前 v{releaseEval.current_version}，状态：{releaseEval.current_status}）</h2>
                {releaseEval.can_release ? (
                  <span className="rounded bg-emerald-50 px-1.5 py-0.5 text-[11px] text-emerald-700">满足发布条件</span>
                ) : (
                  <span className="rounded bg-red-50 px-1.5 py-0.5 text-[11px] text-red-700">不满足发布条件</span>
                )}
                {riskBadge(releaseEval.risk_level)}
              </div>
              <p className="text-xs text-slate-500">暂停：{pauseText(releaseEval.pause)}</p>
              {(releaseEval.blocking ?? []).length === 0 ? (
                <p className="text-xs text-emerald-700">无阻塞原因。</p>
              ) : (
                <ul className="space-y-1">
                  {(releaseEval.blocking ?? []).map((item, index) => (
                    <li key={`${item.code}-${index}`} className="text-xs text-slate-600">
                      · [{item.code}] {item.reason} — {item.suggestion}
                    </li>
                  ))}
                </ul>
              )}
              {releaseEval.latest_valid_simulation && (
                <p className="text-xs text-slate-500">
                  最近有效仿真：v{releaseEval.latest_valid_simulation.rule_version}（匹配 {releaseEval.latest_valid_simulation.matched_count}，风险 {RISK_LEVEL_LABELS[releaseEval.latest_valid_simulation.risk_level] ?? releaseEval.latest_valid_simulation.risk_level}），{formatDate(releaseEval.latest_valid_simulation.created_at)}
                </p>
              )}
            </div>
          )}

          <div className="card">
            <h2 className="text-sm font-semibold">历史发布记录</h2>
            <table className="mt-2 w-full text-xs">
              <thead>
                <tr className="text-left text-slate-500">
                  <th className="py-1">时间</th>
                  <th>版本</th>
                  <th>状态变更</th>
                  <th>风险</th>
                  <th>授权说明</th>
                  <th>操作人</th>
                  <th>仿真凭据</th>
                </tr>
              </thead>
              <tbody>
                {releases.map((row) => (
                  <tr key={row.release_id} className="border-t border-slate-100">
                    <td className="py-1">{formatDate(row.created_at)}</td>
                    <td>v{row.rule_version}</td>
                    <td>{row.from_status} → {row.to_status}</td>
                    <td>{riskBadge(row.risk_level)}</td>
                    <td className="break-all">{row.authorization_note}</td>
                    <td>{row.released_by}</td>
                    <td>{row.simulation_rule_version ? `v${row.simulation_rule_version}` : "—"}</td>
                  </tr>
                ))}
                {releases.length === 0 && (
                  <tr>
                    <td colSpan={7} className="py-2 text-slate-400">暂无发布记录（先选择规则后自动加载）</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* 12. 运营分析（P4-M19：只读统计，真实接口数据） */}
      {!loading && tab === "analytics" && (
        <section className="space-y-3">
          <div className="card space-y-2">
            <h2 className="text-sm font-semibold">运营分析筛选</h2>
            <p className="text-[11px] text-slate-400">
              统计范围与规则筛选同时作用于运行总览、规则效果、失败分析、任务转化、趋势与异常规则；数据全部来自真实统计接口。
            </p>
            <div className="grid gap-2 md:grid-cols-4">
              <label className="text-xs text-slate-500">
                开始时间
                <input
                  type="date"
                  className="input mt-1"
                  aria-label="分析开始时间"
                  value={analyticsFrom}
                  onChange={(event) => setAnalyticsFrom(event.target.value)}
                />
              </label>
              <label className="text-xs text-slate-500">
                结束时间
                <input
                  type="date"
                  className="input mt-1"
                  aria-label="分析结束时间"
                  value={analyticsTo}
                  onChange={(event) => setAnalyticsTo(event.target.value)}
                />
              </label>
              <label className="text-xs text-slate-500">
                规则
                <select
                  className="input mt-1"
                  aria-label="分析规则筛选"
                  value={analyticsRuleId}
                  onChange={(event) => setAnalyticsRuleId(event.target.value)}
                >
                  <option value="">全部规则</option>
                  {rules.map((rule) => (
                    <option key={rule.id} value={rule.id}>
                      {rule.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="text-xs text-slate-500">
                失败类型
                <select
                  className="input mt-1"
                  aria-label="失败类型筛选"
                  value={analyticsFailureKind}
                  onChange={(event) => setAnalyticsFailureKind(event.target.value)}
                >
                  {FAILURE_KIND_FILTERS.map((item) => (
                    <option key={item.key || "all"} value={item.key}>
                      {item.label}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button className="btn" onClick={() => void loadAnalytics()} disabled={analyticsLoading}>
                {analyticsLoading ? "统计中…" : "应用筛选"}
              </button>
              <button
                className="btn-ghost"
                onClick={() => {
                  setAnalyticsFrom("");
                  setAnalyticsTo("");
                  setAnalyticsRuleId("");
                  setAnalyticsFailureKind("");
                }}
              >
                重置
              </button>
            </div>
          </div>

          {analyticsForbidden && (
            <ErrorState message="无权限查看自动化运营分析（需要 content.view 权限）" />
          )}
          {!analyticsForbidden && analyticsError && (
            <ErrorState message={analyticsError} onRetry={() => void loadAnalytics()} />
          )}
          {!analyticsForbidden && !analyticsError && analyticsLoading && (
            <LoadingState label="运营统计计算中…" />
          )}

          {!analyticsForbidden && !analyticsError && !analyticsLoading && analytics.overview && (
            <>
              {/* M19-01 运行总览 */}
              <div className="card">
                <h2 className="text-sm font-semibold">1. 运行总览（五类业务实体独立统计）</h2>
                <div className="mt-2 grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-5">
                  {[
                    { label: "触发事件总数", value: analytics.overview.events.event_total, hint: "事件实体" },
                    { label: "规则匹配次数", value: analytics.overview.rule_matches.match_total, hint: "命中规则（每条规则一个运行实例）" },
                    { label: "运行实例总数", value: analytics.overview.runs.run_total, hint: "运行实体" },
                    { label: "动作回执总数", value: analytics.overview.receipts.receipt_total, hint: "回执实体" },
                    { label: "创建执行任务数", value: analytics.overview.tasks.task_total, hint: "任务实体（可归因）" },
                  ].map((item) => (
                    <div key={item.label} className="rounded-lg border border-slate-200 p-2">
                      <div className="text-xs text-slate-500">{item.label}</div>
                      <div className="text-2xl font-bold">{item.value}</div>
                      <div className="text-[10px] text-slate-400">{item.hint}</div>
                    </div>
                  ))}
                </div>
                <div className="mt-3 grid grid-cols-2 gap-3 md:grid-cols-4 lg:grid-cols-6">
                  {[
                    { label: "成功运行", value: analytics.overview.runs.succeeded },
                    { label: "失败运行", value: analytics.overview.runs.failed },
                    { label: "人工接管运行", value: analytics.overview.runs.manual_review },
                    { label: "已取消运行", value: analytics.overview.runs.cancelled },
                    { label: "重试次数", value: analytics.overview.retries.retry_total },
                    { label: "重试过的运行", value: analytics.overview.retries.retried_runs },
                    { label: "人工接管次数", value: analytics.overview.manual_review.manual_review_total },
                    { label: "事件未命中规则", value: analytics.overview.events.skipped },
                    { label: "任务已完成", value: analytics.overview.tasks.completed },
                    { label: "任务未归因", value: analytics.overview.tasks.unattributed },
                    { label: "运行成功率", value: rateText(analytics.overview.runs.success_rate) },
                    { label: "任务完成率", value: rateText(analytics.overview.tasks.completion_rate) },
                  ].map((item) => (
                    <div key={item.label} className="rounded-lg border border-slate-100 p-2">
                      <div className="text-[11px] text-slate-500">{item.label}</div>
                      <div className="text-lg font-semibold">{item.value}</div>
                    </div>
                  ))}
                </div>
                <p className="mt-2 text-[11px] text-slate-400">
                  统计区间：{formatDate(analytics.overview.window.from)} ~ {formatDate(analytics.overview.window.to)}
                  ；成功率分母为已完成运行实例（成功+失败+取消），分母为零显示「不可计算」。
                </p>
                {analytics.overview.unavailable_reasons.length > 0 && (
                  <ul className="mt-2 list-disc pl-5 text-[11px] text-amber-600">
                    {analytics.overview.unavailable_reasons.map((item) => (
                      <li key={item.metric}>暂不可用：{item.reason}</li>
                    ))}
                  </ul>
                )}
              </div>

              {/* M19-02 规则效果 */}
              <div className="card">
                <h2 className="text-sm font-semibold">2. 规则效果分析</h2>
                <table className="mt-2 w-full text-xs">
                  <thead>
                    <tr className="text-left text-slate-500">
                      <th className="py-1">规则</th>
                      <th>当前版本</th>
                      <th>生命周期状态</th>
                      <th>触发事件</th>
                      <th>匹配</th>
                      <th>匹配率</th>
                      <th>运行</th>
                      <th>成功</th>
                      <th>失败</th>
                      <th>人工接管</th>
                      <th>成功率</th>
                      <th>任务/完成</th>
                      <th>最近运行</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(analytics.rules?.items ?? []).map((row) => (
                      <tr key={row.rule_id} className="border-t border-slate-100">
                        <td className="py-1">
                          <button
                            className="text-brand underline"
                            onClick={() => void openRuleDetail(row.rule_id)}
                            title="进入规则详情"
                          >
                            {row.rule_name}
                          </button>
                        </td>
                        <td>v{row.current_version}</td>
                        <td>{labels.rule_status[row.status] ?? row.status}</td>
                        <td>{row.event_count}</td>
                        <td>{row.match_count}</td>
                        <td>{rateText(row.match_rate)}</td>
                        <td>{row.run_total}</td>
                        <td>{row.succeeded}</td>
                        <td>{row.failed}</td>
                        <td>{row.manual_review}</td>
                        <td>{rateText(row.success_rate)}</td>
                        <td>
                          {row.task_total}/{row.task_completed}
                        </td>
                        <td>{formatDate(row.last_run_at)}</td>
                      </tr>
                    ))}
                    {(analytics.rules?.items ?? []).length === 0 && (
                      <tr>
                        <td colSpan={13} className="py-2 text-slate-400">
                          统计区间内暂无规则运行数据
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
                <p className="mt-2 text-[11px] text-slate-400">
                  匹配率 = 匹配事件数 / 已评估事件数；成功率 = 成功运行 / 已完成运行；规则状态取数据库当前状态。
                </p>
              </div>

              {/* M19-03 失败分析 */}
              <div className="card">
                <h2 className="text-sm font-semibold">3. 失败原因分析</h2>
                <div className="mt-2 flex flex-wrap gap-2 text-[11px] text-slate-600">
                  {Object.entries(analytics.failures?.failure_kind_counts ?? {}).map(([kind, count]) => (
                    <span key={kind} className="rounded bg-slate-100 px-2 py-0.5">
                      {analytics.failures?.failure_kind_labels[kind] ?? kind}：{count}
                    </span>
                  ))}
                </div>
                <table className="mt-2 w-full text-xs">
                  <thead>
                    <tr className="text-left text-slate-500">
                      <th className="py-1">失败原因代码</th>
                      <th>失败类型</th>
                      <th>说明</th>
                      <th>涉及规则</th>
                      <th>运行实例</th>
                      <th>事件</th>
                      <th>重试</th>
                      <th>人工接管</th>
                      <th>最近发生</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(analytics.failures?.items ?? []).map((row) => (
                      <tr key={row.failure_code} className="border-t border-slate-100">
                        <td className="py-1 font-mono text-[11px]">{row.failure_code}</td>
                        <td>{analytics.failures?.failure_kind_labels[row.failure_kind] ?? row.failure_kind}</td>
                        <td className="text-slate-500">{row.reason}</td>
                        <td>{row.rule_count ?? "不归属规则"}</td>
                        <td>{row.run_count}</td>
                        <td>{row.event_count ?? "—"}</td>
                        <td>{row.retry_total}</td>
                        <td>{row.manual_review ? `是（${row.manual_review_count}）` : "否"}</td>
                        <td>{formatDate(row.last_occurred_at)}</td>
                      </tr>
                    ))}
                    {(analytics.failures?.items ?? []).length === 0 && (
                      <tr>
                        <td colSpan={9} className="py-2 text-slate-400">
                          当前筛选条件下没有可识别的失败记录
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
                {(analytics.failures?.unavailable_reasons ?? []).length > 0 && (
                  <div className="mt-2 rounded bg-amber-50 px-3 py-2 text-[11px] text-amber-800">
                    {(analytics.failures?.unavailable_reasons ?? []).map((item) => (
                      <p key={item.metric}>
                        <span className="font-semibold">不可计算：</span>
                        {item.reason}
                      </p>
                    ))}
                  </div>
                )}
              </div>

              {/* M19-04 任务转化 */}
              <div className="card">
                <h2 className="text-sm font-semibold">4. 自动化任务转化</h2>
                <div className="mt-2 grid grid-cols-2 gap-3 md:grid-cols-4 lg:grid-cols-6">
                  {[
                    { label: "运行实例", value: analytics.conversion?.summary.run_total ?? 0 },
                    { label: "生成执行计划", value: analytics.conversion?.summary.runs_with_plan ?? 0 },
                    { label: "生成执行任务", value: analytics.conversion?.summary.runs_with_task ?? 0 },
                    { label: "任务总数", value: analytics.conversion?.summary.task_total ?? 0 },
                    { label: "待处理", value: analytics.conversion?.summary.pending ?? 0 },
                    { label: "执行中", value: analytics.conversion?.summary.in_progress ?? 0 },
                    { label: "阻塞", value: analytics.conversion?.summary.blocked ?? 0 },
                    { label: "待审核", value: analytics.conversion?.summary.review_required ?? 0 },
                    { label: "已完成", value: analytics.conversion?.summary.completed ?? 0 },
                    { label: "已取消", value: analytics.conversion?.summary.cancelled ?? 0 },
                    { label: "任务完成率", value: rateText(analytics.conversion?.summary.completion_rate) },
                    { label: "平均耗时", value: durationText(analytics.conversion?.summary.avg_duration_seconds) },
                  ].map((item) => (
                    <div key={item.label} className="rounded-lg border border-slate-100 p-2">
                      <div className="text-[11px] text-slate-500">{item.label}</div>
                      <div className="text-lg font-semibold">{item.value}</div>
                    </div>
                  ))}
                </div>
                <table className="mt-3 w-full text-xs">
                  <thead>
                    <tr className="text-left text-slate-500">
                      <th className="py-1">任务</th>
                      <th>状态</th>
                      <th>负责人</th>
                      <th>关联运行实例</th>
                      <th>创建时间</th>
                      <th>完成时间</th>
                      <th>耗时</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(analytics.conversion?.items ?? []).map((row) => (
                      <tr key={row.task_id} className="border-t border-slate-100">
                        <td className="py-1">{row.task_title}</td>
                        <td>{row.task_status_label}</td>
                        <td className="font-mono text-[10px]">{row.owner_user_id ?? "未指派"}</td>
                        <td>
                          <button
                            className="text-brand underline"
                            onClick={() => void openRunDetail(row.run_id)}
                            title="查看运行实例"
                          >
                            {row.run_id.slice(0, 8)}…
                          </button>
                        </td>
                        <td>{formatDate(row.created_at)}</td>
                        <td>{formatDate(row.completed_at)}</td>
                        <td>{durationText(row.duration_seconds)}</td>
                      </tr>
                    ))}
                    {(analytics.conversion?.items ?? []).length === 0 && (
                      <tr>
                        <td colSpan={7} className="py-2 text-slate-400">
                          统计区间内没有可归因的自动化任务
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
                {(analytics.conversion?.unattributed.task_count ?? 0) > 0 && (
                  <p className="mt-2 text-[11px] text-amber-600">
                    无法归因任务 {analytics.conversion?.unattributed.task_count} 个：
                    {analytics.conversion?.unattributed.note}（不计入自动化任务统计）
                  </p>
                )}
              </div>

              {/* M19-05 趋势分析 */}
              <div className="card">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h2 className="text-sm font-semibold">5. 趋势分析</h2>
                  <div className="flex gap-1">
                    {TREND_GRANULARITIES.map((item) => (
                      <button
                        key={item.key}
                        onClick={() => setAnalyticsGranularity(item.key)}
                        className={`rounded px-2 py-1 text-xs border ${
                          analyticsGranularity === item.key
                            ? "bg-brand text-white border-brand"
                            : "bg-white text-slate-600 border-slate-300"
                        }`}
                      >
                        {item.label}
                      </button>
                    ))}
                  </div>
                </div>
                <table className="mt-2 w-full text-xs">
                  <thead>
                    <tr className="text-left text-slate-500">
                      <th className="py-1">区间</th>
                      <th>触发事件</th>
                      <th>运行实例</th>
                      <th>成功</th>
                      <th>失败</th>
                      <th>人工接管</th>
                      <th>成功率</th>
                      <th>失败率</th>
                      <th>任务</th>
                      <th>任务完成率</th>
                      <th>异常数</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(analytics.trends?.buckets ?? []).map((row) => (
                      <tr
                        key={row.bucket}
                        className={`border-t border-slate-100 ${row.has_data ? "" : "text-slate-300"}`}
                      >
                        <td className="py-1">{row.label}</td>
                        <td>{row.event_total}</td>
                        <td>{row.run_total}</td>
                        <td>{row.run_succeeded}</td>
                        <td>{row.run_failed}</td>
                        <td>{row.run_manual_review}</td>
                        <td>{row.has_data ? rateText(row.success_rate) : "无数据"}</td>
                        <td>{row.has_data ? rateText(row.failure_rate) : "无数据"}</td>
                        <td>{row.task_total}</td>
                        <td>{row.has_data ? rateText(row.task_completion_rate) : "无数据"}</td>
                        <td>{row.anomaly_count}</td>
                      </tr>
                    ))}
                    {(analytics.trends?.buckets ?? []).length === 0 && (
                      <tr>
                        <td colSpan={11} className="py-2 text-slate-400">
                          统计区间内没有趋势数据
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
                <p className="mt-2 text-[11px] text-slate-400">
                  共 {analytics.trends?.bucket_count ?? 0} 个区间，其中 {analytics.trends?.empty_bucket_count ?? 0}{" "}
                  个区间无数据；空区间显示为「无数据」，不解释为成功。
                </p>
              </div>

              {/* M19-06 异常规则 */}
              <div className="card">
                <h2 className="text-sm font-semibold">6. 异常规则识别（只读，不自动暂停或修改规则）</h2>
                <div className="mt-2 flex flex-wrap gap-2 text-[11px] text-slate-600">
                  {Object.entries(analytics.anomalies?.thresholds ?? {}).map(([key, value]) => (
                    <span key={key} className="rounded bg-slate-100 px-2 py-0.5">
                      {key}：{value}
                    </span>
                  ))}
                </div>
                {(analytics.anomalies?.items ?? []).length === 0 ? (
                  <p className="mt-2 text-xs text-slate-400">当前统计范围内未识别到异常规则</p>
                ) : (
                  <div className="mt-2 space-y-2">
                    {(analytics.anomalies?.items ?? []).map((row) => (
                      <div key={row.rule_id} className="rounded-lg border border-amber-200 bg-amber-50/40 p-2">
                        <div className="flex flex-wrap items-center gap-2 text-xs">
                          <button
                            className="font-semibold text-brand underline"
                            onClick={() => void openRuleDetail(row.rule_id)}
                          >
                            {row.rule_name}
                          </button>
                          <span className="text-slate-500">v{row.current_version}</span>
                          <span className="text-slate-500">{labels.rule_status[row.status] ?? row.status}</span>
                          <span className="text-slate-500">
                            运行 {row.run_total} / 失败 {row.failed} / 人工接管 {row.manual_review} / 任务 {row.task_total}
                          </span>
                          <span className="text-slate-500">成功率 {rateText(row.success_rate)}</span>
                          <span className="text-slate-500">最近成功 {formatDate(row.last_success_at)}</span>
                        </div>
                        <ul className="mt-1 space-y-1">
                          {row.anomalies.map((finding) => (
                            <li key={finding.anomaly_type} className="text-[11px] text-slate-600">
                              <span className="font-semibold text-amber-700">{finding.label}</span>
                              ：依据 {finding.basis}；实际数据 {JSON.stringify(finding.data)}；阈值{" "}
                              {JSON.stringify(finding.threshold)}；建议 {finding.suggestion}
                            </li>
                          ))}
                        </ul>
                      </div>
                    ))}
                  </div>
                )}
                <p className="mt-2 text-[11px] text-slate-400">
                  异常识别只生成分析结果与建议，不修改规则状态、不自动暂停、不自动重试。
                </p>
              </div>
            </>
          )}

          {!analyticsForbidden && !analyticsError && !analyticsLoading && !analytics.overview && (
            <EmptyState label="暂无运营分析数据" hint="选择时间范围后点击「应用筛选」加载真实统计" />
          )}

          {/* ================= P4-M20 自动化×转化关联闭环 ================= */}
          <div className="card space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold">7. 自动化规则 × 真实业务转化关联</h2>
                <p className="text-[11px] text-slate-500">
                  仅统计「显式证据链成立」的关联；同一转化在多模型下独立统计，不混合累加。
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  className="input w-auto"
                  aria-label="选择归因模型"
                  value={attributionModel}
                  onChange={(event) => setAttributionModel(event.target.value)}
                >
                  {ATTRIBUTION_MODELS.map((item) => (
                    <option key={item.key} value={item.key}>
                      {item.label}
                    </option>
                  ))}
                </select>
                <button
                  className="btn-ghost"
                  onClick={() => void buildConversionLinks()}
                  disabled={conversionBusy}
                  title="只在证据链成立时建立关联（写操作，幂等）"
                >
                  重建转化关联
                </button>
              </div>
            </div>

            {conversionMessage && (
              <p className="text-xs text-emerald-600 break-all">{conversionMessage}</p>
            )}
            {conversionError && <p className="text-xs text-red-600 break-all">{conversionError}</p>}
            {conversionBusy && <LoadingState label="转化关联数据加载中…" />}

            {!conversionBusy && conversion.overview && (
              <>
                {/* 7.1 总览：运行覆盖 vs 转化归因（严格区分两种口径） */}
                <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                  {[
                    { label: "自动化运行", value: conversion.overview.automation_runs_total },
                    { label: "有关联的运行", value: conversion.overview.runs_with_links },
                    { label: "关联覆盖率", value: rateText(conversion.overview.linkage_coverage) },
                    { label: "证据完整度", value: rateText(conversion.overview.evidence_completeness) },
                    { label: "关联记录数", value: conversion.overview.total_links },
                    { label: "可归因转化", value: conversion.overview.attributable_conversions },
                    { label: "总转化数", value: conversion.overview.total_conversions },
                    { label: "不可归因转化", value: conversion.overview.unattributed_conversions },
                  ].map((item) => (
                    <div key={item.label} className="rounded-lg border border-slate-100 p-2">
                      <div className="text-[11px] text-slate-500">{item.label}</div>
                      <div className="text-lg font-semibold">{item.value}</div>
                    </div>
                  ))}
                </div>
                <p className="text-[11px] text-slate-400">
                  两条时间轴口径：运行轴={conversion.overview.time_axes?.automation_run ?? "—"}；转化轴=
                  {conversion.overview.time_axes?.conversion ?? "—"}。关联覆盖率 = 有关联运行 / 全部运行（≠ 转化率）；
                  可归因转化按转化事件去重，仅统计当前归因模型。
                </p>
                {(conversion.overview.unavailable_reasons ?? []).length > 0 && (
                  <ul className="list-disc pl-5 text-[11px] text-amber-600">
                    {conversion.overview.unavailable_reasons.map((item) => (
                      <li key={item.metric}>
                        暂不可用：{item.reason}
                      </li>
                    ))}
                  </ul>
                )}
                {(conversion.overview.metric_notes ?? []).length > 0 && (
                  <ul className="list-disc pl-5 text-[11px] text-slate-500">
                    {conversion.overview.metric_notes.map((note) => (
                      <li key={note}>{note}</li>
                    ))}
                  </ul>
                )}
              </>
            )}

            {/* 7.2 规则维度 */}
            <div>
              <h3 className="text-xs font-semibold text-slate-600">规则维度</h3>
              <table className="mt-1 w-full text-xs">
                <thead>
                  <tr className="text-left text-slate-500">
                    <th className="py-1">规则</th>
                    <th>运行</th>
                    <th>有关联运行</th>
                    <th>关联覆盖率</th>
                    <th>可归因转化</th>
                  </tr>
                </thead>
                <tbody>
                  {(conversion.rules?.items ?? []).map((row) => (
                    <tr key={row.rule_id} className="border-t border-slate-100">
                      <td className="py-1">{row.rule_name}</td>
                      <td>{row.automation_runs_total}</td>
                      <td>{row.runs_with_links}</td>
                      <td>{rateText(row.linkage_coverage)}</td>
                      <td>{row.linked_conversions}</td>
                    </tr>
                  ))}
                  {(conversion.rules?.items ?? []).length === 0 && (
                    <tr>
                      <td colSpan={5} className="py-2 text-slate-400">
                        当前模型下统计区间内无规则运行数据
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>

            {/* 7.3 趋势：转化归因随时间 */}
            <div>
              <h3 className="text-xs font-semibold text-slate-600">转化归因趋势（{analyticsGranularity === "day" ? "按日" : analyticsGranularity === "week" ? "按周" : "按月"}）</h3>
              <table className="mt-1 w-full text-xs">
                <thead>
                  <tr className="text-left text-slate-500">
                    <th className="py-1">区间</th>
                    <th>总转化</th>
                    <th>可归因</th>
                    <th>不可归因</th>
                  </tr>
                </thead>
                <tbody>
                  {(conversion.trends?.series ?? []).map((point) => (
                    <tr key={point.bucket} className="border-t border-slate-100">
                      <td className="py-1">{point.bucket}</td>
                      <td>{point.total_conversions}</td>
                      <td>{point.attributable_conversions}</td>
                      <td>{point.unattributed_conversions}</td>
                    </tr>
                  ))}
                  {(conversion.trends?.series ?? []).length === 0 && (
                    <tr>
                      <td colSpan={4} className="py-2 text-slate-400">
                        当前模型下统计区间内无转化数据
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>

            {/* 7.4 证据明细 */}
            <div>
              <h3 className="text-xs font-semibold text-slate-600">证据明细（可回溯）</h3>
              <table className="mt-1 w-full text-xs">
                <thead>
                  <tr className="text-left text-slate-500">
                    <th className="py-1">规则</th>
                    <th>运行</th>
                    <th>转化事件</th>
                    <th>证据类型</th>
                    <th>证据来源</th>
                    <th>创建人</th>
                    <th>创建时间</th>
                  </tr>
                </thead>
                <tbody>
                  {(conversion.evidence?.items ?? []).map((item) => (
                    <tr key={item.link_id} className="border-t border-slate-100">
                      <td className="py-1">
                        <button
                          className="text-brand underline"
                          onClick={() => void openRuleDetail(item.rule_id)}
                          title="进入规则详情"
                        >
                          {item.rule_name}
                        </button>
                      </td>
                      <td className="font-mono text-[10px]">{item.automation_run_id.slice(0, 8)}…</td>
                      <td className="font-mono text-[10px]">{item.conversion_event_id.slice(0, 8)}…</td>
                      <td>{item.link_type_label}</td>
                      <td className="break-all text-slate-500">{item.evidence_source}</td>
                      <td className="font-mono text-[10px]">{item.created_by}</td>
                      <td>{formatDate(item.created_at_local ?? item.created_at)}</td>
                    </tr>
                  ))}
                  {(conversion.evidence?.items ?? []).length === 0 && (
                    <tr>
                      <td colSpan={7} className="py-2 text-slate-400">
                        当前模型下无证据关联记录
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>

            {/* 7.5 不可归因转化 */}
            <div>
              <h3 className="text-xs font-semibold text-slate-600">不可归因转化</h3>
              <div className="mt-1 flex flex-wrap gap-2 text-[11px] text-slate-600">
                {(conversion.unattributed?.reasons ?? []).map((reason) => (
                  <span key={reason.reason} className="rounded bg-slate-100 px-2 py-0.5">
                    {reason.label}：{reason.count}
                  </span>
                ))}
              </div>
              <table className="mt-1 w-full text-xs">
                <thead>
                  <tr className="text-left text-slate-500">
                    <th className="py-1">转化事件</th>
                    <th>转化时间</th>
                    <th>内容资产</th>
                    <th>活动</th>
                    <th>分类原因</th>
                  </tr>
                </thead>
                <tbody>
                  {(conversion.unattributed?.items ?? []).map((item) => (
                    <tr key={item.conversion_event_id} className="border-t border-slate-100">
                      <td className="py-1 font-mono text-[10px]">{item.conversion_event_id.slice(0, 8)}…</td>
                      <td>{formatDate(item.event_time_local ?? item.event_time)}</td>
                      <td className="font-mono text-[10px]">
                        {item.content_asset_id ? `${item.content_asset_id.slice(0, 8)}…` : "无"}
                      </td>
                      <td className="font-mono text-[10px]">
                        {item.campaign_id ? `${item.campaign_id.slice(0, 8)}…` : "无"}
                      </td>
                      <td>
                        <span className="text-slate-600">{item.reason_label}</span>
                        <span className="ml-1 text-slate-400">{item.note}</span>
                      </td>
                    </tr>
                  ))}
                  {(conversion.unattributed?.items ?? []).length === 0 && (
                    <tr>
                      <td colSpan={5} className="py-2 text-slate-400">
                        当前模型下无不可归因转化
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
              {(conversion.unattributed?.metric_notes ?? []).length > 0 && (
                <ul className="mt-1 list-disc pl-5 text-[11px] text-slate-500">
                  {conversion.unattributed?.metric_notes.map((note) => (
                    <li key={note}>{note}</li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        </section>
      )}

      {/* 11. P4-M21 规则效果诊断与优化建议 */}
      {!loading && tab === "diagnostics" && (
        <section className="space-y-3">
          <div className="card space-y-2">
            <h2 className="text-sm font-semibold">诊断与优化建议（只读证据 + 人工控制）</h2>
            <p className="text-xs text-slate-500">
              诊断结论全部来自 M17-M20 真实记录。系统只做诊断与提出建议，绝不自动修改规则、触发条件、动作参数，
              也不会自动启用、暂停、发布规则或批准任何增长决策；如需调整规则，请走「规则仿真」与「安全发布」流程。
            </p>
            <div className="flex flex-wrap items-end gap-2 text-xs">
              <label className="flex flex-col gap-1">
                开始日期
                <input
                  type="date"
                  className="rounded border border-slate-300 px-2 py-1"
                  value={diagFrom}
                  onChange={(e) => setDiagFrom(e.target.value)}
                />
              </label>
              <label className="flex flex-col gap-1">
                结束日期
                <input
                  type="date"
                  className="rounded border border-slate-300 px-2 py-1"
                  value={diagTo}
                  onChange={(e) => setDiagTo(e.target.value)}
                />
              </label>
              <label className="flex flex-col gap-1">
                规则
                <select
                  className="rounded border border-slate-300 px-2 py-1"
                  value={diagRuleId}
                  onChange={(e) => setDiagRuleId(e.target.value)}
                >
                  <option value="">全部规则</option>
                  {rules.map((rule) => (
                    <option key={rule.id} value={rule.id}>
                      {rule.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="flex flex-col gap-1">
                建议状态
                <select
                  className="rounded border border-slate-300 px-2 py-1"
                  value={diagStatusFilter}
                  onChange={(e) => setDiagStatusFilter(e.target.value)}
                >
                  {RECOMMENDATION_STATUS_FILTERS.map((item) => (
                    <option key={item.key} value={item.key}>
                      {item.label}
                    </option>
                  ))}
                </select>
              </label>
              <button
                className="btn-ghost"
                onClick={() => void loadDiagnostics()}
                disabled={diagBusy}
              >
                刷新诊断数据
              </button>
            </div>
            {diagMessage && <p className="text-xs text-brand break-all">{diagMessage}</p>}
            {diagError && <p className="text-xs text-red-600 break-all">{diagError}</p>}
            {diagForbidden && <p className="text-xs text-amber-700">无权限访问该品牌的诊断数据</p>}
          </div>

          {/* 规则效果总览 */}
          <div className="card space-y-2">
            <h3 className="text-sm font-semibold">规则效果总览</h3>
            {!diagnostics.overview || diagnostics.overview.diagnostics.total === 0 ? (
              <EmptyState
                label="暂无诊断记录"
                hint="选择规则并点击「立即诊断」后，这里会显示基于真实运行记录生成的结论"
              />
            ) : (
              <>
                <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                  {[
                    { label: "诊断记录数", value: diagnostics.overview.diagnostics.total },
                    { label: "已诊断规则数", value: diagnostics.overview.diagnostics.rules_diagnosed },
                    { label: "优化建议数", value: diagnostics.overview.recommendations.total },
                    {
                      label: "待审核建议",
                      value: diagnostics.overview.recommendations.by_status.pending_review ?? 0,
                    },
                  ].map((item) => (
                    <div key={item.label} className="rounded-lg border border-slate-200 p-3">
                      <p className="text-xs text-slate-500">{item.label}</p>
                      <p className="text-lg font-semibold">{item.value}</p>
                    </div>
                  ))}
                </div>
                <div className="flex flex-wrap gap-2 text-[11px]">
                  {Object.entries(diagnostics.overview.diagnostics.by_conclusion_status).map(
                    ([status, count]) => (
                      <span
                        key={status}
                        className={`rounded border px-2 py-0.5 ${conclusionBadge(status)}`}
                      >
                        {diagnostics.overview?.diagnostics.conclusion_labels[status] ?? status}：{count}
                      </span>
                    ),
                  )}
                </div>
                <ul className="list-disc pl-5 text-[11px] text-slate-500">
                  {diagnostics.overview.notes.map((note) => (
                    <li key={note}>{note}</li>
                  ))}
                </ul>
              </>
            )}
          </div>

          {/* 规则维度：各诊断维度结论 + 触发诊断 */}
          <div className="card space-y-2">
            <h3 className="text-sm font-semibold">执行可靠性 / 任务表现 / 业务关联 / 数据质量</h3>
            {!diagnostics.rules || diagnostics.rules.items.length === 0 ? (
              <EmptyState label="暂无规则诊断数据" hint="规则创建后即可发起诊断" />
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full text-xs">
                  <thead className="text-left text-slate-500">
                    <tr>
                      <th className="py-1 pr-3">规则</th>
                      <th className="py-1 pr-3">版本</th>
                      {DIAGNOSIS_TYPE_ORDER.map((t) => (
                        <th key={t} className="py-1 pr-3">
                          {DIAGNOSIS_TYPE_TITLES[t]}
                        </th>
                      ))}
                      <th className="py-1 pr-3">建议（待审/总）</th>
                      <th className="py-1 pr-3">操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {diagnostics.rules.items.map((row) => (
                      <tr key={row.rule_id} className="border-t border-slate-100 align-top">
                        <td className="py-1.5 pr-3">
                          <button
                            className="text-brand underline"
                            onClick={() => setDiagDetailRuleId(row.rule_id)}
                          >
                            {row.rule_name}
                          </button>
                          <p className="text-[11px] text-slate-400">状态：{row.status}</p>
                        </td>
                        <td className="py-1.5 pr-3">v{row.current_version}</td>
                        {DIAGNOSIS_TYPE_ORDER.map((t) => {
                          const cell = row.latest_by_type[t];
                          if (!cell) {
                            return (
                              <td key={t} className="py-1.5 pr-3 text-slate-400">
                                未诊断
                              </td>
                            );
                          }
                          return (
                            <td key={t} className="py-1.5 pr-3">
                              <span
                                className={`rounded border px-1.5 py-0.5 ${conclusionBadge(
                                  cell.conclusion_status,
                                )}`}
                              >
                                {cell.conclusion_status_label ?? cell.conclusion_status}
                              </span>
                              <p className="mt-1 max-w-[16rem] text-[11px] text-slate-600">
                                {cell.conclusion}
                              </p>
                              {cell.data_sufficiency !== "sufficient" && (
                                <p className="text-[11px] text-slate-400">
                                  数据充分性：{cell.data_sufficiency}
                                </p>
                              )}
                            </td>
                          );
                        })}
                        <td className="py-1.5 pr-3">
                          {row.recommendations.pending} / {row.recommendations.total}
                        </td>
                        <td className="py-1.5 pr-3">
                          <div className="flex flex-col gap-1">
                            <button
                              className="btn-ghost"
                              disabled={diagBusy || !canEdit}
                              onClick={() => void triggerDiagnosis(row.rule_id)}
                            >
                              立即诊断
                            </button>
                            <button
                              className="btn-ghost"
                              onClick={() => {
                                setDiagDetailRuleId(row.rule_id);
                                setTab("diagnostics");
                              }}
                            >
                              查看历史
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* 诊断结果详情（含证据快照与建议） */}
          {diagnostics.detail && (
            <div className="card space-y-2">
              <h3 className="text-sm font-semibold">
                诊断结果详情：{diagnostics.detail.rule_name}（当前版本 v
                {diagnostics.detail.current_version}）
              </h3>
              <p className="text-[11px] text-slate-500">
                统计窗口：{formatDate(diagnostics.detail.window?.start)} ~{" "}
                {formatDate(diagnostics.detail.window?.end)}；历史诊断按快照保留，不会被新诊断覆盖。
              </p>
              {diagnostics.detail.items.length === 0 ? (
                <EmptyState label="该规则在当前窗口内没有诊断记录" />
              ) : (
                diagnostics.detail.items.map((item) => (
                  <div key={item.id} className="rounded-lg border border-slate-200 p-3 space-y-1">
                    <div className="flex flex-wrap items-center gap-2 text-xs">
                      <span
                        className={`rounded border px-1.5 py-0.5 ${conclusionBadge(
                          item.conclusion_status,
                        )}`}
                      >
                        {item.conclusion_status_label}
                      </span>
                      <span className="font-medium">{item.diagnosis_type_label}</span>
                      <span className="text-slate-500">规则版本 v{item.rule_version}</span>
                      <span className="text-slate-400">诊断时间 {formatDate(item.created_at)}</span>
                      <span className="text-slate-400">严重程度 {item.severity}</span>
                      <span className="text-slate-400">数据充分性 {item.data_sufficiency}</span>
                    </div>
                    <p className="text-xs text-slate-700">{item.conclusion}</p>
                    {item.insufficiency_reason && (
                      <p className="text-[11px] text-amber-700">
                        数据不足原因：{item.insufficiency_reason}
                      </p>
                    )}
                    <details className="text-[11px] text-slate-600">
                      <summary className="cursor-pointer text-brand">证据摘要与关联记录</summary>
                      <pre className="mt-1 max-h-60 overflow-auto rounded bg-slate-50 p-2">
                        {jsonText(item.evidence_summary)}
                      </pre>
                      <pre className="mt-1 max-h-40 overflow-auto rounded bg-slate-50 p-2">
                        {jsonText(item.linked_record_ids)}
                      </pre>
                    </details>
                    {(item.recommendations ?? []).length > 0 && (
                      <div className="space-y-1">
                        {(item.recommendations ?? []).map((reco) => (
                          <button
                            key={reco.id}
                            className="block w-full rounded border border-slate-200 p-2 text-left text-xs hover:bg-slate-50"
                            onClick={() => {
                              setSelectedRecommendationId(reco.id);
                              setReviewNote("");
                            }}
                          >
                            <span
                              className={`mr-2 rounded border px-1.5 py-0.5 ${recommendationStatusBadge(
                                reco.status,
                              )}`}
                            >
                              {reco.status_label}
                            </span>
                            <span className="font-medium">{reco.title}</span>
                            <span className="ml-2 text-slate-500">{reco.action}</span>
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                ))
              )}
            </div>
          )}

          {/* 优化建议列表 */}
          <div className="card space-y-2">
            <h3 className="text-sm font-semibold">优化建议列表</h3>
            {!diagnostics.recommendations || diagnostics.recommendations.items.length === 0 ? (
              <EmptyState
                label="当前筛选条件下没有优化建议"
                hint="数据不足时系统不会输出结论式建议"
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full text-xs">
                  <thead className="text-left text-slate-500">
                    <tr>
                      <th className="py-1 pr-3">建议</th>
                      <th className="py-1 pr-3">规则 / 版本</th>
                      <th className="py-1 pr-3">严重程度</th>
                      <th className="py-1 pr-3">状态</th>
                      <th className="py-1 pr-3">创建时间</th>
                      <th className="py-1 pr-3">操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {diagnostics.recommendations.items.map((reco) => (
                      <tr key={reco.id} className="border-t border-slate-100">
                        <td className="py-1.5 pr-3">
                          <p className="font-medium">{reco.title}</p>
                          <p className="text-[11px] text-slate-500">{reco.problem}</p>
                        </td>
                        <td className="py-1.5 pr-3">
                          {reco.rule_name ?? reco.rule_id}
                          <br />
                          <span className="text-slate-400">v{reco.rule_version}</span>
                        </td>
                        <td className="py-1.5 pr-3">{reco.severity}</td>
                        <td className="py-1.5 pr-3">
                          <span
                            className={`rounded border px-1.5 py-0.5 ${recommendationStatusBadge(
                              reco.status,
                            )}`}
                          >
                            {reco.status_label}
                          </span>
                        </td>
                        <td className="py-1.5 pr-3">{formatDate(reco.created_at)}</td>
                        <td className="py-1.5 pr-3">
                          <button
                            className="btn-ghost"
                            onClick={() => {
                              setSelectedRecommendationId(reco.id);
                              setReviewNote("");
                            }}
                          >
                            查看证据
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* 建议证据详情 + 人工审核 + 审核历史 */}
          {diagnostics.recommendation && (
            <div className="card space-y-2">
              <h3 className="text-sm font-semibold">建议证据详情</h3>
              <div className="rounded-lg border border-slate-200 p-3 text-xs space-y-1">
                <p className="font-medium">{diagnostics.recommendation.title}</p>
                <p>
                  <span className="text-slate-500">发现的问题：</span>
                  {diagnostics.recommendation.problem}
                </p>
                <p>
                  <span className="text-slate-500">影响范围：</span>
                  {diagnostics.recommendation.impact}
                </p>
                <p>
                  <span className="text-slate-500">建议措施：</span>
                  {diagnostics.recommendation.action}
                </p>
                <p>
                  <span className="text-slate-500">建议原因：</span>
                  {diagnostics.recommendation.reason}
                </p>
                <p className="text-amber-700">
                  <span className="text-slate-500">风险提示：</span>
                  {diagnostics.recommendation.risk_note}
                </p>
                <p className="text-slate-500">
                  对应规则 {diagnostics.recommendation.rule_name ?? diagnostics.recommendation.rule_id}
                  （v{diagnostics.recommendation.rule_version}） · 数据充分性{" "}
                  {diagnostics.recommendation.data_sufficiency}
                </p>
                <details>
                  <summary className="cursor-pointer text-brand">真实证据</summary>
                  <pre className="mt-1 max-h-60 overflow-auto rounded bg-slate-50 p-2">
                    {jsonText(diagnostics.recommendation.evidence)}
                  </pre>
                </details>
                {diagnostics.recommendation.diagnostic && (
                  <details>
                    <summary className="cursor-pointer text-brand">诊断证据快照</summary>
                    <pre className="mt-1 max-h-60 overflow-auto rounded bg-slate-50 p-2">
                      {jsonText(diagnostics.recommendation.diagnostic.evidence_summary)}
                    </pre>
                  </details>
                )}
              </div>

              <div className="space-y-2">
                <h4 className="text-xs font-semibold">人工审核（不会自动修改规则）</h4>
                <textarea
                  className="w-full rounded border border-slate-300 px-2 py-1 text-xs"
                  rows={2}
                  placeholder="填写审核说明（实施建议需说明实际操作人与方式）"
                  value={reviewNote}
                  onChange={(e) => setReviewNote(e.target.value)}
                />
                <div className="flex flex-wrap gap-2">
                  {REVIEW_ACTIONS.map((item) => (
                    <button
                      key={item.key}
                      className="btn-ghost"
                      title={item.hint}
                      disabled={
                        diagBusy ||
                        (item.key === "implement" ? !canAdmin : !canEdit)
                      }
                      onClick={() => void submitRecommendationReview(item.key)}
                    >
                      {item.label}
                    </button>
                  ))}
                </div>
                <p className="text-[11px] text-slate-500">
                  接受建议仅记录人工结论；如需调整规则，请到「规则仿真」重新仿真后走安全发布流程。
                </p>
              </div>

              <div className="space-y-1">
                <h4 className="text-xs font-semibold">建议历史记录</h4>
                {diagnostics.recommendation.reviews.length === 0 ? (
                  <p className="text-[11px] text-slate-500">暂无审核历史</p>
                ) : (
                  <ul className="space-y-1 text-[11px] text-slate-600">
                    {diagnostics.recommendation.reviews.map((review) => (
                      <li key={review.id} className="rounded border border-slate-100 p-2">
                        <span className="font-medium">
                          {review.from_status} → {review.to_status_label}
                        </span>
                        <span className="ml-2 text-slate-400">{review.actor}</span>
                        <span className="ml-2 text-slate-400">{formatDate(review.created_at)}</span>
                        {review.note && <p>说明：{review.note}</p>}
                        {Object.keys(review.payload ?? {}).length > 0 && (
                          <p className="text-slate-400 break-all">{jsonText(review.payload)}</p>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          )}

          {/* P4-M22 实施验证与效果复盘工作台 */}
          <div className="card space-y-2">
            <h2 className="text-sm font-semibold">实施验证与效果复盘（人工实施 + 客观观察）</h2>
            <p className="text-xs text-slate-500">
              人工接受建议并完成规则调整后，在这里记录实施事实与可信版本证据；系统只读取 M17-M20 真实记录做前后对比，
              样本不足或口径不一致时返回数据不足 / 不可计算。复盘结论是客观观察，不是因果结论；系统不会自动修改、启用、
              暂停、发布或回退规则，回退必须由人工走原有规则管理与安全发布流程完成。
            </p>
            {optForbidden && <p className="text-xs text-red-600">无权限访问该品牌的实施与复盘数据</p>}
            {optError && <p className="text-xs text-red-600">{optError}</p>}
            {optMessage && <p className="text-xs text-emerald-700">{optMessage}</p>}

            {!optForbidden && (
              <>
                {/* 已接受建议列表 + 实施记录创建 */}
                <div className="rounded-lg border border-slate-200 p-3 space-y-2">
                  <h3 className="text-xs font-semibold">已接受建议（可记录实施）</h3>
                  {(diagnostics.recommendations?.items ?? []).filter((reco) => reco.status === "accepted")
                    .length === 0 ? (
                    <p className="text-[11px] text-slate-500">
                      暂无已接受建议；请先在上方「优化建议列表」中人工接受建议，再人工完成规则调整后回到这里记录实施。
                    </p>
                  ) : (
                    <div className="overflow-x-auto">
                      <table className="min-w-full text-xs">
                        <thead className="text-left text-slate-500">
                          <tr>
                            <th className="py-1 pr-3">建议</th>
                            <th className="py-1 pr-3">规则</th>
                            <th className="py-1 pr-3">原始版本</th>
                            <th className="py-1 pr-3">操作</th>
                          </tr>
                        </thead>
                        <tbody>
                          {(diagnostics.recommendations?.items ?? [])
                            .filter((reco) => reco.status === "accepted")
                            .map((reco) => (
                              <tr key={reco.id} className="border-t border-slate-100">
                                <td className="py-1.5 pr-3">
                                  <p className="font-medium">{reco.title}</p>
                                  <p className="text-[11px] text-slate-500">{reco.action}</p>
                                </td>
                                <td className="py-1.5 pr-3">{reco.rule_name ?? reco.rule_id}</td>
                                <td className="py-1.5 pr-3">v{reco.rule_version}</td>
                                <td className="py-1.5 pr-3">
                                  <button
                                    className="btn-ghost"
                                    onClick={() => {
                                      setImplForm((prev) => ({
                                        ...prev,
                                        recommendation_id: reco.id,
                                        rule_id: reco.rule_id,
                                      }));
                                      setOptMessage("");
                                      setOptError("");
                                    }}
                                  >
                                    记录实施
                                  </button>
                                </td>
                              </tr>
                            ))}
                        </tbody>
                      </table>
                    </div>
                  )}

                  {implForm.recommendation_id && (
                    <div className="grid gap-2 md:grid-cols-2 text-xs">
                      <label className="flex flex-col gap-1">
                        建议 ID（已选）
                        <input
                          className="rounded border border-slate-300 bg-slate-50 px-2 py-1"
                          value={implForm.recommendation_id}
                          readOnly
                        />
                      </label>
                      <label className="flex flex-col gap-1">
                        实施后规则版本
                        <input
                          className="rounded border border-slate-300 px-2 py-1"
                          placeholder="必须与规则版本记录一致"
                          value={implForm.implemented_rule_version}
                          onChange={(e) =>
                            setImplForm((prev) => ({ ...prev, implemented_rule_version: e.target.value }))
                          }
                        />
                      </label>
                      <label className="flex flex-col gap-1">
                        实施时间
                        <input
                          type="datetime-local"
                          className="rounded border border-slate-300 px-2 py-1"
                          value={implForm.implemented_at}
                          onChange={(e) =>
                            setImplForm((prev) => ({ ...prev, implemented_at: e.target.value }))
                          }
                        />
                      </label>
                      <label className="flex flex-col gap-1">
                        观察天数（默认 7 天）
                        <input
                          type="number"
                          min={1}
                          className="rounded border border-slate-300 px-2 py-1"
                          value={implForm.observation_days}
                          onChange={(e) =>
                            setImplForm((prev) => ({ ...prev, observation_days: e.target.value }))
                          }
                        />
                      </label>
                      <label className="flex flex-col gap-1 md:col-span-2">
                        实施说明
                        <textarea
                          rows={2}
                          className="rounded border border-slate-300 px-2 py-1"
                          placeholder="说明由谁、在何时、通过原有规则管理流程完成了调整"
                          value={implForm.implementation_note}
                          onChange={(e) =>
                            setImplForm((prev) => ({ ...prev, implementation_note: e.target.value }))
                          }
                        />
                      </label>
                      <label className="flex flex-col gap-1 md:col-span-2">
                        实际采取的措施
                        <textarea
                          rows={2}
                          className="rounded border border-slate-300 px-2 py-1"
                          placeholder="例如：将失败重试次数从 1 调整为 2"
                          value={implForm.measures}
                          onChange={(e) => setImplForm((prev) => ({ ...prev, measures: e.target.value }))}
                        />
                      </label>
                      <label className="flex flex-col gap-1 md:col-span-2">
                        实施证据（JSON，可选）
                        <textarea
                          rows={2}
                          className="rounded border border-slate-300 px-2 py-1 font-mono"
                          placeholder='{"release_history_id": "..."}'
                          value={implForm.evidence_text}
                          onChange={(e) =>
                            setImplForm((prev) => ({ ...prev, evidence_text: e.target.value }))
                          }
                        />
                      </label>
                      <div className="md:col-span-2 flex flex-wrap gap-2">
                        <button
                          className="btn"
                          disabled={optBusy || !canAdmin}
                          title={canAdmin ? "需要 content.publish 权限" : "无记录实施权限"}
                          onClick={() => void submitImplementation()}
                        >
                          记录实施（不修改规则）
                        </button>
                        <button
                          className="btn-ghost"
                          disabled={optBusy}
                          onClick={() =>
                            setImplForm({
                              recommendation_id: "",
                              rule_id: "",
                              implemented_rule_version: "",
                              implemented_at: "",
                              implementation_note: "",
                              measures: "",
                              observation_days: "7",
                              evidence_text: "",
                            })
                          }
                        >
                          取消
                        </button>
                        {!canAdmin && (
                          <span className="text-[11px] text-slate-500">当前角色无记录实施权限（需 content.publish）</span>
                        )}
                      </div>
                    </div>
                  )}
                </div>

                {/* 实施记录列表 */}
                <div className="rounded-lg border border-slate-200 p-3 space-y-2">
                  <div className="flex flex-wrap items-end justify-between gap-2">
                    <h3 className="text-xs font-semibold">实施记录</h3>
                    <label className="flex flex-col gap-1 text-[11px]">
                      实施状态
                      <select
                        aria-label="实施状态"
                        className="rounded border border-slate-300 px-2 py-1"
                        value={implStatusFilter}
                        onChange={(e) => setImplStatusFilter(e.target.value)}
                      >
                        {IMPLEMENTATION_STATUS_FILTERS.map((item) => (
                          <option key={item.key} value={item.key}>
                            {item.label}
                          </option>
                        ))}
                      </select>
                    </label>
                  </div>
                  {!optimization.implementations || optimization.implementations.items.length === 0 ? (
                    <EmptyState label="暂无实施记录" hint="接受建议并记录实施后，这里会显示可追溯的实施与复盘记录" />
                  ) : (
                    <div className="overflow-x-auto">
                      <table className="min-w-full text-xs">
                        <thead className="text-left text-slate-500">
                          <tr>
                            <th className="py-1 pr-3">规则</th>
                            <th className="py-1 pr-3">版本变化</th>
                            <th className="py-1 pr-3">实施状态</th>
                            <th className="py-1 pr-3">实施人</th>
                            <th className="py-1 pr-3">实施时间</th>
                            <th className="py-1 pr-3">操作</th>
                          </tr>
                        </thead>
                        <tbody>
                          {optimization.implementations.items.map((row) => (
                            <tr key={row.id} className="border-t border-slate-100">
                              <td className="py-1.5 pr-3">{row.rule_name ?? row.rule_id}</td>
                              <td className="py-1.5 pr-3">
                                v{row.original_rule_version} → v{row.implemented_rule_version}
                              </td>
                              <td className="py-1.5 pr-3">
                                <span
                                  className={`rounded border px-1.5 py-0.5 ${implementationBadge(
                                    row.implementation_status,
                                  )}`}
                                >
                                  {row.implementation_status_label}
                                </span>
                              </td>
                              <td className="py-1.5 pr-3">{row.implemented_by}</td>
                              <td className="py-1.5 pr-3">{formatDate(row.implemented_at)}</td>
                              <td className="py-1.5 pr-3">
                                <button
                                  className="btn-ghost"
                                  onClick={() => setSelectedImplementationId(row.id)}
                                >
                                  查看实施详情
                                </button>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>

                {/* 实施详情 + 复盘 */}
                {optimization.detail && (
                  <div className="rounded-lg border border-slate-200 p-3 space-y-3">
                    <h3 className="text-xs font-semibold">
                      实施详情：{optimization.detail.implementation.rule_name ?? optimization.detail.implementation.rule_id}
                    </h3>
                    <div className="grid gap-2 text-[11px] text-slate-600 md:grid-cols-2">
                      <p>
                        <span className="text-slate-500">实施状态：</span>
                        <span
                          className={`ml-1 rounded border px-1.5 py-0.5 ${implementationBadge(
                            optimization.detail.implementation.implementation_status,
                          )}`}
                        >
                          {optimization.detail.implementation.implementation_status_label}
                        </span>
                      </p>
                      <p>
                        <span className="text-slate-500">诊断类型：</span>
                        {DIMENSION_TITLES[optimization.detail.implementation.diagnosis_type] ??
                          optimization.detail.implementation.diagnosis_type}
                      </p>
                      <p>
                        <span className="text-slate-500">规则版本：</span>原始 v
                        {optimization.detail.implementation.original_rule_version} → 实施后 v
                        {optimization.detail.implementation.implemented_rule_version}
                        {optimization.detail.implementation.version_changed ? "" : "（版本未变化）"}
                      </p>
                      <p>
                        <span className="text-slate-500">规则当前版本：</span>
                        v{optimization.detail.rule?.current_version ?? "—"}
                      </p>
                      <p>
                        <span className="text-slate-500">实施前统计窗口：</span>
                        {formatDate(optimization.detail.implementation.baseline_window.start)} ~{" "}
                        {formatDate(optimization.detail.implementation.baseline_window.end)}
                      </p>
                      <p>
                        <span className="text-slate-500">实施后统计窗口：</span>
                        {formatDate(optimization.detail.implementation.after_window.start)} ~{" "}
                        {formatDate(optimization.detail.implementation.after_window.end)}（观察{" "}
                        {optimization.detail.implementation.observation_days} 天）
                      </p>
                      <p>
                        <span className="text-slate-500">实施说明：</span>
                        {optimization.detail.implementation.implementation_note || "—"}
                      </p>
                      <p>
                        <span className="text-slate-500">实际措施：</span>
                        {optimization.detail.implementation.measures || "—"}
                      </p>
                    </div>
                    <details>
                      <summary className="cursor-pointer text-brand">版本变更证据</summary>
                      <pre className="mt-1 max-h-48 overflow-auto rounded bg-slate-50 p-2 text-[11px]">
                        {jsonText(optimization.detail.implementation.version_evidence)}
                      </pre>
                    </details>
                    <details>
                      <summary className="cursor-pointer text-brand">实施证据</summary>
                      <pre className="mt-1 max-h-48 overflow-auto rounded bg-slate-50 p-2 text-[11px]">
                        {jsonText(optimization.detail.implementation.implementation_evidence)}
                      </pre>
                    </details>

                    <div className="flex flex-wrap items-center gap-2 text-xs">
                      <input
                        className="rounded border border-slate-300 px-2 py-1"
                        placeholder="开始观察说明（可选）"
                        value={reviewNoteInput}
                        onChange={(e) => setReviewNoteInput(e.target.value)}
                      />
                      <button
                        className="btn-ghost"
                        disabled={
                          optBusy ||
                          !canEdit ||
                          optimization.detail.implementation.implementation_status !== "verified"
                        }
                        title="仅已核实实施可进入观察；待核实实施需先取得可信版本证据"
                        onClick={() => void startReview()}
                      >
                        开始观察
                      </button>
                      <button
                        className="btn"
                        disabled={
                          optBusy ||
                          !canEdit ||
                          optimization.detail.implementation.implementation_status === "pending_verification"
                        }
                        title="后端只读真实记录计算，样本不足会返回数据不足"
                        onClick={() => void createComparison()}
                      >
                        生成复盘快照
                      </button>
                      {optimization.detail.implementation.implementation_status === "pending_verification" && (
                        <span className="text-[11px] text-amber-700">
                          缺少可信规则版本变更证据，实施状态为待核实，暂不能复盘。
                        </span>
                      )}
                    </div>

                    <div className="grid gap-2 text-[11px] md:grid-cols-4">
                      {(
                        [
                          ["baseline_window_start", "实施前窗口开始"],
                          ["baseline_window_end", "实施前窗口结束"],
                          ["after_window_start", "实施后窗口开始"],
                          ["after_window_end", "实施后窗口结束"],
                        ] as const
                      ).map(([key, label]) => (
                        <label key={key} className="flex flex-col gap-1">
                          {label}
                          <input
                            type="datetime-local"
                            className="rounded border border-slate-300 px-2 py-1"
                            value={comparisonForm[key]}
                            onChange={(e) =>
                              setComparisonForm((prev) => ({ ...prev, [key]: e.target.value }))
                            }
                          />
                        </label>
                      ))}
                    </div>
                    <p className="text-[11px] text-slate-500">
                      窗口留空时使用实施记录中的观察窗口；前后窗口不得重叠，不同规则版本与不同归因模型不会混合统计。
                    </p>

                    {/* 复盘快照 */}
                    <h4 className="text-xs font-semibold">效果复盘（客观观察，不代表因果结论）</h4>
                    {optimization.detail.comparisons.length === 0 ? (
                      <p className="text-[11px] text-slate-500">
                        尚未生成复盘快照；观察窗口结束前生成会返回数据不足或不可计算。
                      </p>
                    ) : (
                      <div className="space-y-3">
                        <div className="flex flex-wrap items-center gap-2 text-xs">
                          <span className="rounded border border-slate-200 px-1.5 py-0.5">
                            最新复盘：{optimization.detail.comparisons.length} 份快照，历史不被覆盖
                          </span>
                        </div>
                        {optimization.detail.comparisons.map((cmp) => (
                          <div key={cmp.id} className="rounded border border-slate-200 p-2 space-y-2">
                            <div className="flex flex-wrap items-center gap-2 text-xs">
                              <span className={`rounded border px-1.5 py-0.5 ${comparisonBadge(cmp.comparison_status)}`}>
                                {cmp.comparison_status_label}
                              </span>
                              <span className="text-slate-500">
                                生成于 {formatDate(cmp.created_at)}（{cmp.created_by}）
                              </span>
                              <span className="text-slate-500">
                                数据充分性：{cmp.data_sufficiency}
                              </span>
                              <span className="text-slate-500">
                                v{cmp.original_rule_version} → v{cmp.implemented_rule_version}
                              </span>
                            </div>
                            <p className="text-[11px] text-slate-600">{cmp.conclusion}</p>
                            {cmp.insufficiency_reason && (
                              <p className="text-[11px] text-amber-700">不足原因：{cmp.insufficiency_reason}</p>
                            )}
                            {Object.keys(cmp.not_computable_reasons ?? {}).length > 0 && (
                              <details>
                                <summary className="cursor-pointer text-[11px] text-brand">不可计算原因</summary>
                                <pre className="mt-1 max-h-40 overflow-auto rounded bg-slate-50 p-2 text-[11px]">
                                  {jsonText(cmp.not_computable_reasons)}
                                </pre>
                              </details>
                            )}

                            {DIAGNOSIS_TYPE_ORDER.filter((dim) => dim !== "data_quality").map((dim) => {
                              const block = cmp.metrics?.[dim] as
                                | {
                                    before: Record<string, unknown>;
                                    after: Record<string, unknown>;
                                    comparisons: Record<string, MetricCompare | Record<string, MetricCompare>>;
                                  }
                                | undefined;
                              if (!block) return null;
                              const defs = cmp.metric_definitions?.[dim] ?? {};
                              const isLinkage = dim === "business_linkage";
                              return (
                                <div key={dim} className="space-y-1">
                                  <p className="text-[11px] font-medium">{DIMENSION_TITLES[dim]}</p>
                                  {isLinkage ? (
                                    Object.entries(block.comparisons).map(([model, modelMetrics]) => (
                                      <div key={model} className="ml-2">
                                        <p className="text-[11px] text-slate-500">归因模型：{model}（独立统计，不混合）</p>
                                        <table className="min-w-full text-[11px]">
                                          <thead className="text-left text-slate-400">
                                            <tr>
                                              <th className="py-0.5 pr-2">指标</th>
                                              <th className="py-0.5 pr-2">实施前</th>
                                              <th className="py-0.5 pr-2">实施后</th>
                                              <th className="py-0.5 pr-2">观察</th>
                                            </tr>
                                          </thead>
                                          <tbody>
                                            {Object.entries(modelMetrics as Record<string, MetricCompare>).map(
                                              ([metric, item]) => (
                                                <tr key={metric} className="border-t border-slate-100">
                                                  <td className="py-0.5 pr-2">{METRIC_LABELS[metric] ?? metric}</td>
                                                  <td className="py-0.5 pr-2">
                                                    {metricValueText(item.before, defs[metric]?.unit)}
                                                  </td>
                                                  <td className="py-0.5 pr-2">
                                                    {metricValueText(item.after, defs[metric]?.unit)}
                                                  </td>
                                                  <td className="py-0.5 pr-2">{directionText(item.direction)}</td>
                                                </tr>
                                              ),
                                            )}
                                          </tbody>
                                        </table>
                                      </div>
                                    ))
                                  ) : (
                                    <table className="min-w-full text-[11px]">
                                      <thead className="text-left text-slate-400">
                                        <tr>
                                          <th className="py-0.5 pr-2">指标</th>
                                          <th className="py-0.5 pr-2">实施前</th>
                                          <th className="py-0.5 pr-2">实施后</th>
                                          <th className="py-0.5 pr-2">观察</th>
                                          <th className="py-0.5 pr-2">分母</th>
                                        </tr>
                                      </thead>
                                      <tbody>
                                        {Object.entries(block.comparisons as Record<string, MetricCompare>).map(
                                          ([metric, item]) => (
                                            <tr key={metric} className="border-t border-slate-100">
                                              <td className="py-0.5 pr-2">{METRIC_LABELS[metric] ?? metric}</td>
                                              <td className="py-0.5 pr-2">
                                                {metricValueText(item.before, defs[metric]?.unit)}
                                              </td>
                                              <td className="py-0.5 pr-2">
                                                {metricValueText(item.after, defs[metric]?.unit)}
                                              </td>
                                              <td className="py-0.5 pr-2">{directionText(item.direction)}</td>
                                              <td className="py-0.5 pr-2 text-slate-400">
                                                {defs[metric]?.denominator ?? "—"}
                                              </td>
                                            </tr>
                                          ),
                                        )}
                                      </tbody>
                                    </table>
                                  )}
                                </div>
                              );
                            })}

                            {/* 数据质量 */}
                            <div className="text-[11px] text-slate-600 space-y-0.5">
                              <p className="font-medium">数据质量</p>
                              <p>
                                样本充分性：实施前{" "}
                                {String(
                                  (cmp.metrics?.data_quality as Record<string, Record<string, unknown>>)
                                    ?.sample_sufficiency?.before,
                                )}
                                ，实施后{" "}
                                {String(
                                  (cmp.metrics?.data_quality as Record<string, Record<string, unknown>>)
                                    ?.sample_sufficiency?.after,
                                )}
                              </p>
                              <p>
                                规则版本一致性：实施前{" "}
                                {String(
                                  (cmp.metrics?.data_quality as Record<string, Record<string, unknown>>)
                                    ?.version_consistency?.before,
                                )}
                                ，实施后{" "}
                                {String(
                                  (cmp.metrics?.data_quality as Record<string, Record<string, unknown>>)
                                    ?.version_consistency?.after,
                                )}
                              </p>
                              <p>
                                统计窗口完整：实施前{" "}
                                {String(
                                  (cmp.metrics?.data_quality as Record<string, Record<string, unknown>>)
                                    ?.window_complete?.before,
                                )}
                                ，实施后{" "}
                                {String(
                                  (cmp.metrics?.data_quality as Record<string, Record<string, unknown>>)
                                    ?.window_complete?.after,
                                )}
                                ；证据有效：{String(
                                  (cmp.metrics?.data_quality as Record<string, Record<string, unknown>>)
                                    ?.evidence_valid?.before,
                                )}
                              </p>
                            </div>

                            <details>
                              <summary className="cursor-pointer text-[11px] text-brand">样本数量与证据记录 ID</summary>
                              <pre className="mt-1 max-h-48 overflow-auto rounded bg-slate-50 p-2 text-[11px]">
                                {jsonText(cmp.sample_sizes)}
                                {"\n"}
                                {jsonText(cmp.linked_record_ids)}
                              </pre>
                            </details>
                            <details>
                              <summary className="cursor-pointer text-[11px] text-brand">指标定义与复盘阈值</summary>
                              <pre className="mt-1 max-h-48 overflow-auto rounded bg-slate-50 p-2 text-[11px]">
                                {jsonText(cmp.metric_definitions)}
                                {"\n"}
                                {jsonText(cmp.thresholds)}
                              </pre>
                            </details>
                          </div>
                        ))}
                      </div>
                    )}

                    {/* 人工复盘决策 */}
                    <div className="rounded border border-slate-200 p-2 space-y-2">
                      <h4 className="text-xs font-semibold">人工复盘决策（只记录决定，不执行规则变更）</h4>
                      {optimization.detail.implementation.implementation_status === "pending_verification" ? (
                        <p className="text-[11px] text-amber-700">
                          实施待核实，暂不能提交复盘决策；请先补充可信版本变更证据。
                        </p>
                      ) : (
                        <div className="grid gap-2 text-[11px] md:grid-cols-2">
                          <label className="flex flex-col gap-1">
                            决策
                            <select
                              aria-label="复盘决策"
                              className="rounded border border-slate-300 px-2 py-1"
                              value={decisionForm.decision}
                              onChange={(e) =>
                                setDecisionForm((prev) => ({ ...prev, decision: e.target.value }))
                              }
                            >
                              {REVIEW_DECISION_OPTIONS.map((item) => (
                                <option key={item.key} value={item.key}>
                                  {item.label}
                                </option>
                              ))}
                            </select>
                          </label>
                          <label className="flex flex-col gap-1">
                            人工确认复盘状态（可选）
                            <select
                              aria-label="复盘状态"
                              className="rounded border border-slate-300 px-2 py-1"
                              value={decisionForm.target_status}
                              onChange={(e) =>
                                setDecisionForm((prev) => ({ ...prev, target_status: e.target.value }))
                              }
                            >
                              <option value="">不调整客观复盘状态</option>
                              {COMPARISON_STATUS_OPTIONS.map((item) => (
                                <option key={item.key} value={item.key}>
                                  {item.label}
                                </option>
                              ))}
                            </select>
                          </label>
                          <label className="flex flex-col gap-1">
                            关联复盘快照（默认最新）
                            <select
                              aria-label="关联复盘快照"
                              className="rounded border border-slate-300 px-2 py-1"
                              value={decisionForm.comparison_id}
                              onChange={(e) =>
                                setDecisionForm((prev) => ({ ...prev, comparison_id: e.target.value }))
                              }
                            >
                              <option value="">最新复盘快照</option>
                              {optimization.detail.comparisons.map((cmp) => (
                                <option key={cmp.id} value={cmp.id}>
                                  {formatDate(cmp.created_at)} · {cmp.comparison_status_label}
                                </option>
                              ))}
                            </select>
                          </label>
                          <label className="flex flex-col gap-1">
                            决策证据（JSON，可选）
                            <textarea
                              rows={1}
                              className="rounded border border-slate-300 px-2 py-1 font-mono"
                              value={decisionForm.evidence_text}
                              onChange={(e) =>
                                setDecisionForm((prev) => ({ ...prev, evidence_text: e.target.value }))
                              }
                            />
                          </label>
                          <label className="flex flex-col gap-1 md:col-span-2">
                            决策说明（至少 5 个字符）
                            <textarea
                              rows={2}
                              className="rounded border border-slate-300 px-2 py-1"
                              placeholder="说明决策依据；如需回退，请注明将由人工走原有规则管理与安全发布流程"
                              value={decisionForm.note}
                              onChange={(e) =>
                                setDecisionForm((prev) => ({ ...prev, note: e.target.value }))
                              }
                            />
                          </label>
                          <div className="md:col-span-2 flex flex-wrap items-center gap-2">
                            <button
                              className="btn"
                              disabled={optBusy || !canEdit}
                              title="需要 content.edit 权限；系统不执行规则修改或回退"
                              onClick={() => void submitDecision()}
                            >
                              提交人工决策
                            </button>
                            {!canEdit && (
                              <span className="text-slate-500">当前角色无复盘决策权限（需 content.edit）</span>
                            )}
                          </div>
                        </div>
                      )}
                    </div>

                    {/* 完整历史 */}
                    <div className="space-y-1">
                      <h4 className="text-xs font-semibold">完整实施与复盘历史</h4>
                      {!optimization.history || optimization.history.items.length === 0 ? (
                        <p className="text-[11px] text-slate-500">暂无历史记录</p>
                      ) : (
                        <ul className="space-y-1 text-[11px] text-slate-600">
                          {optimization.history.items.map((event, index) => (
                            <li key={`${event.event_type}-${event.id ?? index}`} className="rounded border border-slate-100 p-2">
                              <span className="font-medium">{event.event_type}</span>
                              <span className="ml-2 text-slate-400">{event.actor}</span>
                              <span className="ml-2 text-slate-400">{formatDate(event.occurred_at)}</span>
                              <p>{event.summary}</p>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  </div>
                )}
              </>
            )}
          </div>
        </section>
      )}

      {/* 12. 安全控制 */}
      {!loading && tab === "security" && (
        <section className="space-y-3">
          <div className="card space-y-2">
            <h2 className="text-sm font-semibold">安全边界（固定白名单，不可配置绕过）</h2>
            <ul className="list-disc pl-5 text-xs text-slate-600">
              <li>禁止自动投放广告、禁止扣款、禁止修改预算。</li>
              <li>禁止自动批准决策或内容，审核与批准必须由人工完成。</li>
              <li>禁止绕过 M08 发布门禁、M10 排期、M07 发布记录；不伪造发布回执。</li>
              <li>禁止执行任意代码 / SQL / Shell；规则条件仅支持结构化 JSON 过滤。</li>
              <li>全局暂停开启后，所有品牌的所有规则立即停止触发。</li>
            </ul>
          </div>

          <div className="card space-y-2">
            <h2 className="text-sm font-semibold">暂停控制</h2>
            {canAdmin ? (
              <div className="grid gap-2 md:grid-cols-3">
                <select
                  className="input"
                  aria-label="暂停范围"
                  value={pauseForm.scope}
                  onChange={(event) => setPauseForm((prev) => ({ ...prev, scope: event.target.value }))}
                >
                  <option value="brand">当前品牌</option>
                  <option value="global">全局（所有品牌）</option>
                  <option value="rule">单条规则</option>
                </select>
                {pauseForm.scope === "rule" && (
                  <select
                    className="input"
                    aria-label="选择规则"
                    value={pauseForm.rule_id}
                    onChange={(event) => setPauseForm((prev) => ({ ...prev, rule_id: event.target.value }))}
                  >
                    <option value="">选择规则</option>
                    {rules.map((rule) => (
                      <option key={rule.id} value={rule.id}>
                        {rule.name}
                      </option>
                    ))}
                  </select>
                )}
                <input
                  className="input"
                  placeholder="暂停原因"
                  value={pauseForm.reason}
                  onChange={(event) => setPauseForm((prev) => ({ ...prev, reason: event.target.value }))}
                />
                <button
                  className="btn"
                  onClick={() => void submitPause()}
                  disabled={actionBusy || (pauseForm.scope === "rule" && !pauseForm.rule_id)}
                >
                  开启暂停
                </button>
              </div>
            ) : (
              <p className="text-xs text-slate-400">需要 content.publish 权限才能开启或解除全局暂停。</p>
            )}
          </div>

          <div className="card">
            <h2 className="text-sm font-semibold">暂停记录</h2>
            <table className="mt-2 w-full text-xs">
              <thead>
                <tr className="text-left text-slate-500">
                  <th className="py-1">范围</th>
                  <th>原因</th>
                  <th>操作人</th>
                  <th>暂停时间</th>
                  <th>状态</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {pauses.map((row) => (
                  <tr key={row.id} className="border-t border-slate-100">
                    <td className="py-1">
                      {row.scope === "global" ? "全局" : row.scope === "brand" ? "品牌" : "规则"}
                    </td>
                    <td className="break-all">{row.reason || "—"}</td>
                    <td>{row.paused_by}</td>
                    <td>{formatDate(row.paused_at)}</td>
                    <td>{row.active ? "生效中" : `已解除（${row.resumed_by ?? "—"}）`}</td>
                    <td>
                      {canAdmin && row.active && (
                        <button className="btn-ghost" onClick={() => void resumePause(row)} disabled={actionBusy}>
                          解除
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
                {pauses.length === 0 && (
                  <tr>
                    <td colSpan={6} className="py-2 text-slate-400">
                      暂无暂停记录
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
