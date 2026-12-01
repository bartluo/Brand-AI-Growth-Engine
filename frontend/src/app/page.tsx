"use client";

import { useEffect, useState } from "react";
import { apiBase, apiFetch } from "@/lib/api";

type Ready = { status: string; checks: Record<string, string> };

const STATUS_MAP: Record<string, string> = { ok: "正常" };
const CHECK_MAP: Record<string, string> = {
  postgres: "PostgreSQL 数据库",
  redis: "Redis 队列",
};

export default function DashboardPage() {
  const [ready, setReady] = useState<Ready | null>(null);
  const [error, setError] = useState("");

  async function load() {
    setError("");
    try {
      setReady(await apiFetch<Ready>("/ready"));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  useEffect(() => {
    load();
  }, []);

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">系统总览</h1>
      <div className="card">
        <div className="text-sm text-slate-500 mb-3">后端地址：{apiBase}</div>
        {error && <div className="text-red-600 text-sm">后端连接失败：{error}</div>}
        {ready && (
          <div className="space-y-2">
            <div>
              总体状态：
              <span className={`badge ${ready.status === "ok" ? "bg-green-100 text-green-700" : "bg-amber-100 text-amber-700"}`}>
                {STATUS_MAP[ready.status] || ready.status}
              </span>
            </div>
            {Object.entries(ready.checks).map(([k, v]) => (
              <div key={k} className="flex justify-between text-sm border-t pt-2">
                <span>{CHECK_MAP[k] || k}</span>
                <span className={v === "ok" ? "text-green-600" : "text-red-600"}>{STATUS_MAP[v] || v}</span>
              </div>
            ))}
          </div>
        )}
        <button className="btn-ghost mt-4" onClick={load}>刷新状态</button>
      </div>
      <div className="card text-sm leading-6 text-slate-600">
        <div className="font-semibold text-slate-800 mb-2">阶段 2 范围（M01 + M03）</div>
        品牌档案、产品管理、品牌事实库、知识文档入库与向量检索。
        页面中的所有数据均通过 REST API 从 FastAPI + PostgreSQL/pgvector 实时读取。
      </div>
    </div>
  );
}
