"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";
import ProtectedRoute from "@/components/protected-route";

type Brand = { id: string; name: string };
type Hit = {
  chunk_id: string;
  document_id: string;
  document_title: string;
  doc_version: number;
  source_uri: string;
  original_file: string;
  chunk_index: number;
  content: string;
  similarity: number;
  confidence: number;
};
type Result = { query: string; provider: string; model: string; total: number; hits: Hit[] };

function SearchPageContent() {
  const [brands, setBrands] = useState<Brand[]>([]);
  const [brandId, setBrandId] = useState("");
  const [query, setQuery] = useState("");
  const [topK, setTopK] = useState(5);
  const [result, setResult] = useState<Result | null>(null);
  const [message, setMessage] = useState("");

  useEffect(() => {
    apiFetch<{ items: Brand[] }>("/api/v1/brands?page_size=100")
      .then((data) => {
        setBrands(data.items);
        if (data.items[0]) setBrandId(data.items[0].id);
      })
      .catch((e) => setMessage(e.message));
  }, []);

  async function runSearch() {
    if (!query.trim()) {
      setMessage("请输入问题");
      return;
    }
    setMessage("检索中…");
    try {
      const data = await apiFetch<Result>("/api/v1/knowledge/search", {
        method: "POST",
        body: JSON.stringify({ brand_id: brandId, query, top_k: topK }),
      });
      setResult(data);
      setMessage(data.total ? `命中 ${data.total} 条真实向量检索结果` : "知识库中无匹配内容");
    } catch (e) {
      setMessage((e as Error).message);
    }
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">知识检索测试</h1>
      <div className="card space-y-3">
        <select className="input" value={brandId} onChange={(e) => setBrandId(e.target.value)}>
          {brands.map((b) => (
            <option key={b.id} value={b.id}>{b.name}</option>
          ))}
        </select>
        <textarea className="input" rows={3} placeholder="输入问题，例如：产品的核心功能是什么？"
          value={query} onChange={(e) => setQuery(e.target.value)} />
        <div className="flex items-center gap-3">
          <label className="text-sm text-slate-500">top_k</label>
          <input type="number" min={1} max={20} className="input w-24"
            value={topK} onChange={(e) => setTopK(Number(e.target.value))} />
          <button className="btn" onClick={runSearch}>执行检索</button>
        </div>
        {message && <p className="text-sm text-slate-500">{message}</p>}
      </div>

      {result && (
        <div className="card space-y-4">
          <div className="text-sm text-slate-500">
            适配器：{result.provider} / {result.model}
          </div>
          {result.hits.map((h) => (
            <div key={h.chunk_id} className="border rounded-lg p-4 text-sm">
              <div className="flex justify-between">
                <span className="font-semibold">
                  {h.document_title} <span className="text-slate-400">v{h.doc_version} · 分块 #{h.chunk_index}</span>
                </span>
                <span className="badge bg-blue-100 text-blue-700">相似度 {h.similarity}</span>
              </div>
              <p className="mt-2 whitespace-pre-wrap">{h.content}</p>
              <p className="text-slate-500 mt-2">
                来源文件：{h.original_file} · 可信等级 {h.confidence}
              </p>
              <p className="text-slate-400 break-all">{h.source_uri}</p>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// Stage 17 / T4 / P3 / Phase 3B — RISK-FE-1：统一页面级访问守卫（path 与路由首段一致）。
export default function SearchPage() {
  return (
    <ProtectedRoute path="/search">
      <SearchPageContent />
    </ProtectedRoute>
  );
}
