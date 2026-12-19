"use client";

// P4-M25 自动化执行基础设施可观测性与故障恢复工作台。
// 全部数据来自真实 API（/api/v1/growth-automation/operations/*），无 Mock。
// 恢复按钮按后端权限载荷（permissions.can_retry）展示，实际授权仍在服务端二次校验。

import { useCallback, useEffect, useMemo, useState } from "react";
import { apiFetch } from "@/lib/api";
import { payloadCanAction } from "@/lib/auth";
import { useBrands } from "@/components/use-brands";
import { EmptyState, ErrorState, LoadingState, MetricCard } from "@/components/states";

const API = "/api/v1/growth-automation/operations";

const LEVEL_LABELS: Record<string, string> = {
  healthy: "健康",
  degraded: "降级",
  critical: "严重",
  unavailable: "数据不可用",
};

const LEVEL_CLASS: Record<string, string> = {
  healthy: "bg-emerald-600 text-white",
  degraded: "bg-amber-400 text-slate-900",
  critical: "bg-red-600 text-white",
  unavailable: "bg-slate-500 text-white",
};

const WORKER_STATE_LABELS: Record<string, string> = {
  running: "在线",
  stale: "疑似失联",
  stopped: "已停止",
};

const RECOVERY_STATE_LABELS: Record<string, string> = {
  pending_review: "待复核",
  retry_eligible: "可重试",
  retrying: "重试中",
  recovered: "已恢复",
  permanently_failed: "永久失败",
  ignored: "已忽略",
};

const CLASSIFICATION_LABELS: Record<string, string> = {
  retryable: "可安全重试",
  not_retryable: "不可重试",
  manual_review: "需人工确认",
  already_succeeded: "已成功（禁止重复执行）",
  in_progress: "执行中（禁止重复领取）",
  lease_active: "租约有效",
  cancelled: "已取消",
  unknown: "未知",
};

type QueueBlock = {
  status: string;
  reason?: string;
  waiting?: number;
  by_function?: Record<string, number>;
  oldest_enqueued_at?: string | null;
  oldest_wait_seconds?: number | null;
  wait_distribution?: Record<string, number>;
  note?: string;
};

type Overview = {
  level: string;
  checked_at: string;
  evidence: { critical: string[]; degraded: string[]; unavailable: string[] };
  workers: WorkerSummary | null;
  queue: QueueBlock;
  outbox: OutboxSummary;
  failures: { total: number; dead_letters: number };
  timeouts: Timeouts;
  recent_failures: FailureRow[];
  recent_recoveries: RecoveryRow[];
  data_collection: Record<string, boolean>;
};

type WorkerSummary = {
  total: number;
  running: number;
  stale: number;
  stopped: number;
};

type WorkerRow = {
  instance_id: string;
  hostname: string;
  pid: number;
  queue_name: string;
  state: string;
  started_at: string | null;
  last_heartbeat_at: string | null;
  last_activity_at: string | null;
  stopped_at: string | null;
  jobs_started: number;
  jobs_succeeded: number;
  jobs_failed: number;
  last_error: string | null;
};

type OutboxSummary = {
  status: string;
  reason?: string;
  total: number;
  pending: number;
  claimed: number;
  delivered: number;
  skipped: number;
  failed: number;
  max_wait_seconds: number;
  retry_distribution: Record<string, number>;
  over_retry_limit: number;
  by_event_type: Record<string, Record<string, number>>;
};

type Timeouts = {
  stale_running_threshold_seconds: number;
  automation_runs: { stale_running: number; lease_expired: number; lease_seconds: number };
  governance_runs: { stale_running: number; lease_expired: number; lease_seconds: number };
  outbox_events: { lease_expired: number; lease_seconds: number };
  total_stale_running: number;
  total_lease_expired: number;
};

type FailureRow = {
  failure_id: string;
  entity_type: string;
  entity_id: string;
  brand_id: string;
  task_type: string;
  status: string;
  retry_count: number;
  failure_class: string | null;
  error_summary: string;
  last_error_at: string | null;
  finished_at: string | null;
  retryable: boolean;
  classification: string;
  classification_reason: string;
  recovery_state: string | null;
  related: Record<string, unknown>;
};

type RecoveryRow = {
  id: string;
  entity_type: string;
  entity_id: string;
  action: string;
  status_before: string;
  status_after: string;
  result: string;
  reason: string;
  operator_user_id: string;
  created_at: string;
};

type Trace = {
  trace_id: string;
  root_kind: string | null;
  linked: boolean;
  verifiable?: boolean;
  historical_incomplete?: boolean;
  uncertain?: boolean;
  unlinked_reason?: string;
  nodes: Array<Record<string, unknown> & { kind: string; id: string }>;
  links?: Record<string, unknown>;
  attempts?: number | null;
  started_at?: string | null;
  finished_at?: string | null;
  final_status?: string | null;
  failures?: Array<{ kind: string; id: string; reason: string | null }>;
  unlinked_nodes?: Array<{ kind: string; id: string | null; reason: string }>;
  retry_timeline?: Array<Record<string, unknown>>;
  recovery_actions?: Array<Record<string, unknown>>;
};

type JobRecordRow = {
  record_id: string;
  trace_id: string;
  outbox_event_id: string | null;
  business_entity_type: string;
  business_entity_id: string;
  job_name: string;
  arq_job_id: string | null;
  state: string;
  attempt_no: number;
  worker_instance_id: string | null;
  last_error: string | null;
  uncertain: boolean;
  created_at: string | null;
};

