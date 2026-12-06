"use client";

import { useEffect, useRef, useState } from "react";
import { apiFetch } from "@/lib/api";
import { payloadCanAction, ActionCode } from "@/lib/auth";
import ProtectedRoute from "@/components/protected-route";

type Brand = { id: string; name: string };
type Platform = { code: string; name: string; adapter_key: string; configured: boolean };
type Run = {
  id: string;
  status: string;
  model_name: string | null;
  language: string | null;
  web_search: boolean;
  total_queries: number;
  succeeded_queries: number;
  failed_queries: number;
  error_summary: string | null;
  created_at: string;
};
type Result = {
  id: string;
  query_text: string;
  category: string | null;
  mentioned: boolean;
  recommends_brand: boolean;
  recommendation_level: number;
  has_error_info: boolean;
  competitor_recommended: boolean;
  answer_excerpt: string | null;
  analysis: { evidence?: Record<string, unknown>; level_definition?: string };
  review_status: string;
  reviewed_level: number | null;
  latency_ms: number | null;
};

const LEVEL_COLOR = ["bg-slate-200 text-slate-600", "bg-blue-100 text-blue-700", "bg-blue-200 text-blue-800",
  "bg-cyan-100 text-cyan-700", "bg-amber-100 text-amber-700", "bg-green-100 text-green-700"];

