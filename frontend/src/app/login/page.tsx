"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { apiFetch } from "@/lib/api";
import { storeAuth } from "@/lib/auth";

export default function LoginPage() {
  const router = useRouter();
  const params = useSearchParams();
  const next = params.get("next") || "/";
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("Admin@2026!Secure");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError("");
    try {
      const resp = await apiFetch<{ access_token: string; refresh_token: string }>(
        "/api/v1/auth/login",
        { method: "POST", body: JSON.stringify({ username, password }) },
      );
      storeAuth(resp.access_token, resp.refresh_token);
      router.push(next);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center bg-slate-50">
      <div className="w-full max-w-sm card">
        <h1 className="text-2xl font-bold mb-1 text-center">品牌 AI 增长引擎</h1>
        <p className="text-sm text-slate-500 mb-6 text-center">登录以继续</p>

        <form onSubmit={submit} className="space-y-3">
          <div>
            <label className="label">用户名</label>
            <input className="input" value={username} onChange={(e) => setUsername(e.target.value)} required />
          </div>
          <div>
            <label className="label">密码</label>
            <input type="password" className="input" value={password}
              onChange={(e) => setPassword(e.target.value)} required />
          </div>

          {error && <div className="text-red-600 text-sm bg-red-50 rounded px-3 py-2">{error}</div>}

          <button type="submit" className="btn w-full" disabled={loading}>
            {loading ? "登录中…" : "登录"}
          </button>
        </form>

        <div className="mt-4 text-center text-sm text-slate-500">
          还没有账号？<Link href="/register" className="text-brand hover:underline">注册</Link>
        </div>
      </div>
    </div>
  );
}
