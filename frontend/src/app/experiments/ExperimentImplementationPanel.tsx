"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { apiFetch } from "@/lib/api";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";

const BASE = "/api/v1/growth-experiment-monitoring/implementation-verification";
const GOVERNANCE_BASE = "/api/v1/growth-experiment-monitoring/governance";

type Dict = Record<string, unknown>;

interface ImplementationRecord {
  id: string;
  brand_id: string;
  recommendation_id: string;
  implementation_code: string;
  description: string;
  owner_actor: string;
  created_by: string;
  created_at: string;
  policy_id?: string | null;
  before_policy_version_id?: string | null;
  before_version?: number | null;
  after_policy_version_id?: string | null;
  after_version?: number | null;
  publish_audit_id?: string | null;
  effective_from?: string | null;
  status: string;
  evidence_status: string;
  notes?: string;
  allowed_transitions?: string[];
  evidence_check?: Dict | null;
  verification_count?: number;
  audit_history?: Dict[];
  verification_history?: VerificationRecord[];
}

interface VerificationRecord {
  id: string;
  implementation_id: string;
  before_window?: Dict;
  after_window?: Dict;
  before_policy_version?: Dict;
  after_policy_version?: Dict;
  conclusion: string;
  data_sufficiency: string;
  comparison_status: string;
  metrics?: Dict;
  sample_sizes?: Dict;
  cohort_info?: Dict;
  numerator_denominator?: Dict;
  missing_evidence?: string[];
  limitations?: string[];
  definitions?: Dict;
  evidence_hash?: string;
  executed_by?: string;
  executed_at?: string;
  human_review_status?: string;
  reviewer?: string | null;
  reviewed_at?: string | null;
  review_note?: string | null;
  is_final_conclusion?: boolean;
  final_conclusion?: string | null;
  causality_disclaimer?: string;
}

const OBSERVATIONAL_DISCLAIMER =
  "观察性结论免责声明：复验仅描述观察到的关联与时间变化，不得解释为策略变化导致异常数量变化；" +
  "异常数量减少不直接代表策略有效，数据缺失或巡检失败不解释为风险下降；未反馈异常不计入误报率分母。" +
  "未经人工复核的结果不是最终结论，复验结果不会自动修改 M32 建议状态或 M31 策略状态。";

const CONCLUSION_LABEL: Record<string, string> = {
  observed_improvement: "观察到改善（观察性）",
  no_observed_improvement: "未观察到改善（观察性）",
  observed_regression: "观察到回退（观察性）",
  inconclusive: "结论不确定",
  insufficient_data: "数据不足",
};

const STATUS_LABEL: Record<string, string> = {
  planned: "已计划",
  awaiting_policy_release: "待策略发布关联",
  awaiting_verification: "待效果复验",
  verified: "已验证",
  insufficient_evidence: "证据不足",
  rejected: "已拒绝",
  cancelled: "已取消",
};

const EVIDENCE_LABEL: Record<string, string> = {
  incomplete: "证据不完整",
  complete: "证据完整",
  insufficient_evidence: "证据不足",
};

