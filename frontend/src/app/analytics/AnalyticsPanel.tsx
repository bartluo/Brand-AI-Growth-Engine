"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { apiFetch } from "@/lib/api";
import { payloadCanAction } from "@/lib/auth";
import { useBrands } from "@/components/use-brands";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";

type Provider = "google_search_console" | "google_analytics_4";

type Connection = {
  id: string;
  brand_id: string;
  provider: Provider | string;
  provider_label?: string;
  property_id: string;
  property_name?: string;
  connection_status: string;
  credential_configured: boolean;
  last_sync_at?: string | null;
  last_error?: string | null;
  last_error_at?: string | null;
  updated_at?: string;
};

type SearchTotals = {
  clicks: number | null;
  impressions: number | null;
  ctr: number | null;
  average_position: number | null;
};

type WebTotals = {
  sessions: number | null;
  total_users: number | null;
  new_users: number | null;
  engaged_sessions: number | null;
  engagement_rate: number | null;
  conversions: number | null;
  event_count: number | null;
  page_views: number | null;
};

type Overview = {
  brand_id: string;
  date_from: string;
  date_to: string;
  search: { data_state: string; totals: SearchTotals; last_sync_at?: string | null; data_delay_note?: string };
  web: { data_state: string; totals: WebTotals; last_sync_at?: string | null; conversions_note?: string };
  updated_at: string;
};

type SearchResponse = {
  data_state: string;
  totals: SearchTotals;
  items: Array<{ key: string; query?: string; page?: string; device?: string; country?: string; clicks: number; impressions: number; ctr: number; average_position: number | null }>;
  last_sync_at?: string | null;
};

type PageItem = {
  key: string;
  url?: string | null;
  normalized_url?: string | null;
  content_asset_id?: string | null;
  match_status: "confirmed" | "unmatched" | string;
  match_source?: string | null;
  search?: { clicks: number; impressions: number; ctr: number; average_position: number | null } | null;
  web?: { sessions: number; total_users: number; new_users: number; engaged_sessions: number; page_views: number } | null;
};

type PagesResponse = {
  items: PageItem[];
  summary: { page_count: number; matched_count: number; unmatched_count: number; search_data_state?: string; web_data_state?: string };
  data_delay_note?: string;
};

type ContentItem = {
  content_asset_id: string;
  asset_title?: string | null;
  urls: string[];
  clicks: number;
  impressions: number;
  ctr: number | null;
  average_position: number | null;
  sessions: number;
  total_users: number;
  page_views: number;
  published_at?: string | null;
  matched_url_count: number;
};

type ContentResponse = {
  items: ContentItem[];
  unmatched_page_count: number;
  data_state: string;
  note: string;
};

type SyncJob = {
  id: string;
  sync_status: string;
  date_from: string;
  date_to: string;
  rows_written: number;
  error_code?: string | null;
  error_message?: string | null;
  retry_count: number;
  started_at?: string | null;
  completed_at?: string | null;
};

type AssetOption = { id: string; title: string };

const CONNECTION_LABEL: Record<string, string> = {
  pending_authorization: "待授权",
  connected: "已连接",
  error: "凭证异常",
  disconnected: "已断开",
};

const SYNC_LABEL: Record<string, string> = {
  queued: "已排队",
  running: "同步中",
  succeeded: "同步成功",
  failed: "同步失败",
  cancelled: "已取消",
};

const DATA_STATE_LABEL: Record<string, string> = {
  ok: "有数据",
  no_data: "暂无数据",
  not_connected: "尚未连接数据源",
};

function formatNumber(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  return Number(value).toLocaleString("zh-CN");
}

function formatDecimal(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  return Number(value).toFixed(digits);
}

function formatRate(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  return `${(Number(value) * 100).toFixed(2)}%`;
}

function formatDate(value?: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleString("zh-CN", { hour12: false });
}

