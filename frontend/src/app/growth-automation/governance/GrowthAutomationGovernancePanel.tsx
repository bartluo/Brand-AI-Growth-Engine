"use client";

// P4-M23 自动化规则全局治理与冲突预警工作台。
// 只读治理：展示真实规则 / 运行 / 证据的治理概览、冲突风险、依赖、扫描历史与治理问题处置。
// 不提供任何自动修改规则、自动启停或自动发布的按钮。
// P4-M24 扩展：治理巡检计划、执行历史、风险变化时间线、通知中心、SLA 与订阅配置（全部真实 API）。

import { useCallback, useEffect, useMemo, useState } from "react";
import { apiFetch } from "@/lib/api";
import { payloadCanAction } from "@/lib/auth";
import { useBrands } from "@/components/use-brands";
import { EmptyState, ErrorState, LoadingState, MetricCard } from "@/components/states";

const API = "/api/v1/growth-automation/governance";

const RISK_LEVELS = ["critical", "high", "medium", "low", "informational"] as const;
type RiskLevel = (typeof RISK_LEVELS)[number];

const RISK_LEVEL_LABELS: Record<RiskLevel, string> = {
  critical: "严重",
  high: "高",
  medium: "中",
  low: "低",
  informational: "提示",
};

const RISK_LEVEL_CLASS: Record<RiskLevel, string> = {
  critical: "bg-red-600 text-white",
  high: "bg-orange-500 text-white",
  medium: "bg-amber-400 text-slate-900",
  low: "bg-sky-200 text-slate-800",
  informational: "bg-slate-200 text-slate-700",
};

const RISK_TYPES = [
  "TRIGGER_OVERLAP",
  "DUPLICATE_TRIGGER",
  "DUPLICATE_TASK_CREATION",
  "ACTION_CONFLICT",
  "DEPENDENCY_RISK",
  "EXECUTION_FREQUENCY",
  "VERSION_EVIDENCE",
  "EVIDENCE_STALE",
  "CONVERSION_ANOMALY",
] as const;

const RISK_TYPE_LABELS: Record<string, string> = {
  TRIGGER_OVERLAP: "触发条件重叠",
  DUPLICATE_TRIGGER: "重复触发",
  DUPLICATE_TASK_CREATION: "任务重复创建",
  ACTION_CONFLICT: "动作冲突",
  DEPENDENCY_RISK: "依赖关系风险",
  EXECUTION_FREQUENCY: "执行频率风险",
  VERSION_EVIDENCE: "版本证据风险",
  EVIDENCE_STALE: "证据过期",
  CONVERSION_ANOMALY: "转化异常",
};

const CATEGORY_LABELS: Record<string, string> = {
  confirmed: "确认冲突",
  potential: "潜在冲突",
  overlap_only: "仅重叠",
};

const ISSUE_STATUS_LABELS: Record<string, string> = {
  open: "待处理",
  acknowledged: "已确认",
  investigating: "调查中",
  resolved: "已解决",
  dismissed: "已判定非问题",
  reopened: "重新出现",
};

const ISSUE_STATUSES = ["open", "acknowledged", "investigating", "resolved", "dismissed", "reopened"] as const;

const DECISION_OPTIONS: Array<{ value: string; label: string; needsNote: boolean }> = [
  { value: "accept_risk", label: "接受风险", needsNote: true },
  { value: "mark_false_positive", label: "标记误报", needsNote: true },
  { value: "create_remediation", label: "创建人工整改任务", needsNote: true },
  { value: "link_recommendation", label: "关联 M21 优化建议", needsNote: true },
  { value: "link_implementation", label: "关联 M22 实施复盘", needsNote: true },
  { value: "request_simulation", label: "请求重新仿真", needsNote: true },
  { value: "request_diagnosis", label: "请求重新诊断", needsNote: true },
  { value: "continue_observing", label: "继续观察", needsNote: true },
  { value: "close", label: "关闭治理问题", needsNote: true },
];

type Risk = {
  conflict_id: string;
  fingerprint?: string;
  risk_type: string;
  risk_type_label?: string;
  risk_category: string;
  risk_category_label?: string;
  risk_level: RiskLevel;
  risk_level_label?: string;
  title: string;
  description: string;
  impact_scope: string;
  judgment_basis: string;
  suggested_action: string;
  rule_ids: string[];
  rule_versions: Record<string, number>;
  evidence_ids: Record<string, unknown>;
  data_sufficiency: string;
  confidence: string;
  statistics: Record<string, unknown>;
};

type Overview = {
  window: { from: string; to: string; window_days: number; timezone_offset_minutes: number };
  rules: {
    rule_count: number;
    active: number;
    paused: number;
    disabled: number;
    draft: number;
    version_distribution: Record<string, number>;
  };
  runs: {
    run_count: number;
    succeeded: number;
    failed: number;
    cancelled: number;
    manual_review: number;
    retried: number;
    failure_rate: number | null;
    failure_rate_denominator: number;
    retry_rate: number | null;
    manual_review_rate: number | null;
  };
  risks: Record<string, number>;
  issues: {
    total: number;
    open: number;
    status_counts: Record<string, number>;
    level_counts: Record<string, number>;
    category_counts: Record<string, number>;
  };
  latest_scan: Scan | null;
  scan_count: number;
  notes: string[];
};

type RuleRow = {
  id: string;
  name: string;
  status: string;
  current_version: number;
  trigger_event_type: string;
  action_type: string;
  action_type_label?: string | null;
  version_snapshot_available: boolean;
  version_snapshot_versions: number[];
  latest_simulation: null | { rule_version: number; current_version: number; stale: boolean; created_at: string | null };
  latest_diagnostic: null | { rule_version: number; current_version: number; stale: boolean; created_at: string | null };
  open_issue_count: number;
  highest_open_risk_level: RiskLevel | null;
};

type Scan = {
  id: string;
  scan_scope: string;
  ruleset_fingerprint: string;
  rule_count: number;
  risk_count: number;
  data_sufficiency: string;
  insufficiency_reason: string | null;
  executed_by: string;
  scan_status: string;
  created_at: string | null;
  rule_version_distribution: Record<string, number>;
  risk_level_counts: Record<string, number>;
};

type IssueRow = {
  id: string;
  fingerprint: string;
  risk_type: string;
  risk_type_label?: string | null;
  risk_category: string;
  risk_category_label?: string | null;
  risk_level: RiskLevel;
  risk_level_label?: string | null;
  title: string;
  description: string;
  impact_scope: string;
  judgment_basis: string;
  suggested_action: string;
  rule_ids: string[];
  rule_versions: Record<string, number>;
  evidence_ids: Record<string, unknown>;
  data_sufficiency: string;
  confidence: string;
  statistics: Record<string, unknown>;
  status: string;
  status_label?: string | null;
  occurrence_count: number;
  last_detected_at: string | null;
  remediation_task_id: string | null;
};

type IssueDetail = IssueRow & {
  related?: Record<string, unknown>;
  last_scan?: Scan | null;
};

type HistoryRow = {
  id: string;
  action: string;
  from_status: string | null;
  to_status: string | null;
  decision: string | null;
  actor: string;
  note: string | null;
  evidence: Record<string, unknown>;
  scan_id: string | null;
  created_at: string | null;
};