type LinkSearch = {
  filters: Record<string, string | null | boolean>;
  job_records: JobRecordRow[];
  events: Array<Record<string, unknown> & { event_id: string; historical_unlinked?: boolean }>;
  runs: Array<Record<string, unknown> & { run_id: string }>;
  contexts: Array<Record<string, unknown> & { trace_id: string }>;
  workers: string[];
  uncertain_records: JobRecordRow[];
  counts: Record<string, number>;
};

const JOB_STATE_LABELS: Record<string, string> = {
  pending: "待入队",
  enqueued: "已入队",
  enqueue_uncertain: "入队结果不确定",
  enqueue_failed: "入队失败",
  started: "执行中",
  succeeded: "已成功",
  failed: "已失败",
  abandoned: "已放弃",
};

const NODE_KIND_LABELS: Record<string, string> = {
  outbox_event: "Outbox 事件",
  arq_job: "ARQ Job",
  automation_run: "M17 自动化运行",
  execution_task: "M16 执行任务",
  governance_run: "M24 巡检运行",
};

function formatTime(value: string | null | undefined): string {
  if (!value) return "—";
  try {
    return new Date(value).toLocaleString("zh-CN");
  } catch {
    return value;
  }
}

function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  if (seconds < 60) return `${seconds} 秒`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)} 分`;
  return `${Math.floor(seconds / 3600)} 小时`;
}

function shortId(value: string | null | undefined): string {
  if (!value) return "—";
  return value.length > 8 ? `${value.slice(0, 8)}…` : value;
}

function PermissionsPayload(p: { can_retry?: boolean } | null | undefined): boolean {
  return Boolean(p?.can_retry);
}

export default function GrowthAutomationOperationsPanel() {
  const { brands, brandId, setBrandId, loading: brandsLoading, error: brandsError } = useBrands();

  const [overview, setOverview] = useState<Overview | null>(null);
  const [overviewError, setOverviewError] = useState("");
  const [overviewLoading, setOverviewLoading] = useState(false);

  const [workers, setWorkers] = useState<WorkerRow[]>([]);
  const [queues, setQueues] = useState<Record<string, unknown> | null>(null);
  const [outbox, setOutbox] = useState<{ summary: OutboxSummary; recent_failures: Array<Record<string, unknown>> } | null>(null);

  const [failures, setFailures] = useState<FailureRow[]>([]);
  const [failurePermissions, setFailurePermissions] = useState<{ can_retry?: boolean } | null>(null);
  const [deadLetters, setDeadLetters] = useState<FailureRow[]>([]);
  const [recoveryHistory, setRecoveryHistory] = useState<RecoveryRow[]>([]);

  const [selectedFailure, setSelectedFailure] = useState<FailureRow | null>(null);
  const [trace, setTrace] = useState<Trace | null>(null);
  const [traceError, setTraceError] = useState("");
  const [retryReason, setRetryReason] = useState("");
  const [actionMessage, setActionMessage] = useState("");
  const [actionError, setActionError] = useState("");
  const [actionBusy, setActionBusy] = useState(false);

  const [traceQuery, setTraceQuery] = useState("");
  const [arqJobQuery, setArqJobQuery] = useState("");
  const [outboxQuery, setOutboxQuery] = useState("");
  const [entityQuery, setEntityQuery] = useState("");
  const [workerFilter, setWorkerFilter] = useState("");
  const [uncertainOnly, setUncertainOnly] = useState(false);
  const [linkResult, setLinkResult] = useState<LinkSearch | null>(null);
  const [linkError, setLinkError] = useState("");
  const [linkBusy, setLinkBusy] = useState(false);
  const [reconcileJobId, setReconcileJobId] = useState("");
  const [confirmReason, setConfirmReason] = useState("");

  const canEditByRole = useMemo(() => payloadCanAction("generate_content"), []);
  const canRecover = canEditByRole && PermissionsPayload(failurePermissions);

  const loadAll = useCallback(() => {
    if (!brandId) return;
    const q = `brand_id=${encodeURIComponent(brandId)}`;
    setOverviewError("");
    setOverviewLoading(true);
    apiFetch<Overview>(`${API}/overview?${q}`)
      .then(setOverview)
      .catch((e: Error) => setOverviewError(e.message))
      .finally(() => setOverviewLoading(false));

    apiFetch<{ items: WorkerRow[]; summary: WorkerSummary }>(`${API}/workers?${q}`)
      .then((data) => setWorkers(data.items))
      .catch(() => setWorkers([]));

    apiFetch<Record<string, unknown>>(`${API}/queues?${q}`)
      .then(setQueues)
      .catch(() => setQueues(null));

    apiFetch<{ summary: OutboxSummary; recent_failures: Array<Record<string, unknown>> }>(`${API}/outbox?${q}`)
      .then(setOutbox)
      .catch(() => setOutbox(null));

    apiFetch<{ items: FailureRow[]; permissions: { can_retry?: boolean } }>(`${API}/failures?${q}`)
      .then((data) => {
        setFailures(data.items);
        setFailurePermissions(data.permissions);
      })
      .catch(() => setFailures([]));

    apiFetch<{ items: FailureRow[] }>(`${API}/dead-letters?${q}`)
      .then((data) => setDeadLetters(data.items))
      .catch(() => setDeadLetters([]));

    apiFetch<{ items: RecoveryRow[] }>(`${API}/recovery-history?${q}`)
      .then((data) => setRecoveryHistory(data.items))
      .catch(() => setRecoveryHistory([]));
  }, [brandId]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const openTrace = useCallback(
    (id: string) => {
      if (!brandId) return;
      setTraceError("");
      apiFetch<Trace>(`${API}/traces/${encodeURIComponent(id)}?brand_id=${encodeURIComponent(brandId)}`)
        .then(setTrace)
        .catch((e: Error) => {
          setTrace(null);
          setTraceError(e.message);
        });
    },
    [brandId],
  );

  const searchLinks = useCallback(() => {
    if (!brandId) return;
    const params = new URLSearchParams({ brand_id: brandId });
    if (traceQuery.trim()) params.set("trace_id", traceQuery.trim());
    if (arqJobQuery.trim()) params.set("arq_job_id", arqJobQuery.trim());
    if (outboxQuery.trim()) params.set("outbox_event_id", outboxQuery.trim());
    if (entityQuery.trim()) params.set("business_entity_id", entityQuery.trim());
    if (workerFilter) params.set("worker_instance_id", workerFilter);
    if (uncertainOnly) params.set("uncertain_only", "true");
    setLinkError("");
    setLinkBusy(true);
    apiFetch<LinkSearch>(`${API}/links/search?${params.toString()}`)
      .then(setLinkResult)
      .catch((e: Error) => {
        setLinkResult(null);
        setLinkError(e.message);
      })
      .finally(() => setLinkBusy(false));
  }, [brandId, traceQuery, arqJobQuery, outboxQuery, entityQuery, workerFilter, uncertainOnly]);

  const submitReconcile = useCallback(
    (record: JobRecordRow) => {
      if (!brandId) return;
      setActionMessage("");
      setActionError("");
      apiFetch<Record<string, unknown>>(`${API}/job-records/${record.record_id}/reconcile`, {
        method: "POST",
        body: JSON.stringify({ brand_id: brandId, arq_job_id: reconcileJobId.trim() || null }),
      })
        .then((data) => {
          setActionMessage(
            data.requires_manual_confirmation
              ? "无法通过可验证信息确认原 Job：已转入人工确认流程，未自动重投。"
              : `已核对入队记录，状态：${String(data.state ?? "—")}`,
          );
          searchLinks();
        })
        .catch((e: Error) => setActionError(e.message));
    },
    [brandId, reconcileJobId, searchLinks],
  );

  const submitConfirm = useCallback(
    (record: JobRecordRow, action: "confirm_enqueued" | "abandon") => {
      if (!brandId) return;
      if (!confirmReason.trim()) {
        setActionError("请填写人工确认原因（审计要求）");
        return;
      }
      setActionMessage("");
      setActionError("");
      apiFetch<Record<string, unknown>>(`${API}/job-records/${record.record_id}/confirm`, {
        method: "POST",
        body: JSON.stringify({ brand_id: brandId, action, reason: confirmReason.trim() }),
      })
        .then((data) => {
          setActionMessage(`人工确认已记录，状态：${String(data.state ?? "—")}`);
          setConfirmReason("");
          searchLinks();
        })
        .catch((e: Error) => setActionError(e.message));
    },
    [brandId, confirmReason, searchLinks],
  );

  const submitRetry = useCallback(() => {
    if (!brandId || !selectedFailure) return;
    if (!retryReason.trim()) {
      setActionError("请填写重试原因（审计要求）");
      return;
    }
    setActionBusy(true);
    setActionMessage("");
    setActionError("");
    apiFetch<{ result: { status_after: string } }>(
      `${API}/failures/${selectedFailure.failure_id}/retry`,
      {
        method: "POST",
        body: JSON.stringify({
          brand_id: brandId,
          entity_type: selectedFailure.entity_type,
          reason: retryReason.trim(),
        }),
      },
    )
      .then((data) => {
        setActionMessage(`重试已受理，运行状态：${data.result.status_after}`);
        setRetryReason("");
        loadAll();
      })
      .catch((e: Error) => setActionError(e.message))
      .finally(() => setActionBusy(false));
  }, [brandId, selectedFailure, retryReason, loadAll]);

  const submitResolve = useCallback(
    (action: string) => {
      if (!brandId || !selectedFailure) return;
      if (!retryReason.trim()) {
        setActionError("请填写处理原因（审计要求）");
        return;
      }
      setActionBusy(true);
      setActionMessage("");
      setActionError("");
      apiFetch<{ result: { recovery_state: string } }>(
        `${API}/failures/${selectedFailure.failure_id}/resolve`,
        {
          method: "POST",
          body: JSON.stringify({
            brand_id: brandId,
            entity_type: selectedFailure.entity_type,
            action,
            reason: retryReason.trim(),
          }),
        },
      )
        .then((data) => {
          setActionMessage(`已记录人工处理：${RECOVERY_STATE_LABELS[data.result.recovery_state] || data.result.recovery_state}`);
          setRetryReason("");
          loadAll();
        })
        .catch((e: Error) => setActionError(e.message))
        .finally(() => setActionBusy(false));
    },
    [brandId, selectedFailure, retryReason, loadAll],
  );

  if (brandsLoading) return <LoadingState label="加载品牌…" />;
  if (brandsError) return <ErrorState message={brandsError} />;

  return (
    <div className="space-y-6" data-testid="operations-panel">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">执行运维工作台</h1>
          <p className="text-sm text-slate-500">
            自动化执行基础设施可观测性与故障恢复。所有数据来自真实 API；不可用数据会明确标注原因。
          </p>
        </div>
        <div className="flex items-center gap-2">
          <label className="text-sm text-slate-600" htmlFor="operations-brand">
            品牌
          </label>
          <select
            id="operations-brand"
            data-testid="operations-brand-select"
            className="border rounded px-2 py-1 text-sm"
            value={brandId ?? ""}
            onChange={(e) => setBrandId(e.target.value)}
          >
            {brands.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </select>
          <button
            type="button"
            data-testid="operations-refresh"
            className="border rounded px-3 py-1 text-sm"
            onClick={loadAll}
          >
            刷新
          </button>
        </div>
      </header>

      {/* 1. 基础设施健康总览 */}
      <section className="space-y-3" data-testid="operations-overview">
        {overviewLoading && !overview ? <LoadingState label="加载健康概览…" /> : null}
        {overviewError ? <ErrorState message={overviewError} /> : null}
        {overview ? (
          <>
            <div className="flex items-center gap-3">
              <span
                data-testid="operations-health-level"
                className={`px-3 py-1 rounded text-sm font-medium ${LEVEL_CLASS[overview.level] || "bg-slate-200"}`}
              >
                {LEVEL_LABELS[overview.level] || overview.level}
              </span>
              <span className="text-xs text-slate-500">检查时间：{formatTime(overview.checked_at)}</span>
            </div>
            {overview.level === "unavailable" ? (
              <div className="card text-sm text-red-600" data-testid="operations-unavailable">
                数据采集不完整，健康等级不可判定：
                {overview.evidence.unavailable.map((r) => (
                  <div key={r} className="text-xs">
                    · {r}
                  </div>
                ))}
              </div>
            ) : null}
            {(overview.evidence.critical.length > 0 || overview.evidence.degraded.length > 0) && (
              <div className="card text-xs space-y-1" data-testid="operations-evidence">
                {overview.evidence.critical.map((r) => (
                  <div key={r} className="text-red-600">
                    严重：{r}
                  </div>
                ))}
                {overview.evidence.degraded.map((r) => (
                  <div key={r} className="text-amber-700">
                    降级：{r}
                  </div>
                ))}
              </div>
            )}
            <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-6 gap-3" data-testid="operations-metrics">
              <MetricCard label="在线 Worker" value={overview.workers ? overview.workers.running : "不可用"} />
              <MetricCard label="疑似失联 Worker" value={overview.workers ? overview.workers.stale : "不可用"} />
              <MetricCard
                label="队列等待"
                value={overview.queue.status === "ok" ? overview.queue.waiting ?? 0 : "不可用"}
              />
              <MetricCard label="Outbox 待投递" value={overview.outbox.pending} />
              <MetricCard label="失败任务" value={overview.failures.total} />
              <MetricCard label="死信" value={overview.failures.dead_letters} />
              <MetricCard label="超时任务" value={overview.timeouts.total_stale_running} />
              <MetricCard label="过期租约" value={overview.timeouts.total_lease_expired} />
            </div>
            <div className="card text-xs text-slate-600 space-y-1" data-testid="operations-collection">
              数据采集完整性：
              {Object.entries(overview.data_collection).map(([k, v]) => (
                <span key={k} className="mr-3">
                  {k}: {v ? "已采集" : "不可用"}
                </span>
              ))}
            </div>
          </>
        ) : null}
      </section>

      {/* 2. Worker 状态与心跳 */}
      <section className="card space-y-2" data-testid="operations-workers">
        <h2 className="font-medium">Worker 状态与心跳</h2>
        <p className="text-xs text-slate-500">
          状态由服务端时间判定；心跳超过 {overview ? "阈值" : "120"} 秒未更新记为疑似失联，已停止实例不会被误判为在线。
        </p>
        {workers.length === 0 ? (
          <EmptyState label="暂无 Worker 心跳记录" />
        ) : (
          <table className="w-full text-xs">
            <thead className="text-slate-500">
              <tr>
                <th className="text-left">实例</th>
                <th className="text-left">状态</th>
                <th className="text-left">最后心跳</th>
                <th className="text-left">最后活动</th>
                <th className="text-left">启动</th>
                <th className="text-left">停止</th>
                <th className="text-right">执行/成功/失败</th>
                <th className="text-left">最近错误</th>
              </tr>
            </thead>
            <tbody>
              {workers.map((w) => (
                <tr key={w.instance_id} className="border-t" data-testid="worker-item">
                  <td className="font-mono">{shortId(w.instance_id)}</td>
                  <td>
                    <span
                      className={`px-2 py-0.5 rounded ${
                        w.state === "running"
                          ? "bg-emerald-100 text-emerald-700"
                          : w.state === "stale"
                            ? "bg-amber-100 text-amber-700"
                            : "bg-slate-200 text-slate-600"
                      }`}
                    >
                      {WORKER_STATE_LABELS[w.state] || w.state}
                    </span>
                  </td>
                  <td>{formatTime(w.last_heartbeat_at)}</td>
                  <td>{formatTime(w.last_activity_at)}</td>
                  <td>{formatTime(w.started_at)}</td>
                  <td>{formatTime(w.stopped_at)}</td>
                  <td className="text-right">
                    {w.jobs_started}/{w.jobs_succeeded}/{w.jobs_failed}
                  </td>
                  <td className="text-slate-500">{w.last_error || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      {/* 3. 队列积压 */}
      <section className="card space-y-2" data-testid="operations-queues">
        <h2 className="font-medium">队列积压统计</h2>
        <p className="text-xs text-slate-500">
          不同实体分别统计，不相加为“任务总量”。
        </p>
        {queues ? (
          <pre className="text-xs bg-slate-50 p-2 rounded overflow-auto" data-testid="operations-queues-json">
            {JSON.stringify(queues, null, 2)}
          </pre>
        ) : (
          <EmptyState label="队列数据不可用" />
        )}
        <div className="text-xs text-slate-600" data-testid="operations-timeouts">
          超时任务：自动化运行 {overview?.timeouts.automation_runs.stale_running ?? 0}，巡检执行{" "}
          {overview?.timeouts.governance_runs.stale_running ?? 0}；过期租约：自动化运行{" "}
          {overview?.timeouts.automation_runs.lease_expired ?? 0}，巡检执行{" "}
          {overview?.timeouts.governance_runs.lease_expired ?? 0}，Outbox{" "}
          {overview?.timeouts.outbox_events.lease_expired ?? 0}
        </div>
      </section>

      {/* 4. Outbox 投递统计 */}
      <section className="card space-y-2" data-testid="operations-outbox">
        <h2 className="font-medium">Outbox 投递统计</h2>
        {outbox ? (
          <>
            <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-6 gap-3">
              <MetricCard label="待投递" value={outbox.summary.pending} />
              <MetricCard label="已投递" value={outbox.summary.delivered} />
              <MetricCard label="投递失败" value={outbox.summary.failed} />
              <MetricCard label="最大等待" value={formatDuration(outbox.summary.max_wait_seconds)} />
              <MetricCard label="超过重试上限" value={outbox.summary.over_retry_limit} />
              <MetricCard label="事件总数" value={outbox.summary.total} />
            </div>
            <div className="text-xs text-slate-600" data-testid="operations-outbox-retry">
              重试分布：
              {Object.entries(outbox.summary.retry_distribution).map(([k, v]) => (
                <span key={k} className="mr-3">
                  {k} 次：{v}
                </span>
              ))}
            </div>
            <div className="text-xs text-slate-600" data-testid="operations-outbox-by-type">
              {Object.entries(outbox.summary.by_event_type).map(([type, counts]) => (
                <div key={type}>
                  {type}：
                  {Object.entries(counts)
                    .map(([s, n]) => `${s}=${n}`)
                    .join("，")}
                </div>
              ))}
            </div>
            {outbox.recent_failures.length > 0 ? (
              <div className="text-xs space-y-1" data-testid="operations-outbox-failures">
                <div className="font-medium">最近投递失败</div>
                {outbox.recent_failures.map((f) => (
                  <div key={String(f.event_id)} className="border-t pt-1">
                    {String(f.event_type)} · {String(f.object_type)}/{shortId(String(f.object_id))} · 重试{" "}
                    {String(f.retry_count)} 次 · {String(f.last_error || "—")}
                  </div>
                ))}
              </div>
            ) : null}
          </>
        ) : (
          <EmptyState label="Outbox 数据不可用" />
        )}
      </section>

      {/* 5. 失败任务列表 */}
      <section className="card space-y-2" data-testid="operations-failures">
        <h2 className="font-medium">失败任务</h2>
        {failures.length === 0 ? (
          <EmptyState label="暂无失败任务" />
        ) : (
          <table className="w-full text-xs">
            <thead className="text-slate-500">
              <tr>
                <th className="text-left">类型</th>
                <th className="text-left">状态</th>
                <th className="text-left">可重试性</th>
                <th className="text-right">失败次数</th>
                <th className="text-left">最近错误</th>
                <th className="text-left">恢复状态</th>
                <th className="text-left">操作</th>
              </tr>
            </thead>
            <tbody>
              {failures.map((f) => (
                <tr key={`${f.entity_type}-${f.failure_id}`} className="border-t" data-testid="failure-item">
                  <td>{f.task_type}</td>
                  <td>{f.status}</td>
                  <td>
                    <span title={f.classification_reason}>
                      {CLASSIFICATION_LABELS[f.classification] || f.classification}
                    </span>
                  </td>
                  <td className="text-right">{f.retry_count}</td>
                  <td className="text-slate-500 max-w-[16rem] truncate">{f.error_summary || "—"}</td>
                  <td>
                    {f.recovery_state ? RECOVERY_STATE_LABELS[f.recovery_state] || f.recovery_state : "—"}
                  </td>
                  <td>
                    <button
                      type="button"
                      data-testid="failure-select"
                      className="border rounded px-2 py-0.5"
                      onClick={() => {
                        setSelectedFailure(f);
                        setActionMessage("");
                        setActionError("");
                        openTrace(f.failure_id);
                      }}
                    >
                      查看
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      {/* 6. 死信任务 */}
      <section className="card space-y-2" data-testid="operations-dead-letters">
        <h2 className="font-medium">死信任务</h2>
        {deadLetters.length === 0 ? (
          <EmptyState label="暂无死信任务" />
        ) : (
          deadLetters.map((d) => (
            <div key={d.failure_id} className="border rounded p-2 text-xs" data-testid="dead-letter-item">
              {d.task_type} · 失败 {d.retry_count} 次 · {d.error_summary || "—"}
              <button
                type="button"
                className="ml-2 border rounded px-2 py-0.5"
                onClick={() => {
                  setSelectedFailure(d);
                  openTrace(d.failure_id);
                }}
              >
                查看
              </button>
            </div>
          ))
        )}
      </section>

      {/* 6.5 P4-M26 链路检索 */}
      <section className="card space-y-2" data-testid="operations-link-search">
        <h2 className="font-medium">执行链路检索</h2>
        <p className="text-xs text-slate-500">
          按持久化标识精确检索：Trace ID、ARQ Job ID、Outbox Event ID、业务实体 ID、Worker 实例。
          不使用标题、创建人或相近时间推测关联。
        </p>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
          <input
            data-testid="link-search-trace"
            className="border rounded px-2 py-1 text-xs font-mono"
            placeholder="Trace ID"
            value={traceQuery}
            onChange={(e) => setTraceQuery(e.target.value)}
          />
          <input
            data-testid="link-search-job"
            className="border rounded px-2 py-1 text-xs font-mono"
            placeholder="ARQ Job ID"
            value={arqJobQuery}
            onChange={(e) => setArqJobQuery(e.target.value)}
          />
          <input
            data-testid="link-search-outbox"
            className="border rounded px-2 py-1 text-xs font-mono"
            placeholder="Outbox Event ID"
            value={outboxQuery}
            onChange={(e) => setOutboxQuery(e.target.value)}
          />
          <input
            data-testid="link-search-entity"
            className="border rounded px-2 py-1 text-xs font-mono"
            placeholder="业务实体 ID"
            value={entityQuery}
            onChange={(e) => setEntityQuery(e.target.value)}
          />
          <select
            data-testid="link-search-worker"
            className="border rounded px-2 py-1 text-xs"
            value={workerFilter}
            onChange={(e) => setWorkerFilter(e.target.value)}
          >
            <option value="">全部 Worker 实例</option>
            {Array.from(new Set([...workers.map((w) => w.instance_id), ...(linkResult?.workers || [])])).map(
              (id) => (
                <option key={id} value={id}>
                  {shortId(id)}
                </option>
              ),
            )}
          </select>
          <label className="flex items-center gap-2 text-xs">
            <input
              type="checkbox"
              data-testid="link-search-uncertain"
              checked={uncertainOnly}
              onChange={(e) => setUncertainOnly(e.target.checked)}
            />
            仅看入队结果不确定
          </label>
        </div>
        <button
          type="button"
          data-testid="link-search-submit"
          className="border rounded px-3 py-1 text-sm"
          disabled={linkBusy || !brandId}
          onClick={searchLinks}
        >
          检索
        </button>
        {linkError ? <ErrorState message={linkError} /> : null}
        {linkResult ? (
          <div className="space-y-2 text-xs" data-testid="link-search-result">
            <div className="text-slate-600">
              Job 记录 {linkResult.counts.job_records} · Outbox 事件 {linkResult.counts.events} · 自动化运行{" "}
              {linkResult.counts.runs} · 追踪上下文 {linkResult.counts.contexts} · 不确定{" "}
              {linkResult.counts.uncertain}
            </div>
            {linkResult.job_records.length === 0 ? (
              <EmptyState label="未匹配到入队记录（不做模糊匹配）" />
            ) : (
              <table className="w-full text-xs">
                <thead className="text-slate-500">
                  <tr>
                    <th className="text-left">入队时间</th>
                    <th className="text-left">任务</th>
                    <th className="text-left">ARQ Job</th>
                    <th className="text-left">状态</th>
                    <th className="text-right">第 N 次</th>
                    <th className="text-left">Worker</th>
                    <th className="text-left">Trace</th>
                    <th className="text-left">操作</th>
                  </tr>
                </thead>
                <tbody>
                  {linkResult.job_records.map((r) => (
                    <tr key={r.record_id} className="border-t" data-testid="job-record-item">
                      <td>{formatTime(r.created_at)}</td>
                      <td>{r.job_name}</td>
                      <td className="font-mono">{shortId(r.arq_job_id)}</td>
                      <td>
                        <span
                          className={
                            r.uncertain
                              ? "px-2 py-0.5 rounded bg-amber-100 text-amber-700"
                              : "px-2 py-0.5 rounded bg-slate-100 text-slate-700"
                          }
                        >
                          {JOB_STATE_LABELS[r.state] || r.state}
                        </span>
                      </td>
                      <td className="text-right">{r.attempt_no}</td>
                      <td className="font-mono">{shortId(r.worker_instance_id)}</td>
                      <td className="font-mono">{shortId(r.trace_id)}</td>
                      <td>
                        <button
                          type="button"
                          data-testid="job-record-trace"
                          className="border rounded px-2 py-0.5"
                          onClick={() => openTrace(r.trace_id)}
                        >
                          查看链路
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {linkResult.uncertain_records.length > 0 ? (
              <div className="border rounded p-2 space-y-2" data-testid="uncertain-records">
                <div className="font-medium text-amber-700">
                  入队结果不确定（{linkResult.uncertain_records.length}）：需核对或人工确认，禁止盲目重投。
                </div>
                {linkResult.uncertain_records.map((r) => (
                  <div key={r.record_id} className="space-y-1" data-testid="uncertain-record">
                    <div className="font-mono">
                      {shortId(r.record_id)} · {r.job_name} · {r.business_entity_type}/
                      {shortId(r.business_entity_id)}
                      {r.last_error ? ` · ${r.last_error}` : ""}
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <input
                        data-testid="reconcile-job-id"
                        className="border rounded px-2 py-1 text-xs font-mono"
                        placeholder="可验证的 ARQ Job ID（留空=无法核对）"
                        value={reconcileJobId}
                        onChange={(e) => setReconcileJobId(e.target.value)}
                      />
                      <button
                        type="button"
                        data-testid="reconcile-submit"
                        className="border rounded px-2 py-0.5"
                        disabled={!canRecover}
                        onClick={() => submitReconcile(r)}
                      >
                        核对原 Job
                      </button>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <input
                        data-testid="confirm-reason"
                        className="border rounded px-2 py-1 text-xs"
                        placeholder="人工确认原因（审计必填）"
                        value={confirmReason}
                        onChange={(e) => setConfirmReason(e.target.value)}
                      />
                      <button
                        type="button"
                        data-testid="confirm-enqueued"
                        className="border rounded px-2 py-0.5"
                        disabled={!canRecover}
                        onClick={() => submitConfirm(r, "confirm_enqueued")}
                      >
                        确认已入队
                      </button>
                      <button
                        type="button"
                        data-testid="confirm-abandon"
                        className="border rounded px-2 py-0.5"
                        disabled={!canRecover}
                        onClick={() => submitConfirm(r, "abandon")}
                      >
                        确认放弃
                      </button>
                    </div>
                  </div>
                ))}
                {actionMessage ? (
                  <div className="text-emerald-700" data-testid="link-action-message">
                    {actionMessage}
                  </div>
                ) : null}
                {actionError ? (
                  <div className="text-red-600" data-testid="link-action-error">
                    {actionError}
                  </div>
                ) : null}
              </div>
            ) : null}
          </div>
        ) : null}
      </section>

      {/* 7. 执行链路详情 + 8. 人工重试与恢复 */}
      <section className="card space-y-2" data-testid="operations-trace">
        <h2 className="font-medium">执行链路详情</h2>
        <div className="flex flex-wrap items-center gap-2">
          <input
            data-testid="trace-id-input"
            className="border rounded px-2 py-1 text-xs font-mono"
            placeholder="按 Trace ID 打开链路"
            value={traceQuery}
            onChange={(e) => setTraceQuery(e.target.value)}
          />
          <button
            type="button"
            data-testid="trace-open"
            className="border rounded px-2 py-0.5 text-xs"
            disabled={!brandId || !traceQuery.trim()}
            onClick={() => openTrace(traceQuery.trim())}
          >
            打开
          </button>
        </div>
        {traceError ? <ErrorState message={traceError} /> : null}
        {trace ? (
          <>
            {trace.linked ? (
              <div className="text-xs space-y-1">
                <div>
                  起点：{trace.root_kind} · 最终状态：{trace.final_status || "—"} · 尝试次数：
                  {trace.attempts ?? "—"}
                </div>
                <div>
                  开始：{formatTime(trace.started_at)} · 结束：{formatTime(trace.finished_at)}
                </div>
                <div className="flex flex-wrap gap-2" data-testid="trace-flags">
                  <span
                    className={`px-2 py-0.5 rounded ${
                      trace.verifiable
                        ? "bg-emerald-100 text-emerald-700"
                        : "bg-slate-200 text-slate-700"
                    }`}
                  >
                    {trace.verifiable ? "链路可验证" : "链路不可完整验证"}
                  </span>
                  {trace.historical_incomplete ? (
                    <span className="px-2 py-0.5 rounded bg-amber-100 text-amber-700" data-testid="trace-historical-incomplete">
                      历史链路不完整（缺少追踪字段，未伪造补齐）
                    </span>
                  ) : null}
                  {trace.uncertain ? (
                    <span className="px-2 py-0.5 rounded bg-red-100 text-red-700" data-testid="trace-uncertain">
                      执行结果不确定（需人工确认，禁止盲目重放）
                    </span>
                  ) : null}
                </div>
                <div className="text-slate-600" data-testid="trace-links">
                  {Object.entries(trace.links || {}).map(([k, v]) => (
                    <div key={k}>
                      {k}:{" "}
                      {typeof v === "object" && v !== null
                        ? JSON.stringify(v)
                        : String(v ?? "—")}
                    </div>
                  ))}
                </div>
                <div className="space-y-1" data-testid="trace-nodes">
                  {trace.nodes.map((n) => (
                    <div key={`${n.kind}-${n.id}`} className="border-t pt-1" data-testid="trace-node">
                      <span className="font-medium" data-kind={n.kind}>
                        {NODE_KIND_LABELS[n.kind] || n.kind} <span className="text-slate-500">({n.kind})</span>
                      </span> ·{" "}
                      <span className="font-mono">{shortId(n.id)}</span>
                      {n.status ? ` · 状态 ${String(n.status)}` : ""}
                      {n.state ? ` · ${JOB_STATE_LABELS[String(n.state)] || String(n.state)}` : ""}
                      {n.worker_instance_id ? ` · Worker ${shortId(String(n.worker_instance_id))}` : ""}
                      {n.arq_job_id ? ` · Job ${shortId(String(n.arq_job_id))}` : ""}
                      {n.fencing_token !== undefined ? ` · fencing ${String(n.fencing_token)}` : ""}
                    </div>
                  ))}
                </div>
                {trace.failures && trace.failures.length > 0 ? (
                  <div className="text-red-600" data-testid="trace-failures">
                    失败节点：
                    {trace.failures.map((f) => (
                      <div key={`${f.kind}-${f.id}`}>
                        · {NODE_KIND_LABELS[f.kind] || f.kind} {shortId(f.id)}：{f.reason || "未记录原因"}
                      </div>
                    ))}
                  </div>
                ) : null}
                {trace.unlinked_nodes && trace.unlinked_nodes.length > 0 ? (
                  <div className="text-amber-700" data-testid="trace-unlinked-nodes">
                    未关联节点：
                    {trace.unlinked_nodes.map((u, idx) => (
                      <div key={`${u.kind}-${u.id ?? idx}`}>
                        · {NODE_KIND_LABELS[u.kind] || u.kind} {u.id ? shortId(u.id) : "—"}：{u.reason}
                      </div>
                    ))}
                  </div>
                ) : null}
                {trace.retry_timeline && trace.retry_timeline.length > 0 ? (
                  <div data-testid="trace-retry-timeline">
                    入队重试时间线：
                    {trace.retry_timeline.map((t, idx) => (
                      <div key={`${String(t.record_id ?? idx)}`}>
                        · 第 {String(t.attempt_no)} 次 · {formatTime(String(t.at ?? ""))} ·{" "}
                        {JOB_STATE_LABELS[String(t.state)] || String(t.state)} · Job{" "}
                        {shortId(String(t.arq_job_id ?? ""))}
                      </div>
                    ))}
                  </div>
                ) : null}
                {trace.recovery_actions && trace.recovery_actions.length > 0 ? (
                  <div data-testid="trace-recovery-actions">
                    恢复/人工操作：
                    {trace.recovery_actions.map((a, idx) => (
                      <div key={`${String(a.id ?? idx)}`}>
                        · {String(a.action)} · {String(a.status_before)} → {String(a.status_after)} ·{" "}
                        {String(a.result)} · {String(a.reason || "—")}
                      </div>
                    ))}
                  </div>
                ) : null}
              </div>
            ) : (
              <div className="text-xs text-amber-700" data-testid="trace-unlinked">
                {trace.unlinked_reason}
              </div>
            )}
          </>
        ) : (
          <p className="text-xs text-slate-500">选择失败任务或输入 Trace ID 查看链路。</p>
        )}

        {selectedFailure ? (
          <div className="border-t pt-2 space-y-2" data-testid="operations-recovery">
            <div className="text-xs">
              当前选择：{selectedFailure.task_type} · {selectedFailure.classification_reason}
            </div>
            <textarea
              data-testid="recovery-reason"
              className="w-full border rounded p-2 text-xs"
              placeholder="填写原因（审计必填）"
              value={retryReason}
              onChange={(e) => setRetryReason(e.target.value)}
              rows={2}
            />
            <div className="flex flex-wrap gap-2">
              {canRecover ? (
                <>
                  <button
                    type="button"
                    data-testid="recovery-retry"
                    className="bg-slate-900 text-white rounded px-3 py-1 text-xs"
                    disabled={actionBusy || !selectedFailure.retryable}
                    onClick={submitRetry}
                  >
                    安全重试
                  </button>
                  <button
                    type="button"
                    data-testid="recovery-mark-recovered"
                    className="border rounded px-3 py-1 text-xs"
                    disabled={actionBusy}
                    onClick={() => submitResolve("mark_recovered")}
                  >
                    标记已恢复
                  </button>
                  <button
                    type="button"
                    data-testid="recovery-ignore"
                    className="border rounded px-3 py-1 text-xs"
                    disabled={actionBusy}
                    onClick={() => submitResolve("ignore")}
                  >
                    忽略
                  </button>
                  <button
                    type="button"
                    data-testid="recovery-permanent"
                    className="border rounded px-3 py-1 text-xs"
                    disabled={actionBusy}
                    onClick={() => submitResolve("mark_permanently_failed")}
                  >
                    标记永久失败
                  </button>
                </>
              ) : (
                <span className="text-xs text-slate-500" data-testid="recovery-readonly">
                  当前身份仅可查看，恢复操作需编辑权限（服务端同样会校验）。
                </span>
              )}
            </div>
            {actionMessage ? (
              <div className="text-xs text-emerald-700" data-testid="recovery-message">
                {actionMessage}
              </div>
            ) : null}
            {actionError ? (
              <div className="text-xs text-red-600" data-testid="recovery-error">
                {actionError}
              </div>
            ) : null}
          </div>
        ) : null}
      </section>

      {/* 9. 恢复操作历史 */}
      <section className="card space-y-2" data-testid="operations-history">
        <h2 className="font-medium">恢复操作历史</h2>
        {recoveryHistory.length === 0 ? (
          <EmptyState label="暂无恢复操作记录" />
        ) : (
          <table className="w-full text-xs">
            <thead className="text-slate-500">
              <tr>
                <th className="text-left">时间</th>
                <th className="text-left">实体</th>
                <th className="text-left">动作</th>
                <th className="text-left">状态变化</th>
                <th className="text-left">结果</th>
                <th className="text-left">操作人</th>
                <th className="text-left">原因</th>
              </tr>
            </thead>
            <tbody>
              {recoveryHistory.map((r) => (
                <tr key={r.id} className="border-t" data-testid="recovery-history-item">
                  <td>{formatTime(r.created_at)}</td>
                  <td>{r.entity_type}</td>
                  <td>{r.action}</td>
                  <td>
                    {r.status_before} → {r.status_after}
                  </td>
                  <td>{r.result}</td>
                  <td className="font-mono">{r.operator_user_id}</td>
                  <td className="text-slate-500">{r.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
