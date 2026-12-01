"use client";

import { useCallback, useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";
import { getCurrentPayload } from "@/lib/auth";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";

type AuditLog = {
  id: string;
  method: string;
  path: string;
  query: string;
  status_code: number;
  duration_ms: number;
  brand_id: string | null;
  user_id: string | null;
  ip: string | null;
  user_agent: string | null;
  call_source: string;
  is_rate_limited: boolean;
  is_billing_limited: boolean;
  created_at: string;
};

type LogsResp = { items: AuditLog[]; total: number; page: number; page_size: number };
type Stats = {
  total_requests: number;
  error_requests: number;
  rate_limited_requests: number;
  avg_duration_ms: number;
  by_status_code: Record<string, number>;
  by_method: Record<string, number>;
};

const METHOD_STYLE: Record<string, string> = {
  GET: "bg-green-100 text-green-700",
  POST: "bg-blue-100 text-blue-700",
  PUT: "bg-amber-100 text-amber-700",
  PATCH: "bg-purple-100 text-purple-700",
  DELETE: "bg-red-100 text-red-700",
};

function statusClass(code: number): string {
  if (code < 300) return "text-green-600";
  if (code < 400) return "text-blue-600";
  if (code < 500) return "text-amber-600";
  return "text-red-600";
}

export default function AuditLogsPage() {
  const [payload, setPayload] = useState<ReturnType<typeof getCurrentPayload>>(null);
  const [logs, setLogs] = useState<AuditLog[]>([]);
  const [stats, setStats] = useState<Stats | null>(null);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  // 过滤条件
  const [method, setMethod] = useState("");
  const [path, setPath] = useState("");
  const [statusCode, setStatusCode] = useState("");
  const [page, setPage] = useState(1);
  const pageSize = 20;

  useEffect(() => {
    setPayload(getCurrentPayload());
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const params = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
      if (method) params.set("method", method);
      if (path) params.set("path", path);
      if (statusCode) params.set("status_code", statusCode);

      const [logsResp, statsResp] = await Promise.all([
        apiFetch<LogsResp>(`/api/v1/audit-logs?${params}`),
        apiFetch<Stats>("/api/v1/audit-logs/stats"),
      ]);
      setLogs(logsResp.items);
      setTotal(logsResp.total);
      setStats(statsResp);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, [method, path, statusCode, page]);

  useEffect(() => {
    if (payload?.is_super_admin) load();
  }, [load, payload]);

  // 非 super_admin 拒绝访问（后端也会 403）
  if (payload && !payload.is_super_admin) {
    return (
      <div className="space-y-6">
        <h1 className="text-2xl font-bold">审计日志</h1>
        <div className="card text-center text-slate-500 py-12">
          仅超级管理员可查看审计日志
        </div>
      </div>
    );
  }

  const totalPages = Math.ceil(total / pageSize);

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">审计日志</h1>

      {/* 统计卡片 */}
      {stats && (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          <div className="card text-center">
            <div className="text-2xl font-bold text-brand">{stats.total_requests.toLocaleString()}</div>
            <div className="text-xs text-slate-500 mt-1">总请求数</div>
          </div>
          <div className="card text-center">
            <div className="text-2xl font-bold text-red-600">{stats.error_requests.toLocaleString()}</div>
            <div className="text-xs text-slate-500 mt-1">错误请求（4xx/5xx）</div>
          </div>
          <div className="card text-center">
            <div className="text-2xl font-bold text-amber-600">{stats.rate_limited_requests.toLocaleString()}</div>
            <div className="text-xs text-slate-500 mt-1">被限流请求</div>
          </div>
          <div className="card text-center">
            <div className="text-2xl font-bold text-slate-700">{stats.avg_duration_ms} ms</div>
            <div className="text-xs text-slate-500 mt-1">平均响应耗时</div>
          </div>
        </div>
      )}

      {/* 过滤栏 */}
      <div className="card">
        <div className="flex flex-wrap gap-3 items-end">
          <div>
            <label className="label">请求方法</label>
            <select className="input" value={method} onChange={(e) => { setMethod(e.target.value); setPage(1); }}>
              <option value="">全部</option>
              <option value="GET">GET</option>
              <option value="POST">POST</option>
              <option value="PUT">PUT</option>
              <option value="PATCH">PATCH</option>
              <option value="DELETE">DELETE</option>
            </select>
          </div>
          <div className="flex-1 min-w-48">
            <label className="label">路径（模糊匹配）</label>
            <input className="input" placeholder="/api/v1/brands" value={path}
              onChange={(e) => { setPath(e.target.value); setPage(1); }} />
          </div>
          <div>
            <label className="label">状态码</label>
            <input className="input w-28" placeholder="如 401" value={statusCode}
              onChange={(e) => { setStatusCode(e.target.value); setPage(1); }} />
          </div>
          <button className="btn-ghost" onClick={() => { setMethod(""); setPath(""); setStatusCode(""); setPage(1); }}>
            重置
          </button>
        </div>
      </div>

      {/* 日志表格 */}
      <div className="card">
        {loading ? <LoadingState label="加载审计日志…" /> :
          error ? <ErrorState message={error} onRetry={load} /> :
          logs.length === 0 ? <EmptyState label="暂无日志" hint="发起 API 请求后这里会出现审计记录" /> : (
          <>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-xs text-slate-500 border-b">
                    <th className="py-2 pr-3">时间</th>
                    <th className="py-2 pr-3">方法</th>
                    <th className="py-2 pr-3">路径</th>
                    <th className="py-2 pr-3">状态</th>
                    <th className="py-2 pr-3">耗时</th>
                    <th className="py-2 pr-3">调用方</th>
                    <th className="py-2 pr-3">IP</th>
                    <th className="py-2">标记</th>
                  </tr>
                </thead>
                <tbody>
                  {logs.map((log) => (
                    <tr key={log.id} className="border-b last:border-0 hover:bg-slate-50">
                      <td className="py-2 pr-3 text-xs text-slate-500 whitespace-nowrap">
                        {new Date(log.created_at).toLocaleString("zh-CN")}
                      </td>
                      <td className="py-2 pr-3">
                        <span className={`badge ${METHOD_STYLE[log.method] || "bg-slate-100 text-slate-600"}`}>
                          {log.method}
                        </span>
                      </td>
                      <td className="py-2 pr-3 font-mono text-xs max-w-xs truncate" title={log.path + (log.query ? `?${log.query}` : "")}>
                        {log.path}
                      </td>
                      <td className={`py-2 pr-3 font-semibold ${statusClass(log.status_code)}`}>
                        {log.status_code}
                      </td>
                      <td className="py-2 pr-3 text-xs">{log.duration_ms} ms</td>
                      <td className="py-2 pr-3 text-xs">
                        <span className="badge bg-slate-100 text-slate-600">{log.call_source}</span>
                      </td>
                      <td className="py-2 pr-3 text-xs text-slate-500">{log.ip || "-"}</td>
                      <td className="py-2">
                        {log.is_rate_limited && <span className="badge bg-amber-100 text-amber-700 mr-1">限流</span>}
                        {log.is_billing_limited && <span className="badge bg-red-100 text-red-700">计费限流</span>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* 分页 */}
            <div className="flex justify-between items-center mt-4 text-sm">
              <span className="text-slate-500">共 {total} 条 · 第 {page}/{totalPages || 1} 页</span>
              <div className="flex gap-2">
                <button className="btn-ghost" disabled={page <= 1} onClick={() => setPage(page - 1)}>上一页</button>
                <button className="btn-ghost" disabled={page >= totalPages} onClick={() => setPage(page + 1)}>下一页</button>
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
