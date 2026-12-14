"use client";

// P4-M15 增长表现分析与资源投入决策工作台。
// 所有指标来自真实接口；数据缺失、不可计算、无权限、接口异常都显示明确原因，不使用假数据。
import { useCallback, useEffect, useMemo, useState } from "react";
import { apiFetch } from "@/lib/api";
import { payloadCanAction } from "@/lib/auth";
import { useBrands } from "@/components/use-brands";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";

type DataStateValue =
  | "available"
  | "partial"
  | "no_data"
  | "not_connected"
  | "insufficient_data"
  | "multi_currency";

type OverviewMetrics = {
  first_party_visitors: number;
  first_party_sessions: number;
  first_party_page_views: number;
  first_party_conversions: number;
  attributed_conversions: number;
  unattributed_conversions: number;
  conversion_value: number | null;
  conversion_value_currency: string | null;
  actual_spend: number | null;
  actual_spend_currency: string | null;
  planned_budget: number | null;
  planned_budget_currency: string | null;
  campaign_count: number;
  completed_campaign_count: number;
  content_with_data_count: number;
  cpa: number | null;
  roi: number | null;
  roas: number | null;
  unavailable_reasons: string[];
  spend_completion: number | null;
};

type Overview = {
  brand_id: string;
  date_from: string;
  date_to: string;
  attribution_model: string;
  generated_at: string;
  data_state: {
    overall: DataStateValue;
    tracking: DataStateValue;
    spend: DataStateValue;
    search_console: DataStateValue;
    ga4: DataStateValue;
    details?: Record<string, { state: string; note?: string; last_sync_at?: string | null }>;
  };
  metrics: OverviewMetrics;
  spend_breakdown: Array<{ currency: string; amount: number; records: number }>;
  planned_budget_breakdown: Array<{ currency: string; amount: number }>;
  ga4: { sessions: number; users: number; page_views: number; conversions: number; data_state: DataStateValue };
  search_console: {
    clicks: number;
    impressions: number;
    ctr: number | null;
    average_position: number | null;
    page_count: number;
    data_state: DataStateValue;
  };
  metric_definitions: Record<string, string>;
  notes: string[];
};

type ChannelRow = {
  attributed_source: string;
  attributed_medium: string;
  attributed_campaign: string;
  unattributed: boolean;
  visits: number;
  conversions: number;
  conversion_rate: number | null;
  conversion_value: number | null;
  actual_spend: number | null;
  actual_spend_currency: string | null;
  spend_breakdown: Array<{ currency: string; amount: number; records: number }>;
  spend_data_state: DataStateValue;
  cpa: number | null;
  roi: number | null;
  roas: number | null;
  unavailable_reasons: string[];
};

type ChannelsResponse = {
  items: ChannelRow[];
  total: number;
  summary: {
    total_visits: number;
    total_conversions: number;
    unattributed_conversions: number;
    unattributed_visits: number;
    channel_spend_currencies: string[];
  };
  notes: string[];
};

type CampaignRow = {
  campaign_id: string;
  campaign_name: string;
  status: string;
  campaign_type: string;
  start_at: string;
  end_at: string;
  currency: string | null;
  planned_budget: number | null;
  planned_budget_currency: string | null;
  actual_spend: number | null;
  actual_spend_currency: string | null;
  spend_breakdown: Array<{ currency: string; amount: number; records: number }>;
  spend_records: number;
  spend_completion: number | null;
  content_count: number;
  published_content_count: number;
  first_party: { events: number; visitors: number; sessions: number; page_views: number; conversions: number };
  attributed: {
    conversions: number;
    conversion_value: number | null;
    conversion_value_currency: string | null;
    unattributed_conversions: number;
  };
  conversion_rate: number | null;
  cpa: number | null;
  roi: number | null;
  roas: number | null;
  unavailable_reasons: string[];
  ga4: { sessions: number | null; users: number | null; page_views: number | null };
  gsc: { clicks: number | null; impressions: number | null; ctr: number | null; average_position: number | null };
  data_state: Record<string, DataStateValue>;
};

type CampaignsResponse = { items: CampaignRow[]; total: number; notes: string[] };

type CampaignDetail = CampaignRow & {
  objective: string;
  attribution_model: string;
  contents: Array<{
    campaign_content_id: string;
    content_asset_id: string;
    asset_title: string | null;
    content_status: string | null;
    content_version: number | null;
    content_role: string;
    status: string;
  }>;
  spend_records: SpendRow[];
  decisions: DecisionRow[];
};

type ContentRow = {
  content_asset_id: string;
  asset_title: string;
  content_status: string;
  content_version: number;
  published_at: string | null;
  canonical_url: string | null;
  published_urls: string[];
  mapping_count: number;
  first_party: { events: number; visitors: number; sessions: number; page_views: number; conversions: number };
  attributed: {
    conversions: number;
    conversion_value: number | null;
    conversion_value_currency: string | null;
  };
  conversion_rate: number | null;
  actual_spend: number | null;
  actual_spend_currency: string | null;
  spend_breakdown: Array<{ currency: string; amount: number; records: number }>;
  cpa: number | null;
  roi: number | null;
  roas: number | null;
  unavailable_reasons: string[];
  gsc: { clicks: number | null; impressions: number | null; ctr: number | null; average_position: number | null };
  ga4: { sessions: number | null; users: number | null; page_views: number | null };
  campaigns: Array<{ campaign_id: string; campaign_name: string; status: string }>;
  performance_status: string;
  performance_reason: string;
  data_state: Record<string, DataStateValue>;
};

type ContentsResponse = {
  items: ContentRow[];
  total: number;
  unmatched_search_count: number;
  unmatched_web_count: number;
  notes: string[];
};

type ContentDetail = ContentRow & {
  optimization_tasks: Array<{
    task_id: string;
    opportunity_type: string;
    task_status: string;
    priority: string;
    date_from: string | null;
    date_to: string | null;
    baseline_metrics: Record<string, unknown>;
  }>;
  spend_records: SpendRow[];
  decisions: DecisionRow[];
  optimization_note: string;
};

type SpendRow = {
  id: string;
  campaign_id: string | null;
  campaign_name: string | null;
  content_asset_id: string | null;
  spend_category: string;
  spend_category_label: string;
  amount: number;
  currency: string;
  occurred_at: string;
  source_kind: string;
  source_reference: string;
  description: string;
  evidence_reference: string | null;
  channel_source: string | null;
  channel_medium: string | null;
  channel_campaign: string | null;
  recorded_by: string;
  created_at: string;
  updated_at: string;
};

type SpendResponse = {
  items: SpendRow[];
  total: number;
  totals: {
    amount: number | null;
    currency: string | null;
    by_currency: Array<{ currency: string; amount: number; records: number }>;
    record_count: number;
    data_state: DataStateValue;
  };
  note: string;
};

type DecisionRow = {
  id: string;
  brand_id: string;
  decision_type: string;
  decision_type_label: string;
  target_type: string;
  target_id: string | null;
  target_label: string;
  recommendation: string;
  priority: string;
  confidence: string;
  evidence_snapshot: Record<string, unknown>;
  reasoning: string;
  proposed_budget_change: number | null;
  proposed_budget_currency: string | null;
  status: string;
  status_label: string;
  created_by: string;
  decided_by: string | null;
  decision_note: string;
  decided_at: string | null;
  created_at: string;
  updated_at: string;
};

