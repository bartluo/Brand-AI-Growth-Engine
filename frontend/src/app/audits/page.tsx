"use client";

import { useEffect, useRef, useState } from "react";
import { apiFetch } from "@/lib/api";
import { payloadCanAction, ActionCode } from "@/lib/auth";
import ProtectedRoute from "@/components/protected-route";

type Brand = { id: string; name: string };
type Issue = {
  category: string;
  severity: string;
  code: string;
  reason: string;
  advice: string;
};
type Audit = {
  id: string;
  target_url: string;
  status: string;
  score: number | null;
  score_breakdown: Record<string, number>;
  report: { issues?: Issue[]; robots?: { bots?: Array<{ label_zh: string; purpose: string; allowed: boolean; reason: string }> } };
  error_detail: string | null;
  created_at: string;
};

const SCORE_LABELS: Record<string, string> = {
  technical: "网站基础技术",
  search_accessibility: "搜索引擎可访问性",
  ai_bot_policy: "AI 爬虫访问策略",
  content_structure: "内容结构",
  structured_data: "结构化数据",
};

function AuditsPageContent() {
  const [brands, setBrands] = useState<Brand[]>([]);
  const [brandId, setBrandId] = useState("");
  const [targetUrl, setTargetUrl] = useState("http://127.0.0.1:8765/index.html");
  const [depth, setDepth] = useState(1);
  const [pages, setPages] = useState(10);
  const [audits, setAudits] = useState<Audit[]>([]);
  const [selected, setSelected] = useState<Audit | null>(null);
  const [message, setMessage] = useState("");
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);

  async function loadBrands() {
    const data = await apiFetch<{ items: Brand[] }>("/api/v1/brands?page_size=100");
    setBrands(data.items);
    if (data.items[0]) setBrandId(data.items[0].id);
  }
  async function loadAudits(id: string) {
    if (!id) return;
    const data = await apiFetch<{ items: Audit[] }>(
      `/api/v1/website-audits?brand_id=${id}&page_size=20`
    );
    setAudits(data.items);
    const running = data.items.some((a) => ["queued", "running"].includes(a.status));
    if (!running && timer.current) {
      clearInterval(timer.current);
      timer.current = null;
    }
    if (selected) {
      const fresh = data.items.find((a) => a.id === selected.id);
      if (fresh) setSelected(fresh);
    }
  }
  useEffect(() => {
    loadBrands().catch((e) => setMessage(e.message));
    return () => {
      if (timer.current) clearInterval(timer.current);
    };
  }, []);

  async function startAudit() {
    setMessage("审计任务已提交，Worker 抓取中…");
    const audit = await apiFetch<Audit>("/api/v1/website-audits", {
      method: "POST",
      body: JSON.stringify({ brand_id: brandId, target_url: targetUrl, max_depth: depth, max_pages: pages }),
    });
    setSelected(audit);
    await loadAudits(brandId);
    timer.current = setInterval(() => loadAudits(brandId).catch(() => undefined), 3000);
  }

  async function openAudit(a: Audit) {
    const full = await apiFetch<Audit>(`/api/v1/website-audits/${a.id}`);
    setSelected(full);
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">官网技术诊断</h1>
      <div className="card space-y-3">
        <select className="input" value={brandId}
          onChange={(e) => { setBrandId(e.target.value); loadAudits(e.target.value); }}>
          {brands.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
        </select>
        <input className="input" placeholder="入口 URL" value={targetUrl}
          onChange={(e) => setTargetUrl(e.target.value)} />
        <div className="flex gap-3">
          <label className="text-sm flex-1">抓取深度（0–3）
            <input type="number" min={0} max={3} className="input mt-1" value={depth}
              onChange={(e) => setDepth(Number(e.target.value))} />
          </label>
          <label className="text-sm flex-1">最大页数（1–50）
            <input type="number" min={1} max={50} className="input mt-1" value={pages}
              onChange={(e) => setPages(Number(e.target.value))} />
          </label>
        </div>
        <button className="btn" disabled={!payloadCanAction("start_audit")} title={!payloadCanAction("start_audit") ? "无权限执行此操作" : ""} onClick={startAudit}>开始诊断</button>
        {message && <p className="text-sm text-slate-500">{message}</p>}
      </div>

      <div className="card">
        <h2 className="font-semibold mb-3">历史检测记录（{audits.length}）</h2>
        <div className="space-y-2">
          {audits.map((a) => (
            <button key={a.id} onClick={() => openAudit(a)}
              className="w-full text-left border rounded-lg p-3 text-sm hover:bg-slate-50">
              <div className="flex justify-between">
                <span className="font-medium">{a.target_url}</span>
                <span className="badge bg-slate-100">{a.status} {a.score ?? ""}</span>
              </div>
              <div className="text-slate-400">{new Date(a.created_at).toLocaleString("zh-CN")}</div>
            </button>
          ))}
        </div>
      </div>

      {selected && (
        <div className="card space-y-4">
          <h2 className="font-semibold">诊断结果：{selected.target_url}</h2>
          {selected.error_detail && <p className="text-red-600 text-sm">失败原因：{selected.error_detail}</p>}
          <div className="grid grid-cols-5 gap-2">
            {Object.entries(selected.score_breakdown).map(([key, value]) => (
              <div key={key} className="border rounded-lg p-3 text-center">
                <div className="text-2xl font-bold text-brand">{value}</div>
                <div className="text-xs text-slate-500 mt-1">{SCORE_LABELS[key] || key}</div>
              </div>
            ))}
          </div>
          <div>
            <h3 className="font-medium mb-2">爬虫策略（用途严格区分）</h3>
            <div className="text-sm space-y-1">
              {selected.report.robots?.bots?.map((b) => (
                <div key={b.label_zh} className="flex justify-between border-b py-1">
                  <span>{b.label_zh}（{b.purpose}）</span>
                  <span className={b.allowed ? "text-green-600" : "text-red-600"}>
                    {b.allowed ? "允许" : "禁止"} · {b.reason}
                  </span>
                </div>
              ))}
            </div>
          </div>
          <div>
            <h3 className="font-medium mb-2">问题清单与修改建议（{selected.report.issues?.length || 0}）</h3>
            <div className="space-y-2 text-sm">
              {(selected.report.issues || []).map((issue, i) => (
                <div key={i} className="border rounded-lg p-3">
                  <div className="flex justify-between">
                    <span className="font-medium">{issue.code} · {SCORE_LABELS[issue.category]}</span>
                    <span className="badge bg-amber-100 text-amber-700">{issue.severity}</span>
                  </div>
                  <p className="mt-1">原因：{issue.reason}</p>
                  <p className="text-slate-500">建议：{issue.advice}</p>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

// Stage 17 / T4 / P3 / Phase 3B — RISK-FE-1：统一页面级访问守卫（path 与路由首段一致）。
export default function AuditsPage() {
  return (
    <ProtectedRoute path="/audits">
      <AuditsPageContent />
    </ProtectedRoute>
  );
}
