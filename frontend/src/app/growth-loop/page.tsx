"use client";

// P4-M34 统一增长闭环工作台：所有数据来自真实 API，人工关口与恢复入口均由后端鉴权。

import { useCallback, useEffect, useRef, useState } from "react";
import { apiFetch } from "@/lib/api";
import { LoadingState, ErrorState, EmptyState } from "@/components/states";
import { useBrands } from "@/components/use-brands";

type Signal = {
  id: string;
  source_type: string;
  source_ref: string;
  title: string;
  summary: string;
  observed_at: string;
  data_state: string;
  evidence_refs: Array<Record<string, unknown>>;
};

type Step = {
  id: string;
  step_key: string;
  step_order: number;
  step_name: string;
  executor_kind: string;
  status: string;
  correlation_id: string;
  attempt: number;
  fencing_token: number;
  output_ref: Record<string, unknown>;
  error_code: string | null;
  error_message: string | null;
};

type Audit = {
  id: string;
  action: string;
  actor: string;
  from_status: string | null;
  to_status: string | null;
  note: string;
  created_at: string | null;
};

type Retest = {
  id: string;
  outcome: string;
  data_sufficiency: string;
  missing_data: string[];
  before_metrics: Record<string, unknown>;
  after_metrics: Record<string, unknown>;
  sample_sizes: Record<string, unknown>;
  conclusion: string;
  causality_boundary: string;
  human_review_status: string;
};

type Flow = {
  id: string;
  flow_code: string;
  trace_id: string;
  status: string;
  current_step_key: string | null;
  decision_id: string | null;
  plan_id: string | null;
  task_id: string | null;
  content_asset_id: string | null;
  content_version: number | null;
  publishing_record_id: string | null;
  created_by: string;
  created_at: string | null;
  error_code: string | null;
  error_message: string | null;
  payload: Record<string, unknown>;
  steps: Step[];
  audits?: Audit[];
  retest?: Retest | null;
};

const STATUS_LABELS: Record<string, string> = {
  draft: "草稿", running: "运行中", awaiting_human: "待人工处理",
  paused: "已暂停", failed: "失败", dead_letter: "死信",
  succeeded: "已完成", cancelled: "已取消", pending: "等待中",
  insufficient_data: "数据不足", no_observed_improvement: "未见改善",
  observed_improvement: "观测到改善", observed_regression: "观测到回退",
  inconclusive: "结论不明",
};

function label(status: string): string {
  return STATUS_LABELS[status] || status;
}

function findStep(flow: Flow | null, key: string): Step | undefined {
  return flow?.steps.find((s) => s.step_key === key);
}