type DecisionsResponse = { items: DecisionRow[]; total: number };

type TabKey = "overview" | "channels" | "campaigns" | "contents" | "spend" | "decisions";

type SpendForm = {
  amount: string;
  currency: string;
  spend_category: string;
  occurred_at: string;
  campaign_id: string;
  description: string;
  source_reference: string;
  channel_source: string;
  channel_medium: string;
  channel_campaign: string;
};

const MODEL_LABEL: Record<string, string> = {
  first_touch: "首次触点",
  last_non_direct: "最近非直接触点",
  last_touch: "最后一次触点",
  direct: "直接访问",
};

const DATA_STATE_LABEL: Record<string, string> = {
  available: "数据可用",
  partial: "部分数据可用",
  no_data: "暂无数据",
  not_connected: "未连接",
  insufficient_data: "数据不足",
  multi_currency: "多币种无法合并",
};

const REASON_LABEL: Record<string, string> = {
  NO_SPEND_DATA: "缺少实际投入记录",
  ZERO_SPEND: "实际投入为 0",
  NO_CONVERSIONS: "所选归因模型下没有转化",
  NO_CONVERSION_VALUE: "转化目标未配置价值",
  SPEND_CURRENCY_MISSING: "投入记录缺少币种",
  VALUE_CURRENCY_MISSING: "转化价值缺少币种",
  MULTI_CURRENCY_VALUE: "转化价值存在多个币种",
  MULTI_CURRENCY_SPEND: "投入记录存在多个币种",
  CURRENCY_MISMATCH: "投入与转化价值币种不一致",
};

const PERFORMANCE_LABEL: Record<string, string> = {
  strong: "表现较好",
  moderate: "中等",
  weak: "表现较弱",
  no_conversion: "有访问无转化",
  insufficient_data: "数据不足",
};

const SPEND_CATEGORY_LABEL: Record<string, string> = {
  content_production: "内容生产",
  paid_media: "付费推广",
  seo_geo: "SEO/GEO",
  agency: "外部服务",
  tools: "软件与工具",
  labor: "人工",
  other: "其他",
};

const TAB_LIST: Array<{ key: TabKey; label: string }> = [
  { key: "overview", label: "增长总览" },
  { key: "channels", label: "渠道表现" },
  { key: "campaigns", label: "活动表现" },
  { key: "contents", label: "内容表现" },
  { key: "spend", label: "投入管理" },
  { key: "decisions", label: "资源决策" },
];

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
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "不可计算";
  return `${(Number(value) * 100).toFixed(2)}%`;
}

function formatMoney(value: number | null | undefined, currency?: string | null): string {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "不可计算";
  const text = Number(value).toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return currency ? `${text} ${currency}` : text;
}

