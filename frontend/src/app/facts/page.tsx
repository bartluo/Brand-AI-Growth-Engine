"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";
import { payloadCanAction, ActionCode } from "@/lib/auth";
import ProtectedRoute from "@/components/protected-route";

type Brand = { id: string; name: string };
type Fact = {
  id: string;
  fact_type: string;
  content: string;
  source_name: string | null;
  source_url: string | null;
  confidence: number;
  review_status: string;
  fact_version: number;
  verified_at: string | null;
};

const STATUS_STYLE: Record<string, string> = {
  verified: "bg-green-100 text-green-700",
  pending: "bg-amber-100 text-amber-700",
  speculation: "bg-slate-200 text-slate-600",
};

function FactsPageContent() {
  const [brands, setBrands] = useState<Brand[]>([]);
  const [brandId, setBrandId] = useState("");
  const [facts, setFacts] = useState<Fact[]>([]);
  const [form, setForm] = useState({
    fact_type: "claim",
    content: "",
    source_name: "",
    source_url: "",
    confidence: 0.5,
    review_status: "pending",
  });
  const [message, setMessage] = useState("");

  async function loadBrands() {
    const data = await apiFetch<{ items: Brand[] }>("/api/v1/brands?page_size=100");
    setBrands(data.items);
    if (data.items[0]) {
      setBrandId(data.items[0].id);
      loadFacts(data.items[0].id);
    }
  }
  async function loadFacts(id: string) {
    const data = await apiFetch<{ items: Fact[] }>(`/api/v1/facts?brand_id=${id}&page_size=100`);
    setFacts(data.items);
  }
  useEffect(() => {
    loadBrands().catch((e) => setMessage(e.message));
  }, []);

  async function submit() {
    setMessage("提交中…");
    try {
      await apiFetch("/api/v1/facts", {
        method: "POST",
        body: JSON.stringify({ brand_id: brandId, ...form }),
      });
      setForm({ ...form, content: "", source_name: "", source_url: "" });
      setMessage("事实已保存");
      await loadFacts(brandId);
    } catch (e) {
      setMessage((e as Error).message);
    }
  }

  async function verify(id: string) {
    await apiFetch(`/api/v1/facts/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ review_status: "verified" }),
    });
    await loadFacts(brandId);
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">品牌事实库</h1>
      <div className="card space-y-3">
        <select
          className="input"
          value={brandId}
          onChange={(e) => {
            setBrandId(e.target.value);
            loadFacts(e.target.value);
          }}
        >
          {brands.map((b) => (
            <option key={b.id} value={b.id}>{b.name}</option>
          ))}
        </select>
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="label">事实类别</label>
            <select
              className="input"
              value={form.fact_type}
              onChange={(e) => setForm({ ...form, fact_type: e.target.value })}
            >
              {["profile", "claim", "statistic", "contact", "faq", "pricing", "other"].map((t) => (
                <option key={t}>{t}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="label">审核状态</label>
            <select
              className="input"
              value={form.review_status}
              onChange={(e) => setForm({ ...form, review_status: e.target.value })}
            >
              <option value="pending">待验证</option>
              <option value="verified">已验证（须填来源链接）</option>
              <option value="speculation">推测内容</option>
            </select>
          </div>
        </div>
        <div>
          <label className="label">事实内容</label>
          <textarea className="input" rows={3} value={form.content}
            onChange={(e) => setForm({ ...form, content: e.target.value })} />
        </div>
        <div className="grid grid-cols-2 gap-3">
          <input className="input" placeholder="信息来源名称" value={form.source_name}
            onChange={(e) => setForm({ ...form, source_name: e.target.value })} />
          <input className="input" placeholder="来源链接 URL" value={form.source_url}
            onChange={(e) => setForm({ ...form, source_url: e.target.value })} />
        </div>
        <div>
          <label className="label">可信等级（0–1）：{form.confidence}</label>
          <input type="range" min={0} max={1} step={0.05} value={form.confidence}
            onChange={(e) => setForm({ ...form, confidence: Number(e.target.value) })} />
        </div>
        <button className="btn" disabled={!payloadCanAction("create_fact")} title={!payloadCanAction("create_fact") ? "无权限执行此操作" : ""} onClick={submit}>保存事实</button>
        {message && <p className="text-sm text-slate-500">{message}</p>}
      </div>

      <div className="card">
        <h2 className="font-semibold mb-3">事实列表（{facts.length}）</h2>
        <div className="space-y-3">
          {facts.map((f) => (
            <div key={f.id} className="border rounded-lg p-4 text-sm">
              <div className="flex justify-between">
                <span className="badge bg-slate-100 text-slate-600">{f.fact_type}</span>
                <span className={`badge ${STATUS_STYLE[f.review_status]}`}>{f.review_status}</span>
              </div>
              <p className="mt-2">{f.content}</p>
              <p className="text-slate-500 mt-1">
                可信度 {Number(f.confidence)} · v{f.fact_version} ·{" "}
                {f.source_url ? (
                  <a className="text-brand underline" href={f.source_url} target="_blank" rel="noreferrer">
                    {f.source_name || f.source_url}
                  </a>
                ) : (
                  "无来源"
                )}
              </p>
              {f.review_status !== "verified" && f.source_url && (
                <button className="btn-ghost mt-2" disabled={!payloadCanAction("verify_fact")} title={!payloadCanAction("verify_fact") ? "无权限执行此操作" : ""} onClick={() => verify(f.id)}>标记为已验证</button>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

// Stage 17 / T4 / P3 / Phase 3B — RISK-FE-1：统一页面级访问守卫（path 与路由首段一致）。
export default function FactsPage() {
  return (
    <ProtectedRoute path="/facts">
      <FactsPageContent />
    </ProtectedRoute>
  );
}
