"use client";

// Google OAuth 授权完成后回到本页：由前端携带登录态把 state/code 转发给后端。
// 这样后端不存在任何匿名的状态变更端点，凭证也只在服务端被加密保存。
import { useEffect, useState } from "react";
import Link from "next/link";
import { apiFetch } from "@/lib/api";

type Result = { connection_status?: string; provider?: string };

export default function AnalyticsOAuthCallbackPage() {
  const [status, setStatus] = useState<"loading" | "ok" | "error">("loading");
  const [message, setMessage] = useState("正在处理 Google 授权结果…");

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const connectionId = params.get("connection_id") || "";
    const state = params.get("state") || "";
    const code = params.get("code") || "";
    const error = params.get("error") || "";
    if (error) {
      setStatus("error");
      setMessage(`Google 授权未完成：${error}`);
      return;
    }
    if (!connectionId || !state || !code) {
      setStatus("error");
      setMessage("回调参数不完整，无法完成授权");
      return;
    }
    apiFetch<Result>(`/api/v1/analytics/connections/${encodeURIComponent(connectionId)}/oauth-callback`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ state, code }),
    })
      .then((data) => {
        setStatus("ok");
        setMessage(`授权完成，连接状态：${data?.connection_status || "connected"}`);
      })
      .catch((e: unknown) => {
        setStatus("error");
        setMessage(e instanceof Error ? e.message : String(e));
      });
  }, []);

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-bold">Google 数据源授权</h1>
      <div className="card" data-testid="oauth-callback-result">
        <p className={status === "error" ? "text-red-600" : status === "ok" ? "text-emerald-700" : "text-slate-600"}>
          {message}
        </p>
        <Link className="btn-ghost inline-block mt-4" href="/analytics">
          返回 SEO/GEO 分析
        </Link>
      </div>
    </div>
  );
}
