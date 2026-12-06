"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";
import { payloadCanAction, ActionCode } from "@/lib/auth";
import ProtectedRoute from "@/components/protected-route";

type Brand = { id: string; name: string };
type Competitor = {
  id: string;
  name: string;
  website_url: string | null;
  positioning: string | null;
  target_users: string | null;
  features: string[];
  pricing: Record<string, unknown>;
  content_themes: string[];
  public_sources: { title?: string; url?: string }[];
};
type Comparison = {
  brand_feature_count: number;
  competitors: {
    competitor_id: string;
    name: string;
    positioning: string | null;
    pricing: Record<string, unknown>;
    features: { shared: string[]; brand_only: string[]; competitor_only: string[]; coverage: number | null };
    content_themes: string[];
    public_sources_count: number;
    ai_cooccurrence: { sample_size: number; cooccurrence_rate: number | null; recommended_count: number };
  }[];
  disclaimer: string;
};

function CompetitorsPageContent() {
  const [brands, setBrands] = useState<Brand[]>([]);
  const [brandId, setBrandId] = useState("");
  const [competitors, setCompetitors] = useState<Competitor[]>([]);
  const [comparison, setComparison] = useState<Comparison | null>(null);
  const [form, setForm] = useState({ name: "", website_url: "", positioning: "",
    target_users: "", features: "", content_themes: "" });
  const [message, setMessage] = useState("");

  async function load(id: string) {
    const [list, cmp] = await Promise.all([
      apiFetch<{ items: Competitor[] }>(`/api/v1/competitors?brand_id=${id}`),
      apiFetch<Comparison>(`/api/v1/competitors/compare?brand_id=${id}`),
    ]);
    setCompetitors(list.items);
    setComparison(cmp);
  }
  useEffect(() => {
    apiFetch<{ items: Brand[] }>("/api/v1/brands?page_size=100").then((data) => {
      setBrands(data.items);
      if (data.items[0]) {
        setBrandId(data.items[0].id);
        load(data.items[0].id);
      }
    }).catch((e) => setMessage(e.message));
  }, []);

  async function create() {
    if (!form.name) return setMessage("请填写竞品名称");
    await apiFetch("/api/v1/competitors", {
      method: "POST",
      body: JSON.stringify({
        brand_id: brandId,
        ...form,
        features: form.features.split("\n").map((s) => s.trim()).filter(Boolean),
        content_themes: form.content_themes.split("\n").map((s) => s.trim()).filter(Boolean),
      }),
    });
    setForm({ name: "", website_url: "", positioning: "", target_users: "", features: "", content_themes: "" });
    setMessage("竞品已建档（含初始快照）");
    load(brandId);
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">竞品情报</h1>
      <div className="card">
        <select className="input max-w-sm" value={brandId}
          onChange={(e) => { setBrandId(e.target.value); load(e.target.value); }}>
          {brands.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
        </select>
      </div>

      <div className="card space-y-3">
        <h2 className="font-semibold">新建竞品档案（仅公开资料）</h2>
        <div className="grid grid-cols-2 gap-3">
          <input className="input" placeholder="竞品名称" value={form.name}
            onChange={(e) => setForm({ ...form, name: e.target.value })} />
          <input className="input" placeholder="官网 URL" value={form.website_url}
            onChange={(e) => setForm({ ...form, website_url: e.target.value })} />
          <input className="input" placeholder="核心定位" value={form.positioning}
            onChange={(e) => setForm({ ...form, positioning: e.target.value })} />
          <input className="input" placeholder="目标用户" value={form.target_users}
            onChange={(e) => setForm({ ...form, target_users: e.target.value })} />
        </div>
        <textarea className="input" rows={2} placeholder="功能（每行一条）" value={form.features}
          onChange={(e) => setForm({ ...form, features: e.target.value })} />
        <textarea className="input" rows={2} placeholder="内容主题（每行一条）" value={form.content_themes}
          onChange={(e) => setForm({ ...form, content_themes: e.target.value })} />
        <button className="btn" disabled={!payloadCanAction("create_competitor")} title={!payloadCanAction("create_competitor") ? "无权限执行此操作" : ""} onClick={create}>建档</button>
        {message && <span className="text-sm text-slate-500 ml-2">{message}</span>}
      </div>

      {comparison && (
        <div className="card">
          <h2 className="font-semibold mb-1">对比报告</h2>
          <p className="text-xs text-slate-400 mb-3">
            本品牌功能数 {comparison.brand_feature_count} · {comparison.disclaimer}
          </p>
          <div className="space-y-4">
            {comparison.competitors.map((c) => (
              <div key={c.competitor_id} className="border rounded-lg p-4 text-sm">
                <div className="flex justify-between">
                  <span className="font-semibold">{c.name}</span>
                  <span className="badge bg-purple-100 text-purple-700">
                    AI 共现样本 {c.ai_cooccurrence.sample_size}，共现率 {c.ai_cooccurrence.cooccurrence_rate ?? "-"}
                  </span>
                </div>
                <div className="grid grid-cols-3 gap-3 mt-3">
                  <div>
                    <div className="text-xs text-slate-500 mb-1">共同功能</div>
                    {c.features.shared.map((f) => <span key={f} className="badge bg-green-100 text-green-700 mr-1">{f}</span>)}
                    {c.features.shared.length === 0 && <span className="text-slate-400">无</span>}
                  </div>
                  <div>
                    <div className="text-xs text-slate-500 mb-1">本品牌独有</div>
                    {c.features.brand_only.map((f) => <span key={f} className="badge bg-blue-100 text-blue-700 mr-1">{f}</span>)}
                  </div>
                  <div>
                    <div className="text-xs text-slate-500 mb-1">竞品独有</div>
                    {c.features.competitor_only.map((f) => <span key={f} className="badge bg-amber-100 text-amber-700 mr-1">{f}</span>)}
                  </div>
                </div>
                <div className="text-slate-500 mt-3 text-xs">
                  内容主题：{c.content_themes.join("、") || "-"} · 公开信源 {c.public_sources_count} 个 ·
                  定位：{c.positioning || "-"}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="card">
        <h2 className="font-semibold mb-3">竞品档案（{competitors.length}）</h2>
        <div className="space-y-2 text-sm">
          {competitors.map((c) => (
            <div key={c.id} className="border rounded p-3">
              <div className="font-medium">{c.name} {c.website_url && (
                <a className="text-brand underline text-xs" href={c.website_url} target="_blank" rel="noreferrer">{c.website_url}</a>
              )}</div>
              <div className="text-slate-500 mt-1">{c.positioning} · 目标用户：{c.target_users || "-"}</div>
              <div className="text-slate-500">功能：{c.features.join("、") || "-"}</div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

// Stage 17 / T4 / P3 / Phase 3B — RISK-FE-1：统一页面级访问守卫（path 与路由首段一致）。
export default function CompetitorsPage() {
  return (
    <ProtectedRoute path="/competitors">
      <CompetitorsPageContent />
    </ProtectedRoute>
  );
}
