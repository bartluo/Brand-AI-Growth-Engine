"use client";

// P4-M32：实验监控治理成效分析与策略优化建议工作台。
// 所有数据均来自真实治理 API；品牌切换立即清空旧品牌状态；写操作带幂等键与二次确认；
// 建议与报告仅作为人工决策材料，不提供任何自动修改策略、流量或宣布胜出的入口。
import { useCallback, useEffect, useRef, useState } from "react";
import { apiFetch } from "@/lib/api";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";

const API = "/api/v1/growth-experiment-monitoring/governance";

const FEEDBACK_TYPES = [
  "confirmed",
  "false_positive",
  "needs_investigation",
  "insufficient_evidence",
  "resolved_with_action",
] as const;

const FEEDBACK_LABEL: Record<string, string> = {
  confirmed: "确认有效",
  false_positive: "误报",
  needs_investigation: "需进一步调查",
  insufficient_evidence: "证据不足",
  resolved_with_action: "已人工措施解决",
};

const STATUS_LABEL: Record<string, string> = {
  pending_review: "待人工审核",
  accepted: "已接受",
  rejected: "已拒绝",
  implemented: "已人工实施",
};

type Overview = {
  brand_id: string;
  window: { window_start: string; window_end: string; window_days: number };
  data_status: string;
  anomaly_observation: string;
  inspection: {
    total: number;
    success_total: number;
    failed: number;
    insufficient_data: number;
    pending_or_running: number;
    terminal: number;
    failure_rate: number | null;
    failure_rate_status: string;
    data_unavailable_rate: number | null;
    data_unavailable_rate_status: string;
    coverage_by_strategy_version: Array<{
      label: string;
      strategy_id: string | null;
      strategy_version: number | null;
      inspection_runs: number;
      anomaly_count: number;
    }>;
  };
  anomaly_lifecycle: { created: number; updated: number; recovered: number; reopened: number };
  severity_distribution: Array<{ severity: string; count: number; ratio: number | null }>;
  anomaly_type_distribution: Array<{ anomaly_type: string; count: number; ratio: number | null }>;
  duration: { resolved_sample_count: number; median_seconds: number | null; p95_seconds: number | null; data_status: string };
  long_unresolved: { count: number; threshold_hours: number; items: Array<{ anomaly_id: string; anomaly_type: string; severity: string; age_hours_at_window_end: number }> };
  feedback_distribution: {
    false_positive_ratio: number | null;
    false_positive_denominator: number;
    excluded_unfed_anomaly_count: number;
    data_status: string;
    effective_by_type: Record<string, number>;
  };
  experiment_risk: Array<{ experiment_id: string; experiment_name?: string; anomaly_count: number; risk_score: number }>;
  variant_risk: Array<{ variant_id: string | null; variant_name: string; anomaly_count: number; risk_score: number }>;
  evidence_refs: { anomaly_ids: string[]; feedback_ids: string[]; inspection_run_ids: string[] };
  definitions: Record<string, unknown>;
  causality_disclaimer: string;
  data_quality: { warnings: string[] };
};

type TrendBucket = {
  bucket_start: string;
  bucket_end: string;
  inspection_total: number;
  succeeded: number;
  failed: number;
  insufficient_data: number;
  anomalies_created: number;
  anomalies_updated: number;
  anomalies_recovered: number;
  anomalies_reopened: number;
  feedback_events: number;
};

type Trends = { bucket_minutes: number; data_status: string; buckets: TrendBucket[]; causality_disclaimer: string };

type VersionStats = {
  strategy_id: string | null;
  strategy_version: number;
  label?: string;
  observed_anomaly_count: number;
  observed_severe_anomaly_ratio: number | null;
  observed_recovery_count: number;
  inspection: { terminal: number; failed: number; insufficient_data: number; failure_rate: number | null; data_unavailable_rate: number | null };
  feedback: { false_positive_ratio: number | null; effective_feedback_anomalies: number };
  data_status: string;
};

type Effectiveness = {
  data_status: string;
  versions: VersionStats[];
  current: VersionStats | null;
  baseline: VersionStats | null;
  validation: {
    comparison_status: string;
    window_comparable: boolean;
    cohort_comparable: boolean;
    cohort_overlap: number | null;
    sample_sufficient: boolean;
    data_complete: boolean;
    warnings: string[];
  };
  observed_changes: {
    observed_anomaly_count_delta?: number;
    observed_severe_ratio_delta?: number | null;
    inspection_failure_rate_delta?: number | null;
    observed_anomaly_type_deltas?: Array<{ anomaly_type: string; delta: number }>;
    interpretation?: string;
  } | null;
  publish_before_after_trend: {
    effective_from: string;
    status: string;
    pre: { observed_anomaly_count: number; terminal_runs: number };
    post: { observed_anomaly_count: number; terminal_runs: number };
    limitation: string;
  } | null;
  causality_disclaimer: string;
};