function isoDay(offsetDays: number): string {
  const date = new Date();
  date.setDate(date.getDate() + offsetDays);
  return date.toISOString().slice(0, 10);
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function isForbidden(error: unknown): boolean {
  const message = errorMessage(error);
  return message.includes("403") || message.includes("无权限") || message.includes("RBAC");
}

export default function AnalyticsPanel() {
  const { brands, brandId, setBrandId, loading: brandsLoading, error: brandsError } = useBrands();
  const [range, setRange] = useState<{ start: string; end: string }>({ start: isoDay(-27), end: isoDay(0) });
  const [connections, setConnections] = useState<Connection[]>([]);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [queries, setQueries] = useState<SearchResponse | null>(null);
  const [pages, setPages] = useState<PagesResponse | null>(null);
  const [contentPerf, setContentPerf] = useState<ContentResponse | null>(null);
  const [assets, setAssets] = useState<AssetOption[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [forbidden, setForbidden] = useState(false);
  const [message, setMessage] = useState("");
  const [jobs, setJobs] = useState<SyncJob[]>([]);
  const [jobsFor, setJobsFor] = useState("");
  const [authorizeUrl, setAuthorizeUrl] = useState("");
  const [queryFilter, setQueryFilter] = useState("");
  const [mappingTarget, setMappingTarget] = useState<Record<string, string>>({});
  const [createForm, setCreateForm] = useState({
    provider: "google_search_console" as Provider,
    property_id: "",
    property_name: "",
  });

  const canManage = payloadCanAction("generate_content");

  const load = useCallback(async (brand: string, start: string, end: string) => {
    if (!brand) return;
    setLoading(true);
    setError("");
    try {
      const params = `brand_id=${encodeURIComponent(brand)}&start=${start}&end=${end}`;
      const [conn, ov, search, pageResp, contentResp] = await Promise.all([
        apiFetch<Connection[]>(`/api/v1/analytics/connections?brand_id=${encodeURIComponent(brand)}`),
        apiFetch<Overview>(`/api/v1/analytics/overview?${params}`),
        apiFetch<SearchResponse>(`/api/v1/analytics/search-performance?${params}&group_by=query&limit=20`),
        apiFetch<PagesResponse>(`/api/v1/analytics/pages?${params}&limit=50`),
        apiFetch<ContentResponse>(`/api/v1/analytics/content-performance?${params}&limit=50`),
      ]);
      setConnections(Array.isArray(conn) ? conn : []);
      setOverview(ov || null);
      setQueries(search || null);
      setPages(pageResp || null);
      setContentPerf(contentResp || null);
      try {
        const assetResp = await apiFetch<{ items?: AssetOption[] }>(
          `/api/v1/content/assets?brand_id=${encodeURIComponent(brand)}&page_size=100`,
        );
        setAssets(Array.isArray(assetResp?.items) ? assetResp.items : []);
      } catch {
        setAssets([]);
      }
    } catch (e) {
      if (isForbidden(e)) setForbidden(true);
      else setError(errorMessage(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (brandId) void load(brandId, range.start, range.end);
  }, [brandId, range.start, range.end, load]);

  // 品牌列表本身被拒（403）时同样是"无权限"，不能停留在加载态
  useEffect(() => {
    if (brandsError && isForbidden(new Error(brandsError))) setForbidden(true);
  }, [brandsError]);

  const setQuickRange = (days: number) => {
    setRange({ start: isoDay(-(days - 1)), end: isoDay(0) });
  };

  const createConnection = async () => {
    setError("");
    setMessage("");
    try {
      await apiFetch("/api/v1/analytics/connections", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          brand_id: brandId,
          provider: createForm.provider,
          property_id: createForm.property_id,
          property_name: createForm.property_name,
        }),
      });
      setMessage("数据连接已创建，请完成 Google 授权");
      setCreateForm((prev) => ({ ...prev, property_id: "", property_name: "" }));
      await load(brandId, range.start, range.end);
    } catch (e) {
      if (isForbidden(e)) setForbidden(true);
      else setError(errorMessage(e));
    }
  };

  const authorize = async (connection: Connection) => {
    setError("");
    setAuthorizeUrl("");
    try {
      const data = await apiFetch<{ authorize_url: string }>(
        `/api/v1/analytics/connections/${encodeURIComponent(connection.id)}/authorize`,
        { method: "POST" },
      );
      setAuthorizeUrl(data.authorize_url);
      setMessage("已生成授权链接，请在 Google 完成授权后回到本页刷新");
    } catch (e) {
      if (isForbidden(e)) setForbidden(true);
      else setError(errorMessage(e));
    }
  };

  const disconnect = async (connection: Connection) => {
    setError("");
    try {
      await apiFetch(`/api/v1/analytics/connections/${encodeURIComponent(connection.id)}/disconnect`, { method: "POST" });
      setMessage("已断开该数据连接，历史指标仍保留");
      await load(brandId, range.start, range.end);
    } catch (e) {
      if (isForbidden(e)) setForbidden(true);
      else setError(errorMessage(e));
    }
  };

  const triggerSync = async (connection: Connection) => {
    setError("");
    setMessage("");
    try {
      const job = await apiFetch<SyncJob>(`/api/v1/analytics/connections/${encodeURIComponent(connection.id)}/sync`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ date_from: range.start, date_to: range.end }),
      });
      setJobsFor(connection.id);
      setJobs(job ? [job] : []);
      setMessage(`同步任务已创建：${SYNC_LABEL[job?.sync_status] || job?.sync_status || "已排队"}`);
    } catch (e) {
      if (isForbidden(e)) setForbidden(true);
      else setError(errorMessage(e));
    }
  };

  const loadJobs = async (connection: Connection) => {
    setError("");
    try {
      const list = await apiFetch<SyncJob[]>(
        `/api/v1/analytics/connections/${encodeURIComponent(connection.id)}/sync-jobs?limit=10`,
      );
      setJobsFor(connection.id);
      setJobs(Array.isArray(list) ? list : []);
    } catch (e) {
      if (isForbidden(e)) setForbidden(true);
      else setError(errorMessage(e));
    }
  };

  const syncPublishingMappings = async () => {
    setError("");
    try {
      const result = await apiFetch<{ created: number; skipped: number }>(
        `/api/v1/analytics/page-mappings/sync?brand_id=${encodeURIComponent(brandId)}`,
        { method: "POST" },
      );
      setMessage(`已从发布记录补全 ${result.created} 条页面关联，跳过 ${result.skipped} 条`);
      await load(brandId, range.start, range.end);
    } catch (e) {
      if (isForbidden(e)) setForbidden(true);
      else setError(errorMessage(e));
    }
  };

  const mapPage = async (item: PageItem) => {
    const assetId = mappingTarget[item.key];
    if (!assetId) {
      setError("请先选择要关联的内容资产");
      return;
    }
    if (!item.url || !item.url.startsWith("http")) {
      setError("该页面缺少完整 URL，请先补全可访问的页面地址");
      return;
    }
    setError("");
    try {
      await apiFetch("/api/v1/analytics/page-mappings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          brand_id: brandId,
          content_asset_id: assetId,
          url: item.url,
        }),
      });
      setMessage("页面已关联到内容资产");
      await load(brandId, range.start, range.end);
    } catch (e) {
      if (isForbidden(e)) setForbidden(true);
      else setError(errorMessage(e));
    }
  };

  const filteredQueries = useMemo(() => {
    const items = queries?.items || [];
    if (!queryFilter.trim()) return items;
    const needle = queryFilter.trim().toLowerCase();
    return items.filter((item) => (item.query || "").toLowerCase().includes(needle));
  }, [queries, queryFilter]);

  const searchState = overview?.search?.data_state || "not_connected";
  const webState = overview?.web?.data_state || "not_connected";

  if (forbidden) {
    return (
      <div className="space-y-6">
        <h1 className="text-2xl font-bold">SEO/GEO 数据分析</h1>
        <div className="card text-center py-12" data-testid="analytics-forbidden">
          <p className="text-slate-600">当前账号无权访问数据分析或所选品牌，请联系组织管理员。</p>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold">SEO/GEO 数据分析</h1>
          <p className="text-sm text-slate-500 mt-1">
            Search Console 与 GA4 只读数据；不同数据源分列展示，不做未定义口径的合并总分。
          </p>
        </div>
        <div className="flex flex-wrap items-end gap-2">
          <label className="label mb-0">
            品牌
            <select
              className="input mt-1"
              aria-label="品牌筛选"
              value={brandId}
              onChange={(e) => setBrandId(e.target.value)}
            >
              {brands.map((brand) => (
                <option key={brand.id} value={brand.id}>{brand.name}</option>
              ))}
            </select>
          </label>
          <div className="flex items-center gap-1">
            {[7, 28, 90].map((days) => (
              <button key={days} className="btn-ghost" type="button" onClick={() => setQuickRange(days)}>
                近 {days} 天
              </button>
            ))}
          </div>
          <label className="label mb-0">
            开始
            <input
              className="input mt-1"
              type="date"
              aria-label="开始日期"
              value={range.start}
              onChange={(e) => setRange((prev) => ({ ...prev, start: e.target.value }))}
            />
          </label>
          <label className="label mb-0">
            结束
            <input
              className="input mt-1"
              type="date"
              aria-label="结束日期"
              value={range.end}
              onChange={(e) => setRange((prev) => ({ ...prev, end: e.target.value }))}
            />
          </label>
        </div>
      </header>

      {message && <div className="card border-emerald-200 text-sm text-emerald-700" data-testid="analytics-message">{message}</div>}
      {error && <ErrorState message={error} onRetry={() => void load(brandId, range.start, range.end)} />}

      <section className="card space-y-3" data-testid="analytics-connections">
        <div className="flex items-center justify-between">
          <h2 className="font-semibold">数据源连接</h2>
          <span className="text-xs text-slate-500">
            Search Console 属性与 GA4 Property 分开管理，不混用
          </span>
        </div>

        {loading && connections.length === 0 ? (
          <LoadingState label="正在加载数据连接…" />
        ) : connections.length === 0 ? (
          <EmptyState label="尚未连接数据源" hint="创建连接并完成 Google 授权后才会展示真实搜索与站点数据" />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-left text-slate-500">
                <tr>
                  <th className="p-2">数据源</th>
                  <th className="p-2">属性</th>
                  <th className="p-2">状态</th>
                  <th className="p-2">最后同步</th>
                  <th className="p-2">凭证</th>
                  <th className="p-2">操作</th>
                </tr>
              </thead>
              <tbody>
                {connections.map((connection) => (
                  <tr key={connection.id} className="border-t border-slate-100" data-testid={`connection-${connection.id}`}>
                    <td className="p-2">{connection.provider_label || connection.provider}</td>
                    <td className="p-2 break-all">
                      <div>{connection.property_name || "—"}</div>
                      <div className="text-xs text-slate-400">{connection.property_id}</div>
                    </td>
                    <td className="p-2">
                      <span className={`badge ${connection.connection_status === "connected" ? "bg-emerald-100 text-emerald-700" : "bg-slate-100 text-slate-600"}`}>
                        {CONNECTION_LABEL[connection.connection_status] || connection.connection_status}
                      </span>
                      {connection.last_error && (
                        <div className="text-xs text-red-600 mt-1 break-all">{connection.last_error}</div>
                      )}
                    </td>
                    <td className="p-2">{formatDate(connection.last_sync_at)}</td>
                    <td className="p-2">{connection.credential_configured ? "已配置（服务端加密）" : "未配置"}</td>
                    <td className="p-2">
                      <div className="flex flex-wrap gap-2">
                        {canManage && (
                          <button className="btn-ghost" type="button" onClick={() => void authorize(connection)}>
                            授权
                          </button>
                        )}
                        {canManage && (
                          <button
                            className="btn-ghost"
                            type="button"
                            onClick={() => void triggerSync(connection)}
                            disabled={connection.connection_status !== "connected"}
                          >
                            手动同步
                          </button>
                        )}
                        <button className="btn-ghost" type="button" onClick={() => void loadJobs(connection)}>
                          同步记录
                        </button>
                        {canManage && connection.connection_status === "connected" && (
                          <button className="btn-ghost" type="button" onClick={() => void disconnect(connection)}>
                            断开
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {authorizeUrl && (
          <div className="rounded border border-slate-200 p-3 text-sm" data-testid="authorize-link">
            <p className="mb-2">请在新窗口完成 Google 授权：</p>
            <a className="text-brand break-all" href={authorizeUrl} target="_blank" rel="noreferrer">
              {authorizeUrl}
            </a>
          </div>
        )}

        {jobs.length > 0 && (
          <div className="rounded border border-slate-200 p-3" data-testid="sync-jobs">
            <h3 className="text-sm font-semibold mb-2">同步记录（{jobsFor.slice(0, 8)}）</h3>
            <ul className="space-y-1 text-xs">
              {jobs.map((job) => (
                <li key={job.id}>
                  {formatDate(job.started_at || job.completed_at)} · {SYNC_LABEL[job.sync_status] || job.sync_status}
                  {" · "}写入 {job.rows_written} 行
                  {job.retry_count > 0 && ` · 重试 ${job.retry_count} 次`}
                  {job.error_message && <span className="text-red-600"> · {job.error_code}: {job.error_message}</span>}
                </li>
              ))}
            </ul>
          </div>
        )}

        {canManage && (
          <div className="grid gap-2 md:grid-cols-4">
            <select
              className="input"
              aria-label="数据源类型"
              value={createForm.provider}
              onChange={(e) => setCreateForm((prev) => ({ ...prev, provider: e.target.value as Provider }))}
            >
              <option value="google_search_console">Google Search Console</option>
              <option value="google_analytics_4">Google Analytics 4</option>
            </select>
            <input
              className="input"
              aria-label="属性 ID"
              placeholder="站点属性或 GA4 Property ID"
              value={createForm.property_id}
              onChange={(e) => setCreateForm((prev) => ({ ...prev, property_id: e.target.value }))}
            />
            <input
              className="input"
              aria-label="属性名称"
              placeholder="属性名称（可选）"
              value={createForm.property_name}
              onChange={(e) => setCreateForm((prev) => ({ ...prev, property_name: e.target.value }))}
            />
            <button className="btn" type="button" onClick={() => void createConnection()} disabled={!brandId || !createForm.property_id}>
              创建连接
            </button>
          </div>
        )}
      </section>

      {loading || brandsLoading ? (
        <LoadingState label="正在加载搜索表现…" />
      ) : !overview ? (
        <EmptyState label="暂无分析数据" hint="请先创建并授权数据连接" />
      ) : (
        <>
          <section className="grid gap-3 md:grid-cols-4" data-testid="analytics-overview">
            <div className="card">
              <div className="text-xs text-slate-500">搜索点击量（Search Console）</div>
              <div className="text-2xl font-bold mt-1">{formatNumber(overview.search.totals.clicks)}</div>
            </div>
            <div className="card">
              <div className="text-xs text-slate-500">搜索曝光量（Search Console）</div>
              <div className="text-2xl font-bold mt-1">{formatNumber(overview.search.totals.impressions)}</div>
            </div>
            <div className="card">
              <div className="text-xs text-slate-500">搜索 CTR</div>
              <div className="text-2xl font-bold mt-1">{formatRate(overview.search.totals.ctr)}</div>
            </div>
            <div className="card">
              <div className="text-xs text-slate-500">平均搜索排名</div>
              <div className="text-2xl font-bold mt-1">{formatDecimal(overview.search.totals.average_position)}</div>
            </div>
            <div className="card">
              <div className="text-xs text-slate-500">GA4 Sessions</div>
              <div className="text-2xl font-bold mt-1">{formatNumber(overview.web.totals.sessions)}</div>
            </div>
            <div className="card">
              <div className="text-xs text-slate-500">GA4 Users</div>
              <div className="text-2xl font-bold mt-1">{formatNumber(overview.web.totals.total_users)}</div>
            </div>
            <div className="card">
              <div className="text-xs text-slate-500">页面浏览量</div>
              <div className="text-2xl font-bold mt-1">{formatNumber(overview.web.totals.page_views)}</div>
            </div>
            <div className="card">
              <div className="text-xs text-slate-500">Engagement Rate</div>
              <div className="text-2xl font-bold mt-1">{formatRate(overview.web.totals.engagement_rate)}</div>
            </div>
          </section>

          <section className="card text-sm space-y-1" data-testid="analytics-data-state">
            <div>
              数据来源标识：Search Console 状态
              <span className="badge bg-sky-100 text-sky-700 ml-2">{DATA_STATE_LABEL[searchState] || searchState}</span>
              GA4 状态
              <span className="badge bg-violet-100 text-violet-700 ml-2">{DATA_STATE_LABEL[webState] || webState}</span>
            </div>
            <div className="text-xs text-slate-500">
              数据更新时间：{formatDate(overview.updated_at)}；最后同步：Search Console {formatDate(overview.search.last_sync_at)} / GA4 {formatDate(overview.web.last_sync_at)}
            </div>
            {(searchState !== "ok" || webState !== "ok") && (
              <div className="text-xs text-amber-700">
                {searchState === "not_connected" && "尚未连接 Search Console 数据源，空值不按零处理。"}
                {webState === "not_connected" && "尚未连接 GA4 数据源，空值不按零处理。"}
                {(searchState === "no_data" || webState === "no_data") && "已连接但在所选区间没有返回数据（Search Console 通常延迟 2-3 天）。"}
              </div>
            )}
          </section>

          <section className="card space-y-2" data-testid="analytics-queries">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-semibold">搜索词分析</h2>
              <input
                className="input max-w-xs"
                aria-label="搜索词筛选"
                placeholder="按搜索词过滤"
                value={queryFilter}
                onChange={(e) => setQueryFilter(e.target.value)}
              />
            </div>
            {filteredQueries.length === 0 ? (
              <EmptyState label="暂无搜索词数据" hint="同步 Search Console 后展示真实搜索词" />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="text-left text-slate-500">
                    <tr>
                      <th className="p-2">搜索词</th>
                      <th className="p-2">点击</th>
                      <th className="p-2">曝光</th>
                      <th className="p-2">CTR</th>
                      <th className="p-2">平均排名</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredQueries.map((row) => (
                      <tr key={row.key} className="border-t border-slate-100">
                        <td className="p-2 break-all">{row.query || row.key}</td>
                        <td className="p-2">{formatNumber(row.clicks)}</td>
                        <td className="p-2">{formatNumber(row.impressions)}</td>
                        <td className="p-2">{formatRate(row.ctr)}</td>
                        <td className="p-2">{formatDecimal(row.average_position)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="card space-y-2" data-testid="analytics-pages">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-semibold">页面表现</h2>
              <div className="flex items-center gap-2 text-xs text-slate-500">
                <span>已匹配 {pages?.summary?.matched_count ?? 0}</span>
                <span>未匹配 {pages?.summary?.unmatched_count ?? 0}</span>
                {canManage && (
                  <button className="btn-ghost" type="button" onClick={() => void syncPublishingMappings()}>
                    从发布记录补全关联
                  </button>
                )}
              </div>
            </div>
            {!pages || pages.items.length === 0 ? (
              <EmptyState label="暂无页面数据" hint="页面数据来自 Search Console 与 GA4 的真实返回" />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="text-left text-slate-500">
                    <tr>
                      <th className="p-2">页面</th>
                      <th className="p-2">点击</th>
                      <th className="p-2">曝光</th>
                      <th className="p-2">CTR</th>
                      <th className="p-2">平均排名</th>
                      <th className="p-2">Sessions</th>
                      <th className="p-2">浏览</th>
                      <th className="p-2">关联</th>
                    </tr>
                  </thead>
                  <tbody>
                    {pages.items.map((item) => (
                      <tr key={item.key} className="border-t border-slate-100" data-testid={`page-${item.key}`}>
                        <td className="p-2 break-all max-w-[280px]">{item.url || item.key}</td>
                        <td className="p-2">{formatNumber(item.search?.clicks)}</td>
                        <td className="p-2">{formatNumber(item.search?.impressions)}</td>
                        <td className="p-2">{formatRate(item.search?.ctr)}</td>
                        <td className="p-2">{formatDecimal(item.search?.average_position)}</td>
                        <td className="p-2">{formatNumber(item.web?.sessions)}</td>
                        <td className="p-2">{formatNumber(item.web?.page_views)}</td>
                        <td className="p-2">
                          {item.match_status === "confirmed" ? (
                            <span className="badge bg-emerald-100 text-emerald-700">
                              已关联{item.match_source === "publishing_record" ? "（发布记录）" : ""}
                            </span>
                          ) : (
                            <div className="space-y-1">
                              <span className="badge bg-amber-100 text-amber-700">未匹配</span>
                              {canManage && item.url && item.url.startsWith("http") ? (
                                <div className="flex gap-1">
                                  <select
                                    className="input text-xs"
                                    aria-label={`选择内容资产 ${item.key}`}
                                    value={mappingTarget[item.key] || ""}
                                    onChange={(e) => setMappingTarget((prev) => ({ ...prev, [item.key]: e.target.value }))}
                                  >
                                    <option value="">选择内容</option>
                                    {assets.map((asset) => (
                                      <option key={asset.id} value={asset.id}>{asset.title}</option>
                                    ))}
                                  </select>
                                  <button className="btn-ghost" type="button" onClick={() => void mapPage(item)}>
                                    关联
                                  </button>
                                </div>
                              ) : (
                                <span className="text-xs text-slate-400">缺少完整 URL</span>
                              )}
                            </div>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {contentPerf?.unmatched_page_count ? (
              <p className="text-xs text-amber-700">
                有 {contentPerf.unmatched_page_count} 个页面尚未关联内容，未按零表现计入任何内容。
              </p>
            ) : null}
          </section>

          <section className="card space-y-2" data-testid="analytics-content">
            <h2 className="font-semibold">内容表现</h2>
            {!contentPerf || contentPerf.items.length === 0 ? (
              <EmptyState
                label="暂无内容表现数据"
                hint={contentPerf?.note || "只有已确认页面关联的内容才会出现"}
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="text-left text-slate-500">
                    <tr>
                      <th className="p-2">内容</th>
                      <th className="p-2">发布 URL</th>
                      <th className="p-2">点击</th>
                      <th className="p-2">曝光</th>
                      <th className="p-2">平均排名</th>
                      <th className="p-2">Sessions</th>
                      <th className="p-2">浏览</th>
                    </tr>
                  </thead>
                  <tbody>
                    {contentPerf.items.map((item) => (
                      <tr key={item.content_asset_id} className="border-t border-slate-100">
                        <td className="p-2">{item.asset_title || item.content_asset_id}</td>
                        <td className="p-2 break-all max-w-[260px]">{(item.urls || []).join("；") || "—"}</td>
                        <td className="p-2">{formatNumber(item.clicks)}</td>
                        <td className="p-2">{formatNumber(item.impressions)}</td>
                        <td className="p-2">{formatDecimal(item.average_position)}</td>
                        <td className="p-2">{formatNumber(item.sessions)}</td>
                        <td className="p-2">{formatNumber(item.page_views)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
}
