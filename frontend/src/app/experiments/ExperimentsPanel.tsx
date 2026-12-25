"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { apiFetch } from "@/lib/api";
import { payloadCanAction } from "@/lib/auth";
import { useBrands } from "@/components/use-brands";
import { EmptyState, ErrorState, LoadingState, MetricCard } from "@/components/states";
import ExperimentMonitoringPanel from "./ExperimentMonitoringPanel";
import ExperimentPolicyPanel from "./ExperimentPolicyPanel";
import ExperimentGovernancePanel from "./ExperimentGovernancePanel";
import ExperimentImplementationPanel from "./ExperimentImplementationPanel";

const API = "/api/v1/experiments";
// P4-M29：实验决策 → 执行计划闭环接口
const CLOSED_LOOP_API = "/api/v1/growth-experiment-effect";

type Variant = {
  id: string;
  name: string;
  description?: string | null;
  is_control?: boolean;
  weight?: number;
};

type Metric = string | Record<string, unknown>;

type Experiment = {
  id: string;
  brand_id: string;
  campaign_id?: string | null;
  name: string;
  description?: string | null;
  objective?: string | null;
  hypothesis?: string | null;
  experiment_type?: string;
  status: string;
  owner_id?: string | null;
  start_at?: string | null;
  end_at?: string | null;
  observation_window_minutes?: number;
  target_sample_size?: number;
  traffic_fraction?: number;
  target_metrics?: Metric[];
  guardrail_metrics?: Metric[];
  current_version?: number;
  variants?: Variant[];
  versions?: unknown[];
};

type AnalyticsVariant = {
  variant_id: string;
  name: string;
  is_control?: boolean;
  assigned_visitors?: number;
  exposed_visitors?: number;
  converted_visitors?: number;
  conversion_rate?: number | null;
  absolute_difference?: number | null;
  relative_lift?: number | null;
  confidence_interval_95?: [number, number] | { lower?: number; upper?: number } | null;
  p_value?: number | null;
};

type Analytics = {
  experiment_id: string;
  status: string;
  generated_at: string;
  definitions?: Record<string, unknown>;
  data_quality: { status: string; reasons?: string[] };
  overall: {
    assigned_visitors?: number;
    exposed_visitors?: number;
    converted_visitors?: number;
    conversion_rate?: number | null;
  };
  variants: AnalyticsVariant[];
  evidence: {
    sufficient: boolean;
    reasons?: string[];
    winner?: string | null;
    conclusion?: string | null;
  };
  anomalies?: Array<{ code: string; severity: string; message: string }>;
};

type ResultSnapshot = {
  id: string;
  version: number;
  status: string;
  analytics?: Analytics | null;
  data_quality?: { status: string; reasons?: string[] } | null;
  limitations?: string[];
  conclusion?: string | null;
  recommendation?: string | null;
  review_decision?: string | null;
  decided_by?: string | null;
  decided_at?: string | null;
  growth_decision_id?: string | null;
  created_at: string;
};

type Assignment = {
  id: string;
  visitor_id?: string;
  variant_id?: string;
  variant_name?: string;
  status?: string;
  assigned_at?: string;
};

type ReviewResponse = {
  id?: string;
  decision?: string;
  note?: string;
  status?: string;
  growth_decision_id?: string | null;
  decision_id?: string | null;
  growth_decision_url?: string | null;
  idempotent?: boolean;
};

// P4-M29 闭环：决策可创建性评估
type DecisionCandidate = {
  id: string;
  decision_type: string;
  decision_status: string;
  target_label: string;
  recommendation: string;
  confidence: string;
  priority: string;
  experiment_id?: string | null;
  result_snapshot_id?: string | null;
  review_decision?: string | null;
  evidence_sufficient?: boolean | null;
  conversion_state?: string | null;
  created_at?: string | null;
};

type Eligibility = {
  decision_id: string;
  decision_status: string;
  experiment_id: string;
  result_snapshot_id: string;
  result_version: number;
  experiment_version: number;
  review_decision: string;
  evidence_state: "sufficient" | "insufficient";
  conversion_state?: string | null;
  eligibility: "eligible" | "observe" | "investigate" | "not_adopted" | "evidence_insufficient";
  eligibility_label: string;
  can_create_plan: boolean;
  reasons: string[];
};

const ELIGIBILITY_TONE: Record<string, string> = {
  eligible: "bg-green-50 text-green-700 border-green-200",
  observe: "bg-amber-50 text-amber-700 border-amber-200",
  investigate: "bg-amber-50 text-amber-700 border-amber-200",
  not_adopted: "bg-gray-100 text-gray-700 border-gray-200",
  evidence_insufficient: "bg-red-50 text-red-700 border-red-200",
};

const CONVERSION_STATE_LABELS: Record<string, string> = {
  observed: "已观测转化",
  unverified: "转化采集未验证",
  no_exposure: "无有效曝光",
};

type StatusFilter = "" | "draft" | "scheduled" | "running" | "paused" | "completed" | "cancelled";

const STATUS_LABELS: Record<string, string> = {
  draft: "草稿",
  scheduled: "已排期",
  running: "运行中",
  paused: "已暂停",
  completed: "已完成",
  cancelled: "已取消",
};

const ASSIGNMENT_STATUS_LABELS: Record<string, string> = {
  assigned: "已分配",
  excluded: "未进入实验流量",
};

const EMPTY_CREATE_FORM = {
  brand_id: "",
  campaign_id: "",
  name: "",
  description: "",
  objective: "",
  hypothesis: "",
  experiment_type: "ab_test",
  observation_window_minutes: "1440",
  target_sample_size: "1000",
  traffic_fraction: "0.1",
  target_metrics: "conversion_rate",
  guardrail_metrics: "",
};

const EMPTY_VARIANT_FORM = { name: "", description: "", is_control: false, weight: "50" };

function errorMessage(error: unknown): string {
  if (error instanceof Error) return error.message;
  return "请求失败，请稍后重试";
}

function isForbiddenError(error: unknown): boolean {
  const status = (error as { status?: number })?.status;
  const code = (error as { code?: string })?.code;
  const message = errorMessage(error);
  return status === 403 || code === "FORBIDDEN" || message.includes("403") || message.includes("Forbidden") || message.includes("权限");
}

function formatRate(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  return `${(Number(value) * 100).toFixed(1)}%`;
}

function formatNumber(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  return String(value);
}

function metricRate(value: number | null | undefined): string | null {
  return value === null || value === undefined ? null : formatRate(value);
}

function metricNumber(value: number | null | undefined): string | null {
  return value === null || value === undefined ? null : formatNumber(value);
}

function formatCI(ci: AnalyticsVariant["confidence_interval_95"]): string {
  if (!ci) return "—";
  if (Array.isArray(ci)) return `[${formatRate(ci[0])}, ${formatRate(ci[1])}]`;
  return `[${formatRate(ci.lower)}, ${formatRate(ci.upper)}]`;
}

function metricText(metric: Metric): string {
  if (typeof metric === "string") return metric;
  const name = metric.name ?? metric.metric ?? metric.key;
  return typeof name === "string" ? name : JSON.stringify(metric);
}

function metricList(metrics?: Metric[]): string {
  if (!metrics || metrics.length === 0) return "—";
  return metrics.map(metricText).join("、");
}