type FeedbackItem = {
  id: string;
  anomaly_id: string;
  feedback_type: string;
  note: string;
  actor: string;
  correction_of_id: string | null;
  created_at: string;
};

type FeedbackList = {
  items: FeedbackItem[];
  total: number;
  summary: {
    false_positive_ratio: number | null;
    false_positive_denominator: number;
    excluded_unfed_anomaly_count: number;
    effective_by_type: Record<string, number>;
  };
};

type RecommendationItem = {
  id: string;
  recommendation_type: string;
  strategy_id: string | null;
  strategy_version: number | null;
  anomaly_type: string | null;
  rule_code: string | null;
  title: string;
  rationale: string;
  evidence: Record<string, unknown>;
  data_sufficiency: string;
  risks_and_limits: string;
  status: string;
  created_at: string;
};

type ReviewEvent = {
  id: string;
  action: string;
  from_status: string | null;
  to_status: string | null;
  actor: string;
  note: string;
  created_at: string;
};

type RecommendationDetail = RecommendationItem & {
  review_history: ReviewEvent[];
  available_transitions: string[];
};

type ReportItem = {
  id: string;
  window_start: string;
  window_end: string;
  generated_by: string;
  generated_at: string;
  data_scope: Record<string, unknown>;
  snapshot?: Record<string, unknown>;
  definitions: Record<string, unknown>;
};

type Props = {
  brandId: string | null;
  canWrite: boolean;
  canApprove: boolean;
};

