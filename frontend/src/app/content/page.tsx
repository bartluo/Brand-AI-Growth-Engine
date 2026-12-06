"use client";

import { useEffect, useMemo, useState } from "react";
import { apiFetch } from "@/lib/api";
import { payloadCanAction, ActionCode } from "@/lib/auth";
import ProtectedRoute from "@/components/protected-route";

type Brand = { id: string; name: string };
type Topic = {
  id: string;
  title: string;
  content_type: string;
  target_audience: string;
  target_question: string;
  search_intent: string;
  keywords: string[];
  outline: string[];
  platform_suggestions: string[];
  priority_score: number;
  expected_effect: string;
  planned_date: string | null;
  status: string;
};
type Asset = Topic & {
  topic_id: string | null;
  body: string;
  status: string;
  current_version: number;
  generation_meta: { status?: string; model?: string; sources?: unknown[] };
  fact_check_report: {
    passed?: boolean;
    unverifiable_items?: { sentence: string; reason: string; severity: string }[];
    warnings?: { code: string; message: string }[];
    citations_used?: string[];
  };
  quality_scores: {
    overall?: number;
    categories?: Record<string, { score: number; rule: string; evidence: Record<string, unknown> }>;
  };
  reviewer_note: string | null;
  published_at: string | null;
};
type Version = { version: number; status: string; change_note: string | null; created_at: string };

const TYPE_LABELS: Record<string, string> = {
  brand_intro: "品牌介绍", product_intro: "产品介绍", guide: "使用指南",
  industry_article: "行业知识", solution: "场景方案", faq: "FAQ",
  comparison: "对比文章", tutorial: "教程", case_study: "案例文章", release_note: "更新说明",
};
const STATUS_STYLE: Record<string, string> = {
  draft: "bg-slate-100 text-slate-700",
  reviewing: "bg-amber-100 text-amber-700",
  approved: "bg-blue-100 text-blue-700",
  rejected: "bg-red-100 text-red-700",
  published: "bg-green-100 text-green-700",
  planned: "bg-slate-100",
  generating: "bg-amber-100 text-amber-700",
};

