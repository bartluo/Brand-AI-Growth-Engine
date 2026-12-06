"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";
import { payloadCanAction, ActionCode } from "@/lib/auth";
import ProtectedRoute from "@/components/protected-route";

type Brand = {
  id: string;
  name: string;
  name_en: string | null;
  slug: string;
  website_url: string | null;
  description: string | null;
  positioning: string | null;
  industry: string | null;
  target_market: string | null;
  target_users: string | null;
  core_values: string | null;
  keywords: string[];
  contact: Record<string, unknown>;
  social_links: Record<string, unknown>;
  status: string;
  created_at: string;
};

const EMPTY = {
  name: "",
  slug: "",
  name_en: "",
  website_url: "",
  description: "",
  positioning: "",
  industry: "",
  target_market: "",
  target_users: "",
  core_values: "",
  keywords: "",
};

const FIELD_LABELS: Record<string, string> = {
  name: "品牌名称",
  slug: "品牌标识（URL）",
  name_en: "英文名称",
  website_url: "官网地址",
  description: "品牌简介",
  positioning: "核心定位",
  industry: "所属行业",
  target_market: "目标市场",
  target_users: "目标用户",
  core_values: "核心价值",
  keywords: "关键词（逗号分隔）",
};

const STATUS_MAP: Record<string, string> = {
  active: "活跃",
  inactive: "未启用",
  archived: "已归档",
};

function BrandsPageContent() {
  const [brands, setBrands] = useState<Brand[]>([]);
  const [form, setForm] = useState(EMPTY);
  const [message, setMessage] = useState("");

  async function load() {
    const data = await apiFetch<{ items: Brand[] }>("/api/v1/brands?page_size=100");
    setBrands(data.items);
  }
  useEffect(() => {
    load().catch((e) => setMessage(e.message));
  }, []);

  async function submit() {
    setMessage("提交中…");
    try {
      await apiFetch("/api/v1/brands", {
        method: "POST",
        body: JSON.stringify({
          ...form,
          keywords: form.keywords.split(",").map((s) => s.trim()).filter(Boolean),
        }),
      });
      setForm(EMPTY);
      setMessage("创建成功");
      await load();
    } catch (e) {
      setMessage((e as Error).message);
    }
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">品牌档案</h1>
      <div className="card space-y-3">
        <h2 className="font-semibold">新建品牌</h2>
        <div className="grid grid-cols-2 gap-3">
          {(Object.keys(EMPTY) as (keyof typeof EMPTY)[]).map((key) => (
            <div key={key}>
              <label className="label">{FIELD_LABELS[key] || key}</label>
              <input
                className="input"
                value={form[key]}
                onChange={(e) => setForm({ ...form, [key]: e.target.value })}
              />
            </div>
          ))}
        </div>
        <button className="btn" disabled={!payloadCanAction("create_brand")} title={!payloadCanAction("create_brand") ? "无权限执行此操作" : ""} onClick={submit}>创建品牌</button>
        {message && <p className="text-sm text-slate-500">{message}</p>}
      </div>

      <div className="card">
        <h2 className="font-semibold mb-3">品牌列表（{brands.length}）</h2>
        <div className="space-y-3">
          {brands.map((b) => (
            <div key={b.id} className="border rounded-lg p-4 text-sm">
              <div className="flex justify-between">
                <span className="font-semibold">{b.name}</span>
                <span className="badge bg-slate-100 text-slate-600">{STATUS_MAP[b.status] || b.status}</span>
              </div>
              <div className="text-slate-500 mt-1">
                {b.industry || "未填行业"} · {b.target_market || "未填目标市场"} ·{" "}
                {b.website_url || "未填官网"}
              </div>
              <div className="text-slate-500">ID：{b.id}</div>
              <div className="text-slate-500">定位：{b.positioning || "未填写"}</div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

// Stage 17 / T4 / P3 / Phase 3B — RISK-FE-1：统一页面级访问守卫。
// 业务主体（含全部 useState/useEffect/API/表单逻辑）原样下沉为 BrandsPageContent，
// 仅在 ProtectedRoute 判定 authorized 后才挂载；无权限时业务组件、请求与轮询均不启动。
export default function BrandsPage() {
  return (
    <ProtectedRoute path="/brands">
      <BrandsPageContent />
    </ProtectedRoute>
  );
}
