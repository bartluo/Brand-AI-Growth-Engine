"use client";

// P4-M13 SEO/GEO 优化工作台。
// 数据全部来自真实接口；没有数据/未连接/无权限/失败都显示明确状态，不用假数据填充。
import { useCallback, useEffect, useMemo, useState } from "react";
import { apiFetch } from "@/lib/api";
import { payloadCanAction } from "@/lib/auth";
import { useBrands } from "@/components/use-brands";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";

type Opportunity = {
  content_asset_id: string;
  opportunity_type: string;
  opportunity_label?: string;
  priority: string;
  score: number | null;
  score_breakdown?: Record<string, unknown>;
  evidence_snapshot?: Record<string, unknown>;
  baseline_metrics?: Record<string, unknown>;
  source_page_url?: string | null;
  date_from?: string | null;
  date_to?: string | null;
  recommendation?: string;
  has_open_task?: boolean;
};

type OpportunityResponse = {
  data_state: string;
  insufficient_data: boolean;
  unmatched_page_count: number;
  notes?: string[];
  items: Opportunity[];
  counts_by_type?: Record<string, number>;
};

type TaskSummary = {
  id: string;
  content_asset_id: string;
  asset_title?: string | null;
  opportunity_type: string;
  opportunity_label?: string;
  priority: string;
  task_status: string;
  score: number | null;
  resulting_version?: number | null;
  created_at: string;
  source_page_url?: string | null;
};

type TaskListResponse = { items: TaskSummary[]; total: number; page: number; page_size: number };

type Overview = {
  data_state: string;
  insufficient_data: boolean;
  unmatched_page_count: number;
  notes?: string[];
  new_opportunity_count: number;
  counts_by_type?: Record<string, number>;
  task_counts: {
    total: number;
    high_priority_open: number;
    pending_review: number;
    version_created: number;
    published_waiting: number;
    completed: number;
    by_status?: Record<string, number>;
  };
};

type TaskDetail = TaskSummary & {
  evidence_snapshot?: Record<string, unknown>;
  score_breakdown?: Record<string, unknown>;
  baseline_metrics?: Record<string, unknown>;
  recommendation?: string;
  suggested_title?: string | null;
  suggested_keywords?: string[];
  suggested_outline?: string[];
  suggested_body?: string | null;
  geo_suggestions?: Array<{ type?: string; suggestion?: string }>;
  unverified_flags?: string[];
  ai_generation_meta?: Record<string, unknown>;
  baseline_version?: number | null;
  resulting_content_version_id?: string | null;
  version_created_at?: string | null;
  published_at?: string | null;
  review_note?: string | null;
  page_urls?: string[];
  current_content?: {
    title?: string | null;
    body?: string | null;
    outline?: string[];
    keywords?: string[];
    status?: string | null;
    current_version?: number | null;
  };
  content_progress?: Record<string, unknown>;
  history?: Array<{ action: string; actor?: string | null; note?: string | null; created_at: string; to_status?: string | null }>;
};

type DiffResponse = {
  baseline: { version: number; title: string; body: string; status: string } | null;
  resulting: { version: number; title: string; body: string; status: string };
  changed: { title: boolean; body: boolean; outline: boolean };
};

type PerfResponse = {
  data_state: string;
  message?: string;
  urls: string[];
  versions: { baseline_version?: number | null; resulting_version?: number | null; published_at?: string | null };
  baseline: { date_from: string; date_to: string; search: MetricBlock; web: WebBlock } | null;
  post: { date_from: string; date_to: string; search: MetricBlock; web: WebBlock } | null;
  changes: Record<string, { rate: number | null; reason: string | null }>;
  caveats: string[];
};

type MetricBlock = {
  data_state: string;
  clicks: number | null;
  impressions: number | null;
  ctr: number | null;
  average_position: number | null;
};

type WebBlock = {
  data_state: string;
  sessions: number | null;
  page_views: number | null;
  engagement_rate: number | null;
};

type RuleItem = { key: string; value: number; label: string; description: string };

const PRIORITY_LABEL: Record<string, string> = { high: "高", medium: "中", low: "低" };
const STATUS_LABEL: Record<string, string> = {
  suggested: "待处理",
  pending_review: "待审批",
  approved: "已批准",
  rejected: "已驳回",
  version_created: "已建版本",
  content_review: "内容审核中",
  scheduled: "已排期",
  published: "已发布",
  monitoring: "观察中",
  completed: "已完成",
  closed: "已关闭",
};
const TYPE_LABEL: Record<string, string> = {
  low_ctr: "高曝光低点击",
  ranking_opportunity: "排名提升机会",
  content_gap: "内容覆盖不足",
  performance_decline: "表现下降",
  geo_coverage_gap: "GEO 覆盖机会",
};
const DATA_STATE_LABEL: Record<string, string> = {
  ok: "有数据",
  no_data: "暂无数据",
  not_connected: "尚未连接数据源",
  insufficient_data: "数据不足",
};