function AITestsPageContent() {
  const [brands, setBrands] = useState<Brand[]>([]);
  const [brandId, setBrandId] = useState("");
  const [platforms, setPlatforms] = useState<Platform[]>([]);
  const [platformCode, setPlatformCode] = useState("");
  const [limit, setLimit] = useState(5);
  const [runs, setRuns] = useState<Run[]>([]);
  const [results, setResults] = useState<Result[]>([]);
  const [activeRun, setActiveRun] = useState<Run | null>(null);
  const [message, setMessage] = useState("");
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);

  async function loadBase() {
    const brandData = await apiFetch<{ items: Brand[] }>("/api/v1/brands?page_size=100");
    setBrands(brandData.items);
    if (brandData.items[0]) setBrandId(brandData.items[0].id);
    setPlatforms(await apiFetch<Platform[]>("/api/v1/ai-tests/platforms"));
  }
  useEffect(() => {
    loadBase().catch((e) => setMessage(e.message));
    return () => { if (timer.current) clearInterval(timer.current); };
  }, []);

  async function loadRuns(id: string) {
    const data = await apiFetch<{ items: Run[] }>(`/api/v1/ai-tests/runs?brand_id=${id}&page_size=20`);
    setRuns(data.items);
    if (data.items.some((r) => ["queued", "running"].includes(r.status))) {
      if (!timer.current) timer.current = setInterval(() => loadRuns(id), 5000);
    } else if (timer.current) {
      clearInterval(timer.current);
      timer.current = null;
    }
  }
  useEffect(() => { if (brandId) loadRuns(brandId); }, [brandId]);

  async function startRun() {
    const platform = platforms.find((p) => p.code === platformCode);
    if (platform?.adapter_key === "openai-compatible" && !platform.configured) {
      return setMessage("该平台未配置 API 凭证，无法自动测试；请选择已配置平台或使用人工录入");
    }
    setMessage("任务已提交，Worker 逐题调用真实 API…");
    const run = await apiFetch<Run>("/api/v1/ai-tests/runs", {
      method: "POST",
      body: JSON.stringify({ brand_id: brandId, platform_code: platformCode, question_limit: limit }),
    });
    setActiveRun(run);
    loadRuns(brandId);
  }

  async function openRun(run: Run) {
    setActiveRun(run);
    setResults(await apiFetch<Result[]>(`/api/v1/ai-tests/runs/${run.id}/results`));
  }

  async function review(resultId: string, level: number) {
    const updated = await apiFetch<Result>(`/api/v1/ai-tests/results/${resultId}/review`, {
      method: "PATCH",
      body: JSON.stringify({ review_status: "reviewed", reviewed_level: level, reviewer_note: "后台人工复核" }),
    });
    setResults((prev) => prev.map((r) => (r.id === resultId ? updated : r)));
    setMessage("复核已保存，指标将以复核等级为准");
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">AI 可见性测试</h1>
      <div className="card space-y-3">
        <div className="grid grid-cols-3 gap-3">
          <select className="input" value={brandId} onChange={(e) => setBrandId(e.target.value)}>
            {brands.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
          </select>
          <select className="input" value={platformCode} onChange={(e) => setPlatformCode(e.target.value)}>
            <option value="">选择平台</option>
            {platforms.map((p) => (
              <option key={p.code} value={p.code}>
                {p.name}{p.adapter_key === "openai-compatible" ? (p.configured ? "（已配置）" : "（未配置）") : "（人工录入）"}
              </option>
            ))}
          </select>
          <label className="text-sm flex items-center gap-2">题量
            <input type="number" min={1} max={50} className="input" value={limit}
              onChange={(e) => setLimit(Number(e.target.value))} />
          </label>
        </div>
        <button className="btn" disabled={!payloadCanAction("start_ai_test")} title={!payloadCanAction("start_ai_test") ? "无权限执行此操作" : ""} onClick={startRun}>开始测试</button>
        {message && <p className="text-sm text-slate-500">{message}</p>}
      </div>

      <div className="card">
        <h2 className="font-semibold mb-3">测试运行记录</h2>
        <div className="space-y-2">
          {runs.map((run) => (
            <button key={run.id} onClick={() => openRun(run)}
              className="w-full text-left border rounded-lg p-3 text-sm hover:bg-slate-50">
              <div className="flex justify-between">
                <span className="font-medium">{run.model_name || "默认模型"} · {run.language}</span>
                <span className="badge bg-slate-100">{run.status}</span>
              </div>
              <div className="text-slate-500 mt-1">
                进度 {run.succeeded_queries + run.failed_queries}/{run.total_queries}
                （成功 {run.succeeded_queries} / 失败 {run.failed_queries}）·{" "}
                {new Date(run.created_at).toLocaleString("zh-CN")}
              </div>
              {run.error_summary && <div className="text-amber-600 mt-1">{run.error_summary}</div>}
            </button>
          ))}
        </div>
      </div>

      {activeRun && (
        <div className="card">
          <h2 className="font-semibold mb-3">回答详情（{results.length} 条，原始回答已留档）</h2>
          <div className="space-y-3 text-sm">
            {results.map((r) => (
              <div key={r.id} className="border rounded-lg p-4 space-y-2">
                <div className="flex justify-between items-center">
                  <span className="font-medium">{r.query_text}</span>
                  <span className={`badge ${LEVEL_COLOR[r.recommendation_level]}`}>
                    L{r.recommendation_level} {r.analysis.level_definition?.split(" ")[1] || ""}
                  </span>
                </div>
                <p className="text-slate-600 whitespace-pre-wrap">{r.answer_excerpt || "（调用失败，无回答内容）"}</p>
                <div className="flex flex-wrap gap-2 text-xs">
                  <span className={`badge ${r.mentioned ? "bg-green-100 text-green-700" : "bg-slate-100"}`}>
                    提及{r.mentioned ? "✓" : "✗"}</span>
                  <span className={`badge ${r.recommends_brand ? "bg-green-100 text-green-700" : "bg-slate-100"}`}>
                    推荐{r.recommends_brand ? "✓" : "✗"}</span>
                  <span className={`badge ${r.has_error_info ? "bg-red-100 text-red-700" : "bg-slate-100"}`}>
                    错误信息{r.has_error_info ? "✓" : "✗"}</span>
                  <span className={`badge ${r.competitor_recommended ? "bg-amber-100 text-amber-700" : "bg-slate-100"}`}>
                    竞品推荐{r.competitor_recommended ? "✓" : "✗"}</span>
                  <span className="badge bg-slate-100">耗时 {r.latency_ms ?? "-"}ms</span>
                  <span className="badge bg-purple-100 text-purple-700">
                    {r.review_status === "reviewed" ? `已人工复核 L${r.reviewed_level}` :
                      r.review_status === "manual" ? "人工录入" : "自动分析待复核"}</span>
                </div>
                {r.review_status !== "reviewed" && (
                  <div className="flex gap-1 items-center">
                    <span className="text-xs text-slate-500">人工修正等级：</span>
                    {[0, 1, 2, 3, 4, 5].map((lvl) => (
                      <button key={lvl} className="btn-ghost text-xs px-2 py-0.5"
                        disabled={!payloadCanAction("review_ai_level")} title={!payloadCanAction("review_ai_level") ? "无权限执行此操作" : ""}
                        onClick={() => review(r.id, lvl)}>L{lvl}</button>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

// Stage 17 / T4 / P3 / Phase 3B — RISK-FE-1：统一页面级访问守卫（path 与路由首段一致）。
export default function AITestsPage() {
  return (
    <ProtectedRoute path="/ai-tests">
      <AITestsPageContent />
    </ProtectedRoute>
  );
}