export default function ExperimentsPanel() {
  const canWrite = useMemo(() => payloadCanAction("all_writes"), []);
  const { brandId, loading: brandsLoading } = useBrands();

  const [experiments, setExperiments] = useState<Experiment[]>([]);
  const [total, setTotal] = useState(0);
  const [page] = useState(1);
  const [status, setStatus] = useState<StatusFilter>("");
  const [loading, setLoading] = useState(true);
  const [listError, setListError] = useState("");
  const [forbidden, setForbidden] = useState(false);
  const [message, setMessage] = useState("");

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<Experiment | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState("");
  const [assignments, setAssignments] = useState<Assignment[]>([]);
  const [analytics, setAnalytics] = useState<Analytics | null>(null);
  const [analyticsError, setAnalyticsError] = useState("");
  const [results, setResults] = useState<ResultSnapshot[]>([]);
  const [resultsError, setResultsError] = useState("");
  const [validation, setValidation] = useState<string>("");

  // P4-M29 闭环：该品牌来自实验复核的增长决策 + 可创建性评估
  const [candidates, setCandidates] = useState<DecisionCandidate[]>([]);
  const [candidatesLoading, setCandidatesLoading] = useState(false);
  const [candidatesError, setCandidatesError] = useState("");
  const [eligibilities, setEligibilities] = useState<Record<string, Eligibility>>({});
  const [planSubmittingId, setPlanSubmittingId] = useState<string | null>(null);
  const [planMessage, setPlanMessage] = useState("");
  const [planFormDecisionId, setPlanFormDecisionId] = useState<string | null>(null);
  const [planForm, setPlanForm] = useState({
    plan_name: "",
    objective: "",
    execution_scope: "content",
    priority: "high",
    expected_result: "",
    verification_metrics: "conversion_rate",
  });

  const [showCreate, setShowCreate] = useState(false);
  const [createForm, setCreateForm] = useState(EMPTY_CREATE_FORM);
  const [editing, setEditing] = useState(false);
  const [editForm, setEditForm] = useState(EMPTY_CREATE_FORM);

  const [variantForm, setVariantForm] = useState(EMPTY_VARIANT_FORM);
  const [editingVariantId, setEditingVariantId] = useState<string | null>(null);
  const [assignForm, setAssignForm] = useState({ visitor_id: "" });
  const [reviewForm, setReviewForm] = useState({ decision: "adopt", note: "", result_id: "", create_growth_decision: true });
  const [reviewResult, setReviewResult] = useState<ReviewResponse | null>(null);

  const handleApiError = useCallback((error: unknown, setMessageState: (value: string) => void) => {
    if (isForbiddenError(error)) {
      setForbidden(true);
      return;
    }
    setMessageState(errorMessage(error));
  }, []);

  // P4-M29：加载该品牌来自实验复核的决策，并逐条获取服务端可创建性评估。
  // 切换品牌时先清空旧数据，避免展示上一品牌残留。
  const loadClosedLoop = useCallback(async (targetBrandId: string | null) => {
    setCandidates([]);
    setEligibilities({});
    setPlanFormDecisionId(null);
    if (!targetBrandId) return;
    setCandidatesLoading(true);
    setCandidatesError("");
    try {
      const data = await apiFetch<{ items?: DecisionCandidate[] }>(
        `${CLOSED_LOOP_API}/candidates?brand_id=${encodeURIComponent(targetBrandId)}`,
      );
      const items = Array.isArray(data?.items) ? data.items : [];
      setCandidates(items);
      const evaluated = await Promise.all(
        items.map(async (item) => {
          try {
            const eligibility = await apiFetch<Eligibility>(
              `${CLOSED_LOOP_API}/decisions/${encodeURIComponent(item.id)}/eligibility`,
            );
            return [item.id, eligibility] as const;
          } catch {
            return null;
          }
        }),
      );
      const map: Record<string, Eligibility> = {};
      for (const entry of evaluated) {
        if (entry) map[entry[0]] = entry[1];
      }
      setEligibilities(map);
    } catch (error) {
      handleApiError(error, setCandidatesError);
    } finally {
      setCandidatesLoading(false);
    }
  }, [handleApiError]);

  useEffect(() => {
    void loadClosedLoop(brandId ?? null);
  }, [brandId, loadClosedLoop]);

  const loadExperiments = useCallback(async () => {
    setLoading(true);
    setListError("");
    const params = new URLSearchParams({ page: String(page), page_size: "20" });
    if (brandId) params.set("brand_id", brandId);
    if (status) params.set("status", status);
    try {
      const data = await apiFetch<{ items?: Experiment[]; total?: number; page?: number; page_size?: number }>(`${API}?${params.toString()}`);
      setExperiments(Array.isArray(data?.items) ? data.items : []);
      setTotal(data?.total ?? 0);
    } catch (error) {
      handleApiError(error, setListError);
    } finally {
      setLoading(false);
    }
  }, [brandId, handleApiError, page, status]);

  useEffect(() => {
    if (brandsLoading) return;
    void loadExperiments();
  }, [brandsLoading, loadExperiments]);

  useEffect(() => {
    if (brandId) setCreateForm((prev) => (prev.brand_id ? prev : { ...prev, brand_id: brandId }));
  }, [brandId]);

  const loadDetail = useCallback(async (id: string) => {
    setDetailLoading(true);
    setDetailError("");
    setAnalyticsError("");
    setResultsError("");
    const encoded = encodeURIComponent(id);
    const base = `${API}/${encoded}`;
    const [detailResult, assignmentsResult, analyticsResult, resultsResult] = await Promise.all([
      apiFetch<Experiment>(base).catch((error: unknown) => {
        handleApiError(error, setDetailError);
        return null;
      }),
      apiFetch<{ items?: Assignment[] }>(`${base}/assignments`).catch((error: unknown) => {
        handleApiError(error, setDetailError);
        return null;
      }),
      apiFetch<Analytics>(`${base}/analytics`).catch((error: unknown) => {
        handleApiError(error, setAnalyticsError);
        return null;
      }),
      apiFetch<{ items?: ResultSnapshot[] }>(`${base}/results`).catch((error: unknown) => {
        handleApiError(error, setResultsError);
        return null;
      }),
    ]);
    if (detailResult) {
      setDetail(detailResult);
      setEditForm({
        brand_id: detailResult.brand_id || "",
        campaign_id: detailResult.campaign_id || "",
        name: detailResult.name || "",
        description: detailResult.description || "",
        objective: detailResult.objective || "",
        hypothesis: detailResult.hypothesis || "",
        experiment_type: detailResult.experiment_type || "ab_test",
        observation_window_minutes: String(detailResult.observation_window_minutes ?? 1440),
        target_sample_size: String(detailResult.target_sample_size ?? 1000),
        traffic_fraction: String(detailResult.traffic_fraction ?? 0.1),
        target_metrics: (detailResult.target_metrics || []).map(metricText).join(","),
        guardrail_metrics: (detailResult.guardrail_metrics || []).map(metricText).join(","),
      });
    }
    setAssignments(Array.isArray(assignmentsResult?.items) ? assignmentsResult.items : []);
    setAnalytics(analyticsResult);
    setResults(Array.isArray(resultsResult?.items) ? resultsResult.items : []);
    setAssignForm({ visitor_id: "" });
    setReviewForm((prev) => ({ ...prev, result_id: prev.result_id, create_growth_decision: true }));
    setDetailLoading(false);
  }, [handleApiError]);

  const selectExperiment = useCallback((id: string) => {
    setSelectedId(id);
    setEditing(false);
    setEditingVariantId(null);
    setVariantForm(EMPTY_VARIANT_FORM);
    setValidation("");
    setReviewResult(null);
    void loadDetail(id);
  }, [loadDetail]);

  const refresh = useCallback(async (id: string) => {
    await Promise.all([loadExperiments(), loadDetail(id)]);
  }, [loadDetail, loadExperiments]);

  const runAction = useCallback(async (action: "validate" | "start" | "pause" | "resume" | "complete") => {
    if (!selectedId || !canWrite) return;
    setMessage("");
    try {
      const response = await apiFetch<{ valid?: boolean; issues?: string[]; status?: string; message?: string }>(`${API}/${encodeURIComponent(selectedId)}/${action}`, {
        method: "POST",
        body: JSON.stringify({}),
      });
      if (action === "validate") {
        const issues = response?.issues?.length ? `：${response.issues.join("、")}` : "";
        setValidation(response?.valid === false ? `校验未通过${issues}` : `校验通过${issues}`);
      } else {
        setMessage(`${action} 操作已提交`);
      }
      await refresh(selectedId);
    } catch (error) {
      handleApiError(error, setDetailError);
    }
  }, [canWrite, handleApiError, refresh, selectedId]);

  const submitCreate = useCallback(async () => {
    if (!canWrite) return;
    setMessage("");
    try {
      const payload = {
        brand_id: createForm.brand_id || brandId || null,
        campaign_id: createForm.campaign_id || null,
        name: createForm.name.trim(),
        description: createForm.description.trim(),
        objective: createForm.objective.trim(),
        hypothesis: createForm.hypothesis.trim(),
        experiment_type: createForm.experiment_type,
        observation_window_minutes: Number(createForm.observation_window_minutes),
        target_sample_size: Number(createForm.target_sample_size),
        traffic_fraction: Number(createForm.traffic_fraction),
        target_metrics: createForm.target_metrics.split(",").map((item) => item.trim()).filter(Boolean),
        guardrail_metrics: createForm.guardrail_metrics.split(",").map((item) => item.trim()).filter(Boolean),
      };
      const created = await apiFetch<Experiment>(API, { method: "POST", body: JSON.stringify(payload) });
      setShowCreate(false);
      setCreateForm(EMPTY_CREATE_FORM);
      setMessage("实验已创建");
      await loadExperiments();
      if (created?.id) selectExperiment(created.id);
    } catch (error) {
      handleApiError(error, setMessage);
    }
  }, [brandId, canWrite, createForm, handleApiError, loadExperiments, selectExperiment]);

  const submitEdit = useCallback(async () => {
    if (!selectedId || !canWrite) return;
    setMessage("");
    try {
      await apiFetch<Experiment>(`${API}/${encodeURIComponent(selectedId)}`, {
        method: "PUT",
        body: JSON.stringify({
          name: editForm.name.trim(),
          description: editForm.description.trim(),
          objective: editForm.objective.trim(),
          hypothesis: editForm.hypothesis.trim(),
          experiment_type: editForm.experiment_type,
          observation_window_minutes: Number(editForm.observation_window_minutes),
          target_sample_size: Number(editForm.target_sample_size),
          traffic_fraction: Number(editForm.traffic_fraction),
          target_metrics: editForm.target_metrics.split(",").map((item) => item.trim()).filter(Boolean),
          guardrail_metrics: editForm.guardrail_metrics.split(",").map((item) => item.trim()).filter(Boolean),
        }),
      });
      setEditing(false);
      setMessage("实验已更新");
      await refresh(selectedId);
    } catch (error) {
      handleApiError(error, setDetailError);
    }
  }, [canWrite, editForm, handleApiError, refresh, selectedId]);

  const submitVariant = useCallback(async () => {
    if (!selectedId || !canWrite) return;
    setMessage("");
    try {
      const payload = {
        name: variantForm.name.trim(),
        description: variantForm.description.trim(),
        is_control: variantForm.is_control,
        weight: Number(variantForm.weight),
      };
      const url = editingVariantId
        ? `${API}/${encodeURIComponent(selectedId)}/variants/${encodeURIComponent(editingVariantId)}`
        : `${API}/${encodeURIComponent(selectedId)}/variants`;
      await apiFetch<Variant>(url, { method: editingVariantId ? "PUT" : "POST", body: JSON.stringify(payload) });
      setVariantForm(EMPTY_VARIANT_FORM);
      setEditingVariantId(null);
      setMessage(editingVariantId ? "变体已更新" : "变体已添加");
      await refresh(selectedId);
    } catch (error) {
      handleApiError(error, setDetailError);
    }
  }, [canWrite, editingVariantId, handleApiError, refresh, selectedId, variantForm]);

  const submitAssignment = useCallback(async () => {
    if (!selectedId || !canWrite) return;
    setMessage("");
    try {
      const result = await apiFetch<Assignment>(`${API}/${encodeURIComponent(selectedId)}/assign`, {
        method: "POST",
        body: JSON.stringify({ visitor_id: assignForm.visitor_id.trim() }),
      });
      setAssignForm((prev) => ({ ...prev, visitor_id: "" }));
      // 未进入实验流量的访客不创建分配记录，需给出明确提示而非误报“已分配”
      setMessage(
        result?.status === "excluded"
          ? "该访客未进入实验流量（not_in_experiment），未创建实验分组"
          : "访客已分配",
      );
      await loadDetail(selectedId);
    } catch (error) {
      handleApiError(error, setDetailError);
    }
  }, [assignForm, canWrite, handleApiError, loadDetail, selectedId]);

  const submitReview = useCallback(async () => {
    if (!selectedId || !canWrite) return;
    setMessage("");
    try {
      const response = await apiFetch<ReviewResponse>(`${API}/${encodeURIComponent(selectedId)}/review`, {
        method: "POST",
        body: JSON.stringify({
          decision: reviewForm.decision,
          note: reviewForm.note.trim(),
          result_id: reviewForm.result_id || null,
          create_growth_decision: reviewForm.create_growth_decision,
        }),
      });
      setReviewResult(response);
      setMessage("复核已提交");
      await loadDetail(selectedId);
    } catch (error) {
      handleApiError(error, setDetailError);
    }
  }, [canWrite, handleApiError, loadDetail, reviewForm, selectedId]);

  // P4-M29：从已批准 + 已采纳 + 证据充分的实验决策创建待审批执行计划。
  // 前端只负责展示服务端可创建性评估；是否允许创建、是否绕过审批一律由后端决定。
  const submitPlanFromDecision = useCallback(async () => {
    if (!planFormDecisionId || !canWrite || planSubmittingId) return;
    const eligibility = eligibilities[planFormDecisionId];
    if (!eligibility?.can_create_plan) return;
    if (!planForm.plan_name.trim() || !planForm.objective.trim() || !planForm.execution_scope.trim()) {
      setPlanMessage("计划名称、目标与执行范围均为必填");
      return;
    }
    setPlanSubmittingId(planFormDecisionId);
    setPlanMessage("");
    try {
      const metrics = planForm.verification_metrics
        .split(",")
        .map((item) => item.trim())
        .filter((item) => item.length > 0);
      const response = await apiFetch<{ plan?: { id: string; plan_name: string; status: string } }>(
        `${CLOSED_LOOP_API}/decisions/${encodeURIComponent(planFormDecisionId)}/plan`,
        {
          method: "POST",
          body: JSON.stringify({
            plan_name: planForm.plan_name.trim(),
            objective: planForm.objective.trim(),
            execution_scope: planForm.execution_scope,
            priority: planForm.priority,
            expected_result: planForm.expected_result.trim(),
            verification_metrics: metrics,
          }),
        },
      );
      const plan = response?.plan;
      setPlanMessage(
        plan
          ? `已创建待审批执行计划：${plan.plan_name}（状态：${plan.status}）`
          : "已创建待审批执行计划",
      );
      setPlanFormDecisionId(null);
      await loadClosedLoop(brandId ?? null);
    } catch (error) {
      handleApiError(error, setPlanMessage);
    } finally {
      setPlanSubmittingId(null);
    }
  }, [
    brandId,
    canWrite,
    eligibilities,
    handleApiError,
    loadClosedLoop,
    planForm,
    planFormDecisionId,
    planSubmittingId,
  ]);

  // 详情优先：列表行不含变体/版本等细节，选择详情而非列表行，避免变体表与分配表单拿不到数据
  const activeExperiment = detail ?? experiments.find((item) => item.id === selectedId);
  const decisionId = reviewResult?.growth_decision_id || reviewResult?.decision_id;
  const decisionHref = reviewResult?.growth_decision_url || (decisionId ? `/growth-performance?decision_id=${encodeURIComponent(decisionId)}` : "/growth-performance");

  if (forbidden) {
    return (
      <div className="space-y-4" data-testid="experiments-forbidden">
        <h1 className="text-2xl font-bold">增长实验</h1>
        <ErrorState
          message="无访问权限：当前账号无权查看增长实验，请联系管理员开通权限。"
          onRetry={() => { setForbidden(false); void loadExperiments(); }}
        />
      </div>
    );
  }

  return (
    <div className="space-y-6" data-testid="experiments-panel">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold">增长实验</h1>
          <p className="text-sm text-gray-500">管理 A/B 实验、分流分配、统计证据与复盘决策 · 共 {total} 条</p>
        </div>
        <div className="flex items-center gap-2">
          {canWrite && (
            <button
              className="bg-blue-600 text-white px-3 py-2 rounded text-sm"
              data-testid="experiment-create-toggle"
              onClick={() => { setShowCreate((value) => !value); setMessage(""); }}
            >
              {showCreate ? "取消新建" : "新建实验"}
            </button>
          )}
        </div>
      </div>

      {message && <div className="bg-blue-50 text-blue-700 p-3 rounded text-sm" data-testid="experiment-message">{message}</div>}

      <div className="flex items-center gap-3 bg-white p-3 rounded border">
        <label className="text-sm text-gray-600" htmlFor="experiment-status-filter">状态筛选</label>
        <select
          id="experiment-status-filter"
          aria-label="状态筛选"
          className="border rounded px-2 py-1 text-sm"
          value={status}
          data-testid="experiment-status-filter"
          onChange={(event) => { setStatus(event.target.value as StatusFilter); setSelectedId(null); setDetail(null); }}
        >
          <option value="">全部状态</option>
          {Object.entries(STATUS_LABELS).map(([value, label]) => (
            <option key={value} value={value}>{label}</option>
          ))}
        </select>
      </div>

      {showCreate && canWrite && (
        <form
          className="bg-white border rounded p-4 space-y-3"
          data-testid="experiment-create-form"
          onSubmit={(event) => { event.preventDefault(); void submitCreate(); }}
        >
          <h2 className="font-semibold">新建实验</h2>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <label className="text-sm">实验名称
              <input aria-label="实验名称" className="border rounded w-full p-2 mt-1" value={createForm.name} onChange={(e) => setCreateForm({ ...createForm, name: e.target.value })} required />
            </label>
            <label className="text-sm">实验类型
              <input aria-label="实验类型" className="border rounded w-full p-2 mt-1" value={createForm.experiment_type} onChange={(e) => setCreateForm({ ...createForm, experiment_type: e.target.value })} />
            </label>
            <label className="text-sm">关联活动 ID
              <input aria-label="关联活动 ID" className="border rounded w-full p-2 mt-1" value={createForm.campaign_id} onChange={(e) => setCreateForm({ ...createForm, campaign_id: e.target.value })} />
            </label>
            <label className="text-sm">观察窗口（分钟）
              <input aria-label="观察窗口（分钟）" type="number" min="1" className="border rounded w-full p-2 mt-1" value={createForm.observation_window_minutes} onChange={(e) => setCreateForm({ ...createForm, observation_window_minutes: e.target.value })} />
            </label>
            <label className="text-sm">目标样本量
              <input aria-label="目标样本量" type="number" min="1" className="border rounded w-full p-2 mt-1" value={createForm.target_sample_size} onChange={(e) => setCreateForm({ ...createForm, target_sample_size: e.target.value })} />
            </label>
            <label className="text-sm">流量比例
              <input aria-label="流量比例" type="number" step="0.01" min="0" max="1" className="border rounded w-full p-2 mt-1" value={createForm.traffic_fraction} onChange={(e) => setCreateForm({ ...createForm, traffic_fraction: e.target.value })} />
            </label>
          </div>
          <label className="text-sm block">实验目标
            <textarea aria-label="实验目标" className="border rounded w-full p-2 mt-1" value={createForm.objective} onChange={(e) => setCreateForm({ ...createForm, objective: e.target.value })} required />
          </label>
          <label className="text-sm block">实验假设
            <textarea aria-label="实验假设" className="border rounded w-full p-2 mt-1" value={createForm.hypothesis} onChange={(e) => setCreateForm({ ...createForm, hypothesis: e.target.value })} required />
          </label>
          <label className="text-sm block">实验描述
            <textarea aria-label="实验描述" className="border rounded w-full p-2 mt-1" value={createForm.description} onChange={(e) => setCreateForm({ ...createForm, description: e.target.value })} />
          </label>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <label className="text-sm">目标指标（逗号分隔）
              <input aria-label="目标指标" className="border rounded w-full p-2 mt-1" value={createForm.target_metrics} onChange={(e) => setCreateForm({ ...createForm, target_metrics: e.target.value })} />
            </label>
            <label className="text-sm">护栏指标（逗号分隔）
              <input aria-label="护栏指标" className="border rounded w-full p-2 mt-1" value={createForm.guardrail_metrics} onChange={(e) => setCreateForm({ ...createForm, guardrail_metrics: e.target.value })} />
            </label>
          </div>
          <button type="button" onClick={() => void submitCreate()} className="bg-blue-600 text-white px-3 py-2 rounded text-sm" data-testid="experiment-create-submit">保存实验</button>
        </form>
      )}

      {listError ? (
        <div data-testid="experiments-error">
          <ErrorState message={`加载实验失败：${listError}`} onRetry={() => void loadExperiments()} />
        </div>
      ) : loading ? (
        <div data-testid="experiments-loading">
          <LoadingState label="正在加载实验列表" />
        </div>
      ) : experiments.length === 0 ? (
        <div data-testid="experiments-empty">
          <EmptyState label="暂无实验" hint="调整筛选条件，或点击“新建实验”创建第一个实验。" />
        </div>
      ) : (
        <div className="bg-white border rounded overflow-x-auto" data-testid="experiments-list">
          <table className="w-full text-sm">
            <thead className="bg-gray-50 text-left">
              <tr>
                <th className="p-3">实验名称</th>
                <th className="p-3">类型</th>
                <th className="p-3">状态</th>
                <th className="p-3">目标样本量</th>
                <th className="p-3">流量比例</th>
                <th className="p-3">操作</th>
              </tr>
            </thead>
            <tbody>
              {experiments.map((item) => (
                <tr key={item.id} className="border-t" data-testid={`experiment-row-${item.id}`}>
                  <td className="p-3">
                    <div className="font-medium">{item.name}</div>
                    <div className="text-xs text-gray-500 line-clamp-1">{item.objective || "—"}</div>
                  </td>
                  <td className="p-3">{item.experiment_type || "—"}</td>
                  <td className="p-3">
                    <span className="px-2 py-1 bg-gray-100 rounded text-xs" data-testid={`experiment-status-${item.id}`}>
                      {STATUS_LABELS[item.status] || item.status}
                    </span>
                  </td>
                  <td className="p-3">{formatNumber(item.target_sample_size)}</td>
                  <td className="p-3">{formatRate(item.traffic_fraction)}</td>
                  <td className="p-3">
                    <button
                      className="text-blue-600 text-sm"
                      data-testid={`experiment-open-${item.id}`}
                      onClick={() => selectExperiment(item.id)}
                    >
                      查看详情
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

              <div className="bg-white border rounded p-4 space-y-3" data-testid="closed-loop-section">
                <h3 className="font-semibold">决策与执行闭环</h3>
                <p className="text-xs text-gray-500">
                  实验快照 → 人工复核 → 增长决策 → 待审批执行计划 → 执行任务 → 效果复盘。
                  统计显著不等于业务决策；unverified / no_exposure / 证据不足的结果不得创建胜出型执行计划。
                </p>
                {candidatesError && (
                  <ErrorState
                    message={`决策候选加载失败：${candidatesError}`}
                    onRetry={() => void loadClosedLoop(brandId ?? null)}
                  />
                )}
                {candidatesLoading && (
                  <div data-testid="closed-loop-loading">
                    <LoadingState label="正在加载决策候选…" />
                  </div>
                )}
                {!candidatesLoading && !candidatesError && candidates.length === 0 && (
                  <div data-testid="closed-loop-empty">
                    <EmptyState
                      label="暂无来自实验复核的增长决策"
                      hint="在下方完成实验复核并创建增长决策后，这里会显示可进入执行闭环的决策。"
                    />
                  </div>
                )}
                {!candidatesLoading && candidates.length > 0 && (
                  <div className="space-y-2" data-testid="closed-loop-list">
                    {candidates.map((item) => {
                      const eligibility = eligibilities[item.id];
                      const tone = eligibility
                        ? ELIGIBILITY_TONE[eligibility.eligibility] || "bg-gray-100 text-gray-700 border-gray-200"
                        : "bg-gray-100 text-gray-700 border-gray-200";
                      return (
                        <div
                          key={item.id}
                          className="border rounded p-3 text-sm space-y-1"
                          data-testid={`closed-loop-row-${item.id}`}
                        >
                          <div className="flex flex-wrap items-center gap-2 justify-between">
                            <div className="font-medium" data-testid={`closed-loop-label-${item.id}`}>
                              {item.target_label || "—"}
                            </div>
                            <span
                              className={`px-2 py-1 rounded border text-xs ${tone}`}
                              data-testid={`closed-loop-eligibility-${item.id}`}
                            >
                              {eligibility?.eligibility_label || "评估中"}
                            </span>
                          </div>
                          <div className="text-gray-600" data-testid={`closed-loop-decision-${item.id}`}>
                            决策类型：{item.decision_type} · 状态：{item.decision_status} · 置信度：{item.confidence}
                            {" · "}转化采集状态：
                            {CONVERSION_STATE_LABELS[item.conversion_state || ""] || item.conversion_state || "—"}
                          </div>
                          <div className="text-xs text-gray-500">
                            复核结论：{item.review_decision || "—"}
                            {item.evidence_sufficient === false ? " · 证据不足" : ""}
                          </div>
                          {eligibility && eligibility.reasons.length > 0 && (
                            <ul className="text-xs text-gray-600 list-disc ml-5" data-testid={`closed-loop-reasons-${item.id}`}>
                              {eligibility.reasons.map((reason) => (
                                <li key={reason}>{reason}</li>
                              ))}
                            </ul>
                          )}
                          {!eligibility?.can_create_plan && (
                            <div className="text-xs text-red-600" data-testid={`closed-loop-blocked-${item.id}`}>
                              {item.decision_status !== "approved"
                                ? "审批待处理：决策尚未批准，暂不能创建执行计划"
                                : "当前结论不允许创建执行计划"}
                            </div>
                          )}
                          <div className="flex flex-wrap gap-2 items-center">
                            <a
                              className="text-blue-700 underline text-xs"
                              href={`/growth-performance?decision_id=${encodeURIComponent(item.id)}`}
                              data-testid={`closed-loop-open-${item.id}`}
                            >查看增长决策</a>
                            {eligibility?.can_create_plan && canWrite && (
                              <button
                                type="button"
                                className="border rounded px-2 py-1 text-xs"
                                disabled={planSubmittingId !== null}
                                data-testid={`closed-loop-plan-toggle-${item.id}`}
                                onClick={() => {
                                  setPlanMessage("");
                                  setPlanFormDecisionId(item.id);
                                  setPlanForm((prev) => ({
                                    ...prev,
                                    plan_name: `执行：${item.target_label || "实验结论"}`,
                                    objective: item.recommendation || "把实验结论转化为执行任务",
                                  }));
                                }}
                              >创建待审批执行计划</button>
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
                {planMessage && (
                  <div className="bg-blue-50 text-blue-700 p-3 rounded text-sm" data-testid="closed-loop-message">
                    {planMessage}
                  </div>
                )}
                {planFormDecisionId && canWrite && (
                  <form
                    className="border rounded p-3 space-y-2"
                    data-testid="closed-loop-plan-form"
                    onSubmit={(event) => { event.preventDefault(); void submitPlanFromDecision(); }}
                  >
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                      <label className="text-sm">计划名称
                        <input aria-label="计划名称" className="border rounded w-full p-2 mt-1" value={planForm.plan_name} onChange={(e) => setPlanForm({ ...planForm, plan_name: e.target.value })} />
                      </label>
                      <label className="text-sm">执行范围
                        <select aria-label="执行范围" className="border rounded w-full p-2 mt-1" value={planForm.execution_scope} onChange={(e) => setPlanForm({ ...planForm, execution_scope: e.target.value })}>
                          <option value="content">内容</option>
                          <option value="seo">SEO</option>
                          <option value="campaign">活动</option>
                          <option value="distribution">分发</option>
                        </select>
                      </label>
                    </div>
                    <label className="text-sm block">目标
                      <textarea aria-label="计划目标" className="border rounded w-full p-2 mt-1" value={planForm.objective} onChange={(e) => setPlanForm({ ...planForm, objective: e.target.value })} />
                    </label>
                    <label className="text-sm block">预期结果
                      <textarea aria-label="预期结果" className="border rounded w-full p-2 mt-1" value={planForm.expected_result} onChange={(e) => setPlanForm({ ...planForm, expected_result: e.target.value })} />
                    </label>
                    <label className="text-sm block">验证指标（逗号分隔）
                      <input aria-label="验证指标" className="border rounded w-full p-2 mt-1" value={planForm.verification_metrics} onChange={(e) => setPlanForm({ ...planForm, verification_metrics: e.target.value })} />
                    </label>
                    <div className="flex gap-2">
                      <button
                        type="submit"
                        className="bg-blue-600 text-white px-3 py-2 rounded text-sm disabled:opacity-50"
                        disabled={planSubmittingId !== null}
                        data-testid="closed-loop-plan-submit"
                      >{planSubmittingId ? "提交中…" : "创建待审批计划"}</button>
                      <button
                        type="button"
                        className="border rounded px-3 py-2 text-sm"
                        data-testid="closed-loop-plan-cancel"
                        onClick={() => setPlanFormDecisionId(null)}
                      >取消</button>
                    </div>
                  </form>
                )}
              </div>


      {selectedId && (
        <div className="space-y-4" data-testid="experiment-detail">
          {detailLoading && <LoadingState label="正在加载实验详情" />}
          {detailError && (
            <ErrorState message={`实验详情加载失败：${detailError}`} onRetry={() => void loadDetail(selectedId)} />
          )}

          {activeExperiment && !detailLoading && (
            <>
              <div className="bg-white border rounded p-4 space-y-2">
                <div className="flex items-start justify-between">
                  <div>
                    <h2 className="text-xl font-semibold" data-testid="experiment-detail-name">{activeExperiment.name}</h2>
                    <p className="text-sm text-gray-500">ID: {activeExperiment.id} · 品牌: {activeExperiment.brand_id} · 版本: v{activeExperiment.current_version ?? 1}</p>
                  </div>
                  {canWrite && (
                    <button
                      className="border rounded px-3 py-1 text-sm"
                      data-testid="experiment-edit-toggle"
                      onClick={() => setEditing((value) => !value)}
                    >
                      {editing ? "取消编辑" : "编辑实验"}
                    </button>
                  )}
                </div>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-sm" data-testid="experiment-detail-meta">
                  <div>状态：<span data-testid="experiment-detail-status">{STATUS_LABELS[activeExperiment.status] || activeExperiment.status}</span></div>
                  <div>实验类型：{activeExperiment.experiment_type || "—"}</div>
                  <div>目标：<span data-testid="experiment-detail-objective">{activeExperiment.objective || "—"}</span></div>
                  <div>假设：<span data-testid="experiment-detail-hypothesis">{activeExperiment.hypothesis || "—"}</span></div>
                  <div>观察窗口：{formatNumber(activeExperiment.observation_window_minutes)} 分钟</div>
                  <div>目标样本量：{formatNumber(activeExperiment.target_sample_size)}</div>
                  <div>流量比例：{formatRate(activeExperiment.traffic_fraction)}</div>
                  <div>目标指标：{metricList(activeExperiment.target_metrics)}</div>
                  <div>护栏指标：{metricList(activeExperiment.guardrail_metrics)}</div>
                </div>

                {editing && canWrite && (
                  <form
                    className="border-t pt-3 space-y-3"
                    data-testid="experiment-edit-form"
                    onSubmit={(event) => { event.preventDefault(); void submitEdit(); }}
                  >
                    <h3 className="font-semibold">编辑实验</h3>
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                      <label className="text-sm">实验名称
                        <input aria-label="编辑实验名称" className="border rounded w-full p-2 mt-1" value={editForm.name} onChange={(e) => setEditForm({ ...editForm, name: e.target.value })} required />
                      </label>
                      <label className="text-sm">实验类型
                        <input aria-label="编辑实验类型" className="border rounded w-full p-2 mt-1" value={editForm.experiment_type} onChange={(e) => setEditForm({ ...editForm, experiment_type: e.target.value })} />
                      </label>
                    </div>
                    <label className="text-sm block">实验目标
                      <textarea aria-label="编辑实验目标" className="border rounded w-full p-2 mt-1" value={editForm.objective} onChange={(e) => setEditForm({ ...editForm, objective: e.target.value })} required />
                    </label>
                    <label className="text-sm block">实验假设
                      <textarea aria-label="编辑实验假设" className="border rounded w-full p-2 mt-1" value={editForm.hypothesis} onChange={(e) => setEditForm({ ...editForm, hypothesis: e.target.value })} required />
                    </label>
                    <label className="text-sm block">实验描述
                      <textarea aria-label="编辑实验描述" className="border rounded w-full p-2 mt-1" value={editForm.description} onChange={(e) => setEditForm({ ...editForm, description: e.target.value })} />
                    </label>
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                      <label className="text-sm">目标样本量
                        <input aria-label="编辑目标样本量" type="number" className="border rounded w-full p-2 mt-1" value={editForm.target_sample_size} onChange={(e) => setEditForm({ ...editForm, target_sample_size: e.target.value })} />
                      </label>
                      <label className="text-sm">流量比例
                        <input aria-label="编辑流量比例" type="number" step="0.01" className="border rounded w-full p-2 mt-1" value={editForm.traffic_fraction} onChange={(e) => setEditForm({ ...editForm, traffic_fraction: e.target.value })} />
                      </label>
                      <label className="text-sm">目标指标
                        <input aria-label="编辑目标指标" className="border rounded w-full p-2 mt-1" value={editForm.target_metrics} onChange={(e) => setEditForm({ ...editForm, target_metrics: e.target.value })} />
                      </label>
                      <label className="text-sm">护栏指标
                        <input aria-label="编辑护栏指标" className="border rounded w-full p-2 mt-1" value={editForm.guardrail_metrics} onChange={(e) => setEditForm({ ...editForm, guardrail_metrics: e.target.value })} />
                      </label>
                    </div>
                    <button type="button" onClick={() => void submitEdit()} className="bg-blue-600 text-white px-3 py-2 rounded text-sm" data-testid="experiment-edit-submit">保存修改</button>
                  </form>
                )}
              </div>

              {canWrite && (
                <div className="bg-white border rounded p-4 flex flex-wrap gap-2 items-center" data-testid="experiment-actions">
                  <span className="text-sm text-gray-600 mr-2">实验操作</span>
                  <button className="border rounded px-3 py-1 text-sm" data-testid="experiment-validate" onClick={() => void runAction("validate")}>校验实验</button>
                  <button className="border rounded px-3 py-1 text-sm" data-testid="experiment-start" onClick={() => void runAction("start")}>启动实验</button>
                  <button className="border rounded px-3 py-1 text-sm" data-testid="experiment-pause" onClick={() => void runAction("pause")}>暂停实验</button>
                  <button className="border rounded px-3 py-1 text-sm" data-testid="experiment-resume" onClick={() => void runAction("resume")}>恢复实验</button>
                  <button className="border rounded px-3 py-1 text-sm" data-testid="experiment-complete" onClick={() => void runAction("complete")}>完成实验</button>
                  {validation && <span className="text-sm text-green-700" data-testid="experiment-validation-message">{validation}</span>}
                </div>
              )}

              <div className="bg-white border rounded p-4 space-y-3" data-testid="variant-section">
                <h3 className="font-semibold">变体管理</h3>
                <div className="text-xs text-gray-500" data-testid="variant-weight-total">
                  权重合计：{(activeExperiment.variants || []).reduce((sum, item) => sum + Number(item.weight || 0), 0)}
                </div>
                {activeExperiment.variants && activeExperiment.variants.length > 0 ? (
                  <table className="w-full text-sm">
                    <thead className="bg-gray-50 text-left">
                      <tr><th className="p-2">变体</th><th className="p-2">权重</th><th className="p-2">对照组</th><th className="p-2">操作</th></tr>
                    </thead>
                    <tbody>
                      {activeExperiment.variants.map((variant) => (
                        <tr key={variant.id} className="border-t" data-testid={`variant-row-${variant.id}`}>
                          <td className="p-2">{variant.name}</td>
                          <td className="p-2">{formatNumber(variant.weight)}%</td>
                          <td className="p-2" data-testid={`variant-control-${variant.id}`}>{variant.is_control ? "是对照组" : "实验组"}</td>
                          <td className="p-2">
                            {canWrite && (
                              <button
                                className="text-blue-600 text-sm"
                                data-testid={`variant-edit-${variant.id}`}
                                onClick={() => {
                                  setEditingVariantId(variant.id);
                                  setVariantForm({
                                    name: variant.name || "",
                                    description: variant.description || "",
                                    is_control: Boolean(variant.is_control),
                                    weight: String(variant.weight ?? 0),
                                  });
                                }}
                              >编辑变体</button>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                ) : (
                  <EmptyState label="暂无变体" hint="添加对照组与实验组后再进行校验。" />
                )}
                {canWrite && (
                  <form
                    className="border-t pt-3 grid grid-cols-1 md:grid-cols-4 gap-2 items-end"
                    data-testid="variant-form"
                    onSubmit={(event) => { event.preventDefault(); void submitVariant(); }}
                  >
                    <label className="text-sm">变体名称
                      <input aria-label="变体名称" className="border rounded w-full p-2 mt-1" value={variantForm.name} onChange={(e) => setVariantForm({ ...variantForm, name: e.target.value })} required />
                    </label>
                    <label className="text-sm">权重（%）
                      <input aria-label="变体权重" type="number" min="0" max="100" className="border rounded w-full p-2 mt-1" value={variantForm.weight} onChange={(e) => setVariantForm({ ...variantForm, weight: e.target.value })} />
                    </label>
                    <label className="text-sm flex items-center gap-2 mb-2">
                      <input aria-label="设为对照组" type="checkbox" checked={variantForm.is_control} onChange={(e) => setVariantForm({ ...variantForm, is_control: e.target.checked })} />
                      设为对照组
                    </label>
                    <button type="submit" className="bg-blue-600 text-white px-3 py-2 rounded text-sm mb-1" data-testid="variant-submit">
                      {editingVariantId ? "保存变体" : "添加变体"}
                    </button>
                  </form>
                )}
              </div>

              <div className="bg-white border rounded p-4 space-y-3" data-testid="assignment-section">
                <h3 className="font-semibold">分流分配</h3>
                {canWrite && (
                  <form
                    className="grid grid-cols-1 md:grid-cols-3 gap-2 items-end"
                    data-testid="assignment-form"
                    onSubmit={(event) => { event.preventDefault(); void submitAssignment(); }}
                  >
                    <label className="text-sm">访客 ID
                      <input aria-label="访客 ID" className="border rounded w-full p-2 mt-1" value={assignForm.visitor_id} onChange={(e) => setAssignForm({ visitor_id: e.target.value })} required />
                    </label>
                    {/* 变体只能由服务端稳定分组决定，不提供手工指定入口，避免污染 A/B 随机分配 */}
                    <p className="text-xs text-gray-500">实验分组由服务端按实验盐值、访客 ID 与变体权重稳定计算，不支持手工指定变体。</p>
                    <button type="submit" className="bg-blue-600 text-white px-3 py-2 rounded text-sm" data-testid="assignment-submit">分配访客</button>
                  </form>
                )}
                {assignments.length === 0 ? (
                  <EmptyState label="暂无分配记录" hint="实验开始分流后，分配记录会显示在这里。" />
                ) : (
                  <div className="overflow-x-auto" data-testid="assignment-list">
                    <table className="w-full text-sm">
                      <thead className="bg-gray-50 text-left">
                        <tr><th className="p-2">访客</th><th className="p-2">变体</th><th className="p-2">状态</th><th className="p-2">分配时间</th></tr>
                      </thead>
                      <tbody>
                        {assignments.map((assignment) => (
                          <tr key={assignment.id} className="border-t" data-testid={`assignment-row-${assignment.id}`}>
                            <td className="p-2">{assignment.visitor_id || "—"}</td>
                            <td className="p-2">{assignment.variant_name || assignment.variant_id || "—"}</td>
                            <td className="p-2">{ASSIGNMENT_STATUS_LABELS[assignment.status || "assigned"] || assignment.status || "assigned"}</td>
                            <td className="p-2">{assignment.assigned_at || "—"}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              <div className="bg-white border rounded p-4 space-y-3" data-testid="analytics-section">
                <div className="flex items-center justify-between">
                  <h3 className="font-semibold">曝光 / 转化分析</h3>
                  {analytics && <span className="text-xs text-gray-500" data-testid="analytics-generated-at">生成时间：{analytics.generated_at}</span>}
                </div>
                {analyticsError && <ErrorState message={`分析数据加载失败：${analyticsError}`} onRetry={() => void loadDetail(selectedId)} />}
                {!analytics && !analyticsError && <LoadingState label="正在加载分析数据" />}
                {analytics && (
                  <>
                    <div className="grid grid-cols-2 md:grid-cols-4 gap-3" data-testid="analytics-metrics">
                      <MetricCard label="分配访客" value={metricNumber(analytics.overall?.assigned_visitors)} />
                      <MetricCard label="曝光访客" value={metricNumber(analytics.overall?.exposed_visitors)} />
                      <MetricCard label="转化访客" value={metricNumber(analytics.overall?.converted_visitors)} />
                      <MetricCard label="整体转化率" value={metricRate(analytics.overall?.conversion_rate)} />
                    </div>
                    <div className="text-xs text-gray-500" data-testid="analytics-data-quality">
                      数据质量：{analytics.data_quality?.status || "unknown"}
                      {analytics.data_quality?.reasons?.length ? ` · ${analytics.data_quality.reasons.join("、")}` : ""}
                    </div>

                    {(!analytics.data_quality || analytics.data_quality.status !== "sufficient" || !analytics.evidence?.sufficient) && (
                      <div data-testid="insufficient-data">
                        <EmptyState
                          label="样本不足，暂不输出统计结论"
                          hint={(analytics.evidence?.reasons?.length ? analytics.evidence.reasons : analytics.data_quality?.reasons || ["继续积累样本后重新生成分析"]).join("、")}
                        />
                      </div>
                    )}

                    <div className="overflow-x-auto" data-testid="variant-comparison">
                      <table className="w-full text-sm">
                        <thead className="bg-gray-50 text-left">
                          <tr>
                            <th className="p-2">变体</th><th className="p-2">分组</th><th className="p-2">分配</th><th className="p-2">曝光</th>
                            <th className="p-2">转化</th><th className="p-2">转化率</th><th className="p-2">绝对差</th><th className="p-2">相对提升</th>
                            <th className="p-2">95% 置信区间</th><th className="p-2">p 值</th>
                          </tr>
                        </thead>
                        <tbody>
                          {(analytics.variants || []).map((variant) => (
                            <tr key={variant.variant_id} className="border-t" data-testid={`analytics-variant-${variant.variant_id}`}>
                              <td className="p-2">{variant.name}</td>
                              <td className="p-2">{variant.is_control ? "对照组" : "实验组"}</td>
                              <td className="p-2">{formatNumber(variant.assigned_visitors)}</td>
                              <td className="p-2">{formatNumber(variant.exposed_visitors)}</td>
                              <td className="p-2">{formatNumber(variant.converted_visitors)}</td>
                              <td className="p-2" data-testid={`analytics-rate-${variant.variant_id}`}>{variant.conversion_rate === null || variant.conversion_rate === undefined ? "未采集" : formatRate(variant.conversion_rate)}</td>
                              <td className="p-2">{formatRate(variant.absolute_difference)}</td>
                              <td className="p-2">{formatRate(variant.relative_lift)}</td>
                              <td className="p-2">{formatCI(variant.confidence_interval_95)}</td>
                              <td className="p-2">{variant.p_value ?? "—"}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>

                    <div className="border rounded p-3" data-testid="evidence-panel">
                      <h4 className="font-semibold text-sm">证据完整度</h4>
                      <div className="text-sm mt-1" data-testid="evidence-sufficient">
                        证据状态：{analytics.evidence?.sufficient ? "充分" : "不足"}
                      </div>
                      <div className="text-sm">优胜变体：{analytics.evidence?.winner || "—"}</div>
                      <div className="text-sm" data-testid="evidence-conclusion">结论：{analytics.evidence?.conclusion || "—"}</div>
                      {analytics.evidence?.reasons?.length ? (
                        <ul className="text-xs text-gray-600 list-disc ml-5" data-testid="evidence-reasons">
                          {analytics.evidence.reasons.map((reason) => <li key={reason}>{reason}</li>)}
                        </ul>
                      ) : null}
                    </div>

                    <div className="border rounded p-3" data-testid="anomaly-list">
                      <h4 className="font-semibold text-sm">异常检测</h4>
                      {(analytics.anomalies || []).length === 0 ? (
                        <p className="text-xs text-gray-500" data-testid="anomaly-empty">未发现异常</p>
                      ) : (
                        <ul className="space-y-1 mt-1">
                          {analytics.anomalies?.map((anomaly, index) => (
                            <li key={`${anomaly.code}-${index}`} className="text-sm" data-testid="anomaly-item">
                              <span className="font-medium">[{anomaly.severity}]</span> {anomaly.code}：{anomaly.message}
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  </>
                )}
              </div>

              <ExperimentMonitoringPanel
                brandId={brandId ?? null}
                experimentId={selectedId}
                canWrite={canWrite}
              />

              <ExperimentPolicyPanel
                brandId={brandId ?? null}
                canWrite={canWrite}
                canApprove={payloadCanAction("approve_monitoring_policy")}
              />

              <ExperimentGovernancePanel
                brandId={brandId ?? null}
                canWrite={canWrite}
                canApprove={payloadCanAction("approve_monitoring_policy")}
              />

              <ExperimentImplementationPanel
                brandId={brandId ?? null}
                canWrite={canWrite}
                canApprove={payloadCanAction("approve_monitoring_policy")}
              />

              <div className="bg-white border rounded p-4 space-y-3" data-testid="result-section">
                <h3 className="font-semibold">结果快照</h3>
                {resultsError && <ErrorState message={`结果快照加载失败：${resultsError}`} onRetry={() => void loadDetail(selectedId)} />}
                {results.length === 0 && !resultsError ? (
                  <EmptyState label="暂无结果快照" hint="实验完成后可生成复盘快照。" />
                ) : (
                  <div className="space-y-2" data-testid="result-list">
                    {results.map((snapshot) => (
                      <div key={snapshot.id} className="border rounded p-3 text-sm" data-testid={`result-row-${snapshot.id}`}>
                        <div className="flex items-center justify-between">
                          <div className="font-medium">v{snapshot.version} · {snapshot.status}</div>
                          <button
                            className="text-blue-600 text-sm"
                            data-testid={`result-review-${snapshot.id}`}
                            onClick={() => setReviewForm((prev) => ({ ...prev, result_id: snapshot.id }))}
                          >复核此快照</button>
                        </div>
                        <div className="text-gray-600 mt-1" data-testid={`result-conclusion-${snapshot.id}`}>结论：{snapshot.conclusion || "—"}</div>
                        <div className="text-gray-600" data-testid={`result-recommendation-${snapshot.id}`}>建议：{snapshot.recommendation || "—"}</div>
                        {snapshot.limitations?.length ? (
                          <div className="text-xs text-gray-500">局限：{snapshot.limitations.join("、")}</div>
                        ) : null}
                        <div className="text-xs text-gray-500">数据质量：{snapshot.data_quality?.status || "—"} · {snapshot.created_at}</div>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {canWrite && (
                <form
                  className="bg-white border rounded p-4 space-y-3"
                  data-testid="review-form"
                  onSubmit={(event) => { event.preventDefault(); void submitReview(); }}
                >
                  <h3 className="font-semibold">实验复核</h3>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                    <label className="text-sm">复核决策
                      <select aria-label="复核决策" className="border rounded w-full p-2 mt-1" value={reviewForm.decision} onChange={(e) => setReviewForm({ ...reviewForm, decision: e.target.value })}>
                        <option value="adopt">采纳</option>
                        <option value="reject">不采纳</option>
                        <option value="continue">继续观察</option>
                        <option value="inconclusive">证据不足</option>
                      </select>
                    </label>
                    <label className="text-sm">关联结果快照
                      <select aria-label="关联结果快照" className="border rounded w-full p-2 mt-1" value={reviewForm.result_id} onChange={(e) => setReviewForm({ ...reviewForm, result_id: e.target.value })}>
                        <option value="">不关联</option>
                        {results.map((snapshot) => (
                          <option key={snapshot.id} value={snapshot.id}>v{snapshot.version} · {snapshot.status}</option>
                        ))}
                      </select>
                    </label>
                  </div>
                  <label className="text-sm block">复核说明
                    <textarea aria-label="复核说明" className="border rounded w-full p-2 mt-1" value={reviewForm.note} onChange={(e) => setReviewForm({ ...reviewForm, note: e.target.value })} />
                  </label>
                  <label className="text-sm flex items-center gap-2">
                    <input aria-label="创建增长决策" type="checkbox" checked={reviewForm.create_growth_decision} onChange={(e) => setReviewForm({ ...reviewForm, create_growth_decision: e.target.checked })} />
                    同时创建增长决策
                  </label>
                  <button type="submit" className="bg-blue-600 text-white px-3 py-2 rounded text-sm" data-testid="review-submit">提交复核</button>
                  {reviewResult && (
                    <div className="border rounded p-3 bg-green-50 text-sm" data-testid="review-result">
                      <div>复核已提交：{reviewResult.decision || "已记录"}</div>
                      <a
                        className="text-blue-700 underline"
                        href={decisionHref}
                        data-testid="growth-decision-link"
                      >查看增长决策</a>
                    </div>
                  )}
                </form>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}