function isoDay(offset: number): string {
  const date = new Date();
  date.setDate(date.getDate() + offset);
  return date.toISOString().slice(0, 10);
}

function formatNumber(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  return Number(value).toLocaleString("zh-CN");
}

function formatRate(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  const percent = Number(value) * 100;
  return `${percent > 0 ? "+" : ""}${percent.toFixed(1)}%`;
}

function formatDate(value?: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString("zh-CN", { hour12: false });
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function isForbidden(error: unknown): boolean {
  const message = errorMessage(error);
  return message.includes("403") || message.includes("无权限") || message.includes("RBAC");
}

export default function SeoOptimizationPanel() {
  const { brands, brandId, setBrandId, loading: brandsLoading, error: brandsError } = useBrands();
  const [range, setRange] = useState({ start: isoDay(-27), end: isoDay(0) });
  const [overview, setOverview] = useState<Overview | null>(null);
  const [opportunities, setOpportunities] = useState<OpportunityResponse | null>(null);
  const [tasks, setTasks] = useState<TaskListResponse | null>(null);
  const [rules, setRules] = useState<RuleItem[]>([]);
  const [detail, setDetail] = useState<TaskDetail | null>(null);
  const [diff, setDiff] = useState<DiffResponse | null>(null);
  const [perf, setPerf] = useState<PerfResponse | null>(null);
  const [tab, setTab] = useState<"opportunities" | "tasks">("opportunities");
  const [filters, setFilters] = useState({ type: "", priority: "", status: "", keyword: "" });
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(false);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState("");
  const [forbidden, setForbidden] = useState(false);
  const [message, setMessage] = useState("");
  const [rejectReason, setRejectReason] = useState("");
  const [draft, setDraft] = useState({
    recommendation: "",
    suggested_title: "",
    suggested_body: "",
    suggested_keywords: "",
    suggested_outline: "",
  });

  const canEdit = payloadCanAction("generate_content");
  const canApprove = payloadCanAction("publish_content");

  const rangeQuery = `date_from=${range.start}&date_to=${range.end}`;

  const loadOverviewAndOpportunities = useCallback(async (brand: string) => {
    if (!brand) return;
    const [overviewResp, opportunityResp, rulesResp] = await Promise.all([
      apiFetch<Overview>(`/api/v1/seo-optimization/overview?brand_id=${encodeURIComponent(brand)}&${rangeQuery}`),
      apiFetch<OpportunityResponse>(
        `/api/v1/seo-optimization/opportunities?brand_id=${encodeURIComponent(brand)}&${rangeQuery}`,
      ),
      apiFetch<{ rules: RuleItem[] }>("/api/v1/seo-optimization/rules"),
    ]);
    setOverview(overviewResp || null);
    setOpportunities(opportunityResp || null);
    setRules(Array.isArray(rulesResp?.rules) ? rulesResp.rules : []);
  }, [rangeQuery]);

  const loadTasks = useCallback(async (brand: string, currentPage: number) => {
    if (!brand) return;
    const params = new URLSearchParams({
      brand_id: brand,
      page: String(currentPage),
      page_size: "10",
    });
    if (filters.type) params.set("opportunity_type", filters.type);
    if (filters.priority) params.set("priority", filters.priority);
    if (filters.status) params.set("task_status", filters.status);
    if (filters.keyword.trim()) params.set("keyword", filters.keyword.trim());
    const resp = await apiFetch<TaskListResponse>(`/api/v1/seo-optimization/tasks?${params.toString()}`);
    setTasks(resp || null);
  }, [filters]);

  const reload = useCallback(async (brand = brandId, currentPage = page) => {
    if (!brand) return;
    setLoading(true);
    setError("");
    try {
      await Promise.all([loadOverviewAndOpportunities(brand), loadTasks(brand, currentPage)]);
    } catch (e) {
      if (isForbidden(e)) setForbidden(true);
      else setError(errorMessage(e));
    } finally {
      setLoading(false);
    }
  }, [brandId, page, loadOverviewAndOpportunities, loadTasks]);

  useEffect(() => {
    if (brandId) void reload(brandId, page);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [brandId, range.start, range.end, page, filters]);

  useEffect(() => {
    if (brandsError && isForbidden(new Error(brandsError))) setForbidden(true);
  }, [brandsError]);

  const openTask = async (taskId: string) => {
    setDetailLoading(true);
    setError("");
    setDiff(null);
    setPerf(null);
    try {
      const data = await apiFetch<TaskDetail>(`/api/v1/seo-optimization/tasks/${taskId}`);
      setDetail(data);
      setDraft({
        recommendation: data.recommendation || "",
        suggested_title: data.suggested_title || "",
        suggested_body: data.suggested_body || "",
        suggested_keywords: (data.suggested_keywords || []).join(", "),
        suggested_outline: (data.suggested_outline || []).join("\n"),
      });
      setRejectReason("");
    } catch (e) {
      if (isForbidden(e)) setForbidden(true);
      else setError(errorMessage(e));
    } finally {
      setDetailLoading(false);
    }
  };

  const runAction = async (path: string, body?: Record<string, unknown>) => {
    if (!detail) return;
    setError("");
    setMessage("");
    try {
      await apiFetch(`/api/v1/seo-optimization/tasks/${detail.id}${path}`, {
        method: "POST",
        ...(body
          ? { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }
          : {}),
      });
      setMessage(actionMessage(path));
      await openTask(detail.id);
      await reload();
    } catch (e) {
      if (isForbidden(e)) setForbidden(true);
      else setError(errorMessage(e));
    }
  };

  const saveDraft = async () => {
    if (!detail) return;
    setError("");
    try {
      await apiFetch(`/api/v1/seo-optimization/tasks/${detail.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          recommendation: draft.recommendation,
          suggested_title: draft.suggested_title,
          suggested_body: draft.suggested_body,
          suggested_keywords: buildList(draft.suggested_keywords),
          suggested_outline: draft.suggested_outline.split("\n").map((item) => item.trim()).filter(Boolean),
        }),
      });
      setMessage("建议草稿已保存");
      await openTask(detail.id);
    } catch (e) {
      if (isForbidden(e)) setForbidden(true);
      else setError(errorMessage(e));
    }
  };

  const createTask = async (item: Opportunity) => {
    setError("");
    setMessage("");
    try {
      const created = await apiFetch<TaskDetail>("/api/v1/seo-optimization/tasks", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          brand_id: brandId,
          content_asset_id: item.content_asset_id,
          opportunity_type: item.opportunity_type,
          date_from: range.start,
          date_to: range.end,
        }),
      });
      setMessage("已创建优化任务");
      setTab("tasks");
      await reload();
      if (created?.id) await openTask(created.id);
    } catch (e) {
      if (isForbidden(e)) setForbidden(true);
      else setError(errorMessage(e));
    }
  };

  const scanNow = async () => {
    setError("");
    setMessage("");
    try {
      const result = await apiFetch<{ created: number; skipped_duplicate: number; insufficient_data: boolean }>(
        "/api/v1/seo-optimization/opportunities/scan",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            brand_id: brandId,
            date_from: range.start,
            date_to: range.end,
          }),
        },
      );
      setMessage(
        result?.insufficient_data
          ? "当前数据不足以识别机会（未生成任何任务）"
          : `扫描完成：新建 ${result?.created ?? 0} 个任务，跳过重复 ${result?.skipped_duplicate ?? 0} 个`,
      );
      await reload();
    } catch (e) {
      if (isForbidden(e)) setForbidden(true);
      else setError(errorMessage(e));
    }
  };

  const loadDiff = async () => {
    if (!detail) return;
    try {
      setDiff(await apiFetch<DiffResponse>(`/api/v1/seo-optimization/tasks/${detail.id}/versions/diff`));
    } catch (e) {
      setError(errorMessage(e));
    }
  };

  const loadPerformance = async () => {
    if (!detail) return;
    try {
      setPerf(await apiFetch<PerfResponse>(`/api/v1/seo-optimization/tasks/${detail.id}/performance`));
    } catch (e) {
      setError(errorMessage(e));
    }
  };

  const totalPages = useMemo(() => {
    if (!tasks || tasks.page_size <= 0) return 1;
    return Math.max(1, Math.ceil(tasks.total / tasks.page_size));
  }, [tasks]);

  if (forbidden) {
    return (
      <div className="space-y-6">
        <h1 className="text-2xl font-bold">SEO/GEO 内容优化</h1>
        <div className="card text-center py-12" data-testid="seo-forbidden">
          <p className="text-slate-600">当前账号无权访问该品牌的内容优化任务，请联系组织管理员。</p>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold">SEO/GEO 内容优化</h1>
          <p className="text-sm text-slate-500 mt-1">
            真实搜索数据 → 优化任务 → 人工审批 → 新内容版本 → 既有审核/排期/发布 → 效果观察
          </p>
        </div>
        <div className="flex flex-wrap items-end gap-2">
          <label className="label mb-0">
            品牌
            <select className="input mt-1" aria-label="品牌筛选" value={brandId} onChange={(e) => setBrandId(e.target.value)}>
              {brands.map((brand) => (
                <option key={brand.id} value={brand.id}>{brand.name}</option>
              ))}
            </select>
          </label>
          <label className="label mb-0">
            开始
            <input className="input mt-1" type="date" aria-label="开始日期" value={range.start}
                   onChange={(e) => setRange((prev) => ({ ...prev, start: e.target.value }))} />
          </label>
          <label className="label mb-0">
            结束
            <input className="input mt-1" type="date" aria-label="结束日期" value={range.end}
                   onChange={(e) => setRange((prev) => ({ ...prev, end: e.target.value }))} />
          </label>
          <button className="btn-ghost" type="button" onClick={() => void reload()} data-testid="seo-refresh">
            刷新
          </button>
          {canEdit && (
            <button className="btn" type="button" onClick={() => void scanNow()} data-testid="seo-scan">
              扫描机会
            </button>
          )}
        </div>
      </header>

      {message && <div className="card border-emerald-200 text-sm text-emerald-700" data-testid="seo-message">{message}</div>}
      {error && <ErrorState message={error} onRetry={() => void reload()} />}

      <section className="grid gap-3 md:grid-cols-4" data-testid="seo-overview">
        <div className="card">
          <div className="text-xs text-slate-500">高优先级未完成</div>
          <div className="text-2xl font-bold mt-1">{formatNumber(overview?.task_counts?.high_priority_open)}</div>
        </div>
        <div className="card">
          <div className="text-xs text-slate-500">待审批任务</div>
          <div className="text-2xl font-bold mt-1">{formatNumber(overview?.task_counts?.pending_review)}</div>
        </div>
        <div className="card">
          <div className="text-xs text-slate-500">已创建新版本</div>
          <div className="text-2xl font-bold mt-1">{formatNumber(overview?.task_counts?.version_created)}</div>
        </div>
        <div className="card">
          <div className="text-xs text-slate-500">已发布待观察 / 已完成</div>
          <div className="text-2xl font-bold mt-1">
            {formatNumber(overview?.task_counts?.published_waiting)} / {formatNumber(overview?.task_counts?.completed)}
          </div>
        </div>
        <div className="card">
          <div className="text-xs text-slate-500">新增机会（未建任务）</div>
          <div className="text-2xl font-bold mt-1">{formatNumber(overview?.new_opportunity_count)}</div>
        </div>
        <div className="card">
          <div className="text-xs text-slate-500">未匹配页面</div>
          <div className="text-2xl font-bold mt-1">{formatNumber(overview?.unmatched_page_count)}</div>
        </div>
        <div className="card md:col-span-2" data-testid="seo-data-state">
          <div className="text-xs text-slate-500 mb-1">数据状态</div>
          <div className="text-sm">
            <span className="badge bg-sky-100 text-sky-700">
              {DATA_STATE_LABEL[overview?.data_state || ""] || overview?.data_state || "—"}
            </span>
            {overview?.insufficient_data && (
              <span className="text-amber-700 ml-2 text-xs">数据不足，不生成伪评分</span>
            )}
          </div>
          {(overview?.notes || []).map((note) => (
            <p key={note} className="text-xs text-amber-700 mt-1">{note}</p>
          ))}
        </div>
      </section>

      <details className="card text-sm" data-testid="seo-rules">
        <summary className="cursor-pointer font-semibold">评分规则与阈值（后端统一配置）</summary>
        <ul className="mt-2 space-y-1 text-xs text-slate-600">
          {rules.map((item) => (
            <li key={item.key}>
              <span className="font-medium">{item.label}</span>：{String(item.value)} · {item.description}
            </li>
          ))}
        </ul>
      </details>

      <div className="flex items-center gap-2">
        <button className={tab === "opportunities" ? "btn" : "btn-ghost"} type="button"
                onClick={() => setTab("opportunities")} data-testid="tab-opportunities">
          发现机会
        </button>
        <button className={tab === "tasks" ? "btn" : "btn-ghost"} type="button"
                onClick={() => setTab("tasks")} data-testid="tab-tasks">
          优化任务
        </button>
      </div>

      {loading || brandsLoading ? (
        <LoadingState label="正在加载优化数据…" />
      ) : tab === "opportunities" ? (
        <section className="card space-y-2" data-testid="seo-opportunities">
          <h2 className="font-semibold">机会列表</h2>
          {!opportunities || opportunities.items.length === 0 ? (
            <EmptyState
              label="暂无可识别机会"
              hint={
                opportunities?.data_state === "not_connected"
                  ? "尚未连接 Search Console 数据源，不生成虚构机会"
                  : "当前区间没有满足规则的数据（数据延迟时请稍后重试）"
              }
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-left text-slate-500">
                  <tr>
                    <th className="p-2">机会类型</th>
                    <th className="p-2">优先级</th>
                    <th className="p-2">评分</th>
                    <th className="p-2">页面</th>
                    <th className="p-2">证据</th>
                    <th className="p-2">状态</th>
                    <th className="p-2">操作</th>
                  </tr>
                </thead>
                <tbody>
                  {opportunities.items.map((item) => (
                    <tr key={`${item.content_asset_id}-${item.opportunity_type}`}
                        className="border-t border-slate-100"
                        data-testid={`opportunity-${item.opportunity_type}`}>
                      <td className="p-2">{item.opportunity_label || TYPE_LABEL[item.opportunity_type] || item.opportunity_type}</td>
                      <td className="p-2">{PRIORITY_LABEL[item.priority] || item.priority}</td>
                      <td className="p-2">{item.score === null ? "—" : Number(item.score).toFixed(1)}</td>
                      <td className="p-2 break-all max-w-[220px]">{item.source_page_url || "—"}</td>
                      <td className="p-2 text-xs text-slate-600 break-all max-w-[280px]">
                        {String((item.evidence_snapshot as Record<string, unknown>)?.reason || "—")}
                      </td>
                      <td className="p-2">
                        {item.has_open_task ? (
                          <span className="badge bg-slate-100 text-slate-600">已有未完成任务</span>
                        ) : (
                          <span className="badge bg-emerald-100 text-emerald-700">可创建</span>
                        )}
                      </td>
                      <td className="p-2">
                        {canEdit && !item.has_open_task && (
                          <button className="btn-ghost" type="button" onClick={() => void createTask(item)}>
                            创建任务
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      ) : (
        <section className="card space-y-3" data-testid="seo-tasks">
          <div className="flex flex-wrap items-end gap-2">
            <label className="label mb-0">
              类型
              <select className="input mt-1" aria-label="机会类型筛选" value={filters.type}
                      onChange={(e) => { setPage(1); setFilters((prev) => ({ ...prev, type: e.target.value })); }}>
                <option value="">全部</option>
                {Object.entries(TYPE_LABEL).map(([code, label]) => (
                  <option key={code} value={code}>{label}</option>
                ))}
              </select>
            </label>
            <label className="label mb-0">
              优先级
              <select className="input mt-1" aria-label="优先级筛选" value={filters.priority}
                      onChange={(e) => { setPage(1); setFilters((prev) => ({ ...prev, priority: e.target.value })); }}>
                <option value="">全部</option>
                <option value="high">高</option>
                <option value="medium">中</option>
                <option value="low">低</option>
              </select>
            </label>
            <label className="label mb-0">
              状态
              <select className="input mt-1" aria-label="状态筛选" value={filters.status}
                      onChange={(e) => { setPage(1); setFilters((prev) => ({ ...prev, status: e.target.value })); }}>
                <option value="">全部</option>
                {Object.entries(STATUS_LABEL).map(([code, label]) => (
                  <option key={code} value={code}>{label}</option>
                ))}
              </select>
            </label>
            <label className="label mb-0">
              搜索
              <input className="input mt-1" aria-label="内容搜索" placeholder="内容标题/URL"
                     value={filters.keyword}
                     onChange={(e) => { setPage(1); setFilters((prev) => ({ ...prev, keyword: e.target.value })); }} />
            </label>
          </div>

          {!tasks || tasks.items.length === 0 ? (
            <EmptyState label="暂无优化任务" hint="先在机会列表创建任务，或点击扫描机会" />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-left text-slate-500">
                  <tr>
                    <th className="p-2">内容</th>
                    <th className="p-2">机会类型</th>
                    <th className="p-2">优先级</th>
                    <th className="p-2">评分</th>
                    <th className="p-2">状态</th>
                    <th className="p-2">新版本</th>
                    <th className="p-2">创建时间</th>
                    <th className="p-2">操作</th>
                  </tr>
                </thead>
                <tbody>
                  {tasks.items.map((task) => (
                    <tr key={task.id} className="border-t border-slate-100" data-testid={`task-${task.id}`}>
                      <td className="p-2 max-w-[220px] break-all">{task.asset_title || task.content_asset_id}</td>
                      <td className="p-2">{task.opportunity_label || TYPE_LABEL[task.opportunity_type] || task.opportunity_type}</td>
                      <td className="p-2">{PRIORITY_LABEL[task.priority] || task.priority}</td>
                      <td className="p-2">{task.score === null ? "—" : Number(task.score).toFixed(1)}</td>
                      <td className="p-2">{STATUS_LABEL[task.task_status] || task.task_status}</td>
                      <td className="p-2">{task.resulting_version ? `v${task.resulting_version}` : "—"}</td>
                      <td className="p-2 text-xs text-slate-500">{formatDate(task.created_at)}</td>
                      <td className="p-2">
                        <button className="btn-ghost" type="button" onClick={() => void openTask(task.id)}>
                          查看
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <div className="flex items-center justify-between text-sm">
            <span className="text-slate-500">共 {tasks?.total ?? 0} 条 · 第 {tasks?.page ?? page} / {totalPages} 页</span>
            <div className="flex gap-2">
              <button className="btn-ghost" type="button" disabled={page <= 1}
                      onClick={() => setPage((prev) => Math.max(1, prev - 1))}>
                上一页
              </button>
              <button className="btn-ghost" type="button" disabled={page >= totalPages}
                      onClick={() => setPage((prev) => prev + 1)}>
                下一页
              </button>
            </div>
          </div>
        </section>
      )}

      {detailLoading && <LoadingState label="正在加载任务详情…" />}

      {detail && !detailLoading && (
        <section className="card space-y-4" data-testid="seo-task-detail">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-semibold">任务详情：{detail.asset_title || detail.content_asset_id}</h2>
            <span className="text-sm text-slate-500">
              {TYPE_LABEL[detail.opportunity_type] || detail.opportunity_type} ·{" "}
              {PRIORITY_LABEL[detail.priority] || detail.priority} ·{" "}
              {STATUS_LABEL[detail.task_status] || detail.task_status}
            </span>
          </div>

          <div className="grid gap-3 md:grid-cols-2 text-sm">
            <div className="rounded border border-slate-200 p-3">
              <h3 className="font-semibold mb-1">关联发布 URL</h3>
              {(detail.page_urls || []).length === 0 ? (
                <p className="text-amber-700 text-xs">没有已确认的页面 URL 关联</p>
              ) : (
                <ul className="text-xs break-all space-y-1">
                  {(detail.page_urls || []).map((url) => <li key={url}>{url}</li>)}
                </ul>
              )}
              <p className="text-xs text-slate-500 mt-2">
                当前版本 v{detail.current_content?.current_version ?? "—"} · 状态{" "}
                {detail.current_content?.status || "—"}
              </p>
            </div>
            <div className="rounded border border-slate-200 p-3">
              <h3 className="font-semibold mb-1">识别原因与评分</h3>
              <p className="text-xs text-slate-600 break-all">
                {String((detail.evidence_snapshot as Record<string, unknown>)?.reason || "—")}
              </p>
              <p className="text-xs text-slate-500 mt-1">
                评分 {detail.score === null ? "未评分（数据不足）" : Number(detail.score).toFixed(1)} ·{" "}
                {String((detail.score_breakdown as Record<string, unknown>)?.formula || "")}
              </p>
            </div>
          </div>

          <div className="rounded border border-slate-200 p-3 text-sm">
            <h3 className="font-semibold mb-2">人工确认前的未核实提醒</h3>
            {(detail.unverified_flags || []).length === 0 ? (
              <p className="text-xs text-slate-500">无额外提醒</p>
            ) : (
              <ul className="text-xs text-amber-700 space-y-1 list-disc pl-4">
                {(detail.unverified_flags || []).map((flag) => <li key={flag}>{flag}</li>)}
              </ul>
            )}
          </div>

          <div className="space-y-2" data-testid="seo-suggestion">
            <div className="flex items-center justify-between">
              <h3 className="font-semibold">优化建议</h3>
              {detail.ai_generation_meta?.error_code ? (
                <span className="text-xs text-red-600">
                  AI 生成失败：{String(detail.ai_generation_meta.error_message || detail.ai_generation_meta.error_code)}
                </span>
              ) : detail.ai_generation_meta?.model ? (
                <span className="text-xs text-slate-500">AI 模型：{String(detail.ai_generation_meta.model)}</span>
              ) : null}
            </div>
            <label className="label">
              优化说明
              <textarea className="input mt-1 h-20" aria-label="优化说明" value={draft.recommendation}
                        onChange={(e) => setDraft((prev) => ({ ...prev, recommendation: e.target.value }))} />
            </label>
            <label className="label">
              建议标题
              <input className="input mt-1" aria-label="建议标题" value={draft.suggested_title}
                     onChange={(e) => setDraft((prev) => ({ ...prev, suggested_title: e.target.value }))} />
            </label>
            <label className="label">
              建议关键词（逗号分隔）
              <input className="input mt-1" aria-label="建议关键词" value={draft.suggested_keywords}
                     onChange={(e) => setDraft((prev) => ({ ...prev, suggested_keywords: e.target.value }))} />
            </label>
            <label className="label">
              建议大纲（每行一项）
              <textarea className="input mt-1 h-24" aria-label="建议大纲" value={draft.suggested_outline}
                        onChange={(e) => setDraft((prev) => ({ ...prev, suggested_outline: e.target.value }))} />
            </label>
            <label className="label">
              建议正文
              <textarea className="input mt-1 h-40" aria-label="建议正文" value={draft.suggested_body}
                        onChange={(e) => setDraft((prev) => ({ ...prev, suggested_body: e.target.value }))} />
            </label>
            {(detail.geo_suggestions || []).length > 0 && (
              <div className="rounded border border-slate-200 p-3">
                <h4 className="text-sm font-semibold mb-1">GEO 结构建议（内容建议，不是 AI 搜索表现结论）</h4>
                <ul className="text-xs text-slate-600 space-y-1">
                  {(detail.geo_suggestions || []).map((item, index) => (
                    <li key={`${item.type}-${index}`}>[{item.type}] {item.suggestion}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>

          <div className="flex flex-wrap gap-2">
            {canEdit && (
              <button className="btn-ghost" type="button" onClick={() => void saveDraft()}>保存草稿</button>
            )}
            {canEdit && (
              <button className="btn-ghost" type="button" onClick={() => void runAction("/generate")}>
                生成建议
              </button>
            )}
            {canEdit && (
              <button className="btn-ghost" type="button" onClick={() => void runAction("/submit")}>
                提交审批
              </button>
            )}
            {canApprove && (
              <button className="btn" type="button" onClick={() => void runAction("/approve", { note: "人工确认建议" })}>
                批准
              </button>
            )}
            <input className="input max-w-xs" aria-label="驳回原因" placeholder="驳回原因"
                   value={rejectReason} onChange={(e) => setRejectReason(e.target.value)} />
            {canApprove && (
              <button className="btn-ghost" type="button"
                      onClick={() => void runAction("/reject", { reason: rejectReason })}>
                驳回
              </button>
            )}
            {canEdit && (
              <button className="btn" type="button" onClick={() => void runAction("/create-version")}>
                创建新版本
              </button>
            )}
            {canEdit && (
              <button className="btn-ghost" type="button" onClick={() => void runAction("/sync")}>
                同步进展
              </button>
            )}
            {canEdit && (
              <button className="btn-ghost" type="button"
                      onClick={() => void runAction("/close", { reason: "人工关闭" })}>
                关闭任务
              </button>
            )}
            <button className="btn-ghost" type="button" onClick={() => void loadDiff()} data-testid="seo-diff">
              查看版本差异
            </button>
            <button className="btn-ghost" type="button" onClick={() => void loadPerformance()} data-testid="seo-perf">
              优化效果
            </button>
          </div>

          {diff && (
            <div className="rounded border border-slate-200 p-3 text-sm" data-testid="seo-diff-result">
              <h3 className="font-semibold mb-1">
                版本差异：v{diff.baseline?.version ?? "—"} → v{diff.resulting.version}
              </h3>
              <p className="text-xs text-slate-500">
                标题{diff.changed.title ? "已修改" : "未修改"} · 正文{diff.changed.body ? "已修改" : "未修改"} · 大纲
                {diff.changed.outline ? "已修改" : "未修改"}
              </p>
              <div className="grid gap-2 md:grid-cols-2 mt-2">
                <div>
                  <div className="text-xs text-slate-500">原版本标题</div>
                  <div className="text-xs">{diff.baseline?.title || "—"}</div>
                </div>
                <div>
                  <div className="text-xs text-slate-500">新版本标题</div>
                  <div className="text-xs">{diff.resulting.title}</div>
                </div>
              </div>
            </div>
          )}

          {perf && (
            <div className="rounded border border-slate-200 p-3 text-sm" data-testid="seo-perf-result">
              <h3 className="font-semibold mb-1">优化效果对比</h3>
              <p className="text-xs text-slate-500">
                版本 v{perf.versions?.resulting_version ?? "—"} · 发布日期 {formatDate(perf.versions?.published_at)} · 状态{" "}
                {DATA_STATE_LABEL[perf.data_state] || perf.data_state}
              </p>
              {perf.message && <p className="text-xs text-amber-700">{perf.message}</p>}
              <table className="w-full text-xs mt-2">
                <thead className="text-left text-slate-500">
                  <tr>
                    <th className="p-1">指标</th>
                    <th className="p-1">优化前</th>
                    <th className="p-1">优化后</th>
                    <th className="p-1">变化</th>
                  </tr>
                </thead>
                <tbody>
                  <tr className="border-t border-slate-100">
                    <td className="p-1">Search 点击</td>
                    <td className="p-1">{formatNumber(perf.baseline?.search.clicks)}</td>
                    <td className="p-1">{formatNumber(perf.post?.search.clicks)}</td>
                    <td className="p-1">{perf.changes.clicks?.rate === null
                      ? (perf.changes.clicks?.reason || "—") : formatRate(perf.changes.clicks?.rate)}</td>
                  </tr>
                  <tr className="border-t border-slate-100">
                    <td className="p-1">Search 曝光</td>
                    <td className="p-1">{formatNumber(perf.baseline?.search.impressions)}</td>
                    <td className="p-1">{formatNumber(perf.post?.search.impressions)}</td>
                    <td className="p-1">{perf.changes.impressions?.rate === null
                      ? (perf.changes.impressions?.reason || "—") : formatRate(perf.changes.impressions?.rate)}</td>
                  </tr>
                  <tr className="border-t border-slate-100">
                    <td className="p-1">GA4 Sessions</td>
                    <td className="p-1">{formatNumber(perf.baseline?.web.sessions)}</td>
                    <td className="p-1">{formatNumber(perf.post?.web.sessions)}</td>
                    <td className="p-1">{perf.changes.sessions?.rate === null
                      ? (perf.changes.sessions?.reason || "—") : formatRate(perf.changes.sessions?.rate)}</td>
                  </tr>
                  <tr className="border-t border-slate-100">
                    <td className="p-1">GA4 浏览</td>
                    <td className="p-1">{formatNumber(perf.baseline?.web.page_views)}</td>
                    <td className="p-1">{formatNumber(perf.post?.web.page_views)}</td>
                    <td className="p-1">{perf.changes.page_views?.rate === null
                      ? (perf.changes.page_views?.reason || "—") : formatRate(perf.changes.page_views?.rate)}</td>
                  </tr>
                </tbody>
              </table>
              <ul className="text-xs text-slate-500 mt-2 list-disc pl-4">
                {perf.caveats.map((item) => <li key={item}>{item}</li>)}
              </ul>
            </div>
          )}

          <div className="text-sm" data-testid="seo-history">
            <h3 className="font-semibold mb-1">操作记录</h3>
            {(detail.history || []).length === 0 ? (
              <p className="text-xs text-slate-500">暂无操作记录</p>
            ) : (
              <ul className="text-xs text-slate-600 space-y-1">
                {(detail.history || []).map((item, index) => (
                  <li key={`${item.action}-${index}`}>
                    {formatDate(item.created_at)} · {item.action}
                    {item.to_status ? ` → ${STATUS_LABEL[item.to_status] || item.to_status}` : ""}
                    {item.note ? ` · ${item.note}` : ""}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </section>
      )}
    </div>
  );
}

function buildList(value: string): string[] {
  return value.split(/[,，]/).map((item) => item.trim()).filter(Boolean);
}

function actionMessage(path: string): string {
  const map: Record<string, string> = {
    "/generate": "已生成优化建议（需要人工审核）",
    "/submit": "已提交审批",
    "/approve": "已批准，可创建新内容版本",
    "/reject": "已驳回",
    "/create-version": "已创建新内容版本，需走原有审核流程",
    "/sync": "已同步内容推进状态",
    "/close": "任务已关闭",
  };
  return map[path] || "操作完成";
}