function newKey(): string {
  return `m33-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

function isRecord(value: unknown): value is Dict {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function asDict(value: unknown): Dict {
  return isRecord(value) ? value : {};
}

function toItems(value: unknown): Dict[] {
  if (!isRecord(value) || !Array.isArray(value.items)) return [];
  return value.items.filter(isRecord);
}

function fmt(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "number") return String(Math.round(value * 10000) / 10000);
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function shortId(value: unknown): string {
  if (typeof value !== "string" || !value) return "—";
  return value.length > 14 ? `${value.slice(0, 8)}…${value.slice(-4)}` : value;
}

function asDateInput(value: string): string {
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return "";
  return d.toISOString().slice(0, 16);
}

interface Props {
  brandId: string | null;
  canWrite: boolean;
  canApprove: boolean;
}

export default function ExperimentImplementationPanel({ brandId, canWrite, canApprove }: Props) {
  const [items, setItems] = useState<ImplementationRecord[]>([]);
  const [recommendations, setRecommendations] = useState<Dict[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<ImplementationRecord | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [createForm, setCreateForm] = useState({ recommendation_id: "", implementation_code: "", description: "" });
  const [linkForm, setLinkForm] = useState({ policy_id: "", before_policy_version_id: "", after_policy_version_id: "", publish_audit_id: "" });
  const [windowForm, setWindowForm] = useState({ before_start: "", before_end: "", after_start: "", after_end: "", anomaly_type: "" });
  const [reviewNotes, setReviewNotes] = useState<Record<string, string>>({});
  const submittingRef = useRef(false);
  const requestSeq = useRef(0);

  const clearAll = useCallback(() => {
    setItems([]);
    setRecommendations([]);
    setSelectedId(null);
    setDetail(null);
    setLoading(false);
    setError(null);
    setActionError(null);
    setActionMessage(null);
    setSubmitting(false);
    setCreateForm({ recommendation_id: "", implementation_code: "", description: "" });
    setLinkForm({ policy_id: "", before_policy_version_id: "", after_policy_version_id: "", publish_audit_id: "" });
    setWindowForm({ before_start: "", before_end: "", after_start: "", after_end: "", anomaly_type: "" });
    setReviewNotes({});
  }, []);

  const loadList = useCallback(async (targetBrand: string, seq: number) => {
    setLoading(true);
    setError(null);
    try {
      const [implRes, recRes] = await Promise.all([
        apiFetch<Dict>(`${BASE}/implementations?brand_id=${encodeURIComponent(targetBrand)}`),
        apiFetch<Dict>(`${GOVERNANCE_BASE}/recommendations?brand_id=${encodeURIComponent(targetBrand)}&status=accepted`).catch(() => ({})),
      ]);
      if (seq !== requestSeq.current) return;
      setItems(toItems(implRes) as unknown as ImplementationRecord[]);
      setRecommendations(toItems(recRes));
    } catch (e) {
      if (seq !== requestSeq.current) return;
      setError(e instanceof Error ? e.message : "实施追踪加载失败");
    } finally {
      if (seq === requestSeq.current) setLoading(false);
    }
  }, []);

  const loadDetail = useCallback(async (id: string, seq: number) => {
    try {
      const data = await apiFetch<Dict>(`${BASE}/implementations/${id}`);
      if (seq !== requestSeq.current) return;
      if (isRecord(data)) setDetail(data as unknown as ImplementationRecord);
    } catch (e) {
      if (seq !== requestSeq.current) return;
      setError(e instanceof Error ? e.message : "详情加载失败");
    }
  }, []);

  useEffect(() => {
    clearAll();
    requestSeq.current += 1;
    const seq = requestSeq.current;
    if (brandId) void loadList(brandId, seq);
    return () => {
      requestSeq.current += 1;
    };
  }, [brandId, clearAll, loadList]);

  useEffect(() => {
    if (!brandId || !selectedId) return;
    requestSeq.current += 1;
    void loadDetail(selectedId, requestSeq.current);
  }, [brandId, selectedId, loadDetail]);

  const runWrite = async (path: string, body: Dict, confirmText: string, onSuccess: (data: Dict) => void) => {
    if (submittingRef.current) return;
    if (!window.confirm(confirmText)) return;
    submittingRef.current = true;
    setSubmitting(true);
    setActionError(null);
    setActionMessage(null);
    try {
      const data = await apiFetch<Dict>(path, {
        method: "POST",
        headers: { "Content-Type": "application/json", "Idempotency-Key": newKey() },
        body: JSON.stringify(body),
      });
      onSuccess(isRecord(data) ? data : {});
      setActionMessage("操作完成，已记录审计证据。");
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "提交失败");
    } finally {
      submittingRef.current = false;
      setSubmitting(false);
    }
  };

  const handleCreate = () => {
    if (!brandId) return;
    void runWrite(
      `${BASE}/implementations`,
      { brand_id: brandId, ...createForm },
      "确认创建治理建议实施记录？实施人将取自服务端身份。",
      (data) => {
        setCreateForm({ recommendation_id: "", implementation_code: "", description: "" });
        if (typeof data.id === "string") {
          setSelectedId(data.id);
          void loadList(brandId, requestSeq.current);
        }
      },
    );
  };

  const handleLink = () => {
    if (!selectedId) return;
    void runWrite(
      `${BASE}/implementations/${selectedId}/policy-link`,
      {
        policy_id: linkForm.policy_id,
        before_policy_version_id: linkForm.before_policy_version_id,
        after_policy_version_id: linkForm.after_policy_version_id,
        ...(linkForm.publish_audit_id ? { publish_audit_id: linkForm.publish_audit_id } : {}),
        note: "仅只读关联 M31 既有流程已发布版本",
      },
      "确认只读关联 M31 策略版本？本操作不会创建、审批或发布任何策略。",
      () => {
        setLinkForm({ policy_id: "", before_policy_version_id: "", after_policy_version_id: "", publish_audit_id: "" });
        void loadDetail(selectedId, requestSeq.current);
      },
    );
  };

  const handleTransition = (status: string) => {
    if (!selectedId) return;
    void runWrite(
      `${BASE}/implementations/${selectedId}/status`,
      { status, note: `人工将实施记录状态变更为 ${status}` },
      `确认将实施记录状态变更为 ${STATUS_LABEL[status] ?? status}？`,
      () => loadDetail(selectedId, requestSeq.current),
    );
  };

  const handleVerification = () => {
    if (!selectedId) return;
    void runWrite(
      `${BASE}/implementations/${selectedId}/verifications`,
      {
        before_window_start: windowForm.before_start,
        before_window_end: windowForm.before_end,
        after_window_start: windowForm.after_start,
        after_window_end: windowForm.after_end,
        ...(windowForm.anomaly_type ? { anomaly_type: windowForm.anomaly_type } : {}),
      },
      "确认按当前窗口执行实施前后效果复验？将生成不可变快照，不会覆盖历史结果。",
      () => loadDetail(selectedId, requestSeq.current),
    );
  };

  const handleReview = (verificationId: string, decision: "confirm" | "reject") => {
    if (!selectedId) return;
    void runWrite(
      `${BASE}/verifications/${verificationId}/review`,
      { decision, note: reviewNotes[verificationId] || `人工${decision === "confirm" ? "确认" : "驳回"}复验结论` },
      `确认${decision === "confirm" ? "复核确认" : "驳回"}该复验结论？复核身份取自服务端。`,
      () => loadDetail(selectedId, requestSeq.current),
    );
  };

  const evidenceCheck = isRecord(detail?.evidence_check) ? detail?.evidence_check : null;
  const verifications = Array.isArray(detail?.verification_history)
    ? (detail?.verification_history as VerificationRecord[])
    : [];
  const effectiveFrom = detail?.effective_from ? asDateInput(String(detail.effective_from)) : "";

  const applySuggestedWindows = () => {
    if (!effectiveFrom) return;
    const eff = new Date(effectiveFrom);
    const beforeEnd = new Date(eff.getTime() - 60_000);
    const beforeStart = new Date(beforeEnd.getTime() - 7 * 86400_000);
    const afterEnd = new Date(eff.getTime() + 7 * 86400_000);
    const afterStart = new Date(eff.getTime() + 60_000);
    setWindowForm((prev) => ({
      ...prev,
      before_start: beforeStart.toISOString().slice(0, 16),
      before_end: beforeEnd.toISOString().slice(0, 16),
      after_start: afterStart.toISOString().slice(0, 16),
      after_end: afterEnd.toISOString().slice(0, 16),
    }));
  };

  return (
    <section className="bg-white border rounded p-4 space-y-4" data-testid="implementation-verification-panel">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h3 className="font-semibold">治理建议实施追踪与效果复验</h3>
          <p className="text-xs text-gray-500 mt-1">
            M32 优化建议 → 人工接受 → M31 策略发布 → 实施证据登记 → 实施前后复验 → 人工复核结论
          </p>
        </div>
        <span className="text-xs px-2 py-1 rounded bg-amber-50 text-amber-800 border border-amber-200">
          仅观察性结论 · M31 只读关联
        </span>
      </div>

      <div className="text-xs bg-gray-50 border rounded p-3 text-gray-700" data-testid="observational-disclaimer">
        {OBSERVATIONAL_DISCLAIMER}
      </div>

      {!brandId ? (
        <EmptyState label="请先选择品牌" hint="切换品牌后将加载该品牌的实施追踪与复验证据。" />
      ) : loading ? (
        <LoadingState label="正在加载实施追踪数据…" />
      ) : error ? (
        <ErrorState message={error} onRetry={() => void loadList(brandId, requestSeq.current)} />
      ) : (
        <div className="space-y-4">
          {actionError && (
            <div className="text-sm text-red-700 bg-red-50 border border-red-200 rounded p-2" data-testid="m33-action-error">
              {actionError}
            </div>
          )}
          {actionMessage && (
            <div className="text-sm text-green-700 bg-green-50 border border-green-200 rounded p-2" data-testid="m33-action-success">
              {actionMessage}
            </div>
          )}

          {canWrite && (
            <div className="border rounded p-3 space-y-2 bg-slate-50" data-testid="m33-create-form">
              <h4 className="font-medium text-sm">登记实施记录</h4>
              <p className="text-xs text-gray-500">仅已接受（accepted）的 M32 治理建议可登记；实施人由服务端 AuthContext 决定，不接受客户端指定。</p>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
                <select
                  className="border rounded p-2 text-sm"
                  aria-label="关联已接受建议"
                  value={createForm.recommendation_id}
                  onChange={(e) => setCreateForm((p) => ({ ...p, recommendation_id: e.target.value }))}
                >
                  <option value="">选择已接受建议</option>
                  {recommendations.map((rec) => (
                    <option key={String(rec.id)} value={String(rec.id)}>
                      {String(rec.title ?? rec.id)}
                    </option>
                  ))}
                </select>
                <input
                  className="border rounded p-2 text-sm"
                  placeholder="实施记录编号，如 IMPL-2026-001"
                  aria-label="实施记录编号"
                  value={createForm.implementation_code}
                  onChange={(e) => setCreateForm((p) => ({ ...p, implementation_code: e.target.value }))}
                />
                <input
                  className="border rounded p-2 text-sm"
                  placeholder="实施说明"
                  aria-label="实施说明"
                  value={createForm.description}
                  onChange={(e) => setCreateForm((p) => ({ ...p, description: e.target.value }))}
                />
              </div>
              <button
                type="button"
                disabled={submitting || !createForm.recommendation_id || !createForm.implementation_code || !createForm.description}
                onClick={handleCreate}
                className="px-3 py-1.5 text-sm rounded bg-blue-600 text-white disabled:opacity-50"
                data-testid="m33-create-submit"
              >
                {submitting ? "提交中…" : "创建实施记录"}
              </button>
            </div>
          )}

          {items.length === 0 ? (
            <EmptyState label="暂无治理建议实施记录" hint="M32 建议被人工接受后，可在此登记实施证据并关联 M31 已发布版本。" />
          ) : (
            <div className="space-y-2" data-testid="m33-implementation-list">
              {items.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setSelectedId(item.id)}
                  className={`w-full text-left border rounded p-3 text-sm ${selectedId === item.id ? "border-blue-500 bg-blue-50" : "hover:bg-gray-50"}`}
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium">{item.implementation_code}</span>
                    <span className="text-xs px-2 py-0.5 rounded bg-gray-100">{STATUS_LABEL[item.status] ?? item.status}</span>
                    <span className={`text-xs px-2 py-0.5 rounded ${item.evidence_status === "complete" ? "bg-green-100 text-green-800" : "bg-amber-100 text-amber-800"}`}>
                      {EVIDENCE_LABEL[item.evidence_status] ?? item.evidence_status}
                    </span>
                    <span className="text-xs text-gray-500">复验 {item.verification_count ?? 0} 次</span>
                  </div>
                  <div className="text-xs text-gray-600 mt-1">{item.description}</div>
                  <div className="text-xs text-gray-500 mt-1">
                    实施人 {item.owner_actor} · 创建人 {item.created_by} · 策略生效 {fmt(item.effective_from)}
                  </div>
                </button>
              ))}
            </div>
          )}

          {detail && (
            <div className="border-t pt-4 space-y-4" data-testid="m33-implementation-detail">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h4 className="font-medium">实施记录详情：{detail.implementation_code}</h4>
                <div className="flex flex-wrap gap-1">
                  {(detail.allowed_transitions ?? []).filter((s) => !["verified"].includes(s)).map((s) => (
                    <button
                      key={s}
                      type="button"
                      disabled={!canWrite || submitting}
                      onClick={() => handleTransition(s)}
                      className="text-xs px-2 py-1 border rounded hover:bg-gray-100 disabled:opacity-50"
                    >
                      {STATUS_LABEL[s] ?? s}
                    </button>
                  ))}
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-2 text-xs bg-gray-50 rounded p-3" data-testid="m33-policy-link-info">
                <div>策略 ID：{fmt(detail.policy_id)}</div>
                <div>实施前版本：{fmt(detail.before_version)}（{shortId(detail.before_policy_version_id)}）</div>
                <div>实施后版本：{fmt(detail.after_version)}（{shortId(detail.after_policy_version_id)}）</div>
                <div>M31 发布审计：{shortId(detail.publish_audit_id)}</div>
                <div>策略生效时间：{fmt(detail.effective_from)}</div>
                <div>证据完整性：{EVIDENCE_LABEL[detail.evidence_status] ?? detail.evidence_status}</div>
              </div>

              {evidenceCheck && (
                <div className="text-xs border rounded p-3 space-y-1" data-testid="m33-evidence-check">
                  <div className="font-medium">M31 只读证据校验</div>
                  <div>
                    {Object.entries(evidenceCheck.checks ?? {}).map(([k, v]) => (
                      <span key={k} className={`inline-block mr-2 mb-1 px-1.5 py-0.5 rounded ${v ? "bg-green-100 text-green-800" : "bg-red-100 text-red-800"}`}>
                        {k}: {v ? "通过" : "未通过"}
                      </span>
                    ))}
                  </div>
                  {Array.isArray(evidenceCheck.missing_evidence) && evidenceCheck.missing_evidence.length > 0 && (
                    <div className="text-red-700" data-testid="m33-missing-evidence">
                      缺失/不一致证据：{evidenceCheck.missing_evidence.join(", ")}
                    </div>
                  )}
                </div>
              )}

              {canWrite && detail.status === "planned" && (
                <div className="border rounded p-3 space-y-2 bg-slate-50" data-testid="m33-link-form">
                  <h5 className="font-medium text-sm">关联 M31 已发布策略版本（只读）</h5>
                  <p className="text-xs text-gray-500">
                    请在 M31 既有流程完成版本预览、审批与发布后，填写对应 ID 进行只读关联；本界面不提供策略创建、审批、发布或回滚操作。
                  </p>
                  <div className="grid grid-cols-1 md:grid-cols-4 gap-2">
                    <input className="border rounded p-2 text-xs" aria-label="M31 策略 ID" placeholder="policy_id" value={linkForm.policy_id} onChange={(e) => setLinkForm((p) => ({ ...p, policy_id: e.target.value }))} />
                    <input className="border rounded p-2 text-xs" aria-label="实施前策略版本 ID" placeholder="before_version_id" value={linkForm.before_policy_version_id} onChange={(e) => setLinkForm((p) => ({ ...p, before_policy_version_id: e.target.value }))} />
                    <input className="border rounded p-2 text-xs" aria-label="实施后策略版本 ID" placeholder="after_version_id" value={linkForm.after_policy_version_id} onChange={(e) => setLinkForm((p) => ({ ...p, after_policy_version_id: e.target.value }))} />
                    <input className="border rounded p-2 text-xs" aria-label="M31 发布审计 ID" placeholder="publish_audit_id（可选）" value={linkForm.publish_audit_id} onChange={(e) => setLinkForm((p) => ({ ...p, publish_audit_id: e.target.value }))} />
                  </div>
                  <button type="button" disabled={submitting || !linkForm.policy_id || !linkForm.before_policy_version_id || !linkForm.after_policy_version_id} onClick={handleLink} className="px-3 py-1.5 text-sm rounded bg-indigo-600 text-white disabled:opacity-50" data-testid="m33-link-submit">
                    {submitting ? "提交中…" : "校验并关联版本"}
                  </button>
                </div>
              )}

              {canWrite && detail.status === "awaiting_verification" && (
                <div className="border rounded p-3 space-y-2 bg-slate-50" data-testid="m33-verification-form">
                  <div className="flex items-center justify-between">
                    <h5 className="font-medium text-sm">执行实施前后效果复验</h5>
                    {effectiveFrom && (
                      <button type="button" onClick={applySuggestedWindows} className="text-xs text-blue-700 underline">
                        按生效时间 {fmt(detail.effective_from)} 填充建议窗口
                      </button>
                    )}
                  </div>
                  <p className="text-xs text-gray-500">实施前窗口须在生效时间之前结束，实施后窗口须在生效时间之后开始；前后使用一致品牌、异常类型与策略版本过滤。</p>
                  <div className="grid grid-cols-1 md:grid-cols-5 gap-2">
                    <input className="border rounded p-2 text-xs" aria-label="实施前窗口开始" placeholder="before_start ISO" value={windowForm.before_start} onChange={(e) => setWindowForm((p) => ({ ...p, before_start: e.target.value }))} />
                    <input className="border rounded p-2 text-xs" aria-label="实施前窗口结束" placeholder="before_end ISO" value={windowForm.before_end} onChange={(e) => setWindowForm((p) => ({ ...p, before_end: e.target.value }))} />
                    <input className="border rounded p-2 text-xs" aria-label="实施后窗口开始" placeholder="after_start ISO" value={windowForm.after_start} onChange={(e) => setWindowForm((p) => ({ ...p, after_start: e.target.value }))} />
                    <input className="border rounded p-2 text-xs" aria-label="实施后窗口结束" placeholder="after_end ISO" value={windowForm.after_end} onChange={(e) => setWindowForm((p) => ({ ...p, after_end: e.target.value }))} />
                    <input className="border rounded p-2 text-xs" aria-label="异常类型筛选" placeholder="anomaly_type（可选）" value={windowForm.anomaly_type} onChange={(e) => setWindowForm((p) => ({ ...p, anomaly_type: e.target.value }))} />
                  </div>
                  <button type="button" disabled={submitting || !windowForm.before_start || !windowForm.before_end || !windowForm.after_start || !windowForm.after_end} onClick={handleVerification} className="px-3 py-1.5 text-sm rounded bg-emerald-600 text-white disabled:opacity-50" data-testid="m33-verification-submit">
                    {submitting ? "提交中…" : "生成复验快照"}
                  </button>
                </div>
              )}

              <details className="text-xs border rounded p-3">
                <summary className="cursor-pointer font-medium">统计口径与分子/分母定义</summary>
                <div className="mt-2 grid grid-cols-1 md:grid-cols-2 gap-2 text-gray-700">
                  {Object.entries(verifications[0]?.definitions ?? {}).map(([k, v]) => (
                    <div key={k}><span className="font-medium">{k}</span>：{fmt(v)}</div>
                  ))}
                  {verifications.length === 0 && <div>生成复验快照后展示本次复验的固定统计口径。</div>}
                </div>
              </details>

              <div className="space-y-3" data-testid="m33-verification-history">
                <h5 className="font-medium text-sm">复验历史（每次复验生成新不可变快照）</h5>
                {verifications.length === 0 ? (
                  <EmptyState label="暂无复验记录" hint="实施记录进入待效果复验后，可按窗口执行复验。" />
                ) : (
                  verifications.map((v) => {
                    const nd = asDict(v.numerator_denominator);
                    const ss = asDict(v.sample_sizes);
                    const before = asDict(ss.before);
                    const after = asDict(ss.after);
                    const cohort = asDict(v.cohort_info);
                    const reviewable = canApprove && v.human_review_status === "pending_review";
                    return (
                      <div key={v.id} className="border rounded p-3 text-xs space-y-2" data-testid="m33-verification-record">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-medium">复验 {shortId(v.id)}</span>
                          <span className="px-2 py-0.5 rounded bg-blue-100 text-blue-800">
                            {CONCLUSION_LABEL[v.conclusion] ?? v.conclusion}
                          </span>
                          <span className="px-2 py-0.5 rounded bg-gray-100">数据充分性：{v.data_sufficiency}</span>
                          <span className="px-2 py-0.5 rounded bg-gray-100">比较状态：{v.comparison_status}</span>
                          <span className={`px-2 py-0.5 rounded ${v.is_final_conclusion ? "bg-green-100 text-green-800" : "bg-amber-100 text-amber-800"}`}>
                            {v.is_final_conclusion ? "已人工复核 · 最终结论" : `待人工复核（非正式结论）${v.human_review_status && v.human_review_status !== "pending_review" ? `：${v.human_review_status}` : ""}`}
                          </span>
                        </div>
                        <div className="text-gray-600">
                          实施前窗口：{fmt(asDict(v.before_window).window_start)} ~ {fmt(asDict(v.before_window).window_end)}
                          {" · "}实施后窗口：{fmt(asDict(v.after_window).window_start)} ~ {fmt(asDict(v.after_window).window_end)}
                        </div>
                        <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                          <div className="border rounded p-2 bg-slate-50">
                            <div className="font-medium">实施前（{fmt(asDict(v.before_policy_version).version)}）</div>
                            <div>终态巡检：{fmt(before.terminal_runs)} · 异常：{fmt(before.anomalies_created)} · 误报分母：{fmt(before.feedback_denominator)}（排除未反馈 {fmt(before.excluded_unfed_anomalies)}）· 恢复样本：{fmt(before.recovery_samples)}</div>
                          </div>
                          <div className="border rounded p-2 bg-slate-50">
                            <div className="font-medium">实施后（{fmt(asDict(v.after_policy_version).version)}）</div>
                            <div>终态巡检：{fmt(after.terminal_runs)} · 异常：{fmt(after.anomalies_created)} · 误报分母：{fmt(after.feedback_denominator)}（排除未反馈 {fmt(after.excluded_unfed_anomalies)}）· 恢复样本：{fmt(after.recovery_samples)}</div>
                          </div>
                        </div>
                        <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                          {Object.entries(nd).map(([metric, pair]) => {
                            const b = isRecord(pair) && isRecord(pair.before) ? pair.before : {};
                            const a = isRecord(pair) && isRecord(pair.after) ? pair.after : {};
                            return (
                              <div key={metric} className="border rounded p-2">
                                <div className="font-medium">{metric}</div>
                                <div>前：{fmt(b.value)}（{fmt(b.numerator)} / {fmt(b.denominator)}，{fmt(b.status)}）</div>
                                <div>后：{fmt(a.value)}（{fmt(a.numerator)} / {fmt(a.denominator)}，{fmt(a.status)}）</div>
                              </div>
                            );
                          })}
                        </div>
                        <div>
                          cohort 重叠：{fmt(cohort.jaccard_overlap)}（{fmt(cohort.overlap_count)} / {fmt(cohort.overlap_union_count)}）·
                          证据哈希：{shortId(v.evidence_hash)} · 执行人：{fmt(v.executed_by)}
                        </div>
                        {Array.isArray(v.missing_evidence) && v.missing_evidence.length > 0 && (
                          <div className="text-red-700" data-testid="m33-insufficient-reasons">
                            数据不足 / 不可比较原因：{v.missing_evidence.join(", ")}
                          </div>
                        )}
                        {Array.isArray(v.limitations) && v.limitations.length > 0 && (
                          <ul className="list-disc pl-5 text-gray-600">
                            {v.limitations.map((line, idx) => <li key={idx}>{line}</li>)}
                          </ul>
                        )}
                        <div className="border-t pt-2 text-gray-700">
                          复核状态：{fmt(v.human_review_status)} · 复核人：{fmt(v.reviewer)} · 复核时间：{fmt(v.reviewed_at)} · 复核意见：{fmt(v.review_note)}
                        </div>
                        {reviewable && (
                          <div className="flex flex-wrap items-center gap-2" data-testid="m33-review-actions">
                            <input
                              className="border rounded p-1.5 text-xs flex-1 min-w-[180px]"
                              aria-label="复核意见"
                              placeholder="填写人工复核意见"
                              value={reviewNotes[v.id] ?? ""}
                              onChange={(e) => setReviewNotes((p) => ({ ...p, [v.id]: e.target.value }))}
                            />
                            <button type="button" disabled={submitting} onClick={() => handleReview(v.id, "confirm")} className="px-2 py-1 rounded bg-green-600 text-white disabled:opacity-50" data-testid="m33-review-confirm">
                              确认结论
                            </button>
                            <button type="button" disabled={submitting} onClick={() => handleReview(v.id, "reject")} className="px-2 py-1 rounded bg-red-600 text-white disabled:opacity-50" data-testid="m33-review-reject">
                              驳回结论
                            </button>
                          </div>
                        )}
                      </div>
                    );
                  })
                )}
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