type AlertingOverview = {
  brand_id: string;
  generated_at: string;
  schedule_count: number;
  active_schedule_count: number;
  paused_schedule_count: number;
  next_run_at: string | null;
  latest_run: ScheduleRun | null;
  failed_run_count: number;
  change_counts: Record<string, number>;
  change_type_labels: Record<string, string>;
  notification_status_labels: Record<string, string>;
  notification_type_labels: Record<string, string>;
  unread_notification_count: number;
  open_issue_count: number;
  sla_counts: Record<string, number>;
};

type ScheduleRow = {
  id: string;
  brand_id: string;
  name: string;
  frequency: string;
  frequency_label?: string | null;
  interval_minutes: number;
  timezone_offset_minutes: number;
  window_days: number;
  scan_scope: string;
  status: string;
  config_version: number;
  last_run_at: string | null;
  next_run_at: string | null;
  last_run_status: string | null;
  last_run_status_label?: string | null;
  last_success_scan_id: string | null;
  consecutive_failures: number;
  created_by: string;
  updated_by: string;
  created_at: string | null;
  updated_at: string | null;
};

type ScheduleRun = {
  id: string;
  schedule_id: string;
  status: string;
  status_label?: string | null;
  trigger: string;
  attempts: number;
  config_version: number;
  scan_id: string | null;
  change_counts: Record<string, number>;
  notification_counts: Record<string, number>;
  superseded: boolean;
  error_code: string | null;
  error_message: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string | null;
};

type ChangeRow = {
  id: string;
  issue_id: string | null;
  fingerprint: string;
  risk_type: string | null;
  risk_type_label?: string | null;
  change_type: string;
  change_type_label?: string | null;
  previous_level: string | null;
  previous_level_label?: string | null;
  current_level: string | null;
  current_level_label?: string | null;
  previous_rule_versions: Record<string, number>;
  current_rule_versions: Record<string, number>;
  evidence: Record<string, unknown>;
  data_sufficiency: string | null;
  issue_title: string | null;
  issue_status: string | null;
  scan_id: string | null;
  detected_at: string | null;
};

type NotificationRow = {
  id: string;
  notification_type: string;
  notification_type_label?: string | null;
  severity: string;
  title: string;
  body: string;
  payload: Record<string, unknown>;
  target_path: string | null;
  status: string;
  status_label?: string | null;
  attempts: number;
  delivery_error: string | null;
  issue_id: string | null;
  change_id: string | null;
  sent_at: string | null;
  read_at: string | null;
  created_at: string | null;
};

type SubscriptionRow = {
  id: string;
  user_id: string;
  scope: string;
  enabled: boolean;
  risk_levels: string[];
  risk_types: string[];
  persistent_enabled: boolean;
  scan_failed_enabled: boolean;
  sla_due_soon_enabled: boolean;
  sla_overdue_enabled: boolean;
  resolved_enabled: boolean;
  quiet_window_minutes: number;
  updated_at: string | null;
};

type SlaState = {
  issue_id: string;
  title: string;
  risk_level: RiskLevel;
  risk_level_label?: string | null;
  risk_type: string;
  status: string;
  status_label?: string | null;
  sla_hours: number | null;
  first_open_at: string;
  deadline_at: string | null;
  remaining_seconds: number | null;
  bucket: string;
  overdue: boolean;
  acknowledged_at: string | null;
  occurrence_count: number;
  last_detected_at: string | null;
};

const SLA_BUCKET_LABELS: Record<string, string> = {
  on_track: "时限内",
  due_soon: "即将超期",
  overdue: "已超期",
  stale_acknowledged: "已确认但长期未处理",
  no_sla: "无时限",
};

const NOTIFICATION_STATUS_LABELS: Record<string, string> = {
  pending: "待投递",
  sent: "已送达",
  failed: "投递失败",
  read: "已读",
  acknowledged: "已确认",
  dismissed: "已忽略",
};

const SUBSCRIPTION_LEVELS: RiskLevel[] = ["critical", "high", "medium", "low", "informational"];

function formatRemaining(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  const abs = Math.abs(seconds);
  const hours = Math.floor(abs / 3600);
  const minutes = Math.floor((abs % 3600) / 60);
  const text = hours > 0 ? `${hours} 小时 ${minutes} 分` : `${minutes} 分`;
  return seconds < 0 ? `已超期 ${text}` : `剩余 ${text}`;
}

function formatRate(value: number | null | undefined): string {
  if (value === null || value === undefined) return "样本不足";
  return `${(value * 100).toFixed(1)}%`;
}

function shortId(value: string | null | undefined): string {
  if (!value) return "—";
  return value.length > 10 ? `${value.slice(0, 8)}…` : value;
}

function formatTime(value: string | null | undefined): string {
  if (!value) return "—";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleString("zh-CN");
}

function RiskBadge({ level, label }: { level: RiskLevel; label?: string | null }) {
  return (
    <span
      className={`inline-block px-2 py-0.5 rounded text-[11px] font-semibold ${RISK_LEVEL_CLASS[level] || "bg-slate-200"}`}
      data-testid={`risk-level-${level}`}
    >
      {label || RISK_LEVEL_LABELS[level] || level}
    </span>
  );
}

function CategoryBadge({ category }: { category: string }) {
  const cls =
    category === "confirmed"
      ? "bg-red-50 text-red-700 border-red-200"
      : category === "potential"
        ? "bg-amber-50 text-amber-700 border-amber-200"
        : "bg-slate-50 text-slate-600 border-slate-200";
  return (
    <span className={`inline-block px-2 py-0.5 rounded border text-[11px] ${cls}`}>
      {CATEGORY_LABELS[category] || category}
    </span>
  );
}

