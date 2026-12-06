"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";
import { payloadCanAction, ActionCode } from "@/lib/auth";
import ProtectedRoute from "@/components/protected-route";

type Brand = { id: string; name: string };
type Product = {
  id: string;
  brand_id: string;
  name: string;
  description: string | null;
  core_features: string[];
  advantages: string[];
  use_cases: string[];
  target_users: string | null;
  pricing: Record<string, unknown>;
  version: string | null;
  product_url: string | null;
  faq: Record<string, unknown>[];
  status: string;
};

function ProductsPageContent() {
  const [brands, setBrands] = useState<Brand[]>([]);
  const [brandId, setBrandId] = useState("");
  const [products, setProducts] = useState<Product[]>([]);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [features, setFeatures] = useState("");
  const [message, setMessage] = useState("");

  async function loadBrands() {
    const data = await apiFetch<{ items: Brand[] }>("/api/v1/brands?page_size=100");
    setBrands(data.items);
    if (data.items[0]) setBrandId(data.items[0].id);
  }
  async function loadProducts(id: string) {
    if (!id) return;
    const data = await apiFetch<{ items: Product[] }>(`/api/v1/products?brand_id=${id}&page_size=100`);
    setProducts(data.items);
  }
  useEffect(() => {
    loadBrands().catch((e) => setMessage(e.message));
  }, []);

  async function submit() {
    if (!brandId) return setMessage("请先选择品牌");
    setMessage("提交中…");
    try {
      await apiFetch("/api/v1/products", {
        method: "POST",
        body: JSON.stringify({
          brand_id: brandId,
          name,
          description,
          core_features: features.split("\n").map((s) => s.trim()).filter(Boolean),
        }),
      });
      setName("");
      setDescription("");
      setFeatures("");
      setMessage("创建成功");
      await loadProducts(brandId);
    } catch (e) {
      setMessage((e as Error).message);
    }
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">产品管理</h1>
      <div className="card space-y-3">
        <div>
          <label className="label">所属品牌</label>
          <select
            className="input"
            value={brandId}
            onChange={(e) => {
              setBrandId(e.target.value);
              loadProducts(e.target.value);
            }}
          >
            {brands.map((b) => (
              <option key={b.id} value={b.id}>{b.name}</option>
            ))}
          </select>
        </div>
        <div>
          <label className="label">产品名称</label>
          <input className="input" value={name} onChange={(e) => setName(e.target.value)} />
        </div>
        <div>
          <label className="label">产品介绍</label>
          <textarea className="input" rows={3} value={description} onChange={(e) => setDescription(e.target.value)} />
        </div>
        <div>
          <label className="label">核心功能（每行一条）</label>
          <textarea className="input" rows={3} value={features} onChange={(e) => setFeatures(e.target.value)} />
        </div>
        <button className="btn" disabled={!payloadCanAction("create_product")} title={!payloadCanAction("create_product") ? "无权限执行此操作" : ""} onClick={submit}>创建产品</button>
        {message && <p className="text-sm text-slate-500">{message}</p>}
      </div>

      <div className="card">
        <h2 className="font-semibold mb-3">产品列表（{products.length}）</h2>
        <div className="space-y-3">
          {products.map((p) => (
            <div key={p.id} className="border rounded-lg p-4 text-sm">
              <div className="flex justify-between">
                <span className="font-semibold">{p.name}</span>
                <span className="badge bg-slate-100 text-slate-600">{p.status}</span>
              </div>
              <div className="text-slate-500 mt-1">{p.description || "无介绍"}</div>
              <ul className="list-disc ml-5 text-slate-500">
                {p.core_features.map((f, i) => (
                  <li key={i}>{f}</li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

// Stage 17 / T4 / P3 / Phase 3B — RISK-FE-1：统一页面级访问守卫（path 与路由首段一致）。
export default function ProductsPage() {
  return (
    <ProtectedRoute path="/products">
      <ProductsPageContent />
    </ProtectedRoute>
  );
}