export default function GrowthLoopWorkbench() {
  const { brands, brandId, setBrandId, loading: brandsLoading, error: brandsError } = useBrands();
  const [signals, setSignals] = useState<Signal[]>([]);
  const [flows, setFlows] = useState<Flow[]>([]);
  const [selected, setSelected] = useState<Flow | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [actionError, setActionError] = useState("");
  const [note, setNote] = useState("");
  const [contentNote, setContentNote] = useState("");
  const [reviewNote, setReviewNote] = useState("");
  const [signalForm, setSignalForm] = useState({
    source_type: "seo_geo",
    source_ref: "m34-console",
    title: "",
    summary: "",
    data_state: "available",
    content_title: "",
  });
  const submittingRef = useRef(false);
  const requestSeq = useRef(0);

  const load = useCallback(async (bid: string) => {
    const seq = ++requestSeq.current;
    // 品牌切换先清空旧品牌数据，避免展示上一个品牌的残留状态
    setSignals([]);
    setFlows([]);
    setSelected(null);
    setActionError("");
    if (!bid) return;
    setLoading(true);
    setError("");
    try {
      const [signalData, flowData] = await Promise.all([
        apiFetch<{ items: Signal[] }>(`/api/v1/growth-loop/signals?brand_id=${bid}`),
        apiFetch<{ items: Flow[] }>(`/api/v1/growth-loop/flows?brand_id=${bid}`),
      ]);
      if (seq !== requestSeq.current) return; // 丢弃过期请求
      setSignals(signalData.items || []);
      setFlows(flowData.items || []);
      if (flowData.items?.[0]) {
        const detail = await apiFetch<Flow>(`/api/v1/growth-loop/flows/${flowData.items[0].id}`);
        if (seq === requestSeq.current) setSelected(detail);
      }
    } catch (e) {
      if (seq === requestSeq.current) setError((e as Error).message);
    } finally {
      if (seq === requestSeq.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load(brandId);
  }, [brandId, load]);

  const selectFlow = async (id: string) => {
    const seq = requestSeq.current;
    setActionError("");
    try {
      const detail = await apiFetch<Flow>(`/api/v1/growth-loop/flows/${id}`);
      if (seq === requestSeq.current) setSelected(detail);
    } catch (e) {
      if (seq === requestSeq.current) setActionError((e as Error).message);
    }
  };

  const runWrite = async (path: string, body: Record<string, unknown>, onDone?: () => void) => {
    if (submittingRef.current) return; // 防止重复提交
    submittingRef.current = true;
    setActionError("");
    try {
      await apiFetch(path, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key": `m34-ui-${crypto.randomUUID()}`,
        },
        body: JSON.stringify(body),
      });
      onDone?.();
      await load(brandId);
    } catch (e) {
      setActionError((e as Error).message);
    } finally {
      submittingRef.current = false;
    }
  };

  const ingestSignal = () => {
    if (!signalForm.title.trim() || !signalForm.source_ref.trim()) {
      setActionError("请填写信号标题与来源引用");
      return;
    }
    void runWrite(
      "/api/v1/growth-loop/signals",
      {
        brand_id: brandId,
        ...signalForm,
        observed_at: new Date().toISOString(),
        evidence_refs: [],
        raw_payload: {},
        start_flow: true,
      },
      () => setSignalForm({ ...signalForm, title: "", summary: "", content_title: "" }),
    );
  };

  const decisionStep = findStep(selected, "human_decision");
  const contentStep = findStep(selected, "human_content_approval");
  const retestStep = findStep(selected, "human_retest_review");
  const publishStep = findStep(selected, "publish");
  const failedSteps = selected?.steps.filter((s) => s.status === "failed" || s.status === "dead_letter") || [];

  if (brandsLoading) return <LoadingState label="加载品牌列表…" />;
  if (brandsError) return <ErrorState message={brandsError} onRetry={() => void load(brandId)} />;
  if (!brandId) return <EmptyState label="暂无可用品牌" />;

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold">统一增长闭环工作台</h1>
          <p className="text-xs text-slate-500">
            增长信号 → 人工决策 → 执行计划 → 执行任务 → 内容生产 → 人工审批 → 发布 → 效果复测 → 复盘
          </p>
        </div>
        <div className="flex items-center gap-2">
          <select
            aria-label="品牌切换"
            className="input"
            value={brandId}
            onChange={(e) => setBrandId(e.target.value)}
          >
            {brands.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
          </select>
          <button className="btn-ghost" onClick={() => void load(brandId)}>刷新</button>
        </div>
      </div>

      {actionError && <ErrorState message={actionError} />}
      {loading ? <LoadingState /> : error ? <ErrorState message={error} onRetry={() => void load(brandId)} /> : (
        <div className="space-y-6">
          <section className="card space-y-3">
            <h2 className="font-semibold">增长信号接入</h2>
            <div className="grid grid-cols-1 md:grid-cols-4 gap-2">
              <select className="input" aria-label="数据来源类型" value={signalForm.source_type}
                onChange={(e) => setSignalForm({ ...signalForm, source_type: e.target.value })}>
                <option value="seo_geo">SEO/GEO 分析</option>
                <option value="content_performance">内容表现</option>
                <option value="growth_campaign">增长活动</option>
                <option value="experiment_monitoring">实验与异常监控</option>
                <option value="governance_analysis">治理分析</option>
                <option value="implementation_verification">实施复验</option>
              </select>
              <input className="input" aria-label="来源引用" placeholder="source_ref"
                value={signalForm.source_ref} onChange={(e) => setSignalForm({ ...signalForm, source_ref: e.target.value })} />
              <input className="input" aria-label="信号标题" placeholder="信号标题"
                value={signalForm.title} onChange={(e) => setSignalForm({ ...signalForm, title: e.target.value })} />
              <select className="input" aria-label="数据状态" value={signalForm.data_state}
                onChange={(e) => setSignalForm({ ...signalForm, data_state: e.target.value })}>
                <option value="available">数据可用</option>
                <option value="insufficient">数据不足</option>
                <option value="stale">数据过期</option>
                <option value="unavailable">连接失败</option>
              </select>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
              <input className="input" aria-label="内容需求标题" placeholder="内容需求标题（可选）"
                value={signalForm.content_title} onChange={(e) => setSignalForm({ ...signalForm, content_title: e.target.value })} />
              <input className="input" aria-label="信号说明" placeholder="证据与说明"
                value={signalForm.summary} onChange={(e) => setSignalForm({ ...signalForm, summary: e.target.value })} />
            </div>
            <button className="btn-primary" onClick={ingestSignal} disabled={submittingRef.current}>
              接入增长信号并创建闭环
            </button>
            {signals.length === 0 ? <EmptyState label="暂无增长信号" /> : (
              <table className="w-full text-sm">
                <thead><tr className="text-left text-slate-500">
                  <th>标题</th><th>来源</th><th>数据状态</th><th>观测时间</th><th>证据引用</th>
                </tr></thead>
                <tbody>
                  {signals.map((s) => (
                    <tr key={s.id} className="border-t border-slate-100">
                      <td>{s.title}</td>
                      <td>{s.source_type}:{s.source_ref}</td>
                      <td>{s.data_state}</td>
                      <td>{s.observed_at}</td>
                      <td>{s.evidence_refs.length} 条</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>

          <section className="card space-y-3">
            <h2 className="font-semibold">流程列表与待人工决策</h2>
            {flows.length === 0 ? <EmptyState label="暂无闭环流程" hint="接入增长信号后自动生成" /> : (
              <div className="space-y-2">
                {flows.map((f) => (
                  <div key={f.id} className="flex items-center justify-between border-b border-slate-100 py-2 gap-3">
                    <div>
                      <div className="font-medium">{f.flow_code} · {label(f.status)}</div>
                      <div className="text-xs text-slate-500">
                        Trace {f.trace_id} · 当前 {f.current_step_key} · 创建人 {f.created_by}
                      </div>
                    </div>
                    <button className="btn-ghost" onClick={() => void selectFlow(f.id)}>查看详情</button>
                  </div>
                ))}
              </div>
            )}
            {selected && decisionStep?.status === "awaiting_human" && (
              <div className="border border-amber-200 bg-amber-50 p-3 rounded space-y-2">
                <div className="font-medium text-amber-900">待人工增长决策（决策 {selected.decision_id}）</div>
                <input className="input" aria-label="决策意见" placeholder="审批/驳回理由（驳回必填）"
                  value={note} onChange={(e) => setNote(e.target.value)} />
                <div className="flex gap-2">
                  <button className="btn-primary" disabled={submittingRef.current}
                    onClick={() => void runWrite(`/api/v1/growth-loop/flows/${selected.id}/human-decision`,
                      { decision: "approve", note })}>
                    批准并形成执行计划
                  </button>
                  <button className="btn-ghost" disabled={submittingRef.current}
                    onClick={() => void runWrite(`/api/v1/growth-loop/flows/${selected.id}/human-decision`,
                      { decision: "reject", note })}>
                    驳回
                  </button>
                </div>
              </div>
            )}
          </section>

          {selected && (
            <>
              <section className="card space-y-2">
                <h2 className="font-semibold">执行计划与任务进度</h2>
                <div className="grid grid-cols-2 md:grid-cols-4 gap-2 text-sm">
                  <div>决策 ID：<span className="font-mono">{selected.decision_id || "—"}</span></div>
                  <div>执行计划：<span className="font-mono">{selected.plan_id || "—"}</span></div>
                  <div>执行任务：<span className="font-mono">{selected.task_id || "—"}</span></div>
                  <div>状态：{label(selected.status)}</div>
                </div>
                <div className="flex flex-wrap gap-2">
                  {selected.steps.map((s) => (
                    <span key={s.id} className="text-xs px-2 py-1 rounded bg-slate-100">
                      {s.step_order}. {s.step_name} · {label(s.status)}
                    </span>
                  ))}
                </div>
              </section>

              <section className="card space-y-2">
                <h2 className="font-semibold">内容生产与人工审批</h2>
                <div className="text-sm text-slate-600">
                  内容资产：{selected.content_asset_id || "尚未生成"} · 版本：{selected.content_version ?? "—"}
                </div>
                {contentStep?.status === "awaiting_human" && (
                  <div className="border border-amber-200 bg-amber-50 p-3 rounded space-y-2">
                    <div className="font-medium text-amber-900">内容待人工审批（须经事实核查与审核状态机）</div>
                    <input className="input" aria-label="内容审批意见" placeholder="审批说明（驳回必填）"
                      value={contentNote} onChange={(e) => setContentNote(e.target.value)} />
                    <div className="flex gap-2">
                      <button className="btn-primary" disabled={submittingRef.current}
                        onClick={() => void runWrite(`/api/v1/growth-loop/flows/${selected.id}/content-approval`,
                          { decision: "approve", note: contentNote, publish_mode: "publish" })}>
                        审批通过并排期发布
                      </button>
                      <button className="btn-ghost" disabled={submittingRef.current}
                        onClick={() => void runWrite(`/api/v1/growth-loop/flows/${selected.id}/content-approval`,
                          { decision: "reject", note: contentNote })}>
                        驳回内容
                      </button>
                    </div>
                  </div>
                )}
              </section>

              <section className="card space-y-2">
                <h2 className="font-semibold">发布结果</h2>
                <div className="text-sm">
                  发布记录：{selected.publishing_record_id || "尚未创建"} ·
                  状态：{String(publishStep?.output_ref?.publish_status || publishStep?.status || "pending")}
                </div>
                {publishStep?.error_message && <p className="text-red-600 text-xs">{publishStep.error_message}</p>}
              </section>

              <section className="card space-y-2">
                <h2 className="font-semibold">效果复测结果与复盘</h2>
                {selected.retest ? (
                  <div className="space-y-1 text-sm">
                    <div>结论：{label(selected.retest.outcome)} · 数据充分性：{selected.retest.data_sufficiency}</div>
                    <div>缺失数据：{selected.retest.missing_data.join(", ") || "无"}</div>
                    <div>执行前指标：{JSON.stringify(selected.retest.before_metrics)}</div>
                    <div>执行后指标：{JSON.stringify(selected.retest.after_metrics)}</div>
                    <div>样本量：{JSON.stringify(selected.retest.sample_sizes)}</div>
                    <div className="text-xs text-slate-500">{selected.retest.causality_boundary}</div>
                    <div>人工复核：{selected.retest.human_review_status}</div>
                    {retestStep?.status === "awaiting_human" && (
                      <div className="flex gap-2 items-center pt-2">
                        <input className="input" aria-label="复测复核意见" placeholder="复核意见"
                          value={reviewNote} onChange={(e) => setReviewNote(e.target.value)} />
                        <button className="btn-primary" disabled={submittingRef.current}
                          onClick={() => void runWrite(`/api/v1/growth-loop/flows/${selected.id}/retest-review`,
                            { decision: "confirm", note: reviewNote })}>确认复盘</button>
                        <button className="btn-ghost" disabled={submittingRef.current}
                          onClick={() => void runWrite(`/api/v1/growth-loop/flows/${selected.id}/retest-review`,
                            { decision: "reject", note: reviewNote })}>驳回复盘</button>
                      </div>
                    )}
                  </div>
                ) : <EmptyState label="尚无复测结果" hint="发布成功后由后端建立复测任务，不将执行完成视为增长成功" />}
              </section>

              <section className="card space-y-2">
                <h2 className="font-semibold">流程运行历史与失败恢复</h2>
                <table className="w-full text-xs">
                  <thead><tr className="text-left text-slate-500">
                    <th>步骤</th><th>状态</th><th>尝试</th><th>Fencing</th><th>关联 ID</th><th>错误</th>
                  </tr></thead>
                  <tbody>
                    {selected.steps.map((s) => (
                      <tr key={s.id} className="border-t border-slate-100">
                        <td>{s.step_order}. {s.step_name}</td>
                        <td>{label(s.status)}</td>
                        <td>{s.attempt}</td>
                        <td>{s.fencing_token}</td>
                        <td className="font-mono">{s.correlation_id}</td>
                        <td className="text-red-600">{s.error_code || "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {failedSteps.length > 0 && (
                  <div className="flex flex-wrap gap-2 pt-2">
                    {failedSteps.map((s) => (
                      <button key={s.id} className="btn-primary" disabled={submittingRef.current}
                        onClick={() => void runWrite(`/api/v1/growth-loop/flows/${selected.id}/control`,
                          { action: s.status === "dead_letter" ? "recover" : "retry", step_key: s.step_key })}>
                        恢复 {s.step_name}
                      </button>
                    ))}
                  </div>
                )}
                <div className="flex flex-wrap gap-2 pt-2">
                  {(["pause", "resume", "cancel"] as const).map((action) => (
                    <button key={action} className="btn-ghost" disabled={submittingRef.current}
                      onClick={() => void runWrite(`/api/v1/growth-loop/flows/${selected.id}/control`, { action })}>
                      {action === "pause" ? "暂停" : action === "resume" ? "恢复" : "取消"}
                    </button>
                  ))}
                </div>
                {selected.audits && selected.audits.length > 0 && (
                  <details className="text-xs text-slate-500">
                    <summary>追加式审计（{selected.audits.length} 条）</summary>
                    <ul className="mt-2 space-y-1">
                      {selected.audits.map((a) => (
                        <li key={a.id}>{a.created_at} · {a.action} · {a.actor} · {a.from_status || "∅"} → {a.to_status || "∅"}</li>
                      ))}
                    </ul>
                  </details>
                )}
              </section>
            </>
          )}
        </div>
      )}
    </div>
  );
}
