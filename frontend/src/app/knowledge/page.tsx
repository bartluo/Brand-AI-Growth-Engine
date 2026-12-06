"use client";

import { useEffect, useRef, useState } from "react";
import { apiFetch } from "@/lib/api";
import { payloadCanAction, ActionCode } from "@/lib/auth";
import ProtectedRoute from "@/components/protected-route";

type Brand = { id: string; name: string };
type Doc = {
  id: string;
  title: string;
  doc_type: string;
  status: string;
  error_detail: string | null;
  doc_version: number;
  token_count: number | null;
  embedding_model: string | null;
  created_at: string;
};

const STATUS_STYLE: Record<string, string> = {
  ready: "bg-green-100 text-green-700",
  pending: "bg-amber-100 text-amber-700",
  processing: "bg-blue-100 text-blue-700",
  failed: "bg-red-100 text-red-700",
  archived: "bg-slate-200 text-slate-600",
};

function KnowledgePageContent() {
  const [brands, setBrands] = useState<Brand[]>([]);
  const [brandId, setBrandId] = useState("");
  const [docs, setDocs] = useState<Doc[]>([]);
  const [title, setTitle] = useState("");
  const [message, setMessage] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);

  async function loadBrands() {
    const data = await apiFetch<{ items: Brand[] }>("/api/v1/brands?page_size=100");
    setBrands(data.items);
    if (data.items[0]) {
      setBrandId(data.items[0].id);
      loadDocs(data.items[0].id);
    }
  }
  async function loadDocs(id: string) {
    const data = await apiFetch<{ items: Doc[] }>(
      `/api/v1/knowledge/documents?brand_id=${id}&page_size=100`
    );
    setDocs(data.items);
  }
  useEffect(() => {
    loadBrands().catch((e) => setMessage(e.message));
    const timer = setInterval(() => {
      if (brandId) loadDocs(brandId).catch(() => undefined);
    }, 4000);
    return () => clearInterval(timer);
  }, [brandId]);

  async function upload() {
    const file = fileRef.current?.files?.[0];
    if (!file || !brandId) {
      setMessage("请选择品牌与文件");
      return;
    }
    const form = new FormData();
    form.append("file", file);
    form.append("brand_id", brandId);
    if (title) form.append("title", title);
    setMessage("上传中，已进入异步处理队列…");
    try {
      await apiFetch("/api/v1/knowledge/documents", { method: "POST", body: form });
      setTitle("");
      if (fileRef.current) fileRef.current.value = "";
      setMessage("上传成功，等待 Worker 解析与向量化");
      await loadDocs(brandId);
    } catch (e) {
      setMessage((e as Error).message);
    }
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">知识文档</h1>
      <div className="card space-y-3">
        <select className="input" value={brandId}
          onChange={(e) => {
            setBrandId(e.target.value);
            loadDocs(e.target.value);
          }}>
          {brands.map((b) => (
            <option key={b.id} value={b.id}>{b.name}</option>
          ))}
        </select>
        <input className="input" placeholder="文档标题（可选，默认用文件名）"
          value={title} onChange={(e) => setTitle(e.target.value)} />
        <input ref={fileRef} type="file"
          accept=".pdf,.docx,.md,.markdown,.txt,.html,.htm" />
        <p className="text-xs text-slate-400">支持 PDF / DOCX / Markdown / TXT / HTML</p>
        <button className="btn" disabled={!payloadCanAction("upload_knowledge")} title={!payloadCanAction("upload_knowledge") ? "无权限执行此操作" : ""} onClick={upload}>上传并入库</button>
        {message && <p className="text-sm text-slate-500">{message}</p>}
      </div>

      <div className="card">
        <h2 className="font-semibold mb-3">文档列表（{docs.length}，每 4 秒自动刷新状态）</h2>
        <div className="space-y-3">
          {docs.map((d) => (
            <div key={d.id} className="border rounded-lg p-4 text-sm">
              <div className="flex justify-between">
                <span className="font-semibold">{d.title} <span className="text-slate-400">v{d.doc_version}</span></span>
                <span className={`badge ${STATUS_STYLE[d.status]}`}>{d.status}</span>
              </div>
              <p className="text-slate-500 mt-1">
                {d.doc_type} · 字符数 {d.token_count ?? "-"} · 向量模型 {d.embedding_model || "待处理"}
              </p>
              {d.error_detail && <p className="text-red-600 mt-1">失败原因：{d.error_detail}</p>}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

// Stage 17 / T4 / P3 / Phase 3B — RISK-FE-1：统一页面级访问守卫（path 与路由首段一致）。
export default function KnowledgePage() {
  return (
    <ProtectedRoute path="/knowledge">
      <KnowledgePageContent />
    </ProtectedRoute>
  );
}
