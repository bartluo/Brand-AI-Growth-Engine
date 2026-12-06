"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";
import { payloadCanAction, ActionCode } from "@/lib/auth";
import ProtectedRoute from "@/components/protected-route";

type Brand = { id: string; name: string };
type Source = {
  id: string;
  name: string;
  url: string;
  domain: string;
  source_type: string;
  trust_level: number;
  last_mentioned: boolean;
  last_product_mentioned: boolean;
  last_has_brand_link: boolean;
  last_fact_consistent: boolean | null;
  last_status_code: number | null;
  last_checked_at: string | null;
};
type Check = {
  id: string;
  status_code: number | null;
  page_alive: boolean;
  mentioned: boolean;
  product_mentioned: boolean;
  has_brand_link: boolean;
  fact_consistent: boolean | null;
  evidence: { title?: string; brand_hits?: string[] };
  error_detail: string | null;
  checked_at: string;
};

const TYPE_LABELS: Record<string, string> = {
  media: "媒体网站", industry_site: "行业网站", directory: "产品目录",
  independent_review: "独立评测", community: "社区讨论",
  customer_case: "客户案例", partner: "合作伙伴", other: "其他",
};

function AuthorityPageContent() {
  const [brands, setBrands] = useState<Brand[]>([]);
  const [brandId, setBrandId] = useState("");
  const [sources, setSources] = useState<Source[]>([]);
  const [form, setForm] = useState({ name: "", url: "", source_type: "media", trust_level: 0.5 });
  const [checks, setChecks] = useState<Check[]>([]);
  const [message, setMessage] = useState("");

  useEffect(() => {
    apiFetch<{ items: Brand[] }>("/api/v1/brands?page_size=100").then((data) => {
      setBrands(data.items);
      if (data.items[0]) setBrandId(data.items[0].id);
    }).catch((e) => setMessage(e.message));
  }, []);
  useEffect(() => {
    if (brandId) apiFetch<{ items: Source[] }>(`/api/v1/authority-sources?brand_id=${brandId}`)
      .then((d) => setSources(d.items));
  }, [brandId]);

  async function create() {
    if (!form.url.startsWith("http")) return setMessage("URL 必须以 http 开头");
    await apiFetch("/api/v1/authority-sources", {
      method: "POST",
      body: JSON.stringify({ brand_id: brandId, ...form }),
    });
    setForm({ name: "", url: "", source_type: "media", trust_level: 0.5 });
    setMessage("信源已登记");
    const d = await apiFetch<{ items: Source[] }>(`/api/v1/authority-sources?brand_id=${brandId}`);
    setSources(d.items);
  }

  async function check(id: string) {
    setMessage("正在检查公开页面…");
    await apiFetch(`/api/v1/authority-sources/${id}/check`, { method: "POST" });
    const [src, chk] = await Promise.all([
      apiFetch<{ items: Source[] }>(`/api/v1/authority-sources?brand_id=${brandId}`),
      apiFetch<Check[]>(`/api/v1/authority-sources/${id}/checks`),
    ]);
    setSources(src.items);
    setChecks(chk);
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">权威信源管理</h1>
      <div className="card space-y-3">
        <select className="input max-w-sm" value={brandId} onChange={(e) => setBrandId(e.target.value)}>
          {brands.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
        </select>
        <div className="grid grid-cols-4 gap-3">
          <input className="input" placeholder="信源名称" value={form.name}
            onChange={(e) => setForm({ ...form, name: e.target.value })} />
          <input className="input col-span-2" placeholder="公开页面 URL" value={form.url}
            onChange={(e) => setForm({ ...form, url: e.target.value })} />
          <select className="input" value={form.source_type}
            onChange={(e) => setForm({ ...form, source_type: e.target.value })}>
            {Object.entries(TYPE_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </div>
        <div className="flex items-center gap-3">
          <label className="text-sm">可信等级 {form.trust_level}
            <input type="range" min={0} max={1} step={0.1} className="ml-2"
              value={form.trust_level}
              onChange={(e) => setForm({ ...form, trust_level: Number(e.target.value) })} />
          </label>
          <button className="btn" disabled={!payloadCanAction("create_authority")} title={!payloadCanAction("create_authority") ? "无权限执行此操作" : ""} onClick={create}>登记信源</button>
          {message && <span className="text-sm text-slate-500">{message}</span>}
        </div>
      </div>

      <div className="card space-y-3">
        <h2 className="font-semibold">信源列表（{sources.length}）</h2>
        {sources.length === 0 && (
          <div className="border-dashed border rounded-lg p-8 text-center text-slate-400 text-sm">
            暂无信源，请先登记公开页面
          </div>
        )}
        {sources.map((s) => (
          <div key={s.id} className="border rounded-lg p-4 text-sm space-y-2">
            <div className="flex justify-between">
              <div>
                <span className="font-medium">{s.name}</span>
                <span className="badge bg-blue-50 text-blue-700 ml-2">{TYPE_LABELS[s.source_type]}</span>
                <span className="badge bg-slate-100 ml-1">可信 {s.trust_level}</span>
              </div>
              <button className="btn-ghost" disabled={!payloadCanAction("check_authority")} title={!payloadCanAction("check_authority") ? "无权限执行此操作" : ""} onClick={() => check(s.id)}>检查公开页面</button>
            </div>
            <a className="text-brand underline break-all" href={s.url} target="_blank" rel="noreferrer">{s.url}</a>
            {s.last_checked_at && (
              <div className="flex flex-wrap gap-2 text-xs">
                <span className="badge bg-slate-100">HTTP {s.last_status_code}</span>
                <span className={`badge ${s.last_mentioned ? "bg-green-100 text-green-700" : "bg-slate-100"}`}>
                  品牌提及 {s.last_mentioned ? "✓" : "✗"}</span>
                <span className={`badge ${s.last_product_mentioned ? "bg-green-100 text-green-700" : "bg-slate-100"}`}>
                  产品提及 {s.last_product_mentioned ? "✓" : "✗"}</span>
                <span className={`badge ${s.last_has_brand_link ? "bg-green-100 text-green-700" : "bg-slate-100"}`}>
                  品牌链接 {s.last_has_brand_link ? "✓" : "✗"}</span>
                <span className={`badge ${s.last_fact_consistent ? "bg-green-100 text-green-700" : "bg-amber-100 text-amber-700"}`}>
                  事实一致性 {s.last_fact_consistent === null ? "无法判定" : s.last_fact_consistent ? "一致" : "存疑"}</span>
              </div>
            )}
          </div>
        ))}
      </div>

      {checks.length > 0 && (
        <div className="card">
          <h2 className="font-semibold mb-3">检查历史（最近 {checks.length} 次）</h2>
          <div className="space-y-2 text-sm">
            {checks.map((c) => (
              <div key={c.id} className="border-b py-2">
                {new Date(c.checked_at).toLocaleString("zh-CN")} · HTTP {c.status_code} ·
                {" "}提及 {c.mentioned ? "✓" : "✗"} · 链接 {c.has_brand_link ? "✓" : "✗"}
                {c.error_detail && <span className="text-red-600"> · {c.error_detail}</span>}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

// Stage 17 / T4 / P3 / Phase 3B — RISK-FE-1：统一页面级访问守卫（path 与路由首段一致）。
export default function AuthorityPage() {
  return (
    <ProtectedRoute path="/authority">
      <AuthorityPageContent />
    </ProtectedRoute>
  );
}