function ContentPageContent() {
  const [brands, setBrands] = useState<Brand[]>([]);
  const [brandId, setBrandId] = useState("");
  const [tab, setTab] = useState<"topics" | "assets">("topics");
  const [topics, setTopics] = useState<Topic[]>([]);
  const [assets, setAssets] = useState<Asset[]>([]);
  const [asset, setAsset] = useState<Asset | null>(null);
  const [versions, setVersions] = useState<Version[]>([]);
  const [draftBody, setDraftBody] = useState("");
  const [message, setMessage] = useState("");

  async function loadBrands() {
    const data = await apiFetch<{ items: Brand[] }>("/api/v1/brands?page_size=100");
    setBrands(data.items);
    if (data.items[0]) setBrandId(data.items[0].id);
  }
  async function loadTopics(id: string) {
    const data = await apiFetch<{ items: Topic[] }>(`/api/v1/content/topics?brand_id=${id}&page_size=100`);
    setTopics(data.items);
  }
  async function loadAssets(id: string) {
    const data = await apiFetch<{ items: Asset[] }>(`/api/v1/content/assets?brand_id=${id}&page_size=50`);
    setAssets(data.items);
    const running = data.items.some((x) => x.generation_meta.status === "queued" || x.generation_meta.status === "generating");
    return running;
  }
  useEffect(() => {
    loadBrands().catch((e) => setMessage(e.message));
  }, []);
  useEffect(() => {
    if (!brandId) return;
    loadTopics(brandId);
    const timer = setInterval(() => loadAssets(brandId).catch(() => undefined), 5000);
    loadAssets(brandId);
    return () => clearInterval(timer);
  }, [brandId]);

  async function generate(topicId: string) {
    setMessage("已提交生成任务，Worker 正在检索知识库并调用 LLM…");
    await apiFetch("/api/v1/content/assets/generate", {
      method: "POST",
      body: JSON.stringify({ topic_id: topicId }),
    });
    setTab("assets");
    await loadAssets(brandId);
  }

  async function openAsset(item: Asset) {
    const full = await apiFetch<Asset>(`/api/v1/content/assets/${item.id}`);
    setAsset(full);
    setDraftBody(full.body);
    setVersions(await apiFetch<Version[]>(`/api/v1/content/assets/${item.id}/versions`));
  }

  async function action(path: string, body?: unknown) {
    const updated = await apiFetch<Asset>(`/api/v1/content/assets/${asset?.id}${path}`, {
      method: "POST",
      body: body ? JSON.stringify(body) : undefined,
    });
    setAsset(updated);
    setDraftBody(updated.body);
    await loadAssets(brandId);
    setVersions(await apiFetch<Version[]>(`/api/v1/content/assets/${updated.id}/versions`));
  }

  async function saveEdit() {
    const updated = await apiFetch<Asset>(`/api/v1/content/assets/${asset?.id}`, {
      method: "PATCH",
      body: JSON.stringify({ body: draftBody, change_note: "后台编辑器人工修改" }),
    });
    setAsset(updated);
    setMessage("已保存新版本并重新核验");
  }

  const qualityEntries = useMemo(
    () => Object.entries(asset?.quality_scores.categories || {}),
    [asset],
  );

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">GEO 内容工厂</h1>
      <div className="card flex gap-4 items-center">
        <select className="input max-w-sm" value={brandId} onChange={(e) => setBrandId(e.target.value)}>
          {brands.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
        </select>
        <div className="flex gap-2">
          <button className={`btn-ghost ${tab === "topics" ? "bg-brand text-white" : ""}`}
            onClick={() => setTab("topics")}>选题规划（{topics.length}）</button>
          <button className={`btn-ghost ${tab === "assets" ? "bg-brand text-white" : ""}`}
            onClick={() => setTab("assets")}>内容资产（{assets.length}）</button>
        </div>
        {message && <span className="text-sm text-slate-500">{message}</span>}
      </div>

      {tab === "topics" && (
        <div className="card space-y-3">
          {topics.map((t) => (
            <div key={t.id} className="border rounded-lg p-4 text-sm">
              <div className="flex justify-between gap-3">
                <div>
                  <div className="font-semibold">{t.title}</div>
                  <div className="mt-1 flex gap-2 flex-wrap">
                    <span className="badge bg-blue-50 text-blue-700">{TYPE_LABELS[t.content_type] || t.content_type}</span>
                    <span className="badge bg-slate-100">{t.search_intent}</span>
                    <span className="badge bg-purple-100 text-purple-700">优先级 {t.priority_score}</span>
                    {t.planned_date && <span className="badge bg-slate-100">{t.planned_date.slice(0, 10)}</span>}
                  </div>
                </div>
                <button className="btn shrink-0" disabled={!payloadCanAction("generate_content")} title={!payloadCanAction("generate_content") ? "无权限执行此操作" : ""} onClick={() => generate(t.id)}>生成内容</button>
              </div>
              <div className="mt-2 text-slate-600">目标问题：{t.target_question}</div>
              <div className="text-slate-500">受众：{t.target_audience}</div>
              <div className="text-slate-500">关键词：{t.keywords.join(" / ")}</div>
              <div className="text-slate-500">发布建议：{t.platform_suggestions.join("、")}</div>
            </div>
          ))}
        </div>
      )}

      {tab === "assets" && !asset && (
        <div className="card space-y-3">
          {assets.length === 0 && <p className="text-slate-500">暂无内容资产，请从选题规划生成。</p>}
          {assets.map((a) => (
            <button key={a.id} onClick={() => openAsset(a)}
              className="w-full text-left border rounded-lg p-4 text-sm hover:bg-slate-50">
              <div className="flex justify-between">
                <span className="font-semibold">{a.title}</span>
                <span className={`badge ${STATUS_STYLE[a.status]}`}>{a.status} v{a.current_version}</span>
              </div>
              <div className="text-slate-500 mt-1">
                生成状态：{a.generation_meta.status || "-"} · 总分 {a.quality_scores.overall ?? "-"}
              </div>
            </button>
          ))}
        </div>
      )}

      {asset && (
        <div className="space-y-4">
          <button className="btn-ghost" onClick={() => setAsset(null)}>← 返回列表</button>
          <div className="card space-y-3">
            <div className="flex justify-between items-start">
              <div>
                <h2 className="font-bold text-lg">{asset.title}</h2>
                <div className="text-sm text-slate-500">模型：{asset.generation_meta.model || "-"} · 状态：
                  <span className={`badge ${STATUS_STYLE[asset.status]}`}>{asset.status}</span>
                </div>
              </div>
              <div className="space-x-2">
                <button className="btn-ghost" disabled={!payloadCanAction("audit_content")} title={!payloadCanAction("audit_content") ? "无权限执行此操作" : ""} onClick={() => action("/fact-check")}>重新核验</button>
                {asset.status === "draft" && <button className="btn-ghost" disabled={!payloadCanAction("audit_content")} title={!payloadCanAction("audit_content") ? "无权限执行此操作" : ""} onClick={() => action("/submit")}>提交审核</button>}
                {asset.status === "reviewing" && <button className="btn" disabled={!payloadCanAction("audit_content")} title={!payloadCanAction("audit_content") ? "无权限执行此操作" : ""} onClick={() => action("/approve", { note: "后台审核通过" })}>通过</button>}
                {asset.status === "reviewing" && <button className="btn-ghost" disabled={!payloadCanAction("audit_content")} title={!payloadCanAction("audit_content") ? "无权限执行此操作" : ""} onClick={() => action("/reject", { note: "需要补充来源" })}>驳回</button>}
                {asset.status === "approved" && <button className="btn" disabled={!payloadCanAction("publish_content")} title={!payloadCanAction("publish_content") ? "无权限执行此操作" : ""} onClick={() => action("/publish")}>标记发布</button>}
              </div>
            </div>

            <div className="grid grid-cols-7 gap-2">
              {qualityEntries.map(([key, q]) => (
                <div key={key} className="border rounded p-2 text-center">
                  <div className="font-bold text-brand">{q.score}</div>
                  <div className="text-[10px] text-slate-500">{key}</div>
                </div>
              ))}
            </div>

            <div className="grid grid-cols-2 gap-4">
              <div>
                <label className="label">正文编辑器（保存即创建版本并重新评分）</label>
                <textarea className="input h-96 font-mono text-xs" value={draftBody}
                  onChange={(e) => setDraftBody(e.target.value)} />
                <button className="btn mt-2" disabled={!payloadCanAction("generate_content")} title={!payloadCanAction("generate_content") ? "无权限执行此操作" : ""} onClick={saveEdit}>保存修改</button>
              </div>
              <div className="space-y-3 text-sm">
                <div>
                  <h3 className="font-semibold">事实核验</h3>
                  <p className={asset.fact_check_report.passed ? "text-green-600" : "text-amber-600"}>
                    {asset.fact_check_report.passed ? "未发现未验证高风险表述" : `${(asset.fact_check_report.unverifiable_items || []).length} 个待核实项`}
                  </p>
                  <ul className="list-disc ml-5 text-xs text-slate-600 mt-1 space-y-1">
                    {(asset.fact_check_report.unverifiable_items || []).map((item, i) => (
                      <li key={i}>{item.reason}：{item.sentence}</li>
                    ))}
                  </ul>
                </div>
                <div>
                  <h3 className="font-semibold">评分依据</h3>
                  <div className="text-xs text-slate-600 space-y-1 max-h-40 overflow-auto">
                    {qualityEntries.map(([key, q]) => <p key={key}>{key}：{q.rule}</p>)}
                  </div>
                </div>
                <div>
                  <h3 className="font-semibold">版本记录（{versions.length}）</h3>
                  {versions.map((v) => (
                    <div key={v.version} className="text-xs border-b py-1">
                      v{v.version} · {v.status} · {v.change_note}
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

// Stage 17 / T4 / P3 / Phase 3B — RISK-FE-1：统一页面级访问守卫（path 与路由首段一致）。
export default function ContentPage() {
  return (
    <ProtectedRoute path="/content">
      <ContentPageContent />
    </ProtectedRoute>
  );
}
