"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";
import { payloadCanAction, ActionCode } from "@/lib/auth";
import ProtectedRoute from "@/components/protected-route";

type Brand = { id: string; name: string };
type Question = {
  id: string;
  question_text: string;
  language: string;
  category: string;
  frequency: string;
  priority: number;
  is_template: boolean;
  status: string;
};

const CATEGORIES: Record<string, string> = {
  brand: "品牌词", product: "产品词", industry: "行业词", scenario: "场景词",
  user_need: "用户需求", comparison: "对比", recommendation: "推荐", long_tail: "长尾",
};

function QuestionsPageContent() {
  const [brands, setBrands] = useState<Brand[]>([]);
  const [brandId, setBrandId] = useState("");
  const [questions, setQuestions] = useState<Question[]>([]);
  const [total, setTotal] = useState(0);
  const [category, setCategory] = useState("");
  const [form, setForm] = useState({ question_text: "", category: "brand", language: "zh-CN", priority: 3 });
  const [message, setMessage] = useState("");

  async function loadBrands() {
    const data = await apiFetch<{ items: Brand[] }>("/api/v1/brands?page_size=100");
    setBrands(data.items);
    if (data.items[0]) setBrandId(data.items[0].id);
  }
  async function load(id: string, cat = "") {
    const qs = new URLSearchParams({ brand_id: id, page_size: "200" });
    if (cat) qs.set("category", cat);
    const data = await apiFetch<{ items: Question[]; total: number }>(`/api/v1/questions?${qs}`);
    setQuestions(data.items);
    setTotal(data.total);
  }
  useEffect(() => {
    loadBrands().catch((e) => setMessage(e.message));
  }, []);
  useEffect(() => {
    if (brandId) load(brandId, category);
  }, [brandId, category]);

  async function create() {
    if (!form.question_text.trim()) return setMessage("请输入问题内容");
    await apiFetch("/api/v1/questions", {
      method: "POST",
      body: JSON.stringify({ brand_id: brandId, ...form }),
    });
    setForm({ ...form, question_text: "" });
    setMessage("问题已创建");
    load(brandId, category);
  }

  async function archive(id: string) {
    await apiFetch(`/api/v1/questions/${id}`, { method: "DELETE" });
    setMessage("已归档");
    load(brandId, category);
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">测试问题库</h1>
      <div className="card space-y-3">
        <div className="flex gap-3">
          <select className="input flex-1" value={brandId} onChange={(e) => setBrandId(e.target.value)}>
            {brands.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
          </select>
          <select className="input flex-1" value={category} onChange={(e) => setCategory(e.target.value)}>
            <option value="">全部分类（{total}）</option>
            {Object.entries(CATEGORIES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </div>
        <div className="grid grid-cols-3 gap-3">
          <input className="input col-span-2" placeholder="新增问题（可随时编辑）"
            value={form.question_text} onChange={(e) => setForm({ ...form, question_text: e.target.value })} />
          <select className="input" value={form.category}
            onChange={(e) => setForm({ ...form, category: e.target.value })}>
            {Object.entries(CATEGORIES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </div>
        <div className="flex gap-3 items-center">
          <select className="input w-40" value={form.language}
            onChange={(e) => setForm({ ...form, language: e.target.value })}>
            <option value="zh-CN">中文</option>
            <option value="en-US">English</option>
          </select>
          <button className="btn" disabled={!payloadCanAction("create_question")} title={!payloadCanAction("create_question") ? "无权限执行此操作" : ""} onClick={create}>添加问题</button>
          {message && <span className="text-sm text-slate-500">{message}</span>}
        </div>
      </div>

      <div className="card">
        <h2 className="font-semibold mb-3">问题列表（显示 {questions.length} 条）</h2>
        <div className="space-y-2 text-sm">
          {questions.map((q) => (
            <div key={q.id} className="border rounded-lg p-3 flex justify-between items-start gap-3">
              <div>
                <div className="flex gap-2 mb-1">
                  <span className="badge bg-blue-100 text-blue-700">{CATEGORIES[q.category] || q.category}</span>
                  <span className="badge bg-slate-100">{q.language}</span>
                  {q.is_template && <span className="badge bg-purple-100 text-purple-700">模板</span>}
                  {q.status === "archived" && <span className="badge bg-amber-100 text-amber-700">已归档</span>}
                </div>
                <p>{q.question_text}</p>
              </div>
              {q.status === "active" && (
                <button className="btn-ghost shrink-0" disabled={!payloadCanAction("archive_question")} title={!payloadCanAction("archive_question") ? "无权限执行此操作" : ""} onClick={() => archive(q.id)}>归档</button>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

// Stage 17 / T4 / P3 / Phase 3B — RISK-FE-1：统一页面级访问守卫（path 与路由首段一致）。
export default function QuestionsPage() {
  return (
    <ProtectedRoute path="/questions">
      <QuestionsPageContent />
    </ProtectedRoute>
  );
}