function formatIndex(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "不可计算";
  return Number(value).toFixed(2);
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function isForbidden(error: unknown): boolean {
  const message = errorMessage(error);
  return message.includes("403") || message.includes("无权限") || message.includes("RBAC");
}

function reasonText(reasons: string[] | undefined): string {
  if (!reasons || reasons.length === 0) return "";
  return reasons.map((reason) => REASON_LABEL[reason] || reason).join("；");
}

export default function GrowthPerformancePanel() {
  const { brands, brandId, setBrandId, loading: brandsLoading, error: brandsError } = useBrands();
  const [range, setRange] = useState({ start: isoDay(-27), end: isoDay(0) });
  const [model, setModel] = useState("last_touch");
  const [tab, setTab] = useState<TabKey>("overview");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [forbidden, setForbidden] = useState(false);
  const [message, setMessage] = useState("");

  const [overview, setOverview] = useState<Overview | null>(null);
  const [channels, setChannels] = useState<ChannelsResponse | null>(null);
  const [campaigns, setCampaigns] = useState<CampaignsResponse | null>(null);
  const [contents, setContents] = useState<ContentsResponse | null>(null);
  const [spend, setSpend] = useState<SpendResponse | null>(null);
  const [decisions, setDecisions] = useState<DecisionsResponse | null>(null);

  const [campaignSort, setCampaignSort] = useState("actual_spend");
  const [contentSort, setContentSort] = useState("sessions");
  const [contentFilter, setContentFilter] = useState("");

  const [campaignDetail, setCampaignDetail] = useState<CampaignDetail | null>(null);
  const [contentDetail, setContentDetail] = useState<ContentDetail | null>(null);
  const [decisionDetail, setDecisionDetail] = useState<(DecisionRow & { history: Array<Record<string, unknown>> }) | null>(null);
  const [decisionNote, setDecisionNote] = useState("");

  const canEdit = payloadCanAction("generate_content");
  const canApprove = payloadCanAction("publish_content");

  const [spendForm, setSpendForm] = useState<SpendForm>({
    amount: "",
    currency: "CNY",
    spend_category: "paid_media",
    occurred_at: isoDay(0),
    campaign_id: "",
    description: "",
    source_reference: "",
    channel_source: "",
    channel_medium: "",
    channel_campaign: "",
  });
  const [editingSpendId, setEditingSpendId] = useState<string | null>(null);
  const [editSpend, setEditSpend] = useState({ amount: "", description: "" });

  const baseQuery = useMemo(
    () =>
      `brand_id=${brandId}&date_from=${range.start}&date_to=${range.end}&attribution_model=${model}`,
    [brandId, range.start, range.end, model],
  );

  const load = useCallback(async () => {
    if (!brandId) return;
    setLoading(true);
    setError("");
    setForbidden(false);
    const filterQuery = contentFilter ? `&performance=${contentFilter}` : "";
    try {
      const [ov, ch, cp, ct, sp, dc] = await Promise.all([
        apiFetch<Overview>(`/api/v1/growth-performance/overview?${baseQuery}`),
        apiFetch<ChannelsResponse>(`/api/v1/growth-performance/channels?${baseQuery}`),
        apiFetch<CampaignsResponse>(
          `/api/v1/growth-performance/campaigns?${baseQuery}&sort=${campaignSort}`,
        ),
        apiFetch<ContentsResponse>(
          `/api/v1/growth-performance/contents?${baseQuery}&sort=${contentSort}${filterQuery}`,
        ),
        apiFetch<SpendResponse>(
          `/api/v1/growth-performance/spend?brand_id=${brandId}&date_from=${range.start}&date_to=${range.end}`,
        ),
        apiFetch<DecisionsResponse>(`/api/v1/growth-performance/decisions?brand_id=${brandId}`),
      ]);
      setOverview(ov);
      setChannels(ch);
      setCampaigns(cp);
      setContents(ct);
      setSpend(sp);
      setDecisions(dc);
    } catch (err) {
      if (isForbidden(err)) {
        setForbidden(true);
      } else {
        setError(errorMessage(err));
      }
      setOverview(null);
    } finally {
      setLoading(false);
    }
  }, [brandId, baseQuery, campaignSort, contentSort, contentFilter, range.start, range.end]);

  useEffect(() => {
    void load();
  }, [load]);

  const openCampaign = async (campaignId: string) => {
    setMessage("");
    try {
      const detail = await apiFetch<CampaignDetail>(
        `/api/v1/growth-performance/campaigns/${campaignId}?${baseQuery}`,
      );
      setCampaignDetail(detail);
    } catch (err) {
      setMessage(`活动详情加载失败：${errorMessage(err)}`);
    }
  };

  const openContent = async (assetId: string) => {
    setMessage("");
    try {
      const detail = await apiFetch<ContentDetail>(
        `/api/v1/growth-performance/contents/${assetId}?${baseQuery}`,
      );
      setContentDetail(detail);
    } catch (err) {
      setMessage(`内容详情加载失败：${errorMessage(err)}`);
    }
  };

  const openDecision = async (decisionId: string) => {
    setMessage("");
    try {
      const detail = await apiFetch<DecisionRow & { history: Array<Record<string, unknown>> }>(
        `/api/v1/growth-performance/decisions/${decisionId}`,
      );
      setDecisionDetail(detail);
    } catch (err) {
      setMessage(`决策详情加载失败：${errorMessage(err)}`);
    }
  };

  const submitSpend = async () => {
    if (!brandId) return;
    setMessage("");
    const amount = Number(spendForm.amount);
    if (!spendForm.amount || Number.isNaN(amount) || amount < 0) {
      setMessage("请输入大于等于 0 的投入金额");
      return;
    }
    try {
      await apiFetch("/api/v1/growth-performance/spend", {
        method: "POST",
        body: JSON.stringify({
          brand_id: brandId,
          campaign_id: spendForm.campaign_id || null,
          spend_category: spendForm.spend_category,
          amount,
          currency: spendForm.currency,
          occurred_at: `${spendForm.occurred_at}T00:00:00+00:00`,
          source_kind: "manual",
          source_reference: spendForm.source_reference,
          description: spendForm.description,
          channel_source: spendForm.channel_source || null,
          channel_medium: spendForm.channel_medium || null,
          channel_campaign: spendForm.channel_campaign || null,
        }),
      });
      setMessage("投入记录已保存，汇总结果已同步更新");
      setSpendForm((prev) => ({ ...prev, amount: "", description: "", source_reference: "" }));
      await load();
    } catch (err) {
      setMessage(`保存失败：${errorMessage(err)}`);
    }
  };

  const saveSpendEdit = async (spendId: string) => {
    setMessage("");
    try {
      await apiFetch(`/api/v1/growth-performance/spend/${spendId}`, {
        method: "PATCH",
        body: JSON.stringify({
          amount: Number(editSpend.amount),
          description: editSpend.description,
        }),
      });
      setEditingSpendId(null);
      setMessage("投入记录已更新");
      await load();
    } catch (err) {
      setMessage(`更新失败：${errorMessage(err)}`);
    }
  };

  const removeSpend = async (spendId: string) => {
    setMessage("");
    try {
      await apiFetch(`/api/v1/growth-performance/spend/${spendId}`, { method: "DELETE" });
      setMessage("投入记录已删除，汇总结果已同步更新");
      await load();
    } catch (err) {
      setMessage(`删除失败：${errorMessage(err)}`);
    }
  };

  const generateDecisions = async () => {
    if (!brandId) return;
    setMessage("");
    try {
      const result = await apiFetch<{ count: number }>("/api/v1/growth-performance/decisions", {
        method: "POST",
        body: JSON.stringify({
          brand_id: brandId,
          generate: true,
          date_from: range.start,
          date_to: range.end,
          attribution_model: model,
        }),
      });
      setMessage(`已根据真实数据生成 ${result.count} 条建议草稿`);
      await load();
    } catch (err) {
      setMessage(`生成建议失败：${errorMessage(err)}`);
    }
  };

  const decide = async (decisionId: string, action: string) => {
    setMessage("");
    const body = action === "reject" || decisionNote ? JSON.stringify({ note: decisionNote }) : undefined;
    try {
      await apiFetch(`/api/v1/growth-performance/decisions/${decisionId}/${action}`, {
        method: "POST",
        body,
      });
      setDecisionNote("");
      setMessage("决策状态已更新");
      await load();
      await openDecision(decisionId);
    } catch (err) {
      setMessage(`操作失败：${errorMessage(err)}`);
    }
  };

  if (brandsLoading) return <LoadingState label="品牌加载中…" />;
  if (brandsError) return <ErrorState message={brandsError} onRetry={load} />;
  if (brands.length === 0) {
    return <EmptyState label="还没有可访问的品牌" hint="请先创建品牌后再查看增长表现" />;
  }
  if (forbidden) {
    return <EmptyState label="无访问权限" hint="当前账号没有该品牌的增长表现查看权限（需要 content.view）" />;
  }
  if (error) return <ErrorState message={error} onRetry={load} />;

  return (
    <div className="space-y-4">
      <header className="card">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-xl font-bold">增长表现与资源投入决策</h1>
            <p className="text-xs text-slate-500 mt-1">
              真实投入记录 + 第一方追踪 + Search Console / GA4 分列展示；不混算、不推断、不自动改预算。
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <select
              className="input w-48"
              value={brandId}
              onChange={(event) => setBrandId(event.target.value)}
              aria-label="选择品牌"
            >
              {brands.map((brand) => (
                <option key={brand.id} value={brand.id}>
                  {brand.name}
                </option>
              ))}
            </select>
            <input
              type="date"
              className="input w-40"
              value={range.start}
              onChange={(event) => setRange((prev) => ({ ...prev, start: event.target.value }))}
              aria-label="开始日期"
            />
            <input
              type="date"
              className="input w-40"
              value={range.end}
              onChange={(event) => setRange((prev) => ({ ...prev, end: event.target.value }))}
              aria-label="结束日期"
            />
            <select
              className="input w-44"
              value={model}
              onChange={(event) => setModel(event.target.value)}
              aria-label="归因模型"
            >
              {Object.entries(MODEL_LABEL).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
            <button className="btn-ghost" onClick={() => void load()} disabled={loading}>
              刷新
            </button>
          </div>
        </div>
        <div className="mt-2 flex flex-wrap gap-2 text-xs text-slate-500">
          <span>归因模型：{MODEL_LABEL[model]}</span>
          <span>· 时间范围：{range.start} ~ {range.end}</span>
          {overview && <span>· 数据更新时间：{new Date(overview.generated_at).toLocaleString("zh-CN")}</span>}
        </div>
        {message && <p className="mt-2 text-xs text-brand break-all">{message}</p>}
      </header>

      <nav className="flex flex-wrap gap-2">
        {TAB_LIST.map((item) => (
          <button
            key={item.key}
            onClick={() => setTab(item.key)}
            className={`rounded-lg px-3 py-1.5 text-sm border ${
              tab === item.key
                ? "bg-brand text-white border-brand"
                : "bg-white text-slate-600 border-slate-300 hover:bg-slate-100"
            }`}
          >
            {item.label}
          </button>
        ))}
      </nav>

      {loading && <LoadingState label="增长表现数据加载中…" />}

      {!loading && tab === "overview" && (
        <OverviewSection overview={overview} model={model} />
      )}

      {!loading && tab === "channels" && <ChannelsSection data={channels} model={model} />}

      {!loading && tab === "campaigns" && (
        <section className="space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <label className="text-xs text-slate-500">排序</label>
            <select
              className="input w-48"
              value={campaignSort}
              onChange={(event) => setCampaignSort(event.target.value)}
              aria-label="活动排序"
            >
              <option value="actual_spend">按实际投入</option>
              <option value="conversions">按归因转化</option>
              <option value="conversion_value">按转化价值</option>
              <option value="cpa">按 CPA</option>
              <option value="roi">按 ROI</option>
              <option value="status">按状态</option>
            </select>
            <span className="text-xs text-slate-400">共 {campaigns?.total ?? 0} 个活动</span>
          </div>
          {!campaigns || campaigns.items.length === 0 ? (
            <EmptyState label="该时间范围内没有增长活动" hint="先到「增长活动」创建工作，或调整时间范围" />
          ) : (
            <div className="card overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-xs text-slate-500 text-left">
                  <tr>
                    <th className="py-2 pr-3">活动</th>
                    <th className="py-2 pr-3">状态</th>
                    <th className="py-2 pr-3">计划预算</th>
                    <th className="py-2 pr-3">实际投入</th>
                    <th className="py-2 pr-3">投入完成度</th>
                    <th className="py-2 pr-3">内容（已发布）</th>
                    <th className="py-2 pr-3">第一方会话/转化</th>
                    <th className="py-2 pr-3">归因转化/价值</th>
                    <th className="py-2 pr-3">CPA</th>
                    <th className="py-2 pr-3">ROI / ROAS</th>
                    <th className="py-2 pr-3">GA4 会话</th>
                    <th className="py-2 pr-3">GSC 点击</th>
                    <th className="py-2" />
                  </tr>
                </thead>
                <tbody>
                  {campaigns.items.map((row) => (
                    <tr key={row.campaign_id} className="border-t border-slate-100">
                      <td className="py-2 pr-3 font-medium">{row.campaign_name}</td>
                      <td className="py-2 pr-3">{row.status}</td>
                      <td className="py-2 pr-3">
                        {row.planned_budget === null
                          ? "未设置"
                          : formatMoney(row.planned_budget, row.planned_budget_currency)}
                      </td>
                      <td className="py-2 pr-3">
                        {row.actual_spend === null
                          ? row.spend_breakdown.length > 1
                            ? "多币种（见明细）"
                            : "无投入记录"
                          : formatMoney(row.actual_spend, row.actual_spend_currency)}
                      </td>
                      <td className="py-2 pr-3">{formatRate(row.spend_completion)}</td>
                      <td className="py-2 pr-3">
                        {row.content_count}（{row.published_content_count}）
                      </td>
                      <td className="py-2 pr-3">
                        {formatNumber(row.first_party.sessions)} / {formatNumber(row.first_party.conversions)}
                      </td>
                      <td className="py-2 pr-3">
                        {formatNumber(row.attributed.conversions)} /{" "}
                        {formatMoney(row.attributed.conversion_value, row.attributed.conversion_value_currency)}
                      </td>
                      <td className="py-2 pr-3">{formatMoney(row.cpa, row.actual_spend_currency)}</td>
                      <td className="py-2 pr-3">
                        {formatIndex(row.roi)} / {formatIndex(row.roas)}
                      </td>
                      <td className="py-2 pr-3">{formatNumber(row.ga4.sessions)}</td>
                      <td className="py-2 pr-3">{formatNumber(row.gsc.clicks)}</td>
                      <td className="py-2">
                        <button className="btn-ghost" onClick={() => void openCampaign(row.campaign_id)}>
                          详情
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="mt-2 text-[11px] text-slate-400">
                计划预算与实际投入分列；CPA/ROI/ROAS 不可计算时显示原因，不使用预算替代成本。
              </p>
            </div>
          )}
          {campaignDetail && (
            <div className="card space-y-2">
              <div className="flex items-center justify-between">
                <h3 className="font-semibold">活动详情：{campaignDetail.campaign_name}</h3>
                <button className="btn-ghost" onClick={() => setCampaignDetail(null)}>
                  关闭
                </button>
              </div>
              <p className="text-xs text-slate-500">目标：{campaignDetail.objective || "未填写"}</p>
              <p className="text-xs text-slate-500">
                时间：{new Date(campaignDetail.start_at).toLocaleDateString("zh-CN")} ~{" "}
                {new Date(campaignDetail.end_at).toLocaleDateString("zh-CN")} · 归因模型：
                {MODEL_LABEL[campaignDetail.attribution_model] || campaignDetail.attribution_model}
              </p>
              {campaignDetail.unavailable_reasons.length > 0 && (
                <p className="text-xs text-amber-600">
                  不可计算原因：{reasonText(campaignDetail.unavailable_reasons)}
                </p>
              )}
              <div>
                <h4 className="text-sm font-medium mb-1">关联内容</h4>
                {campaignDetail.contents.length === 0 ? (
                  <p className="text-xs text-slate-400">该活动还没有关联内容</p>
                ) : (
                  <ul className="text-xs space-y-1">
                    {campaignDetail.contents.map((content) => (
                      <li key={content.campaign_content_id}>
                        {content.asset_title || "(已删除内容)"} · 版本 {content.content_version ?? "—"} ·{" "}
                        {content.content_role} · {content.status}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
              <div>
                <h4 className="text-sm font-medium mb-1">投入记录（本期）</h4>
                {campaignDetail.spend_records.length === 0 ? (
                  <p className="text-xs text-slate-400">该活动本期没有实际投入记录</p>
                ) : (
                  <ul className="text-xs space-y-1">
                    {campaignDetail.spend_records.map((row) => (
                      <li key={row.id}>
                        {row.spend_category_label} · {formatMoney(row.amount, row.currency)} ·{" "}
                        {new Date(row.occurred_at).toLocaleDateString("zh-CN")} · {row.description || "无备注"}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
              <div>
                <h4 className="text-sm font-medium mb-1">相关决策</h4>
                {campaignDetail.decisions.length === 0 ? (
                  <p className="text-xs text-slate-400">暂无决策记录</p>
                ) : (
                  <ul className="text-xs space-y-1">
                    {campaignDetail.decisions.map((item) => (
                      <li key={item.id}>
                        [{item.status_label}] {item.decision_type_label} · {item.recommendation}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          )}
        </section>
      )}

      {!loading && tab === "contents" && (
        <section className="space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <label className="text-xs text-slate-500">筛选</label>
            <select
              className="input w-44"
              value={contentFilter}
              onChange={(event) => setContentFilter(event.target.value)}
              aria-label="内容表现筛选"
            >
              <option value="">全部内容</option>
              <option value="strong">表现较好</option>
              <option value="weak">表现较弱</option>
              <option value="no_conversion">没有转化</option>
              <option value="insufficient_data">数据不足</option>
            </select>
            <label className="text-xs text-slate-500">排序</label>
            <select
              className="input w-44"
              value={contentSort}
              onChange={(event) => setContentSort(event.target.value)}
              aria-label="内容排序"
            >
              <option value="sessions">按第一方会话</option>
              <option value="conversions">按归因转化</option>
              <option value="page_views">按页面浏览</option>
              <option value="gsc_clicks">按 GSC 点击</option>
            </select>
            <span className="text-xs text-slate-400">共 {contents?.total ?? 0} 条内容</span>
          </div>
          {!contents || contents.items.length === 0 ? (
            <EmptyState label="没有符合条件的内容" hint="先到「GEO 内容」创建内容并确认页面映射" />
          ) : (
            <div className="card overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-xs text-slate-500 text-left">
                  <tr>
                    <th className="py-2 pr-3">内容</th>
                    <th className="py-2 pr-3">版本/状态</th>
                    <th className="py-2 pr-3">发布地址</th>
                    <th className="py-2 pr-3">第一方浏览/会话</th>
                    <th className="py-2 pr-3">归因转化/价值</th>
                    <th className="py-2 pr-3">GSC 点击/曝光/CTR</th>
                    <th className="py-2 pr-3">GA4 会话</th>
                    <th className="py-2 pr-3">关联活动</th>
                    <th className="py-2 pr-3">表现</th>
                    <th className="py-2" />
                  </tr>
                </thead>
                <tbody>
                  {contents.items.map((row) => (
                    <tr key={row.content_asset_id} className="border-t border-slate-100">
                      <td className="py-2 pr-3 font-medium">{row.asset_title}</td>
                      <td className="py-2 pr-3">
                        v{row.content_version} / {row.content_status}
                      </td>
                      <td className="py-2 pr-3 break-all text-xs">
                        {row.published_urls.length ? row.published_urls.join(", ") : "未确认页面映射"}
                      </td>
                      <td className="py-2 pr-3">
                        {formatNumber(row.first_party.page_views)} / {formatNumber(row.first_party.sessions)}
                      </td>
                      <td className="py-2 pr-3">
                        {formatNumber(row.attributed.conversions)} /{" "}
                        {formatMoney(row.attributed.conversion_value, row.attributed.conversion_value_currency)}
                      </td>
                      <td className="py-2 pr-3">
                        {formatNumber(row.gsc.clicks)} / {formatNumber(row.gsc.impressions)} /{" "}
                        {formatRate(row.gsc.ctr)}
                      </td>
                      <td className="py-2 pr-3">{formatNumber(row.ga4.sessions)}</td>
                      <td className="py-2 pr-3 text-xs">
                        {row.campaigns.length ? row.campaigns.map((c) => c.campaign_name).join("、") : "—"}
                      </td>
                      <td className="py-2 pr-3">
                        <span className="badge bg-slate-100 text-slate-600">
                          {PERFORMANCE_LABEL[row.performance_status] || row.performance_status}
                        </span>
                      </td>
                      <td className="py-2">
                        <button className="btn-ghost" onClick={() => void openContent(row.content_asset_id)}>
                          详情
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="mt-2 text-[11px] text-slate-400">
                仅统计已确认页面映射的内容；未匹配搜索页面 {contents.unmatched_search_count} 个、未匹配站点页面{" "}
                {contents.unmatched_web_count} 个，均未归入任何内容。
              </p>
            </div>
          )}
          {contentDetail && (
            <div className="card space-y-2">
              <div className="flex items-center justify-between">
                <h3 className="font-semibold">内容详情：{contentDetail.asset_title}</h3>
                <button className="btn-ghost" onClick={() => setContentDetail(null)}>
                  关闭
                </button>
              </div>
              <p className="text-xs text-slate-500">{contentDetail.performance_reason}</p>
              {contentDetail.unavailable_reasons.length > 0 && (
                <p className="text-xs text-amber-600">
                  不可计算原因：{reasonText(contentDetail.unavailable_reasons)}
                </p>
              )}
              <div className="grid grid-cols-2 gap-3 text-xs">
                <div>
                  <h4 className="font-medium mb-1">第一方指标</h4>
                  <p>页面浏览：{formatNumber(contentDetail.first_party.page_views)}</p>
                  <p>会话：{formatNumber(contentDetail.first_party.sessions)}</p>
                  <p>独立访客：{formatNumber(contentDetail.first_party.visitors)}</p>
                  <p>转化：{formatNumber(contentDetail.attributed.conversions)}</p>
                </div>
                <div>
                  <h4 className="font-medium mb-1">外部指标（分列）</h4>
                  <p>
                    GSC 点击 / 曝光：{formatNumber(contentDetail.gsc.clicks)} /{" "}
                    {formatNumber(contentDetail.gsc.impressions)}
                  </p>
                  <p>GSC CTR：{formatRate(contentDetail.gsc.ctr)}</p>
                  <p>GA4 会话：{formatNumber(contentDetail.ga4.sessions)}</p>
                  <p>内容投入：{formatMoney(contentDetail.actual_spend, contentDetail.actual_spend_currency)}</p>
                </div>
              </div>
              <div>
                <h4 className="text-sm font-medium mb-1">优化任务（M13）</h4>
                {contentDetail.optimization_tasks.length === 0 ? (
                  <p className="text-xs text-slate-400">暂无优化任务</p>
                ) : (
                  <ul className="text-xs space-y-1">
                    {contentDetail.optimization_tasks.map((task) => (
                      <li key={task.task_id}>
                        {task.opportunity_type} · {task.task_status} · {task.priority}
                        {task.date_from && task.date_to ? ` · ${task.date_from} ~ ${task.date_to}` : ""}
                      </li>
                    ))}
                  </ul>
                )}
                <p className="mt-1 text-[11px] text-slate-400">{contentDetail.optimization_note}</p>
              </div>
            </div>
          )}
        </section>
      )}

      {!loading && tab === "spend" && (
        <SpendSection
          spend={spend}
          campaigns={campaigns}
          canEdit={canEdit}
          form={spendForm}
          setForm={setSpendForm}
          onSubmit={submitSpend}
          editingId={editingSpendId}
          edit={editSpend}
          setEdit={setEditSpend}
          onStartEdit={(row) => {
            setEditingSpendId(row.id);
            setEditSpend({ amount: String(row.amount), description: row.description });
          }}
          onCancelEdit={() => setEditingSpendId(null)}
          onSaveEdit={saveSpendEdit}
          onDelete={removeSpend}
        />
      )}

      {!loading && tab === "decisions" && (
        <DecisionsSection
          decisions={decisions}
          canEdit={canEdit}
          canApprove={canApprove}
          note={decisionNote}
          setNote={setDecisionNote}
          onGenerate={generateDecisions}
          onAction={decide}
          onOpen={openDecision}
          detail={decisionDetail}
          onClose={() => setDecisionDetail(null)}
        />
      )}
    </div>
  );
}

function DataStateBadge({ state, label }: { state: DataStateValue | string; label: string }) {
  const tone =
    state === "available"
      ? "bg-emerald-50 text-emerald-700"
      : state === "partial"
        ? "bg-amber-50 text-amber-700"
        : "bg-slate-100 text-slate-600";
  return (
    <span className={`badge ${tone}`}>
      {label}：{DATA_STATE_LABEL[state] || state}
    </span>
  );
}

function OverviewSection({ overview, model }: { overview: Overview | null; model: string }) {
  if (!overview) return <EmptyState label="暂无总览数据" />;
  const metrics = overview.metrics;
  return (
    <section className="space-y-3">
      <div className="flex flex-wrap gap-2">
        <DataStateBadge state={overview.data_state.overall} label="整体" />
        <DataStateBadge state={overview.data_state.tracking} label="第一方追踪" />
        <DataStateBadge state={overview.data_state.search_console} label="Search Console" />
        <DataStateBadge state={overview.data_state.ga4} label="GA4" />
        <DataStateBadge state={overview.data_state.spend} label="实际投入" />
      </div>

      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <MetricTile label="第一方独立访客" value={formatNumber(metrics.first_party_visitors)} />
        <MetricTile label="第一方会话" value={formatNumber(metrics.first_party_sessions)} />
        <MetricTile label="第一方页面浏览" value={formatNumber(metrics.first_party_page_views)} />
        <MetricTile label="第一方转化" value={formatNumber(metrics.first_party_conversions)} hint="与归因模型无关" />
        <MetricTile
          label={`归因转化（${MODEL_LABEL[model] || model}）`}
          value={formatNumber(metrics.attributed_conversions)}
        />
        <MetricTile label="未归因转化" value={formatNumber(metrics.unattributed_conversions)} hint="不分配给任何渠道" />
        <MetricTile
          label="转化价值"
          value={formatMoney(metrics.conversion_value, metrics.conversion_value_currency)}
          hint="未配置价值时为不可计算"
        />
        <MetricTile
          label="实际投入"
          value={
            metrics.actual_spend === null
              ? overview.spend_breakdown.length > 1
                ? "多币种（见明细）"
                : "无投入记录"
              : formatMoney(metrics.actual_spend, metrics.actual_spend_currency)
          }
          hint="来自真实投入记录"
        />
        <MetricTile
          label="计划预算"
          value={
            metrics.planned_budget === null
              ? "未设置"
              : formatMoney(metrics.planned_budget, metrics.planned_budget_currency)
          }
          hint="不参与 ROI 计算"
        />
        <MetricTile label="活动数量（已完成）" value={`${formatNumber(metrics.campaign_count)}（${formatNumber(metrics.completed_campaign_count)}）`} />
        <MetricTile label="有数据的内容数" value={formatNumber(metrics.content_with_data_count)} />
        <MetricTile
          label="CPA / ROI / ROAS"
          value={`${formatMoney(metrics.cpa, metrics.actual_spend_currency)} / ${formatIndex(metrics.roi)} / ${formatIndex(metrics.roas)}`}
        />
      </div>

      {metrics.unavailable_reasons.length > 0 && (
        <div className="card text-xs text-amber-700">
          CPA / ROI / ROAS 不可计算原因：{reasonText(metrics.unavailable_reasons)}
        </div>
      )}
      {overview.spend_breakdown.length > 1 && (
        <div className="card text-xs text-amber-700">
          投入记录存在多币种，系统不会直接相加：
          {overview.spend_breakdown
            .map((item) => `${item.currency} ${formatMoney(item.amount)}（${item.records} 条）`)
            .join("；")}
        </div>
      )}

      <div className="grid md:grid-cols-2 gap-3">
        <div className="card">
          <h3 className="font-semibold text-sm mb-2">GA4（独立来源）</h3>
          <p className="text-xs text-slate-600">会话：{formatNumber(overview.ga4.sessions)}</p>
          <p className="text-xs text-slate-600">用户：{formatNumber(overview.ga4.users)}</p>
          <p className="text-xs text-slate-600">页面浏览：{formatNumber(overview.ga4.page_views)}</p>
          <p className="text-xs text-slate-600">GA4 转化事件：{formatNumber(overview.ga4.conversions)}</p>
          <p className="mt-1 text-[11px] text-slate-400">GA4 转化与第一方转化分别统计，不相加。</p>
        </div>
        <div className="card">
          <h3 className="font-semibold text-sm mb-2">Search Console（独立来源）</h3>
          <p className="text-xs text-slate-600">点击：{formatNumber(overview.search_console.clicks)}</p>
          <p className="text-xs text-slate-600">曝光：{formatNumber(overview.search_console.impressions)}</p>
          <p className="text-xs text-slate-600">CTR：{formatRate(overview.search_console.ctr)}</p>
          <p className="text-xs text-slate-600">平均排名：{formatIndex(overview.search_console.average_position)}</p>
          <p className="mt-1 text-[11px] text-slate-400">仅按页面维度聚合行汇总，避免重复累计。</p>
        </div>
      </div>

      <div className="card">
        <h3 className="font-semibold text-sm mb-2">指标口径</h3>
        <ul className="text-xs text-slate-600 space-y-1">
          {overview.notes.map((note) => (
            <li key={note}>· {note}</li>
          ))}
        </ul>
        <details className="mt-2">
          <summary className="text-xs text-slate-500 cursor-pointer">查看计算公式</summary>
          <ul className="mt-1 text-[11px] text-slate-500 space-y-1">
            {Object.entries(overview.metric_definitions).map(([key, text]) => (
              <li key={key}>
                <span className="font-mono text-slate-600">{key}</span>：{text}
              </li>
            ))}
          </ul>
        </details>
      </div>
    </section>
  );
}

function MetricTile({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="card text-center">
      <div className="text-lg font-bold text-brand break-all">{value}</div>
      <div className="text-xs text-slate-500 mt-1">{label}</div>
      {hint && <div className="text-[10px] text-slate-400 mt-0.5">{hint}</div>}
    </div>
  );
}

function ChannelsSection({ data, model }: { data: ChannelsResponse | null; model: string }) {
  if (!data) return <EmptyState label="暂无渠道数据" />;
  return (
    <section className="space-y-3">
      <div className="card flex flex-wrap gap-4 text-xs text-slate-600">
        <span>归因模型：{MODEL_LABEL[model] || model}</span>
        <span>总会话：{formatNumber(data.summary.total_visits)}</span>
        <span>总归因转化：{formatNumber(data.summary.total_conversions)}</span>
        <span>未归因会话：{formatNumber(data.summary.unattributed_visits)}</span>
        <span>未归因转化：{formatNumber(data.summary.unattributed_conversions)}</span>
        <span>
          渠道投入币种：
          {data.summary.channel_spend_currencies.length
            ? data.summary.channel_spend_currencies.join("、")
            : "无渠道级投入记录"}
        </span>
      </div>
      {data.items.length === 0 ? (
        <EmptyState label="该范围没有渠道数据" hint="需要先采集第一方访问数据或录入渠道级投入" />
      ) : (
        <div className="card overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-xs text-slate-500 text-left">
              <tr>
                <th className="py-2 pr-3">来源 / 媒介 / 活动</th>
                <th className="py-2 pr-3">会话</th>
                <th className="py-2 pr-3">归因转化</th>
                <th className="py-2 pr-3">转化率</th>
                <th className="py-2 pr-3">转化价值</th>
                <th className="py-2 pr-3">渠道投入</th>
                <th className="py-2 pr-3">CPA</th>
                <th className="py-2 pr-3">ROI / ROAS</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((row, index) => (
                <tr key={`${row.attributed_source}-${row.attributed_medium}-${row.attributed_campaign}-${index}`} className="border-t border-slate-100">
                  <td className="py-2 pr-3">
                    {row.unattributed ? (
                      <span className="badge bg-slate-100 text-slate-600">未归因</span>
                    ) : (
                      <>
                        {row.attributed_source}
                        {row.attributed_medium ? ` / ${row.attributed_medium}` : ""}
                        {row.attributed_campaign ? ` / ${row.attributed_campaign}` : ""}
                      </>
                    )}
                  </td>
                  <td className="py-2 pr-3">{formatNumber(row.visits)}</td>
                  <td className="py-2 pr-3">{formatNumber(row.conversions)}</td>
                  <td className="py-2 pr-3">{formatRate(row.conversion_rate)}</td>
                  <td className="py-2 pr-3">{formatMoney(row.conversion_value)}</td>
                  <td className="py-2 pr-3">
                    {row.actual_spend !== null
                      ? formatMoney(row.actual_spend, row.actual_spend_currency)
                      : row.spend_breakdown.length > 1
                        ? "多币种"
                        : "无渠道投入记录"}
                  </td>
                  <td className="py-2 pr-3">{formatMoney(row.cpa, row.actual_spend_currency)}</td>
                  <td className="py-2 pr-3">
                    {formatIndex(row.roi)} / {formatIndex(row.roas)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <ul className="mt-2 text-[11px] text-slate-400 space-y-1">
            {data.notes.map((note) => (
              <li key={note}>· {note}</li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

function SpendSection({
  spend,
  campaigns,
  canEdit,
  form,
  setForm,
  onSubmit,
  editingId,
  edit,
  setEdit,
  onStartEdit,
  onCancelEdit,
  onSaveEdit,
  onDelete,
}: {
  spend: SpendResponse | null;
  campaigns: CampaignsResponse | null;
  canEdit: boolean;
  form: SpendForm;
  setForm: (updater: (prev: SpendForm) => SpendForm) => void;
  onSubmit: () => void;
  editingId: string | null;
  edit: { amount: string; description: string };
  setEdit: (updater: (prev: { amount: string; description: string }) => { amount: string; description: string }) => void;
  onStartEdit: (row: SpendRow) => void;
  onCancelEdit: () => void;
  onSaveEdit: (spendId: string) => void;
  onDelete: (spendId: string) => void;
}) {
  return (
    <section className="space-y-3">
      <div className="card text-xs text-slate-600 flex flex-wrap gap-4">
        <span>
          本期实际投入：
          {spend?.totals.amount === null || spend?.totals.amount === undefined
            ? spend?.totals.by_currency.length
              ? "多币种，无法合并"
              : "无投入记录（NULL，不显示为 0）"
            : formatMoney(spend.totals.amount, spend.totals.currency)}
        </span>
        <span>记录数：{spend?.totals.record_count ?? 0}</span>
        {spend && spend.totals.by_currency.length > 1 && (
          <span className="text-amber-600">
            分币种：
            {spend.totals.by_currency
              .map((item) => `${item.currency} ${formatMoney(item.amount)}`)
              .join("；")}
          </span>
        )}
      </div>

      {canEdit ? (
        <div className="card space-y-2">
          <h3 className="font-semibold text-sm">新增投入记录</h3>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
            <div>
              <label className="label">金额</label>
              <input
                className="input"
                value={form.amount}
                onChange={(event) => setForm((prev) => ({ ...prev, amount: event.target.value }))}
                placeholder="0.00"
                aria-label="投入金额"
              />
            </div>
            <div>
              <label className="label">币种</label>
              <input
                className="input"
                value={form.currency}
                onChange={(event) => setForm((prev) => ({ ...prev, currency: event.target.value.toUpperCase() }))}
                aria-label="投入币种"
              />
            </div>
            <div>
              <label className="label">类别</label>
              <select
                className="input"
                value={form.spend_category}
                onChange={(event) => setForm((prev) => ({ ...prev, spend_category: event.target.value }))}
                aria-label="投入类别"
              >
                {Object.entries(SPEND_CATEGORY_LABEL).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="label">发生日期</label>
              <input
                type="date"
                className="input"
                value={form.occurred_at}
                onChange={(event) => setForm((prev) => ({ ...prev, occurred_at: event.target.value }))}
                aria-label="投入日期"
              />
            </div>
            <div>
              <label className="label">归属活动（可选）</label>
              <select
                className="input"
                value={form.campaign_id}
                onChange={(event) => setForm((prev) => ({ ...prev, campaign_id: event.target.value }))}
                aria-label="归属活动"
              >
                <option value="">品牌级投入（不归属活动）</option>
                {(campaigns?.items ?? []).map((campaign) => (
                  <option key={campaign.campaign_id} value={campaign.campaign_id}>
                    {campaign.campaign_name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="label">渠道来源（可选）</label>
              <input
                className="input"
                value={form.channel_source}
                onChange={(event) => setForm((prev) => ({ ...prev, channel_source: event.target.value }))}
                aria-label="渠道来源"
              />
            </div>
            <div>
              <label className="label">渠道媒介（可选）</label>
              <input
                className="input"
                value={form.channel_medium}
                onChange={(event) => setForm((prev) => ({ ...prev, channel_medium: event.target.value }))}
                aria-label="渠道媒介"
              />
            </div>
            <div>
              <label className="label">渠道活动（可选）</label>
              <input
                className="input"
                value={form.channel_campaign}
                onChange={(event) => setForm((prev) => ({ ...prev, channel_campaign: event.target.value }))}
                aria-label="渠道活动"
              />
            </div>
          </div>
          <div className="grid md:grid-cols-2 gap-2">
            <div>
              <label className="label">说明</label>
              <input
                className="input"
                value={form.description}
                onChange={(event) => setForm((prev) => ({ ...prev, description: event.target.value }))}
                aria-label="投入说明"
              />
            </div>
            <div>
              <label className="label">来源/凭证引用（可选）</label>
              <input
                className="input"
                value={form.source_reference}
                onChange={(event) => setForm((prev) => ({ ...prev, source_reference: event.target.value }))}
                aria-label="来源引用"
              />
            </div>
          </div>
          <button className="btn" onClick={onSubmit}>
            保存投入记录
          </button>
          <p className="text-[11px] text-slate-400">
            实际投入与活动计划预算严格分开；渠道字段只有填写后才用于渠道级 CPA/ROI。
          </p>
        </div>
      ) : (
        <div className="card text-xs text-amber-700">当前账号没有编辑投入记录的权限（需要 content.edit）</div>
      )}

      {!spend || spend.items.length === 0 ? (
        <EmptyState label="该时间范围没有投入记录" hint="没有真实投入记录时实际成本保持为空，不显示为 0" />
      ) : (
        <div className="card overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-xs text-slate-500 text-left">
              <tr>
                <th className="py-2 pr-3">日期</th>
                <th className="py-2 pr-3">类别</th>
                <th className="py-2 pr-3">金额</th>
                <th className="py-2 pr-3">归属活动</th>
                <th className="py-2 pr-3">渠道</th>
                <th className="py-2 pr-3">说明</th>
                <th className="py-2 pr-3">记录人</th>
                <th className="py-2">操作</th>
              </tr>
            </thead>
            <tbody>
              {spend.items.map((row) => (
                <tr key={row.id} className="border-t border-slate-100">
                  <td className="py-2 pr-3">{new Date(row.occurred_at).toLocaleDateString("zh-CN")}</td>
                  <td className="py-2 pr-3">{row.spend_category_label}</td>
                  <td className="py-2 pr-3">
                    {editingId === row.id ? (
                      <input
                        className="input w-24"
                        value={edit.amount}
                        onChange={(event) => setEdit((prev) => ({ ...prev, amount: event.target.value }))}
                        aria-label="编辑投入金额"
                      />
                    ) : (
                      formatMoney(row.amount, row.currency)
                    )}
                  </td>
                  <td className="py-2 pr-3">{row.campaign_name || "品牌级投入"}</td>
                  <td className="py-2 pr-3 text-xs">
                    {row.channel_source
                      ? `${row.channel_source}${row.channel_medium ? ` / ${row.channel_medium}` : ""}`
                      : "未关联渠道"}
                  </td>
                  <td className="py-2 pr-3">
                    {editingId === row.id ? (
                      <input
                        className="input"
                        value={edit.description}
                        onChange={(event) => setEdit((prev) => ({ ...prev, description: event.target.value }))}
                        aria-label="编辑投入说明"
                      />
                    ) : (
                      row.description || "—"
                    )}
                  </td>
                  <td className="py-2 pr-3 text-xs">{row.recorded_by}</td>
                  <td className="py-2">
                    {canEdit ? (
                      editingId === row.id ? (
                        <div className="flex gap-1">
                          <button className="btn-ghost" onClick={() => onSaveEdit(row.id)}>
                            保存
                          </button>
                          <button className="btn-ghost" onClick={onCancelEdit}>
                            取消
                          </button>
                        </div>
                      ) : (
                        <div className="flex gap-1">
                          <button className="btn-ghost" onClick={() => onStartEdit(row)}>
                            编辑
                          </button>
                          <button className="btn-ghost" onClick={() => onDelete(row.id)}>
                            删除
                          </button>
                        </div>
                      )
                    ) : (
                      <span className="text-xs text-slate-400">只读</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {spend.note && <p className="mt-2 text-[11px] text-slate-400">{spend.note}</p>}
        </div>
      )}
    </section>
  );
}

function DecisionsSection({
  decisions,
  canEdit,
  canApprove,
  note,
  setNote,
  onGenerate,
  onAction,
  onOpen,
  detail,
  onClose,
}: {
  decisions: DecisionsResponse | null;
  canEdit: boolean;
  canApprove: boolean;
  note: string;
  setNote: (value: string) => void;
  onGenerate: () => void;
  onAction: (decisionId: string, action: string) => void;
  onOpen: (decisionId: string) => void;
  detail: (DecisionRow & { history: Array<Record<string, unknown>> }) | null;
  onClose: () => void;
}) {
  return (
    <section className="space-y-3">
      <div className="card flex flex-wrap items-center gap-3">
        <button className="btn" onClick={onGenerate} disabled={!canEdit}>
          根据真实数据生成建议
        </button>
        <span className="text-xs text-slate-500">
          建议会固化证据快照；批准只记录人工结论，系统不会自动修改预算或投放。
        </span>
        {!canEdit && <span className="text-xs text-amber-600">当前账号无生成权限（需要 content.edit）</span>}
      </div>

      <div className="card">
        <label className="label">审批/驳回备注（驳回必填）</label>
        <input
          className="input"
          value={note}
          onChange={(event) => setNote(event.target.value)}
          placeholder="例如：本期预算已锁定，暂不增加投放"
          aria-label="决策备注"
        />
      </div>

      {!decisions || decisions.items.length === 0 ? (
        <EmptyState label="暂无资源决策" hint="点击上方按钮基于真实数据生成建议草稿" />
      ) : (
        <div className="card overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-xs text-slate-500 text-left">
              <tr>
                <th className="py-2 pr-3">目标</th>
                <th className="py-2 pr-3">建议类型</th>
                <th className="py-2 pr-3">优先级</th>
                <th className="py-2 pr-3">可信度</th>
                <th className="py-2 pr-3">状态</th>
                <th className="py-2 pr-3">建议</th>
                <th className="py-2">操作</th>
              </tr>
            </thead>
            <tbody>
              {decisions.items.map((row) => (
                <tr key={row.id} className="border-t border-slate-100 align-top">
                  <td className="py-2 pr-3 text-xs">
                    {row.target_type === "campaign"
                      ? `活动：${row.target_label}`
                      : row.target_type === "content"
                        ? `内容：${row.target_label}`
                        : row.target_label || "品牌级"}
                  </td>
                  <td className="py-2 pr-3">{row.decision_type_label}</td>
                  <td className="py-2 pr-3">{row.priority}</td>
                  <td className="py-2 pr-3">{row.confidence}</td>
                  <td className="py-2 pr-3">
                    <span className="badge bg-slate-100 text-slate-600">{row.status_label}</span>
                  </td>
                  <td className="py-2 pr-3 text-xs max-w-md">{row.recommendation}</td>
                  <td className="py-2">
                    <div className="flex flex-wrap gap-1">
                      <button className="btn-ghost" onClick={() => onOpen(row.id)}>
                        证据
                      </button>
                      {row.status === "draft" && canEdit && (
                        <button className="btn-ghost" onClick={() => onAction(row.id, "submit")}>
                          提交审核
                        </button>
                      )}
                      {row.status === "pending_review" && canApprove && (
                        <>
                          <button className="btn-ghost" onClick={() => onAction(row.id, "approve")}>
                            批准
                          </button>
                          <button className="btn-ghost" onClick={() => onAction(row.id, "reject")}>
                            驳回
                          </button>
                        </>
                      )}
                      {row.status === "approved" && canApprove && (
                        <button className="btn-ghost" onClick={() => onAction(row.id, "complete")}>
                          标记完成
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

      {detail && (
        <div className="card space-y-2">
          <div className="flex items-center justify-between">
            <h3 className="font-semibold">决策证据快照</h3>
            <button className="btn-ghost" onClick={onClose}>
              关闭
            </button>
          </div>
          <p className="text-xs text-slate-600">建议：{detail.recommendation}</p>
          <p className="text-xs text-slate-500">理由：{detail.reasoning || "—"}</p>
          <p className="text-xs text-slate-500">
            决策人：{detail.decided_by || "—"} · 备注：{detail.decision_note || "—"}
          </p>
          <pre className="text-[11px] bg-slate-50 rounded-lg p-3 overflow-x-auto">
            {JSON.stringify(detail.evidence_snapshot, null, 2)}
          </pre>
          <div>
            <h4 className="text-sm font-medium mb-1">状态历史</h4>
            <ul className="text-xs space-y-1">
              {detail.history.map((item, index) => (
                <li key={index}>
                  {String(item.action)}：{String(item.from_status ?? "—")} → {String(item.to_status ?? "—")} ·{" "}
                  {String(item.actor ?? "")} {item.note ? `· ${String(item.note)}` : ""}
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </section>
  );
}