export default function GrowthAutomationGovernancePanel() {
  const { brands, brandId, setBrandId, loading: brandsLoading, error: brandsError } = useBrands();
  const [overview, setOverview] = useState<Overview | null>(null);
  const [overviewError, setOverviewError] = useState("");
  const [overviewLoading, setOverviewLoading] = useState(false);

  const [rules, setRules] = useState<RuleRow[]>([]);
  const [risks, setRisks] = useState<Risk[]>([]);
  const [risksLoading, setRisksLoading] = useState(false);
  const [risksError, setRisksError] = useState("");
  const [riskLevelFilter, setRiskLevelFilter] = useState<string>("");
  const [riskTypeFilter, setRiskTypeFilter] = useState<string>("");
  const [categoryFilter, setCategoryFilter] = useState<string>("");

  const [scans, setScans] = useState<Scan[]>([]);
  const [scanRunning, setScanRunning] = useState(false);
  const [scanMessage, setScanMessage] = useState("");

  const [issues, setIssues] = useState<IssueRow[]>([]);
  const [issueStatusFilter, setIssueStatusFilter] = useState<string>("");
  const [selectedIssue, setSelectedIssue] = useState<IssueDetail | null>(null);
  const [issueHistory, setIssueHistory] = useState<HistoryRow[]>([]);
  const [reviewDecision, setReviewDecision] = useState("continue_observing");
  const [reviewNote, setReviewNote] = useState("");
  const [reviewEvidence, setReviewEvidence] = useState("");
  const [reviewMessage, setReviewMessage] = useState("");
  const [reviewError, setReviewError] = useState("");
  const [reviewBusy, setReviewBusy] = useState(false);
  const [remediationPlanId, setRemediationPlanId] = useState("");
  const [taskMessage, setTaskMessage] = useState("");

  const canEdit = useMemo(() => payloadCanAction("generate_content"), []);
  const canPublish = useMemo(() => payloadCanAction("publish_content"), []);

  // ---------- P4-M24 运营区块 ----------
  const [alerting, setAlerting] = useState<AlertingOverview | null>(null);
  const [schedules, setSchedules] = useState<ScheduleRow[]>([]);
  const [runs, setRuns] = useState<ScheduleRun[]>([]);
  const [changes, setChanges] = useState<ChangeRow[]>([]);
  const [notifications, setNotifications] = useState<NotificationRow[]>([]);
  const [slaOverview, setSlaOverview] = useState<{ counts: Record<string, number>; policy: Record<string, number | null> } | null>(null);
  const [slaIssues, setSlaIssues] = useState<SlaState[]>([]);
  const [slaBucket, setSlaBucket] = useState("due_soon");
  const [subscription, setSubscription] = useState<SubscriptionRow | null>(null);
  const [alertingMessage, setAlertingMessage] = useState("");
  const [alertingError, setAlertingError] = useState("");
  const [alertingBusy, setAlertingBusy] = useState(false);
  const [newScheduleName, setNewScheduleName] = useState("每日治理巡检");
  const [newScheduleFrequency, setNewScheduleFrequency] = useState("daily");
  const [subLevels, setSubLevels] = useState<string[]>([]);
  const [subQuietWindow, setSubQuietWindow] = useState(360);
  const [subFlags, setSubFlags] = useState({
    persistent_enabled: false,
    scan_failed_enabled: true,
    sla_due_soon_enabled: true,
    sla_overdue_enabled: true,
    resolved_enabled: false,
  });

  const loadAlerting = useCallback(() => {
    if (!brandId) return;
    const q = `brand_id=${encodeURIComponent(brandId)}`;
    setAlertingError("");
    apiFetch<AlertingOverview>(`${API}/alerting-overview?${q}`)
      .then(setAlerting)
      .catch((e: Error) => setAlertingError(e.message));
    apiFetch<{ items: ScheduleRow[] }>(`${API}/schedules?${q}&page_size=50`)
      .then((data) => setSchedules(data.items))
      .catch(() => setSchedules([]));
    apiFetch<{ items: ScheduleRun[] }>(`${API}/schedule-runs?${q}&page_size=20`)
      .then((data) => setRuns(data.items))
      .catch(() => setRuns([]));
    apiFetch<{ items: ChangeRow[] }>(`${API}/changes?${q}&page_size=30`)
      .then((data) => setChanges(data.items))
      .catch(() => setChanges([]));
    apiFetch<{ items: NotificationRow[] }>(`${API}/notifications?${q}&page_size=30`)
      .then((data) => setNotifications(data.items))
      .catch(() => setNotifications([]));
    apiFetch<{ counts: Record<string, number>; policy: Record<string, number | null> }>(`${API}/sla/overview?${q}`)
      .then(setSlaOverview)
      .catch(() => setSlaOverview(null));
    apiFetch<{ items: SubscriptionRow[]; effective: SubscriptionRow | null }>(`${API}/subscriptions?${q}`)
      .then((data) => {
        const mine = data.items.find((s) => s.scope === "user") || data.effective || data.items[0] || null;
        setSubscription(mine);
        if (mine) {
          setSubLevels(mine.risk_levels);
          setSubQuietWindow(mine.quiet_window_minutes);
          setSubFlags({
            persistent_enabled: mine.persistent_enabled,
            scan_failed_enabled: mine.scan_failed_enabled,
            sla_due_soon_enabled: mine.sla_due_soon_enabled,
            sla_overdue_enabled: mine.sla_overdue_enabled,
            resolved_enabled: mine.resolved_enabled,
          });
        }
      })
      .catch(() => setSubscription(null));
  }, [brandId]);

  const loadSlaIssues = useCallback(() => {
    if (!brandId) return;
    const params = new URLSearchParams({ brand_id: brandId });
    if (slaBucket) params.set("bucket", slaBucket);
    apiFetch<{ items: SlaState[] }>(`${API}/sla/issues?${params.toString()}`)
      .then((data) => setSlaIssues(data.items))
      .catch(() => setSlaIssues([]));
  }, [brandId, slaBucket]);

  useEffect(() => {
    loadAlerting();
  }, [loadAlerting]);

  useEffect(() => {
    loadSlaIssues();
  }, [loadSlaIssues]);

  const createSchedule = () => {
    if (!brandId || !canEdit) return;
    setAlertingBusy(true);
    setAlertingMessage("");
    apiFetch<{ created: boolean; schedule: ScheduleRow }>(`${API}/schedules`, {
      method: "POST",
      body: JSON.stringify({
        brand_id: brandId,
        name: newScheduleName,
        frequency: newScheduleFrequency,
        window_days: 14,
        timezone_offset_minutes: 480,
      }),
    })
      .then((data) => {
        setAlertingMessage(
          data.created ? `已创建巡检计划（${data.schedule.frequency_label || data.schedule.frequency}）` : "已存在相同配置的巡检计划，已复用。",
        );
        loadAlerting();
      })
      .catch((e: Error) => setAlertingError(e.message))
      .finally(() => setAlertingBusy(false));
  };

  const scheduleAction = (scheduleId: string, action: "pause" | "resume" | "run") => {
    if (!canEdit) return;
    setAlertingBusy(true);
    setAlertingMessage("");
    apiFetch<Record<string, unknown>>(`${API}/schedules/${scheduleId}/${action}`, { method: "POST" })
      .then(() => {
        setAlertingMessage(
          action === "pause" ? "巡检计划已暂停" : action === "resume" ? "巡检计划已恢复" : "已触发一次巡检",
        );
        loadAlerting();
        loadSlaIssues();
      })
      .catch((e: Error) => setAlertingError(e.message))
      .finally(() => setAlertingBusy(false));
  };

  const retryRun = (runId: string) => {
    if (!canEdit) return;
    setAlertingBusy(true);
    apiFetch<{ created: boolean }>(`${API}/schedule-runs/${runId}/retry`, { method: "POST" })
      .then((data) => {
        setAlertingMessage(data.created ? "已重新排队巡检执行" : "原执行仍在可重试状态，无需重复排队");
        loadAlerting();
      })
      .catch((e: Error) => setAlertingError(e.message))
      .finally(() => setAlertingBusy(false));
  };

  const actOnNotification = (id: string, action: "read" | "acknowledge" | "dismiss") => {
    apiFetch<NotificationRow>(`${API}/notifications/${id}/${action}`, { method: "POST" })
      .then((row) => {
        setNotifications((prev) => prev.map((n) => (n.id === row.id ? row : n)));
        loadAlerting();
      })
      .catch((e: Error) => setAlertingError(e.message));
  };

  const saveSubscription = () => {
    if (!brandId || !canEdit) return;
    setAlertingBusy(true);
    apiFetch<{ subscription: SubscriptionRow }>(`${API}/subscriptions`, {
      method: "PUT",
      body: JSON.stringify({
        brand_id: brandId,
        risk_levels: subLevels,
        quiet_window_minutes: subQuietWindow,
        ...subFlags,
      }),
    })
      .then((data) => {
        setSubscription(data.subscription);
        setAlertingMessage("通知订阅已保存");
        loadAlerting();
      })
      .catch((e: Error) => setAlertingError(e.message))
      .finally(() => setAlertingBusy(false));
  };

  const toggleSubLevel = (level: string) => {
    setSubLevels((prev) => (prev.includes(level) ? prev.filter((l) => l !== level) : [...prev, level]));
  };

  const loadOverview = useCallback(() => {
    if (!brandId) return;
    setOverviewLoading(true);
    setOverviewError("");
    apiFetch<Overview>(`${API}/overview?brand_id=${encodeURIComponent(brandId)}`)
      .then(setOverview)
      .catch((e: Error) => setOverviewError(e.message))
      .finally(() => setOverviewLoading(false));
  }, [brandId]);

  const loadRules = useCallback(() => {
    if (!brandId) return;
    apiFetch<{ items: RuleRow[] }>(`${API}/rules?brand_id=${encodeURIComponent(brandId)}&page_size=100`)
      .then((data) => setRules(data.items))
      .catch(() => setRules([]));
  }, [brandId]);

  const loadRisks = useCallback(() => {
    if (!brandId) return;
    setRisksLoading(true);
    setRisksError("");
    const params = new URLSearchParams({
      brand_id: brandId,
      page_size: "100",
    });
    if (riskLevelFilter) params.set("risk_level", riskLevelFilter);
    if (riskTypeFilter) params.set("risk_type", riskTypeFilter);
    if (categoryFilter) params.set("category", categoryFilter);
    apiFetch<{ items: Risk[] }>(`${API}/conflicts?${params.toString()}`)
      .then((data) => setRisks(data.items))
      .catch((e: Error) => setRisksError(e.message))
      .finally(() => setRisksLoading(false));
  }, [brandId, riskLevelFilter, riskTypeFilter, categoryFilter]);

  const loadScans = useCallback(() => {
    if (!brandId) return;
    apiFetch<{ items: Scan[] }>(`${API}/scans?brand_id=${encodeURIComponent(brandId)}&page_size=20`)
      .then((data) => setScans(data.items))
      .catch(() => setScans([]));
  }, [brandId]);

  const loadIssues = useCallback(() => {
    if (!brandId) return;
    const params = new URLSearchParams({ brand_id: brandId, page_size: "100" });
    if (issueStatusFilter) params.set("status", issueStatusFilter);
    apiFetch<{ items: IssueRow[] }>(`${API}/issues?${params.toString()}`)
      .then((data) => setIssues(data.items))
      .catch(() => setIssues([]));
  }, [brandId, issueStatusFilter]);

  useEffect(() => {
    if (!brandId) return;
    loadOverview();
    loadRules();
    loadScans();
  }, [brandId, loadOverview, loadRules, loadScans]);

  useEffect(() => {
    loadRisks();
  }, [loadRisks]);

  useEffect(() => {
    loadIssues();
  }, [loadIssues]);

  const openIssue = (issueId: string) => {
    setReviewMessage("");
    setReviewError("");
    apiFetch<IssueDetail>(`${API}/issues/${issueId}`)
      .then(setSelectedIssue)
      .catch((e: Error) => setReviewError(e.message));
    apiFetch<{ items: HistoryRow[] }>(`${API}/issues/${issueId}/history`)
      .then((data) => setIssueHistory(data.items))
      .catch(() => setIssueHistory([]));
  };

  useEffect(() => {
    // 通知中心的“查看治理问题”链接带 issue 参数，进入页面后直接定位该问题
    const params = new URLSearchParams(window.location.search);
    const target = params.get("issue") || params.get("issue_id");
    if (target) openIssue(target);
  }, [brandId]);

  const runScan = () => {
    if (!brandId || !canEdit) return;
    setScanRunning(true);
    setScanMessage("");
    apiFetch<{ created: boolean; id: string; risk_count: number }>(`${API}/scans`, {
      method: "POST",
      body: JSON.stringify({ brand_id: brandId, window_days: 14, timezone_offset_minutes: 480 }),
    })
      .then((data) => {
        setScanMessage(
          data.created
            ? `已生成治理扫描，发现 ${data.risk_count} 项风险。`
            : "当前规则版本快照下已有治理扫描记录，已复用历史结果（幂等）。",
        );
        loadScans();
        loadIssues();
        loadOverview();
      })
      .catch((e: Error) => setScanMessage(`扫描失败：${e.message}`))
      .finally(() => setScanRunning(false));
  };

  const submitReview = () => {
    if (!selectedIssue || !canEdit) return;
    setReviewBusy(true);
    setReviewError("");
    setReviewMessage("");
    const decision = reviewDecision;
    const body: Record<string, unknown> = { decision, note: reviewNote };
    if (reviewEvidence.trim()) {
      try {
        body.evidence = JSON.parse(reviewEvidence);
      } catch {
        body.evidence = { note: reviewEvidence };
      }
    }
    apiFetch<IssueDetail>(`${API}/issues/${selectedIssue.id}/review`, {
      method: "POST",
      body: JSON.stringify(body),
    })
      .then((data) => {
        setSelectedIssue(data);
        setReviewMessage(`已提交处置：${ISSUE_STATUS_LABELS[data.status] || data.status}`);
        setReviewNote("");
        setReviewEvidence("");
        loadIssues();
        apiFetch<{ items: HistoryRow[] }>(`${API}/issues/${selectedIssue.id}/history`)
          .then((h) => setIssueHistory(h.items))
          .catch(() => undefined);
      })
      .catch((e: Error) => setReviewError(e.message))
      .finally(() => setReviewBusy(false));
  };

  const createRemediationTask = () => {
    if (!selectedIssue || !canPublish) return;
    setTaskMessage("");
    apiFetch<{ created: boolean; task_id: string }>(`${API}/issues/${selectedIssue.id}/create-task`, {
      method: "POST",
      body: JSON.stringify({
        execution_plan_id: remediationPlanId,
        note: reviewNote || "创建治理整改任务",
      }),
    })
      .then((data) => {
        setTaskMessage(
          data.created ? `已创建 M16 整改任务 ${shortId(data.task_id)}` : "已存在整改任务，已复用。",
        );
        openIssue(selectedIssue.id);
      })
      .catch((e: Error) => setTaskMessage(`创建整改任务失败：${e.message}`))
      .finally(() => undefined);
  };

  if (brandsLoading) return <LoadingState label="品牌加载中…" />;
  if (brandsError) return <ErrorState message={brandsError} />;

  const versionEntries = overview ? Object.entries(overview.rules.version_distribution) : [];

  return (
    <div className="space-y-6" data-testid="governance-panel">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold">自动化规则治理</h1>
          <p className="text-xs text-slate-500 mt-1">
            全局规则治理与冲突预警：只读检测，不自动修改规则、不自动启停、不自动发布。
          </p>
        </div>
        <div className="flex items-center gap-2">
          <label className="text-sm text-slate-600">品牌</label>
          <select
            className="border rounded px-2 py-1 text-sm"
            value={brandId}
            onChange={(e) => setBrandId(e.target.value)}
          >
            {brands.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </select>
        </div>
      </div>

      {!brandId ? (
        <EmptyState label="暂无可用品牌" hint="请先创建品牌后再查看规则治理。" />
      ) : overviewLoading ? (
        <LoadingState label="治理概览加载中…" />
      ) : overviewError ? (
        <ErrorState message={overviewError} onRetry={loadOverview} />
      ) : overview ? (
        <>
        <section className="space-y-4" data-testid="governance-overview">
          <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-6 gap-3">
            <MetricCard label="规则总数" value={overview.rules.rule_count} />
            <MetricCard label="Active" value={overview.rules.active} />
            <MetricCard label="Paused" value={overview.rules.paused} />
            <MetricCard label="Disabled" value={overview.rules.disabled} />
            <MetricCard label="Draft" value={overview.rules.draft} />
            <MetricCard label="近期运行" value={overview.runs.run_count} />
            <MetricCard label="失败率" value={formatRate(overview.runs.failure_rate)} hint={`分母 ${overview.runs.failure_rate_denominator}`} />
            <MetricCard label="重试率" value={formatRate(overview.runs.retry_rate)} />
            <MetricCard label="人工接管" value={overview.runs.manual_review} />
            <MetricCard label="重复触发风险" value={overview.risks.duplicate_trigger_issue_count ?? 0} />
            <MetricCard label="触发条件重叠" value={overview.risks.trigger_overlap_issue_count ?? 0} />
            <MetricCard label="任务重复创建风险" value={overview.risks.duplicate_task_issue_count ?? 0} />
            <MetricCard label="依赖风险" value={overview.risks.dependency_risk_count ?? 0} />
            <MetricCard label="动作冲突" value={overview.risks.action_conflict_count ?? 0} />
            <MetricCard label="版本证据失效" value={overview.risks.stale_evidence_count ?? 0} />
            <MetricCard label="版本快照风险" value={overview.risks.version_risk_count ?? 0} />
            <MetricCard label="待处理治理问题" value={overview.issues.open} />
          </div>
          <div className="card text-xs text-slate-500 space-y-1">
            <div>
              统计窗口：{formatTime(overview.window.from)} ~ {formatTime(overview.window.to)}（{overview.window.window_days} 天）
            </div>
            <div>规则版本分布：{versionEntries.length ? versionEntries.map(([k, v]) => `${k} × ${v}`).join("、") : "无"}</div>
            {overview.notes.map((n, i) => (
              <div key={i} className="text-slate-400">· {n}</div>
            ))}
          </div>
        </section>
        </>
      ) : null}

      {brandId && (
        <section className="space-y-4" data-testid="governance-alerting">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-lg font-semibold">治理巡检与预警运营</h2>
              <p className="text-xs text-slate-500">
                自动发现、自动提醒、人工治理：巡检只调用 M23 治理扫描服务，不自动修改规则、不自动关闭治理问题。
              </p>
            </div>
            <button className="btn-ghost" onClick={loadAlerting}>
              刷新
            </button>
          </div>

          {alertingError && <div className="text-xs text-red-600">{alertingError}</div>}
          {alertingMessage && <div className="text-xs text-emerald-600">{alertingMessage}</div>}

          {alerting && (
            <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-6 gap-3" data-testid="alerting-metrics">
              <MetricCard label="巡检计划" value={alerting.schedule_count} hint={`启用 ${alerting.active_schedule_count} / 暂停 ${alerting.paused_schedule_count}`} />
              <MetricCard label="下次巡检" value={formatTime(alerting.next_run_at)} />
              <MetricCard label="失败执行" value={alerting.failed_run_count} />
              <MetricCard label="未读通知" value={alerting.unread_notification_count} />
              <MetricCard label="即将超期" value={alerting.sla_counts?.due_soon ?? 0} />
              <MetricCard label="已超期问题" value={alerting.sla_counts?.overdue ?? 0} />
            </div>
          )}

          <div className="card space-y-2" data-testid="alerting-schedules">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold">治理巡检计划</h3>
              {canEdit && (
                <div className="flex flex-wrap items-center gap-2 text-sm">
                  <input
                    className="border rounded px-2 py-1"
                    value={newScheduleName}
                    onChange={(e) => setNewScheduleName(e.target.value)}
                    placeholder="计划名称"
                  />
                  <select className="border rounded px-2 py-1" value={newScheduleFrequency} onChange={(e) => setNewScheduleFrequency(e.target.value)}>
                    <option value="hourly">每小时</option>
                    <option value="every_6_hours">每 6 小时</option>
                    <option value="daily">每日</option>
                    <option value="weekly">每周</option>
                  </select>
                  <button className="btn" onClick={createSchedule} disabled={alertingBusy}>
                    创建巡检计划
                  </button>
                </div>
              )}
            </div>
            {schedules.length === 0 ? (
              <EmptyState label="暂无巡检计划" hint="创建计划后由 Worker 按频率自动执行治理扫描。" />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="text-left text-xs text-slate-500">
                    <tr>
                      <th className="py-2 px-2">计划</th>
                      <th className="py-2 px-2">频率</th>
                      <th className="py-2 px-2">状态</th>
                      <th className="py-2 px-2">最近执行</th>
                      <th className="py-2 px-2">下次执行</th>
                      <th className="py-2 px-2">连续失败</th>
                      <th className="py-2 px-2">操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {schedules.map((s) => (
                      <tr key={s.id} className="border-t" data-testid="schedule-item">
                        <td className="py-2 px-2">
                          <div className="font-medium">{s.name}</div>
                          <div className="text-[11px] text-slate-400">v{s.config_version} · {s.scan_scope}</div>
                        </td>
                        <td className="py-2 px-2">{s.frequency_label || s.frequency}</td>
                        <td className="py-2 px-2">{s.status === "active" ? "启用" : "已暂停"}</td>
                        <td className="py-2 px-2 text-xs">
                          {formatTime(s.last_run_at)}
                          {s.last_run_status && <div className="text-[11px] text-slate-400">{s.last_run_status_label || s.last_run_status}</div>}
                        </td>
                        <td className="py-2 px-2 text-xs">{formatTime(s.next_run_at)}</td>
                        <td className={`py-2 px-2 ${s.consecutive_failures > 0 ? "text-red-600" : ""}`}>{s.consecutive_failures}</td>
                        <td className="py-2 px-2">
                          {canEdit ? (
                            <div className="flex flex-wrap gap-1">
                              <button className="btn-ghost" onClick={() => scheduleAction(s.id, s.status === "active" ? "pause" : "resume")} disabled={alertingBusy}>
                                {s.status === "active" ? "暂停" : "恢复"}
                              </button>
                              <button className="btn-ghost" onClick={() => scheduleAction(s.id, "run")} disabled={alertingBusy || s.status !== "active"}>
                                立即执行
                              </button>
                            </div>
                          ) : (
                            <span className="text-xs text-slate-400">只读</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="card space-y-2" data-testid="alerting-runs">
            <h3 className="text-sm font-semibold">巡检执行历史</h3>
            {runs.length === 0 ? (
              <div className="text-xs text-slate-400">暂无巡检执行记录</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="text-left text-xs text-slate-500">
                    <tr>
                      <th className="py-2 px-2">时间</th>
                      <th className="py-2 px-2">状态</th>
                      <th className="py-2 px-2">触发</th>
                      <th className="py-2 px-2">尝试</th>
                      <th className="py-2 px-2">变化 / 通知</th>
                      <th className="py-2 px-2">错误</th>
                      <th className="py-2 px-2">操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {runs.map((r) => (
                      <tr key={r.id} className="border-t">
                        <td className="py-2 px-2 text-xs">{formatTime(r.created_at)}</td>
                        <td className="py-2 px-2">
                          <span className={r.status === "succeeded" ? "text-emerald-600" : r.status === "failed" || r.status === "abandoned" ? "text-red-600" : ""}>
                            {r.status_label || r.status}
                          </span>
                          {r.superseded && <span className="ml-1 text-[11px] text-amber-600">配置已变更</span>}
                        </td>
                        <td className="py-2 px-2 text-xs">{r.trigger}</td>
                        <td className="py-2 px-2">{r.attempts}</td>
                        <td className="py-2 px-2 text-[11px] text-slate-500">
                          {Object.entries(r.change_counts || {}).map(([k, v]) => `${k}:${v}`).join(" ") || "—"}
                          <div>{Object.entries(r.notification_counts || {}).map(([k, v]) => `${k}:${v}`).join(" ") || ""}</div>
                        </td>
                        <td className="py-2 px-2 text-[11px] text-red-600">{r.error_code || ""}</td>
                        <td className="py-2 px-2">
                          {(r.status === "abandoned" || r.status === "failed") && canEdit ? (
                            <button className="btn-ghost" onClick={() => retryRun(r.id)} disabled={alertingBusy}>
                              人工重试
                            </button>
                          ) : (
                            <span className="text-xs text-slate-400">—</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="card space-y-2" data-testid="alerting-changes">
            <h3 className="text-sm font-semibold">治理风险变化时间线</h3>
            {changes.length === 0 ? (
              <div className="text-xs text-slate-400">暂无风险变化事件</div>
            ) : (
              <div className="space-y-1">
                {changes.map((c) => (
                  <div key={c.id} className="text-xs border-t pt-1" data-testid="change-item">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{c.change_type_label || c.change_type}</span>
                      {c.current_level && <RiskBadge level={c.current_level as RiskLevel} label={c.current_level_label} />}
                      {c.previous_level && <span className="text-slate-400">{c.previous_level_label || c.previous_level} → </span>}
                      <span className="text-slate-500">{c.risk_type_label || c.risk_type || "—"}</span>
                      <span className="text-slate-400">数据充分性：{c.data_sufficiency || "—"}</span>
                      <span className="text-slate-400">{formatTime(c.detected_at)}</span>
                    </div>
                    <div className="text-slate-600">{c.issue_title || "—"}</div>
                    <div className="text-[11px] text-slate-400">
                      规则版本：{Object.keys(c.current_rule_versions || {}).length ? Object.entries(c.current_rule_versions).map(([k, v]) => `${shortId(k)}(v${v})`).join("、") : "—"}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="card space-y-2" data-testid="alerting-notifications">
            <h3 className="text-sm font-semibold">治理预警通知中心</h3>
            {notifications.length === 0 ? (
              <div className="text-xs text-slate-400">暂无治理预警通知</div>
            ) : (
              <div className="space-y-2">
                {notifications.map((n) => (
                  <div key={n.id} className="border rounded p-2 space-y-1" data-testid="notification-item">
                    <div className="flex flex-wrap items-center gap-2">
                      <RiskBadge level={n.severity as RiskLevel} />
                      <span className="text-xs text-slate-500">{n.notification_type_label || n.notification_type}</span>
                      <span className="text-[11px] text-slate-400">{NOTIFICATION_STATUS_LABELS[n.status] || n.status_label || n.status}</span>
                      {n.status === "failed" && <span className="text-[11px] text-red-600">投递失败（第 {n.attempts} 次）</span>}
                    </div>
                    <div className="font-medium text-sm">{n.title}</div>
                    <div className="text-xs text-slate-600">{n.body}</div>
                    <div className="text-[11px] text-slate-400">发现时间：{formatTime(n.created_at)}</div>
                    <div className="flex flex-wrap gap-1">
                      {n.status === "sent" && (
                        <button className="btn-ghost" onClick={() => actOnNotification(n.id, "read")}>
                          标记已读
                        </button>
                      )}
                      {canEdit && (n.status === "sent" || n.status === "read") && (
                        <>
                          <button className="btn-ghost" onClick={() => actOnNotification(n.id, "acknowledge")}>
                            确认
                          </button>
                          <button className="btn-ghost" onClick={() => actOnNotification(n.id, "dismiss")}>
                            忽略
                          </button>
                        </>
                      )}
                      {n.target_path && (
                        <a className="btn-ghost" href={n.target_path}>
                          查看治理问题
                        </a>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="card space-y-2" data-testid="alerting-sla">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold">治理问题 SLA</h3>
              <select className="border rounded px-2 py-1 text-sm" value={slaBucket} onChange={(e) => setSlaBucket(e.target.value)}>
                <option value="">全部</option>
                <option value="due_soon">即将超期</option>
                <option value="overdue">已超期</option>
                <option value="stale_acknowledged">已确认但长期未处理</option>
                <option value="on_track">时限内</option>
              </select>
            </div>
            {slaOverview && (
              <div className="flex flex-wrap gap-3 text-xs text-slate-500">
                {Object.entries(slaOverview.counts || {}).map(([k, v]) => (
                  <span key={k}>{SLA_BUCKET_LABELS[k] || k}：{v}</span>
                ))}
                <span>
                  时限策略：
                  {Object.entries(slaOverview.policy || {}).map(([k, v]) => `${RISK_LEVEL_LABELS[k as RiskLevel] || k}=${v ?? "无"}h`).join(" / ")}
                </span>
              </div>
            )}
            {slaIssues.length === 0 ? (
              <div className="text-xs text-slate-400">该分档下暂无治理问题</div>
            ) : (
              <div className="space-y-1">
                {slaIssues.map((s) => (
                  <div key={s.issue_id} className="text-xs border-t pt-1 flex flex-wrap items-center gap-2" data-testid="sla-item">
                    <RiskBadge level={s.risk_level} label={s.risk_level_label} />
                    <span className="font-medium">{s.title}</span>
                    <span className={s.overdue ? "text-red-600" : "text-amber-600"}>{SLA_BUCKET_LABELS[s.bucket] || s.bucket}</span>
                    <span className="text-slate-400">{formatRemaining(s.remaining_seconds)}</span>
                    <span className="text-slate-400">截止：{formatTime(s.deadline_at)}</span>
                    <span className="text-slate-400">{s.status_label || s.status}</span>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="card space-y-2" data-testid="alerting-subscription">
            <h3 className="text-sm font-semibold">通知订阅配置</h3>
            <div className="text-[11px] text-slate-400">
              订阅只决定是否接收提醒，不构成品牌数据访问授权；critical / high 风险默认必达。
            </div>
            <div className="flex flex-wrap gap-3 text-xs">
              {SUBSCRIPTION_LEVELS.map((l) => (
                <label key={l} className="flex items-center gap-1">
                  <input
                    type="checkbox"
                    checked={subLevels.includes(l)}
                    disabled={!canEdit}
                    onChange={() => toggleSubLevel(l)}
                  />
                  {RISK_LEVEL_LABELS[l]}
                </label>
              ))}
            </div>
            <div className="flex flex-wrap gap-3 text-xs">
              {(
                [
                  ["persistent_enabled", "持续风险提醒"],
                  ["scan_failed_enabled", "巡检失败提醒"],
                  ["sla_due_soon_enabled", "即将超期提醒"],
                  ["sla_overdue_enabled", "已超期提醒"],
                  ["resolved_enabled", "风险消失提醒"],
                ] as const
              ).map(([key, label]) => (
                <label key={key} className="flex items-center gap-1">
                  <input
                    type="checkbox"
                    checked={subFlags[key]}
                    disabled={!canEdit}
                    onChange={(e) => setSubFlags((prev) => ({ ...prev, [key]: e.target.checked }))}
                  />
                  {label}
                </label>
              ))}
            </div>
            <div className="flex items-center gap-2 text-xs">
              <span>静默窗口（分钟）</span>
              <input
                type="number"
                className="border rounded px-2 py-1 w-28"
                value={subQuietWindow}
                disabled={!canEdit}
                onChange={(e) => setSubQuietWindow(Number(e.target.value))}
              />
            </div>
            {canEdit ? (
              <button className="btn" onClick={saveSubscription} disabled={alertingBusy}>
                保存订阅
              </button>
            ) : (
              <div className="text-xs text-slate-400">当前角色无订阅修改权限（只读）。</div>
            )}
            {subscription && (
              <div className="text-[11px] text-slate-400">
                生效范围：{subscription.scope} · 最近更新：{formatTime(subscription.updated_at)}
              </div>
            )}
          </div>
        </section>
      )}

      <section className="space-y-3" data-testid="governance-rules">
        <h2 className="text-lg font-semibold">规则状态及版本分布</h2>
        {rules.length === 0 ? (
          <EmptyState label="暂无规则" />
        ) : (
          <div className="overflow-x-auto card">
            <table className="w-full text-sm">
              <thead className="text-left text-xs text-slate-500">
                <tr>
                  <th className="py-2 px-2">规则</th>
                  <th className="py-2 px-2">状态</th>
                  <th className="py-2 px-2">当前版本</th>
                  <th className="py-2 px-2">触发事件</th>
                  <th className="py-2 px-2">动作</th>
                  <th className="py-2 px-2">版本快照</th>
                  <th className="py-2 px-2">仿真证据</th>
                  <th className="py-2 px-2">诊断证据</th>
                  <th className="py-2 px-2">治理问题</th>
                </tr>
              </thead>
              <tbody>
                {rules.map((r) => (
                  <tr key={r.id} className="border-t">
                    <td className="py-2 px-2">
                      <div className="font-medium">{r.name}</div>
                      <div className="text-[11px] text-slate-400">{shortId(r.id)}</div>
                    </td>
                    <td className="py-2 px-2">{r.status}</td>
                    <td className="py-2 px-2">v{r.current_version}</td>
                    <td className="py-2 px-2">{r.trigger_event_type}</td>
                    <td className="py-2 px-2">{r.action_type_label || r.action_type}</td>
                    <td className="py-2 px-2">
                      {r.version_snapshot_available ? (
                        <span className="text-emerald-600">已就绪</span>
                      ) : (
                        <span className="text-red-600">缺失</span>
                      )}
                    </td>
                    <td className="py-2 px-2">
                      {!r.latest_simulation ? (
                        <span className="text-slate-400">无</span>
                      ) : r.latest_simulation.stale ? (
                        <span className="text-amber-600">旧版本 v{r.latest_simulation.rule_version}</span>
                      ) : (
                        <span className="text-emerald-600">v{r.latest_simulation.rule_version}</span>
                      )}
                    </td>
                    <td className="py-2 px-2">
                      {!r.latest_diagnostic ? (
                        <span className="text-slate-400">无</span>
                      ) : r.latest_diagnostic.stale ? (
                        <span className="text-amber-600">旧版本 v{r.latest_diagnostic.rule_version}</span>
                      ) : (
                        <span className="text-emerald-600">v{r.latest_diagnostic.rule_version}</span>
                      )}
                    </td>
                    <td className="py-2 px-2">
                      {r.open_issue_count === 0 ? (
                        <span className="text-slate-400">—</span>
                      ) : (
                        <div className="flex items-center gap-1">
                          <span>{r.open_issue_count}</span>
                          {r.highest_open_risk_level && <RiskBadge level={r.highest_open_risk_level} />}
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="space-y-3" data-testid="governance-conflicts">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-lg font-semibold">冲突与风险</h2>
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <select className="border rounded px-2 py-1" value={riskLevelFilter} onChange={(e) => setRiskLevelFilter(e.target.value)}>
              <option value="">全部风险等级</option>
              {RISK_LEVELS.map((l) => (
                <option key={l} value={l}>{RISK_LEVEL_LABELS[l]}</option>
              ))}
            </select>
            <select className="border rounded px-2 py-1" value={riskTypeFilter} onChange={(e) => setRiskTypeFilter(e.target.value)}>
              <option value="">全部风险类型</option>
              {RISK_TYPES.map((t) => (
                <option key={t} value={t}>{RISK_TYPE_LABELS[t]}</option>
              ))}
            </select>
            <select className="border rounded px-2 py-1" value={categoryFilter} onChange={(e) => setCategoryFilter(e.target.value)}>
              <option value="">全部判定</option>
              <option value="confirmed">确认冲突</option>
              <option value="potential">潜在冲突</option>
              <option value="overlap_only">仅重叠</option>
            </select>
          </div>
        </div>
        {risksLoading ? (
          <LoadingState label="冲突检测中…" />
        ) : risksError ? (
          <ErrorState message={risksError} onRetry={loadRisks} />
        ) : risks.length === 0 ? (
          <EmptyState label="未发现冲突或风险" hint="当前规则版本与统计窗口内没有匹配的冲突证据。" />
        ) : (
          <div className="space-y-2">
            {risks.map((r) => (
              <div key={r.conflict_id} className="card space-y-1" data-testid="risk-item">
                <div className="flex flex-wrap items-center gap-2">
                  <RiskBadge level={r.risk_level} label={r.risk_level_label} />
                  <CategoryBadge category={r.risk_category} />
                  <span className="text-xs text-slate-500">{r.risk_type_label || RISK_TYPE_LABELS[r.risk_type] || r.risk_type}</span>
                  <span className="text-xs text-slate-400">置信度：{r.confidence}</span>
                  <span className="text-xs text-slate-400">数据充分性：{r.data_sufficiency}</span>
                </div>
                <div className="font-medium">{r.title}</div>
                <div className="text-sm text-slate-600">{r.description}</div>
                <div className="text-xs text-slate-500">判断依据：{r.judgment_basis}</div>
                <div className="text-xs text-slate-500">影响范围：{r.impact_scope}</div>
                <div className="text-xs text-slate-500">建议处理：{r.suggested_action}</div>
                <div className="text-[11px] text-slate-400">
                  涉及规则：{Object.entries(r.rule_versions).map(([id, v]) => `${shortId(id)}(v${v})`).join("、") || "—"}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="space-y-3" data-testid="governance-scans">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-lg font-semibold">治理扫描历史</h2>
          {canEdit && (
            <button className="btn" onClick={runScan} disabled={scanRunning}>
              {scanRunning ? "扫描中…" : "生成治理扫描"}
            </button>
          )}
        </div>
        {scanMessage && <div className="text-xs text-slate-500">{scanMessage}</div>}
        {scans.length === 0 ? (
          <EmptyState label="暂无治理扫描记录" hint="点击“生成治理扫描”后可追溯治理快照。" />
        ) : (
          <div className="overflow-x-auto card">
            <table className="w-full text-sm">
              <thead className="text-left text-xs text-slate-500">
                <tr>
                  <th className="py-2 px-2">扫描</th>
                  <th className="py-2 px-2">规则数</th>
                  <th className="py-2 px-2">风险数</th>
                  <th className="py-2 px-2">数据充分性</th>
                  <th className="py-2 px-2">状态</th>
                  <th className="py-2 px-2">执行人</th>
                  <th className="py-2 px-2">时间</th>
                </tr>
              </thead>
              <tbody>
                {scans.map((s) => (
                  <tr key={s.id} className="border-t">
                    <td className="py-2 px-2">
                      <div className="text-[11px] text-slate-400">{shortId(s.id)}</div>
                      <div className="text-[11px] text-slate-400">指纹 {s.ruleset_fingerprint.slice(0, 10)}…</div>
                    </td>
                    <td className="py-2 px-2">{s.rule_count}</td>
                    <td className="py-2 px-2">{s.risk_count}</td>
                    <td className="py-2 px-2">
                      {s.data_sufficiency}
                      {s.insufficiency_reason && (
                        <div className="text-[11px] text-amber-600">{s.insufficiency_reason}</div>
                      )}
                    </td>
                    <td className="py-2 px-2">{s.scan_status}</td>
                    <td className="py-2 px-2">{s.executed_by}</td>
                    <td className="py-2 px-2 text-xs">{formatTime(s.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="space-y-3" data-testid="governance-issues">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-lg font-semibold">治理问题处理</h2>
          <select className="border rounded px-2 py-1 text-sm" value={issueStatusFilter} onChange={(e) => setIssueStatusFilter(e.target.value)}>
            <option value="">全部状态</option>
            {ISSUE_STATUSES.map((s) => (
              <option key={s} value={s}>{ISSUE_STATUS_LABELS[s]}</option>
            ))}
          </select>
        </div>
        {issues.length === 0 ? (
          <EmptyState label="暂无治理问题" />
        ) : (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
            <div className="space-y-2">
              {issues.map((it) => (
                <button
                  key={it.id}
                  className="card text-left w-full space-y-1"
                  onClick={() => openIssue(it.id)}
                  data-testid="issue-item"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <RiskBadge level={it.risk_level} label={it.risk_level_label} />
                    <CategoryBadge category={it.risk_category} />
                    <span className="text-xs text-slate-500">{ISSUE_STATUS_LABELS[it.status] || it.status}</span>
                    <span className="text-[11px] text-slate-400">出现 {it.occurrence_count} 次</span>
                  </div>
                  <div className="font-medium">{it.title}</div>
                  <div className="text-[11px] text-slate-400">最近发现：{formatTime(it.last_detected_at)}</div>
                </button>
              ))}
            </div>
            <div className="card space-y-2">
              {!selectedIssue ? (
                <div className="text-sm text-slate-500">选择左侧治理问题查看详情与处置。</div>
              ) : (
                <>
                  <div className="flex flex-wrap items-center gap-2">
                    <RiskBadge level={selectedIssue.risk_level} label={selectedIssue.risk_level_label} />
                    <CategoryBadge category={selectedIssue.risk_category} />
                    <span className="text-xs text-slate-500">{ISSUE_STATUS_LABELS[selectedIssue.status] || selectedIssue.status}</span>
                  </div>
                  <div className="font-semibold">{selectedIssue.title}</div>
                  <div className="text-sm text-slate-600">{selectedIssue.description}</div>
                  <div className="text-xs text-slate-500">判断依据：{selectedIssue.judgment_basis}</div>
                  <div className="text-xs text-slate-500">建议处理：{selectedIssue.suggested_action}</div>
                  <div className="text-[11px] text-slate-400">
                    涉及规则：{Object.entries(selectedIssue.rule_versions).map(([id, v]) => `${shortId(id)}(v${v})`).join("、") || "—"}
                  </div>
                  <div className="text-[11px] text-slate-400 break-all">
                    证据：{JSON.stringify(selectedIssue.evidence_ids).slice(0, 240)}
                  </div>
                  {selectedIssue.last_scan && (
                    <div className="text-[11px] text-slate-400">
                      关联治理扫描：{shortId(selectedIssue.last_scan.id)}（{selectedIssue.last_scan.scan_status}）
                    </div>
                  )}
                  {selectedIssue.remediation_task_id && (
                    <div className="text-[11px] text-emerald-600">
                      已创建 M16 整改任务：{shortId(selectedIssue.remediation_task_id)}
                    </div>
                  )}

                  <div className="border-t pt-2 space-y-2">
                    <div className="text-sm font-medium">人工处置</div>
                    {!canEdit ? (
                      <div className="text-xs text-slate-400">当前角色无处置权限（只读）。</div>
                    ) : (
                      <>
                        <select
                          className="border rounded px-2 py-1 text-sm w-full"
                          value={reviewDecision}
                          onChange={(e) => setReviewDecision(e.target.value)}
                        >
                          {DECISION_OPTIONS.map((d) => (
                            <option key={d.value} value={d.value}>{d.label}</option>
                          ))}
                        </select>
                        <textarea
                          className="border rounded px-2 py-1 text-sm w-full"
                          rows={2}
                          placeholder="处理说明（必填）"
                          value={reviewNote}
                          onChange={(e) => setReviewNote(e.target.value)}
                        />
                        <textarea
                          className="border rounded px-2 py-1 text-sm w-full"
                          rows={2}
                          placeholder="证据（可选，JSON 或文本）"
                          value={reviewEvidence}
                          onChange={(e) => setReviewEvidence(e.target.value)}
                        />
                        <button className="btn" onClick={submitReview} disabled={reviewBusy}>
                          {reviewBusy ? "提交中…" : "提交处置"}
                        </button>
                      </>
                    )}
                    {reviewMessage && <div className="text-xs text-emerald-600">{reviewMessage}</div>}
                    {reviewError && <div className="text-xs text-red-600">{reviewError}</div>}
                  </div>

                  {canPublish && (
                    <div className="border-t pt-2 space-y-2">
                      <div className="text-sm font-medium">创建 M16 整改任务</div>
                      <input
                        className="border rounded px-2 py-1 text-sm w-full"
                        placeholder="执行计划 ID"
                        value={remediationPlanId}
                        onChange={(e) => setRemediationPlanId(e.target.value)}
                      />
                      <button className="btn-ghost" onClick={createRemediationTask}>
                        创建整改任务
                      </button>
                      {taskMessage && <div className="text-xs text-slate-500">{taskMessage}</div>}
                    </div>
                  )}

                  <div className="border-t pt-2 space-y-1">
                    <div className="text-sm font-medium">人工处置历史</div>
                    {issueHistory.length === 0 ? (
                      <div className="text-xs text-slate-400">暂无处置记录</div>
                    ) : (
                      issueHistory.map((h) => (
                        <div key={h.id} className="text-[11px] text-slate-500">
                          {formatTime(h.created_at)} · {h.actor} · {h.action}
                          {h.decision ? ` · ${h.decision}` : ""}
                          {h.from_status || h.to_status ? ` · ${h.from_status || "—"} → ${h.to_status || "—"}` : ""}
                          {h.note ? ` · ${h.note}` : ""}
                        </div>
                      ))
                    )}
                  </div>
                </>
              )}
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