function newKey(prefix: string): string {
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

function fmtRate(value: number | null): string {
  return value === null || value === undefined ? "insufficient_data" : `${(value * 100).toFixed(1)}%`;
}

async function governanceCall<T>(path: string, method: string, body?: unknown, key?: string): Promise<T> {
  return apiFetch<T>(path, {
    method,
    headers: key ? { "Idempotency-Key": key } : undefined,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

export default function ExperimentGovernancePanel({ brandId, canWrite, canApprove }: Props) {
  const [windowDays, setWindowDays] = useState("7");
  const [strategyVersion, setStrategyVersion] = useState("");
  const [anomalyType, setAnomalyType] = useState("");
  const [compareVersion, setCompareVersion] = useState("");

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [trends, setTrends] = useState<Trends | null>(null);
  const [effectiveness, setEffectiveness] = useState<Effectiveness | null>(null);
  const [feedback, setFeedback] = useState<FeedbackList | null>(null);
  const [recommendations, setRecommendations] = useState<RecommendationItem[]>([]);
  const [reports, setReports] = useState<ReportItem[]>([]);

  const [selectedReport, setSelectedReport] = useState<ReportItem | null>(null);
  const [selectedRec, setSelectedRec] = useState<RecommendationDetail | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState<string | null>(null);
  const submittingRef = useRef(false);
  const requestSeq = useRef(0);

  // 反馈表单
  const [feedbackAnomalyId, setFeedbackAnomalyId] = useState("");
  const [feedbackType, setFeedbackType] = useState<string>("confirmed");
  const [feedbackNote, setFeedbackNote] = useState("");
  const [correctionOfId, setCorrectionOfId] = useState("");
  const [reviewNote, setReviewNote] = useState("");

  const clearAll = useCallback(() => {
    requestSeq.current += 1;
    setOverview(null);
    setTrends(null);
    setEffectiveness(null);
    setFeedback(null);
    setRecommendations([]);
    setReports([]);
    setSelectedReport(null);
    setSelectedRec(null);
    setError(null);
    setActionError(null);
    setActionMessage(null);
    setSubmitting(null);
    submittingRef.current = false;
    setFeedbackAnomalyId("");
    setFeedbackNote("");
    setCorrectionOfId("");
    setReviewNote("");
    setStrategyVersion("");
    setAnomalyType("");
    setCompareVersion("");
  }, []);

  useEffect(() => {
    clearAll();
  }, [brandId, clearAll]);

  const query = useCallback(() => {
    if (!brandId) return new URLSearchParams();
    const end = new Date();
    const start = new Date(end.getTime() - Number(windowDays) * 86400 * 1000);
    const params = new URLSearchParams({
      brand_id: brandId,
      window_start: start.toISOString(),
      window_end: end.toISOString(),
    });
    if (strategyVersion) params.set("strategy_version", strategyVersion);
    if (anomalyType) params.set("anomaly_type", anomalyType);
    if (compareVersion) params.set("compare_version", compareVersion);
    return params;
  }, [brandId, windowDays, strategyVersion, anomalyType, compareVersion]);

  const load = useCallback(async () => {
    if (!brandId) return;
    const seq = ++requestSeq.current;
    setLoading(true);
    setError(null);
    try {
      const qs = query();
      const [ov, tr, eff, fb, rec, rep] = await Promise.all([
        governanceCall<Overview>(`${API}/overview?${qs.toString()}`, "GET"),
        governanceCall<Trends>(`${API}/trends?${qs.toString()}`, "GET"),
        governanceCall<Effectiveness>(`${API}/strategy-effectiveness?${qs.toString()}`, "GET"),
        governanceCall<FeedbackList>(`${API}/feedback?brand_id=${brandId}`, "GET"),
        governanceCall<{ items: RecommendationItem[] }>(`${API}/recommendations?brand_id=${brandId}`, "GET"),
        governanceCall<{ items: ReportItem[] }>(`${API}/reports?brand_id=${brandId}`, "GET"),
      ]);
      if (seq !== requestSeq.current) return;
      setOverview(ov?.inspection && ov.evidence_refs ? ov : null);
      setTrends(tr?.buckets ? tr : null);
      setEffectiveness(eff?.validation ? eff : null);
      setFeedback(fb?.summary ? fb : null);
      setRecommendations(rec.items ?? []);
      setReports(rep.items ?? []);
      setFeedbackAnomalyId((prev) => prev || ov?.evidence_refs?.anomaly_ids?.[0] || "");
    } catch (err) {
      if (seq !== requestSeq.current) return;
      setError(err instanceof Error ? err.message : "治理数据加载失败");
    } finally {
      if (seq === requestSeq.current) setLoading(false);
    }
  }, [brandId, query]);

  useEffect(() => {
    if (brandId) void load();
  }, [brandId, load]);

  const runAction = useCallback(
    async (label: string, keyPrefix: string, fn: (key: string) => Promise<void>, confirmText?: string) => {
      if (!brandId || submittingRef.current) return;
      if (confirmText && !window.confirm(confirmText)) return;
      submittingRef.current = true;
      setSubmitting(label);
      setActionError(null);
      setActionMessage(null);
      try {
        await fn(newKey(keyPrefix));
        await load();
      } catch (err) {
        setActionError(err instanceof Error ? err.message : `${label}失败`);
      } finally {
        submittingRef.current = false;
        setSubmitting(null);
      }
    },
    [brandId, load],
  );

  if (!brandId) return <EmptyState label="请先选择品牌以查看监控治理成效分析" />;

  const anomalyOptions = overview?.evidence_refs?.anomaly_ids ?? [];
  const versionOptions = Array.from(
    new Set(
      (overview?.inspection.coverage_by_strategy_version ?? [])
        .map((x) => x.strategy_version)
        .filter((v): v is number => v !== null && v !== undefined),
    ),
  ).sort((a, b) => b - a);
  const typeOptions = (overview?.anomaly_type_distribution ?? []).map((x) => x.anomaly_type);

  return (
    <section className="bg-white border rounded p-4 space-y-5" data-testid="governance-panel">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="font-semibold text-base">监控治理成效分析与策略优化建议</h3>
          <p className="text-xs text-gray-500">
            只读关联 M30 巡检/异常与 M31 策略版本证据；仅描述观察关联，不推断因果，不自动修改配置或实验状态。
          </p>
        </div>
        <div className="flex flex-wrap gap-2 text-xs">
          <label className="flex items-center gap-1">
            时间窗口
            <select
              aria-label="治理时间窗口"
              className="border rounded px-2 py-1"
              value={windowDays}
              onChange={(e) => setWindowDays(e.target.value)}
            >
              <option value="1">近 1 天</option>
              <option value="7">近 7 天</option>
              <option value="30">近 30 天</option>
            </select>
          </label>
          <label className="flex items-center gap-1">
            版本
            <select
              aria-label="治理版本筛选"
              className="border rounded px-2 py-1"
              value={strategyVersion}
              onChange={(e) => setStrategyVersion(e.target.value)}
            >
              <option value="">全部版本</option>
              {versionOptions.map((v) => (
                <option key={v} value={v}>v{v}</option>
              ))}
            </select>
          </label>
          <label className="flex items-center gap-1">
            异常类型
            <select
              aria-label="治理异常类型筛选"
              className="border rounded px-2 py-1"
              value={anomalyType}
              onChange={(e) => setAnomalyType(e.target.value)}
            >
              <option value="">全部类型</option>
              {typeOptions.map((t) => (
                <option key={t} value={t}>{t}</option>
              ))}
            </select>
          </label>
          <label className="flex items-center gap-1">
            对比基线版本
            <select
              aria-label="对比基线版本"
              className="border rounded px-2 py-1"
              value={compareVersion}
              onChange={(e) => setCompareVersion(e.target.value)}
            >
              <option value="">自动选择</option>
              {versionOptions.map((v) => (
                <option key={v} value={v}>v{v}</option>
              ))}
            </select>
          </label>
          <button type="button" className="border rounded px-2 py-1" onClick={() => void load()} disabled={loading}>
            刷新
          </button>
        </div>
      </div>

      {loading && <LoadingState label="正在加载监控治理证据…" />}
      {error && <ErrorState message={error} onRetry={() => void load()} />}
      {actionError && <ErrorState message={actionError} onRetry={() => setActionError(null)} />}
      {actionMessage && (
        <div className="text-xs text-green-700 bg-green-50 border border-green-200 rounded p-2" data-testid="governance-action-message">
          {actionMessage}
        </div>
      )}

      {overview && trends && effectiveness && (
        <>
          {/* 1. 治理总览 */}
          <div className="space-y-2" data-testid="governance-overview">
            <h4 className="font-medium">1. 治理总览</h4>
            <div className="text-xs text-gray-600">
              数据状态：<strong>{overview.data_status}</strong> · 异常观测：<strong>{overview.anomaly_observation}</strong>
              {" · "}窗口：{overview.window.window_start.slice(0, 16)} ~ {overview.window.window_end.slice(0, 16)}
            </div>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-2 text-xs">
              <div className="border rounded p-2">巡检总量：{overview.inspection.total}</div>
              <div className="border rounded p-2">巡检成功：{overview.inspection.success_total}</div>
              <div className="border rounded p-2">巡检失败：{overview.inspection.failed}</div>
              <div className="border rounded p-2">数据不足：{overview.inspection.insufficient_data}</div>
              <div className="border rounded p-2">巡检失败率：{fmtRate(overview.inspection.failure_rate)}</div>
              <div className="border rounded p-2">数据不可用率：{fmtRate(overview.inspection.data_unavailable_rate)}</div>
              <div className="border rounded p-2">
                异常创建/更新/恢复/重开：{overview.anomaly_lifecycle.created} / {overview.anomaly_lifecycle.updated} / {overview.anomaly_lifecycle.recovered} / {overview.anomaly_lifecycle.reopened}
              </div>
              <div className="border rounded p-2">
                误报率（已反馈样本）：{fmtRate(overview.feedback_distribution.false_positive_ratio)}
                {" "}（分母 {overview.feedback_distribution.false_positive_denominator}，未反馈排除 {overview.feedback_distribution.excluded_unfed_anomaly_count}）
              </div>
            </div>
            <div className="text-xs text-gray-600">
              恢复耗时：样本 {overview.duration.resolved_sample_count}，中位数 {overview.duration.median_seconds ?? "insufficient_data"} 秒，P95 {overview.duration.p95_seconds ?? "insufficient_data"} 秒
            </div>
            <div className="text-xs text-gray-600">
              严重程度分布：{overview.severity_distribution.map((x) => `${x.severity}=${x.count}`).join("，") || "无异常"}
              {" | "}类型分布：{overview.anomaly_type_distribution.map((x) => `${x.anomaly_type}=${x.count}`).join("，") || "无异常"}
            </div>
            <div className="text-xs text-gray-600">
              长期未处理（≥{overview.long_unresolved.threshold_hours}h）：{overview.long_unresolved.count} 条
              {" | "}实验风险：{overview.experiment_risk.map((x) => `${x.experiment_name || x.experiment_id}=${x.anomaly_count}`).join("，") || "无"}
            </div>
            {overview.data_quality.warnings.length > 0 && (
              <ul className="text-xs text-amber-700 list-disc pl-5">
                {overview.data_quality.warnings.map((w) => <li key={w}>{w}</li>)}
              </ul>
            )}
            <p className="text-xs text-gray-500">{overview.causality_disclaimer}</p>
          </div>

          {/* 2. 巡检与异常趋势 */}
          <div className="space-y-2" data-testid="governance-trends">
            <h4 className="font-medium">2. 巡检与异常趋势（每桶 {trends.bucket_minutes} 分钟）</h4>
            {trends.buckets.length === 0 ? (
              <EmptyState label="窗口内无趋势数据" />
            ) : (
              <div className="overflow-x-auto max-h-64">
                <table className="w-full text-xs border-collapse">
                  <thead>
                    <tr className="bg-gray-50 text-left">
                      <th className="border px-2 py-1">时段</th>
                      <th className="border px-2 py-1">巡检</th>
                      <th className="border px-2 py-1">成功</th>
                      <th className="border px-2 py-1">失败</th>
                      <th className="border px-2 py-1">数据不足</th>
                      <th className="border px-2 py-1">异常创建</th>
                      <th className="border px-2 py-1">更新</th>
                      <th className="border px-2 py-1">恢复</th>
                      <th className="border px-2 py-1">重开</th>
                      <th className="border px-2 py-1">反馈</th>
                    </tr>
                  </thead>
                  <tbody>
                    {trends.buckets.map((b) => (
                      <tr key={b.bucket_start}>
                        <td className="border px-2 py-1">{b.bucket_start.slice(5, 16)}</td>
                        <td className="border px-2 py-1">{b.inspection_total}</td>
                        <td className="border px-2 py-1">{b.succeeded}</td>
                        <td className="border px-2 py-1">{b.failed}</td>
                        <td className="border px-2 py-1">{b.insufficient_data}</td>
                        <td className="border px-2 py-1">{b.anomalies_created}</td>
                        <td className="border px-2 py-1">{b.anomalies_updated}</td>
                        <td className="border px-2 py-1">{b.anomalies_recovered}</td>
                        <td className="border px-2 py-1">{b.anomalies_reopened}</td>
                        <td className="border px-2 py-1">{b.feedback_events}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* 3. 策略版本效果对比 */}
          <div className="space-y-2" data-testid="governance-effectiveness">
            <h4 className="font-medium">3. 策略版本效果对比</h4>
            <div className="text-xs text-gray-600">
              对比校验：{effectiveness.validation.comparison_status} · 窗口可比 {String(effectiveness.validation.window_comparable)} ·
              cohort 可比 {String(effectiveness.validation.cohort_comparable)} · 样本充分 {String(effectiveness.validation.sample_sufficient)} ·
              数据完整 {String(effectiveness.validation.data_complete)}
            </div>
            {effectiveness.validation.warnings.length > 0 && (
              <ul className="text-xs text-amber-700 list-disc pl-5">
                {effectiveness.validation.warnings.map((w) => <li key={w}>{w}</li>)}
              </ul>
            )}
            {effectiveness.versions.length === 0 ? (
              <EmptyState label="暂无可对比的策略版本观测数据" />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs border-collapse">
                  <thead>
                    <tr className="bg-gray-50 text-left">
                      <th className="border px-2 py-1">版本</th>
                      <th className="border px-2 py-1">终态巡检</th>
                      <th className="border px-2 py-1">异常数</th>
                      <th className="border px-2 py-1">严重异常比</th>
                      <th className="border px-2 py-1">恢复数</th>
                      <th className="border px-2 py-1">失败率</th>
                      <th className="border px-2 py-1">数据不可用率</th>
                      <th className="border px-2 py-1">误报率（已反馈）</th>
                      <th className="border px-2 py-1">数据状态</th>
                    </tr>
                  </thead>
                  <tbody>
                    {effectiveness.versions.map((v) => (
                      <tr key={`${v.strategy_id}-${v.strategy_version}`}>
                        <td className="border px-2 py-1">{v.strategy_id}@v{v.strategy_version}</td>
                        <td className="border px-2 py-1">{v.inspection.terminal}</td>
                        <td className="border px-2 py-1">{v.observed_anomaly_count}</td>
                        <td className="border px-2 py-1">{fmtRate(v.observed_severe_anomaly_ratio)}</td>
                        <td className="border px-2 py-1">{v.observed_recovery_count}</td>
                        <td className="border px-2 py-1">{fmtRate(v.inspection.failure_rate)}</td>
                        <td className="border px-2 py-1">{fmtRate(v.inspection.data_unavailable_rate)}</td>
                        <td className="border px-2 py-1">{fmtRate(v.feedback.false_positive_ratio)}</td>
                        <td className="border px-2 py-1">{v.data_status}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {effectiveness.observed_changes && (
              <div className="text-xs text-gray-600">
                观察差异（非因果）：异常数 Δ{effectiveness.observed_changes.observed_anomaly_count_delta}，
                严重异常比 Δ{fmtRate(effectiveness.observed_changes.observed_severe_ratio_delta ?? null)}，
                巡检失败率 Δ{fmtRate(effectiveness.observed_changes.inspection_failure_rate_delta ?? null)}
              </div>
            )}
            {effectiveness.publish_before_after_trend && (
              <div className="text-xs text-gray-600">
                发布前后观察 ({effectiveness.publish_before_after_trend.effective_from.slice(0, 16)}, {effectiveness.publish_before_after_trend.status})：
                前 {effectiveness.publish_before_after_trend.pre.observed_anomaly_count} 条异常 / {effectiveness.publish_before_after_trend.pre.terminal_runs} 次巡检，
                后 {effectiveness.publish_before_after_trend.post.observed_anomaly_count} 条异常 / {effectiveness.publish_before_after_trend.post.terminal_runs} 次巡检。
                {effectiveness.publish_before_after_trend.limitation}
              </div>
            )}
            <p className="text-xs text-gray-500">{effectiveness.causality_disclaimer}</p>
          </div>

          {/* 4. 人工异常反馈 */}
          <div className="space-y-2" data-testid="governance-feedback">
            <h4 className="font-medium">4. 人工异常复盘反馈</h4>
            <div className="text-xs text-gray-600">
              已反馈异常去重数：{feedback?.summary.false_positive_denominator ?? 0} ·
              误报率：{fmtRate(feedback?.summary.false_positive_ratio ?? null)} ·
              未反馈异常（不计入分母）：{feedback?.summary.excluded_unfed_anomaly_count ?? 0}
            </div>
            {canWrite && (
              <div className="border rounded p-3 space-y-2 text-xs bg-gray-50">
                <div className="font-medium">提交复盘反馈（追加式审计，更正须形成新事件）</div>
                <div className="flex flex-wrap gap-2">
                  <select
                    aria-label="反馈关联异常"
                    className="border rounded px-2 py-1 max-w-xs"
                    value={feedbackAnomalyId}
                    onChange={(e) => { setFeedbackAnomalyId(e.target.value); setCorrectionOfId(""); }}
                  >
                    {anomalyOptions.length === 0 && <option value="">当前窗口无异常可选</option>}
                    {anomalyOptions.map((id) => (
                      <option key={id} value={id}>{id.slice(0, 8)}…</option>
                    ))}
                  </select>
                  <select
                    aria-label="反馈类型"
                    className="border rounded px-2 py-1"
                    value={feedbackType}
                    onChange={(e) => setFeedbackType(e.target.value)}
                  >
                    {FEEDBACK_TYPES.map((t) => <option key={t} value={t}>{FEEDBACK_LABEL[t]}</option>)}
                  </select>
                  <select
                    aria-label="更正原反馈"
                    className="border rounded px-2 py-1"
                    value={correctionOfId}
                    onChange={(e) => setCorrectionOfId(e.target.value)}
                  >
                    <option value="">非更正（新反馈）</option>
                    {(feedback?.items ?? [])
                      .filter((f) => f.anomaly_id === feedbackAnomalyId)
                      .map((f) => (
                        <option key={f.id} value={f.id}>
                          更正 {f.id.slice(0, 8)}… ({FEEDBACK_LABEL[f.feedback_type] || f.feedback_type})
                        </option>
                      ))}
                  </select>
                  <input
                    aria-label="反馈说明"
                    className="border rounded px-2 py-1 flex-1 min-w-48"
                    placeholder="填写人工复盘说明（必填）"
                    value={feedbackNote}
                    onChange={(e) => setFeedbackNote(e.target.value)}
                  />
                  <button
                    type="button"
                    className="bg-blue-600 text-white rounded px-3 py-1 disabled:opacity-50"
                    disabled={submitting !== null || !feedbackAnomalyId || !feedbackNote.trim()}
                    onClick={() =>
                      void runAction(
                        "feedback",
                        "m32-feedback",
                        async (key) => {
                          await governanceCall(`${API}/feedback`, "POST", {
                            brand_id: brandId,
                            anomaly_id: feedbackAnomalyId,
                            feedback_type: feedbackType,
                            note: feedbackNote.trim(),
                            correction_of_id: correctionOfId || null,
                          }, key);
                          setFeedbackNote("");
                          setCorrectionOfId("");
                          setActionMessage("人工复盘反馈已追加记录（未修改异常状态或策略配置）");
                        },
                        correctionOfId
                          ? "确认提交更正反馈？原反馈将完整保留为新审计事件的历史。"
                          : "确认提交该异常的人工复盘反馈？提交后不可覆盖或删除。",
                      )
                    }
                  >
                    {submitting === "feedback" ? "提交中…" : "提交反馈"}
                  </button>
                </div>
              </div>
            )}
            {!feedback || feedback.items.length === 0 ? (
              <EmptyState label="暂无人工复盘反馈记录（未反馈异常不会自动算作有效或误报）" />
            ) : (
              <div className="overflow-x-auto max-h-56">
                <table className="w-full text-xs border-collapse">
                  <thead>
                    <tr className="bg-gray-50 text-left">
                      <th className="border px-2 py-1">时间</th>
                      <th className="border px-2 py-1">异常</th>
                      <th className="border px-2 py-1">结论</th>
                      <th className="border px-2 py-1">说明</th>
                      <th className="border px-2 py-1">操作者</th>
                      <th className="border px-2 py-1">更正关联</th>
                    </tr>
                  </thead>
                  <tbody>
                    {feedback.items.map((f) => (
                      <tr key={f.id}>
                        <td className="border px-2 py-1">{f.created_at.slice(0, 16)}</td>
                        <td className="border px-2 py-1">{f.anomaly_id.slice(0, 8)}…</td>
                        <td className="border px-2 py-1">{FEEDBACK_LABEL[f.feedback_type] || f.feedback_type}</td>
                        <td className="border px-2 py-1">{f.note}</td>
                        <td className="border px-2 py-1">{f.actor}</td>
                        <td className="border px-2 py-1">{f.correction_of_id ? f.correction_of_id.slice(0, 8) + "…" : "-"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* 5. 治理复盘报告 */}
          <div className="space-y-2" data-testid="governance-reports">
            <div className="flex items-center justify-between">
              <h4 className="font-medium">5. 治理复盘报告（不可变快照）</h4>
              {canWrite && (
                <button
                  type="button"
                  className="bg-blue-600 text-white text-xs rounded px-3 py-1 disabled:opacity-50"
                  disabled={submitting !== null}
                  onClick={() =>
                    void runAction(
                      "report",
                      "m32-report",
                      async (key) => {
                        const created = await governanceCall<ReportItem>(`${API}/reports`, "POST", {
                          brand_id: brandId,
                          window_start: overview.window.window_start,
                          window_end: overview.window.window_end,
                        }, key);
                        setSelectedReport(created);
                        setActionMessage("治理复盘报告快照已生成，历史数据变化不会改写该快照");
                      },
                      "确认基于当前时间窗口生成不可变治理复盘报告快照？",
                    )
                  }
                >
                  {submitting === "report" ? "生成中…" : "生成复盘报告"}
                </button>
              )}
            </div>
            {reports.length === 0 ? (
              <EmptyState label="暂无已生成的治理复盘报告快照" />
            ) : (
              <div className="space-y-2">
                <div className="overflow-x-auto">
                  <table className="w-full text-xs border-collapse">
                    <thead>
                      <tr className="bg-gray-50 text-left">
                        <th className="border px-2 py-1">生成时间</th>
                        <th className="border px-2 py-1">窗口</th>
                        <th className="border px-2 py-1">生成者</th>
                        <th className="border px-2 py-1">数据状态</th>
                        <th className="border px-2 py-1">操作</th>
                      </tr>
                    </thead>
                    <tbody>
                      {reports.map((r) => (
                        <tr key={r.id}>
                          <td className="border px-2 py-1">{r.generated_at.slice(0, 16)}</td>
                          <td className="border px-2 py-1">{r.window_start.slice(0, 10)} ~ {r.window_end.slice(0, 10)}</td>
                          <td className="border px-2 py-1">{r.generated_by}</td>
                          <td className="border px-2 py-1">{String(r.data_scope.data_status ?? "-")}</td>
                          <td className="border px-2 py-1">
                            <button
                              type="button"
                              className="underline"
                              onClick={() => {
                                setSelectedReport((prev) => (prev?.id === r.id ? null : r));
                                if (selectedReport?.id !== r.id) {
                                  void governanceCall<ReportItem>(`${API}/reports/${r.id}`, "GET")
                                    .then(setSelectedReport)
                                    .catch((e) => setActionError(e instanceof Error ? e.message : "报告快照加载失败"));
                                }
                              }}
                            >
                              {selectedReport?.id === r.id ? "收起" : "查看快照"}
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {selectedReport && (
                  <div className="border rounded p-3 text-xs space-y-1 bg-gray-50" data-testid="governance-report-detail">
                    <div className="font-medium">报告快照：{selectedReport.id.slice(0, 8)}…（生成时间 {selectedReport.generated_at}）</div>
                    <div>数据范围：{JSON.stringify(selectedReport.data_scope)}</div>
                    {selectedReport.snapshot && (
                      <>
                        <div>巡检运行：{JSON.stringify((selectedReport.snapshot.inspection_operation as Record<string, unknown>) ?? {})}</div>
                        <div>人工反馈分布：{JSON.stringify(selectedReport.snapshot.feedback_distribution)}</div>
                        <div>需要人工关注的方向：{JSON.stringify(selectedReport.snapshot.attention_directions)}</div>
                        <div>数据质量与统计限制：{JSON.stringify(selectedReport.snapshot.data_quality_and_statistical_limits)}</div>
                        <div className="text-gray-500">{String(selectedReport.snapshot.causality_disclaimer ?? "")}</div>
                      </>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>

          {/* 6. 策略优化建议列表与审核详情 */}
          <div className="space-y-2" data-testid="governance-recommendations">
            <div className="flex items-center justify-between">
              <h4 className="font-medium">6. 策略优化建议（仅人工决策材料）</h4>
              {canWrite && (
                <button
                  type="button"
                  className="bg-blue-600 text-white text-xs rounded px-3 py-1 disabled:opacity-50"
                  disabled={submitting !== null}
                  onClick={() =>
                    void runAction(
                      "generate",
                      "m32-recommendations",
                      async (key) => {
                        const res = await governanceCall<{ total: number }>(`${API}/recommendations`, "POST", {
                          brand_id: brandId,
                          window_start: overview.window.window_start,
                          window_end: overview.window.window_end,
                        }, key);
                        setActionMessage(`已根据历史证据生成/复用 ${res.total} 条候选建议，等待人工审核`);
                      },
                      "确认根据当前窗口历史证据生成候选优化建议？不会自动修改任何策略配置。",
                    )
                  }
                >
                  {submitting === "generate" ? "生成中…" : "生成候选建议"}
                </button>
              )}
            </div>
            {recommendations.length === 0 ? (
              <EmptyState label="暂无候选优化建议" />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs border-collapse">
                  <thead>
                    <tr className="bg-gray-50 text-left">
                      <th className="border px-2 py-1">类型</th>
                      <th className="border px-2 py-1">策略/版本</th>
                      <th className="border px-2 py-1">异常/规则</th>
                      <th className="border px-2 py-1">标题</th>
                      <th className="border px-2 py-1">数据充分性</th>
                      <th className="border px-2 py-1">状态</th>
                      <th className="border px-2 py-1">操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {recommendations.map((r) => (
                      <tr key={r.id}>
                        <td className="border px-2 py-1">{r.recommendation_type}</td>
                        <td className="border px-2 py-1">{r.strategy_id ? `${r.strategy_id}@v${r.strategy_version}` : "-"}</td>
                        <td className="border px-2 py-1">{r.anomaly_type || r.rule_code || "-"}</td>
                        <td className="border px-2 py-1">{r.title}</td>
                        <td className="border px-2 py-1">{r.data_sufficiency}</td>
                        <td className="border px-2 py-1">{STATUS_LABEL[r.status] || r.status}</td>
                        <td className="border px-2 py-1">
                          <button
                            type="button"
                            className="underline"
                            onClick={() => {
                              if (selectedRec?.id === r.id) {
                                setSelectedRec(null);
                              } else {
                                setReviewNote("");
                                void governanceCall<RecommendationDetail>(`${API}/recommendations/${r.id}`, "GET")
                                  .then(setSelectedRec)
                                  .catch((e) => setActionError(e instanceof Error ? e.message : "建议详情加载失败"));
                              }
                            }}
                          >
                            {selectedRec?.id === r.id ? "收起" : "审核详情"}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {selectedRec && (
              <div className="border rounded p-3 text-xs space-y-2 bg-gray-50" data-testid="governance-recommendation-detail">
                <div className="font-medium">{selectedRec.title}（{selectedRec.recommendation_type}）</div>
                <div>建议理由：{selectedRec.rationale}</div>
                <div>证据数据与时间范围：{JSON.stringify(selectedRec.evidence)}</div>
                <div>风险与限制：{selectedRec.risks_and_limits}</div>
                <div className="text-gray-600">
                  审核历史：{selectedRec.review_history.length === 0 ? "暂无审核记录" : selectedRec.review_history.map((h) => `${h.from_status ?? "none"}→${h.to_status} (${h.actor}: ${h.note})`).join("；")}
                </div>
                {canApprove && selectedRec.available_transitions.length > 0 && (
                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    <input
                      aria-label="审核说明"
                      className="border rounded px-2 py-1 flex-1 min-w-48"
                      placeholder="填写人工审核说明（必填）"
                      value={reviewNote}
                      onChange={(e) => setReviewNote(e.target.value)}
                    />
                    {selectedRec.available_transitions.map((target) => (
                      <button
                        key={target}
                        type="button"
                        className="border rounded px-2 py-1 disabled:opacity-50"
                        disabled={submitting !== null || !reviewNote.trim()}
                        onClick={() =>
                          void runAction(
                            `review-${target}`,
                            "m32-review",
                            async (key) => {
                              await governanceCall<{ recommendation: RecommendationDetail }>(
                                `${API}/recommendations/${selectedRec.id}/review`,
                                "POST",
                                { status: target, note: reviewNote.trim() },
                                key,
                              );
                              const detail = await governanceCall<RecommendationDetail>(
                                `${API}/recommendations/${selectedRec.id}`,
                                "GET",
                              );
                              setSelectedRec(detail);
                              setReviewNote("");
                              setActionMessage(`建议状态已人工流转为 ${STATUS_LABEL[target] || target}（需按 M31 既有流程实施）`);
                            },
                            `确认将该建议人工标记为「${STATUS_LABEL[target] || target}」？此操作仅记录审核决定，不会自动修改策略。`,
                          )
                        }
                      >
                        {STATUS_LABEL[target] || target}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        </>
      )}
      {!loading && !error && !overview && <EmptyState label="当前窗口暂无治理分析数据" />}
    </section>
  );
}
