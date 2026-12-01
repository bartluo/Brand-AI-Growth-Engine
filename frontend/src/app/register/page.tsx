"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { apiFetch } from "@/lib/api";
import { storeAuth } from "@/lib/auth";

export default function RegisterPage() {
  const router = useRouter();
  const [form, setForm] = useState({
    username: "", email: "", password: "", full_name: "", org_name: "",
  });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError("");
    try {
      const resp = await apiFetch<{ access_token: string; refresh_token: string }>(
        "/api/v1/auth/register",
        { method: "POST", body: JSON.stringify(form) },
      );
      storeAuth(resp.access_token, resp.refresh_token);
      router.push("/");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center bg-slate-50">
      <div className="w-full max-w-sm card">
        <h1 className="text-2xl font-bold mb-1 text-center">创建账号</h1>
        <p className="text-sm text-slate-500 mb-6 text-center">注册后你将自动成为组织管理员</p>

        <form onSubmit={submit} className="space-y-3">
          <div>
            <label className="label">用户名</label>
            <input className="input" value={form.username} minLength={3} maxLength={80}
              onChange={(e) => setForm({ ...form, username: e.target.value })} required />
          </div>
          <div>
            <label className="label">邮箱</label>
            <input type="email" className="input" value={form.email}
              onChange={(e) => setForm({ ...form, email: e.target.value })} required />
          </div>
          <div>
            <label className="label">密码（≥ 6 位）</label>
            <input type="password" className="input" value={form.password} minLength={6}
              onChange={(e) => setForm({ ...form, password: e.target.value })} required />
          </div>
          <div>
            <label className="label">姓名（可选）</label>
            <input className="input" value={form.full_name}
              onChange={(e) => setForm({ ...form, full_name: e.target.value })} />
          </div>
          <div>
            <label className="label">组织名称（可选，注册后自动创建）</label>
            <input className="input" value={form.org_name}
              onChange={(e) => setForm({ ...form, org_name: e.target.value })}
              placeholder="如：我的品牌公司" />
          </div>

          {error && <div className="text-red-600 text-sm bg-red-50 rounded px-3 py-2">{error}</div>}

          <button type="submit" className="btn w-full" disabled={loading}>
            {loading ? "注册中…" : "注册并登录"}
          </button>
        </form>

        <div className="mt-4 text-center text-sm text-slate-500">
          已有账号？<Link href="/login" className="text-brand hover:underline">登录</Link>
        </div>
      </div>
    </div>
  );
}
