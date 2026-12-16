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

type ListPayload<T> = { items: T[]; total?: number; page?: number; page_size?: number };

type TabKey = "overview" | "rules" | "rule-detail" | "runs" | "failures" | "dependencies" | "security";

const TABS: Array<{ key: TabKey; label: string }> = [
  { key: "overview", label: "自动化总览" },
  { key: "rules", label: "规则管理" },
  { key: "rule-detail", label: "规则详情与版本" },
  { key: "runs", label: "运行记录" },
  { key: "failures", label: "失败处理" },
  { key: "dependencies", label: "依赖关系" },
  { key: "security", label: "安全控制" },
];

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

  const runLoaders = useCallback(async () => {
    resetFeedback();
    setLoading(true);
    try {
      await Promise.all([loadOverview(), loadRules(), loadEvents(), loadRuns(), loadPauses()]);
    } catch (err) {
      if (isForbidden(err)) setForbidden(true);
      else setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [loadOverview, loadRules, loadEvents, loadRuns, loadPauses, resetFeedback]);

  useEffect(() => {
    void runLoaders();
  }, [runLoaders]);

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

      {/* 7. 安全控制 */}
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
