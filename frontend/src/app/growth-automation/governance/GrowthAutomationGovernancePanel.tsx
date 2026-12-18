"use client";

// P4-M23 自动化规则全局治理与冲突预警工作台。
// 只读治理：展示真实规则 / 运行 / 证据的治理概览、冲突风险、依赖、扫描历史与治理问题处置。
// 不提供任何自动修改规则、自动启停或自动发布的按钮。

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
      ) : null}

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
