"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { apiFetch } from "@/lib/api";
import { storeAuth } from "@/lib/auth";

// 登录跳转安全校验：next 只允许站内相对路径，任何外链/协议相对 URL/脚本协议/混淆输入一律回退 "/"。
// 模块内私有函数，不导出，避免为测试扩大生产公共 API。
function safeNextPath(raw: string | null): string {
  const fallback = "/";
  if (typeof raw !== "string" || raw.length === 0) return fallback;
  // 拒绝控制字符（NULL、tab、换行、DEL 等），防止 URL 解析混淆
  for (const ch of raw) {
    const code = ch.charCodeAt(0);
    if (code <= 0x1f || code === 0x7f) return fallback;
  }
  // 拒绝反斜杠混淆（浏览器可能将 \ 规范化为路径分隔符，如 /\evil.example、\\evil.example）
  if (raw.includes("\\")) return fallback;
  // 必须以单个 "/" 开头：此步同时拒绝 javascript:/data: 等协议与 "//"、"///" 协议相对 URL
  if (!raw.startsWith("/") || raw.startsWith("//")) return fallback;
  try {
    // 标准 URL 解析二次确认：基于当前 origin 解析后 origin 必须仍是本站
    const origin = typeof window === "undefined" ? "http://localhost" : window.location.origin;
    const resolved = new URL(raw, origin);
    return resolved.origin === origin ? raw : fallback;
  } catch {
    return fallback;
  }
}

export default function LoginPage() {
  const router = useRouter();
  const params = useSearchParams();
  const next = safeNextPath(params.get("next"));
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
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
