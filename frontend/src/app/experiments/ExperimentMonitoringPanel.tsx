"use client";

// P4-M30：实验运行监控与异常治理工作台（嵌入既有 /experiments 页面，不另建实验系统）
// 所有结论与状态均来自真实后端监控 API；不用于前端本地计算冒充后端结论。
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { apiFetch } from "@/lib/api";
import { EmptyState, ErrorState, LoadingState, MetricCard } from "@/components/states";

const MONITOR_API = "/api/v1/growth-experiment-monitoring";

type Health = {
  status: string;
  brand_id: string;
  experiment_id: string;
  experiment_status: string;
  window_start: string;
  window_end: string;
  as_of: string;
  rule_version: string;
  last_inspection_at?: string | null;
  unresolved_anomaly_count?: number;
  detected_codes: string[];
  limitations: string[];
  srm: {
    applicable: boolean;
    sufficient: boolean;
    anomaly: boolean;
    total_assignments: number;
    chi_square?: number | null;
    p_value?: number | null;
    df?: number;
    reason?: string;
  };
  metrics: {
    experiment_status: string;
    started_at?: string | null;
    running_duration_minutes?: number | null;
    exposure: {
      event_count: number;
      valid_distinct_visitors: number;
      window_event_count: number;
      last_event_at?: string | null;
    };
    conversion: {
      event_count: number;
      distinct_visitors: number;
      conversion_rate?: number | null;
      state: string;
    };
    data_quality: {
      collection_state: string;
      freshness_minutes?: number | null;
      ingestion_delay_minutes?: number | null;
      sample_sufficient: boolean;
      invalid_exposure_event_count: number;
    };
    variants: VariantMetric[];
  };
};

type VariantMetric = {
  variant_id: string;
  variant_name: string;
  expected_ratio?: number | null;
  actual_ratio?: number | null;
  assigned_visitors: number;
  exposed_visitors: number;
  conversion_events: number;
  converted_visitors: number;
  conversion_rate?: number | null;
  conversion_state: string;
};

type Anomaly = {
  id: string;
  anomaly_type: string;
  anomaly_code: string;
  severity: string;
  status: string;
  first_detected_at: string;
  last_detected_at: string;
  resolved_at?: string | null;
  description: string;
  occurrence_count: number;
  resolution_note?: string;
};

type HistoryItem = {
  id: string;
  action: string;
  from_status?: string | null;
  to_status?: string | null;
  actor: string;
  note: string;
  created_at: string;
};

type InspectionRun = {
  id: string;
  status: string;
  trigger: string;
  started_at?: string | null;
  finished_at?: string | null;
  error_code?: string | null;
  result_summary?: Record<string, unknown>;
};

const HEALTH_LABEL: Record<string, string> = {
  healthy: "健康",
  warning: "告警",
  critical: "严重",
  unavailable: "数据不可用",
  insufficient_data: "样本不足",
};

const STATUS_LABEL: Record<string, string> = {
  open: "待处理",
  acknowledged: "已确认",
  investigating: "调查中",
  resolved: "已解决",
  reopened: "重新打开",
};

const SEVERITY_LABEL: Record<string, string> = {
  critical: "严重",
  high: "高",
  medium: "中",
  low: "低",
  info: "提示",
};

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "请求失败";
}

function isForbidden(error: unknown): boolean {
  const text = errorMessage(error);
  return text.includes("403") || text.includes("权限") || text.includes("无权");
}

function pct(value?: number | null): string {
  return value === null || value === undefined ? "—" : `${(value * 100).toFixed(1)}%`;
}

function rate(value?: number | null): string {
  return value === null || value === undefined ? "—" : value.toFixed(4);
}

function shortTime(value?: string | null): string {
  return value ? value.replace("T", " ").slice(0, 19) : "—";
}

function newInspectionKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") return crypto.randomUUID();
  return `m30-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

type Props = {
  brandId: string | null;
  experimentId: string | null;
  canWrite: boolean;
};

export default function ExperimentMonitoringPanel({ brandId, experimentId, canWrite }: Props) {
  const [health, setHealth] = useState<Health | null>(null);
  const [healthLoading, setHealthLoading] = useState(false);
  const [healthError, setHealthError] = useState("");
  const [healthForbidden, setHealthForbidden] = useState(false);

  const [anomalies, setAnomalies] = useState<Anomaly[]>([]);
  const [anomalyLoading, setAnomalyLoading] = useState(false);
  const [anomalyError, setAnomalyError] = useState("");
  const [typeFilter, setTypeFilter] = useState("");
  const [severityFilter, setSeverityFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");

  const [runs, setRuns] = useState<InspectionRun[]>([]);
  const [inspecting, setInspecting] = useState(false);
  const [inspectionKey, setInspectionKey] = useState<string | null>(null);
  const inspectionKeyRef = useRef<string | null>(null);
  const inspectionInFlightRef = useRef(false);
  const [actionSubmittingId, setActionSubmittingId] = useState<string | null>(null);
  const [actionMessage, setActionMessage] = useState("");
  const [detailId, setDetailId] = useState<string | null>(null);
  const [history, setHistory] = useState<HistoryItem[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState("");

  const loadHealth = useCallback(async () => {
    if (!experimentId) return;
    setHealthLoading(true);
    setHealthError("");
    setHealthForbidden(false);
    try {
      const data = await apiFetch<Health>(
        `${MONITOR_API}/experiments/${encodeURIComponent(experimentId)}/health`,
      );
      setHealth(data);
    } catch (error) {
      if (isForbidden(error)) setHealthForbidden(true);
      else setHealthError(errorMessage(error));
    } finally {
      setHealthLoading(false);
    }
  }, [experimentId]);

  const loadAnomalies = useCallback(async () => {
    if (!brandId || !experimentId) return;
    setAnomalyLoading(true);
    setAnomalyError("");
    const params = new URLSearchParams({ brand_id: brandId, experiment_id: experimentId, page_size: "100" });
    if (typeFilter) params.set("anomaly_type", typeFilter);
    if (severityFilter) params.set("severity", severityFilter);
    if (statusFilter) params.set("status", statusFilter);
    try {
      const data = await apiFetch<{ items?: Anomaly[] }>(`${MONITOR_API}/anomalies?${params.toString()}`);
      setAnomalies(Array.isArray(data?.items) ? data.items : []);
    } catch (error) {
      if (isForbidden(error)) setHealthForbidden(true);
      else setAnomalyError(errorMessage(error));
    } finally {
      setAnomalyLoading(false);
    }
  }, [brandId, experimentId, typeFilter, severityFilter, statusFilter]);

  const loadRuns = useCallback(async () => {
    if (!brandId || !experimentId) return;
    try {
      const params = new URLSearchParams({ brand_id: brandId, experiment_id: experimentId, page_size: "10" });
      const data = await apiFetch<{ items?: InspectionRun[] }>(`${MONITOR_API}/inspection-runs?${params.toString()}`);
      setRuns(Array.isArray(data?.items) ? data.items : []);
    } catch {
      // 巡检记录失败不覆盖健康度主视图
    }
  }, [brandId, experimentId]);

  // 品牌或实验切换时先清空旧数据，避免串品牌展示
  useEffect(() => {
    setHealth(null);
    setAnomalies([]);
    setRuns([]);
    setDetailId(null);
    setHistory([]);
    setActionMessage("");
    setHealthError("");
    setAnomalyError("");
    setHealthForbidden(false);
    setTypeFilter("");
    setSeverityFilter("");
    setStatusFilter("");
    inspectionKeyRef.current = null;
    inspectionInFlightRef.current = false;
    setInspectionKey(null);
    setInspecting(false);
  }, [brandId, experimentId]);

  useEffect(() => {
    if (brandId && experimentId) {
      void loadHealth();
      void loadAnomalies();
      void loadRuns();
    }
  }, [brandId, experimentId, loadHealth, loadAnomalies, loadRuns]);

  const loadHistory = useCallback(async (id: string) => {
    setHistoryLoading(true);
    setHistoryError("");
    try {
      const data = await apiFetch<{ items?: HistoryItem[] }>(
        `${MONITOR_API}/anomalies/${encodeURIComponent(id)}/history`,
      );
      setHistory(Array.isArray(data?.items) ? data.items : []);
    } catch (error) {
      setHistoryError(errorMessage(error));
    } finally {
      setHistoryLoading(false);
    }
  }, []);

  const runInspection = useCallback(async () => {
    if (!brandId || !experimentId || !canWrite || inspectionInFlightRef.current) return;
    const key = inspectionKeyRef.current ?? newInspectionKey();
    inspectionKeyRef.current = key;
    setInspectionKey(key);
    inspectionInFlightRef.current = true;
    setInspecting(true);
    setActionMessage("");
    try {
      const result = await apiFetch<{
        status: string;
        idempotent_replay?: boolean;
        in_progress?: boolean;
      }>(`${MONITOR_API}/inspections`, {
        method: "POST",
        headers: { "Idempotency-Key": key },
        body: JSON.stringify({ brand_id: brandId, experiment_id: experimentId }),
      });
      const inProgress =
        result.in_progress === true || result.status === "pending" || result.status === "running";
      // 仅终态结果清理幂等键；处理中或异常时保留原键供重试复用，避免创建第二条巡检任务
      if (!inProgress && inspectionKeyRef.current === key) {
        inspectionKeyRef.current = null;
        setInspectionKey(null);
      }
      setActionMessage(inProgress ? `原巡检仍在处理中（${result.status}），请稍后重试` : `巡检完成：${result.status}`);
      await Promise.all([loadHealth(), loadAnomalies(), loadRuns()]);
    } catch (error) {
      // 失败时保留原幂等键，同一操作的重试复用原键，不生成新巡检任务
      if (isForbidden(error)) setHealthForbidden(true);
      else setActionMessage(`巡检失败：${errorMessage(error)}`);
    } finally {
      inspectionInFlightRef.current = false;
      setInspecting(false);
    }
  }, [brandId, experimentId, canWrite, loadHealth, loadAnomalies, loadRuns]);

  const actOnAnomaly = useCallback(async (id: string, action: "acknowledge" | "investigate" | "resolve") => {
    if (!canWrite || actionSubmittingId) return;
    setActionSubmittingId(id);
    setActionMessage("");
    try {
      await apiFetch(`${MONITOR_API}/anomalies/${encodeURIComponent(id)}/${action}`, {
        method: "POST",
        body: JSON.stringify({ note: `${action} 操作` }),
      });
      setActionMessage(`已提交：${action}`);
      await Promise.all([loadAnomalies(), loadHealth(), detailId === id ? loadHistory(id) : Promise.resolve()]);
    } catch (error) {
      if (isForbidden(error)) setHealthForbidden(true);
      else setActionMessage(`处理失败：${errorMessage(error)}`);
    } finally {
      setActionSubmittingId(null);
    }
  }, [canWrite, actionSubmittingId, loadAnomalies, loadHealth, detailId, loadHistory]);

  const toggleHistory = useCallback((id: string) => {
    if (detailId === id) {
      setDetailId(null);
      setHistory([]);
      return;
    }
    setDetailId(id);
    void loadHistory(id);
  }, [detailId, loadHistory]);

  const unresolved = useMemo(
    () => anomalies.filter((item) => item.status !== "resolved").length,
    [anomalies],
  );

  if (!experimentId) return null;
  if (healthForbidden) {
    return (
      <section data-testid="m30-monitoring-forbidden" className="card space-y-2">
        <h2>实验运行监控与异常治理</h2>
        <ErrorState message="无权限查看该品牌实验监控数据" onRetry={() => void loadHealth()} />
      </section>
    );
  }

  return (
    <section data-testid="m30-monitoring-section" className="card space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2>实验运行监控与异常治理</h2>
          <p className="text-xs text-slate-500">基线来自后端实时评估 · 不修改 M28 快照与实验生命周期 · 不构成因果证明</p>
        </div>
        <div className="flex items-center gap-2">
          <a className="btn-ghost" href="#m30-anomaly-workbench" data-testid="m30-anomaly-entry">
            异常处理工作台（{unresolved} 未解决）
          </a>
          {canWrite && (
            <button
              type="button"
              className="btn"
              data-testid="m30-manual-inspection"
              data-idempotency-key={inspectionKey ?? ""}
              disabled={inspecting}
              onClick={() => void runInspection()}
            >
              {inspecting ? "巡检中..." : inspectionKey ? "重试巡检" : "手动巡检"}
            </button>
          )}
        </div>
      </div>

      {actionMessage && <div data-testid="m30-action-message" className="text-sm text-blue-700">{actionMessage}</div>}

      {healthLoading && <LoadingState label="加载实验健康度..." />}
      {healthError && <ErrorState message={healthError} onRetry={() => void loadHealth()} />}
      {!healthLoading && !healthError && !health && (
        <EmptyState label="暂无监控结果" hint="尚未生成实验运行健康度数据" />
      )}

      {health && (
        <>
          <div data-testid="m30-health-summary" className="grid gap-3 md:grid-cols-4">
            <MetricCard label="健康状态" value={HEALTH_LABEL[health.status] || health.status} />
            <MetricCard label="实验状态" value={health.experiment_status} />
            <MetricCard label="有效曝光访客" value={health.metrics.exposure.valid_distinct_visitors} />
            <MetricCard label="未解决异常" value={health.unresolved_anomaly_count ?? unresolved} />
          </div>

          <div className="grid gap-3 md:grid-cols-3" data-testid="m30-overview">
            <div className="rounded border p-3 text-sm">
              <div className="font-medium">运行概况</div>
              <div>开始时间：{shortTime(health.metrics.started_at)}</div>
              <div>运行时长：{health.metrics.running_duration_minutes ?? "—"} 分钟</div>
              <div>最近巡检：{shortTime(health.last_inspection_at)}</div>
            </div>
            <div className="rounded border p-3 text-sm">
              <div className="font-medium">曝光与转化</div>
              <div>曝光事件：{health.metrics.exposure.event_count}（近窗口 {health.metrics.exposure.window_event_count}）</div>
              <div>转化事件：{health.metrics.conversion.event_count}，去重访客：{health.metrics.conversion.distinct_visitors}</div>
              <div>转化率：{rate(health.metrics.conversion.conversion_rate)}（状态：{health.metrics.conversion.state}）</div>
            </div>
            <div className="rounded border p-3 text-sm">
              <div className="font-medium">数据完整性与新鲜度</div>
              <div>采集状态：{health.metrics.data_quality.collection_state}</div>
              <div>数据新鲜度：{health.metrics.data_quality.freshness_minutes ?? "—"} 分钟</div>
              <div>接收延迟：{health.metrics.data_quality.ingestion_delay_minutes ?? "—"} 分钟</div>
            </div>
          </div>

          {health.status === "unavailable" && (
            <div data-testid="m30-unavailable" className="rounded border border-amber-300 bg-amber-50 p-3 text-sm">
              数据不可用或尚无曝光：系统不将未知数据解释为实验表现差。
            </div>
          )}
          {health.status === "insufficient_data" && (
            <div data-testid="m30-insufficient" className="rounded border border-amber-300 bg-amber-50 p-3 text-sm">
              统计样本不足：不误报样本比例异常（SRM），请等待积累足够样本。
            </div>
          )}

          <div data-testid="m30-traffic-distribution" className="space-y-2">
            <div className="font-medium">
              变体流量分布
              <span className="ml-2 text-xs text-slate-500">
                SRM：{health.srm.anomaly ? "检出样本比例异常（仅风险提示）"
                  : health.srm.sufficient ? "未检出样本比例异常"
                  : health.srm.reason || "样本不足，不判断 SRM"}
              </span>
            </div>
            <table className="w-full text-sm">
              <thead>
                <tr>
                  <th className="text-left">变体</th>
                  <th className="text-left">预期比例</th>
                  <th className="text-left">实际比例</th>
                  <th className="text-left">分配 / 曝光 / 转化人数</th>
                  <th className="text-left">转化率</th>
                  <th className="text-left">转化状态</th>
                </tr>
              </thead>
              <tbody>
                {health.metrics.variants.map((variant) => (
                  <tr key={variant.variant_id} data-testid={`m30-variant-${variant.variant_id}`}>
                    <td>{variant.variant_name}</td>
                    <td>{pct(variant.expected_ratio)}</td>
                    <td>{pct(variant.actual_ratio)}</td>
                    <td>{variant.assigned_visitors} / {variant.exposed_visitors} / {variant.converted_visitors}</td>
                    <td>{rate(variant.conversion_rate)}</td>
                    <td>{variant.conversion_state}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="text-xs text-slate-500" data-testid="m30-limitations">
            规则版本：{health.rule_version} · 限制：{health.limitations.join("；")}
          </div>
        </>
      )}

      <div id="m30-anomaly-workbench" data-testid="m30-anomaly-workbench" className="space-y-3 border-t pt-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3>异常处理工作台</h3>
          <div className="flex flex-wrap gap-2">
            <select
              aria-label="异常类型筛选"
              className="input w-40"
              value={typeFilter}
              onChange={(event) => setTypeFilter(event.target.value)}
            >
              <option value="">全部类型</option>
              <option value="data_collection">数据采集</option>
              <option value="exposure">曝光异常</option>
              <option value="conversion_data">转化数据</option>
              <option value="traffic_allocation">流量分配</option>
              <option value="sample_ratio">样本比例</option>
              <option value="metric_deviation">指标波动</option>
              <option value="data_delay">数据延迟</option>
              <option value="experiment_state">运行状态</option>
            </select>
            <select
              aria-label="严重等级筛选"
              className="input w-28"
              value={severityFilter}
              onChange={(event) => setSeverityFilter(event.target.value)}
            >
              <option value="">全部等级</option>
              <option value="critical">严重</option>
              <option value="high">高</option>
              <option value="medium">中</option>
              <option value="low">低</option>
            </select>
            <select
              aria-label="处理状态筛选"
              className="input w-28"
              value={statusFilter}
              onChange={(event) => setStatusFilter(event.target.value)}
            >
              <option value="">全部状态</option>
              <option value="open">待处理</option>
              <option value="acknowledged">已确认</option>
              <option value="investigating">调查中</option>
              <option value="resolved">已解决</option>
              <option value="reopened">重新打开</option>
            </select>
            <button type="button" className="btn-ghost" onClick={() => void loadAnomalies()}>刷新</button>
          </div>
        </div>

        {anomalyLoading && <LoadingState label="加载异常记录..." />}
        {anomalyError && <ErrorState message={anomalyError} onRetry={() => void loadAnomalies()} />}
        {!anomalyLoading && !anomalyError && anomalies.length === 0 && (
          <EmptyState label="当前筛选条件下无异常" hint="巡检未发现异常或异常已恢复" />
        )}

        <div className="space-y-2">
          {anomalies.map((item) => (
            <div key={item.id} data-testid={`m30-anomaly-${item.id}`} className="rounded border p-3 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="badge mr-2">{SEVERITY_LABEL[item.severity] || item.severity}</span>
                  <span className="badge mr-2">{STATUS_LABEL[item.status] || item.status}</span>
                  <span className="font-medium">{item.anomaly_code}</span>
                  <span className="ml-2 text-xs text-slate-500">（{item.anomaly_type} · 发现 {item.occurrence_count} 次）</span>
                </div>
                <div className="flex gap-2">
                  <button
                    type="button"
                    className="btn-ghost"
                    data-testid={`m30-history-btn-${item.id}`}
                    onClick={() => toggleHistory(item.id)}
                  >
                    处理历史
                  </button>
                  {canWrite && item.status !== "resolved" && (
                    <>
                      <button
                        type="button"
                        className="btn-ghost"
                        disabled={actionSubmittingId !== null}
                        data-testid={`m30-ack-${item.id}`}
                        onClick={() => void actOnAnomaly(item.id, "acknowledge")}
                      >确认</button>
                      <button
                        type="button"
                        className="btn-ghost"
                        disabled={actionSubmittingId !== null}
                        data-testid={`m30-investigate-${item.id}`}
                        onClick={() => void actOnAnomaly(item.id, "investigate")}
                      >调查</button>
                      <button
                        type="button"
                        className="btn"
                        disabled={actionSubmittingId !== null}
                        data-testid={`m30-resolve-${item.id}`}
                        onClick={() => void actOnAnomaly(item.id, "resolve")}
                      >标记解决</button>
                    </>
                  )}
                </div>
              </div>
              <div className="mt-1 text-slate-700">{item.description}</div>
              <div className="mt-1 text-xs text-slate-500">
                首次发现：{shortTime(item.first_detected_at)} · 最近发现：{shortTime(item.last_detected_at)}
                {item.resolution_note ? ` · 处理说明：${item.resolution_note}` : ""}
              </div>
              {detailId === item.id && (
                <div data-testid={`m30-history-${item.id}`} className="mt-2 border-t pt-2">
                  {historyLoading && <LoadingState label="加载处理历史..." />}
                  {historyError && <ErrorState message={historyError} onRetry={() => void loadHistory(item.id)} />}
                  {!historyLoading && !historyError && history.length === 0 && (
                    <EmptyState label="暂无历史记录" />
                  )}
                  <ul className="space-y-1 text-xs">
                    {history.map((entry) => (
                      <li key={entry.id}>
                        {shortTime(entry.created_at)} · {entry.actor} · {entry.action}
                        {entry.from_status ? ` (${entry.from_status} → ${entry.to_status})` : ""}
                        {entry.note ? `：${entry.note}` : ""}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          ))}
        </div>

        <div className="text-xs text-slate-500" data-testid="m30-recent-inspections">
          最近巡检：
          {runs.length === 0 ? "暂无巡检记录" : runs.slice(0, 3).map((run) => `${run.trigger}/${run.status}`).join("，")}
        </div>
      </div>
    </section>
  );
}
