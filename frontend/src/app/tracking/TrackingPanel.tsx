"use client";

// P4-M14 第一方追踪与转化归因工作台。
// 所有数据来自真实接口；未安装 / 无数据 / 无权限 / 失败都显示明确状态，不用假数据填充。
import { useCallback, useEffect, useMemo, useState } from "react";
import { apiFetch } from "@/lib/api";
import { payloadCanAction } from "@/lib/auth";
import { useBrands } from "@/components/use-brands";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";

type EffectiveConfig = {
  require_consent: boolean;
  retention_days: number;
  track_page_views: boolean;
  track_sessions: boolean;
  allow_referrer: boolean;
  cross_session_attribution: boolean;
};

type TrackingProperty = {
  id: string;
  property_name: string;
  public_tracking_key: string;
  tracking_status: string;
  allowed_domains: string[];
  effective_config: EffectiveConfig;
  install_snippet: string;
  install_doc: Record<string, string>;
  brand_website_url?: string | null;
};

type Overview = {
  data_state: string;
  note: string;
  technical_note?: string;
  metrics: {
    page_views: number;
    visitors: number;
    sessions: number;
    conversions: number;
    conversion_value: number | null;
    conversion_rate: number | null;
    last_event_at: string | null;
    retention_days: number;
  } | null;
  properties: TrackingProperty[];
  conversion_definitions?: ConversionDefinition[];
  top_pages: Array<{ page_path: string; page_url: string; page_views: number; visitors: number }>;
  entry_pages: Array<{ landing_page: string; sessions: number }>;
  referrers: Array<{ referrer_host: string; sessions: number }>;
  utm_sources: Array<{ utm_source: string; utm_medium: string; sessions: number }>;
  utm_mediums: Array<{ utm_medium: string; sessions: number }>;
};

type ConversionDefinition = {
  id: string;
  event_name: string;
  display_name: string;
  conversion_type: string;
  value_configuration: { mode?: string; fixed_value?: number | null; currency?: string | null };
  is_active: boolean;
};

type AttributionRow = {
  attributed_source: string;
  attributed_medium: string;
  attributed_campaign: string;
  visits: number;
  conversions: number;
  conversion_rate: number | null;
  conversion_value: number | null;
  unattributed: boolean;
};

type Attribution = {
  attribution_model: string;
  items: AttributionRow[];
  total_conversions: number;
  unattributed_conversions: number;
  total_visits: number;
  note: string;
};

type ContentRow = {
  content_asset_id: string;
  asset_title: string | null;
  sessions: number;
  visitors: number;
  page_views: number;
  conversions: number;
  conversion_rate: number | null;
  conversion_value: number | null;
};

type CampaignRow = {
  campaign_id: string;
  campaign_name: string | null;
  campaign_status: string | null;
  sessions: number;
  page_views: number;
  conversions: number;
  conversion_rate: number | null;
  conversion_value: number | null;
};

type Privacy = {
  items: Array<{ property_id: string; property_name: string; tracking_status: string; effective_config: EffectiveConfig }>;
  principles: string[];
};

const MODEL_LABEL: Record<string, string> = {
  first_touch: "首次触点",
  last_non_direct: "最近非直接触点",
  last_touch: "最后一次触点",
  direct: "直接访问",
};
const CONVERSION_TYPE_LABEL: Record<string, string> = {
  lead: "线索",
  signup: "注册",
  purchase: "购买",
  contact: "联系",
  download: "下载",
  custom: "自定义",
};
const DATA_STATE_LABEL: Record<string, string> = {
  ok: "有数据",
  no_data: "暂无数据",
  not_installed: "未安装追踪",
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
  return `${(Number(value) * 100).toFixed(2)}%`;
}

function formatMoney(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  return Number(value).toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function isForbidden(error: unknown): boolean {
  const message = errorMessage(error);
  return message.includes("403") || message.includes("无权限") || message.includes("RBAC");
}

type TabKey = "properties" | "traffic" | "conversions" | "attribution" | "content" | "privacy";

export default function TrackingPanel() {
  const { brands, brandId, setBrandId, loading: brandsLoading, error: brandsError } = useBrands();
  const [range, setRange] = useState({ start: isoDay(-27), end: isoDay(0) });
  const [tab, setTab] = useState<TabKey>("properties");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [forbidden, setForbidden] = useState(false);
  const [message, setMessage] = useState("");

  const [properties, setProperties] = useState<TrackingProperty[]>([]);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [definitions, setDefinitions] = useState<ConversionDefinition[]>([]);
  const [attribution, setAttribution] = useState<Attribution | null>(null);
  const [model, setModel] = useState("last_touch");
  const [contentRows, setContentRows] = useState<ContentRow[]>([]);
  const [contentUnattributed, setContentUnattributed] = useState(0);
  const [campaignRows, setCampaignRows] = useState<CampaignRow[]>([]);
  const [campaignUnattributed, setCampaignUnattributed] = useState(0);
  const [privacyInfo, setPrivacyInfo] = useState<Privacy | null>(null);

  const [propertyForm, setPropertyForm] = useState({ name: "官网", domains: "example.com" });
  const [editingDomains, setEditingDomains] = useState<{ id: string; value: string } | null>(null);
  const [definitionForm, setDefinitionForm] = useState({
    event_name: "signup",
    display_name: "注册",
    conversion_type: "signup",
    mode: "none",
    fixed_value: "",
  });
  const [visitorToDelete, setVisitorToDelete] = useState("");

  const canEdit = payloadCanAction("generate_content");
  const canAdmin = payloadCanAction("publish_content");

  const rangeQuery = `date_from=${range.start}&date_to=${range.end}`;

  const loadProperties = useCallback(async (brand: string) => {
    const resp = await apiFetch<{ items: TrackingProperty[] }>(
      `/api/v1/tracking/properties?brand_id=${encodeURIComponent(brand)}`,
    );
    setProperties(resp?.items || []);
  }, []);

  const loadOverview = useCallback(async (brand: string) => {
    const resp = await apiFetch<Overview>(
      `/api/v1/tracking/overview?brand_id=${encodeURIComponent(brand)}&${rangeQuery}`,
    );
    setOverview(resp || null);
    setDefinitions(resp?.conversion_definitions || []);
  }, [rangeQuery]);

  const loadDefinitions = useCallback(async (brand: string) => {
    const resp = await apiFetch<{ items: ConversionDefinition[] }>(
      `/api/v1/tracking/conversion-definitions?brand_id=${encodeURIComponent(brand)}`,
    );
    setDefinitions(resp?.items || []);
  }, []);

  const loadAttribution = useCallback(async (brand: string, selected: string) => {
    const resp = await apiFetch<Attribution>(
      `/api/v1/tracking/attribution?brand_id=${encodeURIComponent(brand)}&model=${selected}&${rangeQuery}`,
    );
    setAttribution(resp || null);
  }, [rangeQuery]);

  const loadPerformance = useCallback(async (brand: string) => {
    const [content, campaigns] = await Promise.all([
      apiFetch<{ items: ContentRow[]; unattributed_event_count: number }>(
        `/api/v1/tracking/content-performance?brand_id=${encodeURIComponent(brand)}&${rangeQuery}`,
      ),
      apiFetch<{ items: CampaignRow[]; unattributed_event_count: number }>(
        `/api/v1/tracking/campaign-performance?brand_id=${encodeURIComponent(brand)}&${rangeQuery}`,
      ),
    ]);
    setContentRows(content?.items || []);
    setContentUnattributed(content?.unattributed_event_count || 0);
    setCampaignRows(campaigns?.items || []);
    setCampaignUnattributed(campaigns?.unattributed_event_count || 0);
  }, [rangeQuery]);

  const loadPrivacy = useCallback(async (brand: string) => {
    const resp = await apiFetch<Privacy>(`/api/v1/tracking/privacy?brand_id=${encodeURIComponent(brand)}`);
    setPrivacyInfo(resp || null);
  }, []);

  const reload = useCallback(async (brand = brandId) => {
    if (!brand) return;
    setLoading(true);
    setError("");
    try {
      await Promise.all([
        loadProperties(brand),
        loadOverview(brand),
        loadDefinitions(brand),
        loadAttribution(brand, model),
        loadPerformance(brand),
        loadPrivacy(brand),
      ]);
    } catch (e) {
      if (isForbidden(e)) setForbidden(true);
      else setError(errorMessage(e));
    } finally {
      setLoading(false);
    }
  }, [brandId, model, loadProperties, loadOverview, loadDefinitions, loadAttribution, loadPerformance, loadPrivacy]);

  useEffect(() => {
    if (brandId) void reload(brandId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [brandId, range.start, range.end, model]);

  useEffect(() => {
    if (brandsError && isForbidden(new Error(brandsError))) setForbidden(true);
  }, [brandsError]);

  const run = async (action: () => Promise<void>, success: string) => {
    setError("");
    setMessage("");
    try {
      await action();
      setMessage(success);
      await reload();
    } catch (e) {
      if (isForbidden(e)) setForbidden(true);
      else setError(errorMessage(e));
    }
  };

  const createProperty = async () => {
    if (!brandId) return;
    const domains = propertyForm.domains
      .split(/[,，\s]+/)
      .map((item) => item.trim().toLowerCase())
      .filter(Boolean);
    await run(async () => {
      await apiFetch("/api/v1/tracking/properties", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          brand_id: brandId,
          property_name: propertyForm.name || "官网",
          allowed_domains: domains,
          configuration: { require_consent: false, retention_days: 400 },
        }),
      });
    }, "追踪属性已创建");
  };

  const saveDomains = async () => {
    if (!editingDomains) return;
    const domains = editingDomains.value
      .split(/[,，\s]+/)
      .map((item) => item.trim().toLowerCase())
      .filter(Boolean);
    await run(async () => {
      await apiFetch(`/api/v1/tracking/properties/${editingDomains.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ allowed_domains: domains }),
      });
      setEditingDomains(null);
    }, "域名配置已保存");
  };

  const togglePropertyStatus = async (item: TrackingProperty) => {
    await run(async () => {
      await apiFetch(`/api/v1/tracking/properties/${item.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ tracking_status: item.tracking_status === "active" ? "disabled" : "active" }),
      });
    }, "追踪状态已更新");
  };

  const rotateKey = async (item: TrackingProperty) => {
    await run(async () => {
      await apiFetch(`/api/v1/tracking/properties/${item.id}/rotate-key`, { method: "POST" });
    }, "tracking key 已轮换，请更新站点嵌入代码");
  };

  const copySnippet = async (snippet: string) => {
    setMessage("");
    try {
      if (typeof navigator !== "undefined" && navigator.clipboard) {
        await navigator.clipboard.writeText(snippet);
        setMessage("嵌入代码已复制");
      } else {
        setMessage("当前环境不支持剪贴板，请手动复制");
      }
    } catch {
      setMessage("复制失败，请手动选择代码复制");
    }
  };

  const createDefinition = async () => {
    if (!brandId) return;
    const fixed = Number(definitionForm.fixed_value);
    const valueConfiguration =
      definitionForm.mode === "fixed"
        ? { mode: "fixed", fixed_value: Number.isFinite(fixed) ? fixed : 0 }
        : { mode: definitionForm.mode };
    await run(async () => {
      await apiFetch("/api/v1/tracking/conversion-definitions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          brand_id: brandId,
          event_name: definitionForm.event_name,
          display_name: definitionForm.display_name,
          conversion_type: definitionForm.conversion_type,
          value_configuration: valueConfiguration,
          is_active: true,
        }),
      });
    }, "转化目标已创建");
  };

  const toggleDefinition = async (item: ConversionDefinition) => {
    await run(async () => {
      await apiFetch(`/api/v1/tracking/conversion-definitions/${item.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ is_active: !item.is_active }),
      });
    }, "转化目标状态已更新");
  };

  const deleteVisitor = async () => {
    if (!brandId || !visitorToDelete.trim()) return;
    await run(async () => {
      await apiFetch(
        `/api/v1/tracking/visitors/${encodeURIComponent(visitorToDelete.trim())}?brand_id=${encodeURIComponent(brandId)}`,
        { method: "DELETE" },
      );
      setVisitorToDelete("");
    }, "该访客的追踪数据已删除");
  };

  const purgeRetention = async () => {
    if (!brandId) return;
    await run(async () => {
      await apiFetch(`/api/v1/tracking/retention/purge?brand_id=${encodeURIComponent(brandId)}`, {
        method: "POST",
      });
    }, "已按保留期清理过期数据");
  };

  const activeProperty = useMemo(
    () => properties.find((item) => item.tracking_status === "active") || properties[0] || null,
    [properties],
  );

  if (forbidden) {
    return (
      <div className="space-y-6">
        <h1 className="text-2xl font-bold">第一方追踪与转化归因</h1>
        <div className="card text-center py-12" data-testid="tracking-forbidden">
          <p className="text-slate-600">当前账号无权访问该品牌的追踪数据，请联系品牌管理员。</p>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold">第一方追踪与转化归因</h1>
          <p className="text-sm text-slate-500 mt-1">
            安装 SDK → 采集访问与转化 → 识别 UTM 来源 → 归因到渠道 / 内容 / 增长活动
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
          <button className="btn-ghost" type="button" onClick={() => void reload()} data-testid="tracking-refresh">
            刷新
          </button>
        </div>
      </header>

      {message && <div className="card border-emerald-200 text-sm text-emerald-700" data-testid="tracking-message">{message}</div>}
      {error && <ErrorState message={error} onRetry={() => void reload()} />}

      <div className="flex flex-wrap items-center gap-2">
        {([
          ["properties", "追踪属性"],
          ["traffic", "访问数据"],
          ["conversions", "转化目标"],
          ["attribution", "渠道归因"],
          ["content", "内容与活动"],
          ["privacy", "隐私与数据"],
        ] as Array<[TabKey, string]>).map(([key, label]) => (
          <button key={key} className={tab === key ? "btn" : "btn-ghost"} type="button"
                  onClick={() => setTab(key)} data-testid={`tab-${key}`}>
            {label}
          </button>
        ))}
      </div>

      {loading || brandsLoading ? (
        <LoadingState label="正在加载追踪数据…" />
      ) : (
        <>
          {tab === "properties" && (
            <section className="card space-y-4" data-testid="tracking-properties">
              <h2 className="font-semibold">追踪属性</h2>
              {properties.length === 0 ? (
                <EmptyState label="尚未创建追踪属性" hint="创建属性后可获得公开 tracking key 与可复制的嵌入代码" />
              ) : (
                <div className="space-y-3">
                  {properties.map((item) => (
                    <div key={item.id} className="rounded border border-slate-200 p-3 space-y-2"
                         data-testid={`property-${item.id}`}>
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="font-medium">
                          {item.property_name}
                          <span className={`badge ml-2 ${item.tracking_status === "active"
                            ? "bg-emerald-100 text-emerald-700" : "bg-slate-200 text-slate-600"}`}>
                            {item.tracking_status === "active" ? "追踪中" : "已停用"}
                          </span>
                        </div>
                        <div className="flex gap-2">
                          {canEdit && (
                            <button className="btn-ghost" type="button" onClick={() => void togglePropertyStatus(item)}>
                              {item.tracking_status === "active" ? "停用" : "启用"}
                            </button>
                          )}
                          {canAdmin && (
                            <button className="btn-ghost" type="button" onClick={() => void rotateKey(item)}>
                              轮换 key
                            </button>
                          )}
                        </div>
                      </div>
                      <div className="text-xs text-slate-600 space-y-1">
                        <div>
                          公开 tracking key：<code data-testid="tracking-key">{item.public_tracking_key}</code>
                          <span className="ml-2 text-slate-400">（公开标识，不是管理凭证）</span>
                        </div>
                        <div>
                          允许域名：{item.allowed_domains.length ? item.allowed_domains.join("、") : "未配置（上报会被拒绝）"}
                          {canEdit && (
                            <button className="btn-ghost ml-2" type="button"
                                    onClick={() => setEditingDomains({ id: item.id, value: item.allowed_domains.join(", ") })}>
                              编辑域名
                            </button>
                          )}
                        </div>
                        <div>
                          保留期 {item.effective_config.retention_days} 天 ·
                          {item.effective_config.require_consent ? " 需要用户同意后才采集" : " 不强制同意（仍可被拒绝）"}
                        </div>
                      </div>
                      <div className="rounded bg-slate-900 text-slate-100 p-2 text-xs overflow-x-auto">
                        <code data-testid="tracking-snippet">{item.install_snippet}</code>
                      </div>
                      <button className="btn-ghost" type="button" onClick={() => void copySnippet(item.install_snippet)}
                              data-testid="copy-snippet">
                        复制嵌入代码
                      </button>
                      <details className="text-xs text-slate-600">
                        <summary className="cursor-pointer">安装说明</summary>
                        <ul className="mt-1 space-y-1 pl-4 list-disc">
                          {Object.entries(item.install_doc || {}).map(([key, value]) => (
                            <li key={key}><span className="font-medium">{key}</span>：{value}</li>
                          ))}
                        </ul>
                      </details>
                    </div>
                  ))}
                </div>
              )}

              {editingDomains && (
                <div className="rounded border border-slate-200 p-3 space-y-2" data-testid="domain-editor">
                  <div className="text-sm font-medium">编辑允许域名（逗号分隔）</div>
                  <input className="input" aria-label="允许域名" value={editingDomains.value}
                         onChange={(e) => setEditingDomains({ ...editingDomains, value: e.target.value })} />
                  <div className="flex gap-2">
                    <button className="btn" type="button" onClick={() => void saveDomains()}>保存</button>
                    <button className="btn-ghost" type="button" onClick={() => setEditingDomains(null)}>取消</button>
                  </div>
                </div>
              )}

              {canEdit && (
                <div className="rounded border border-slate-200 p-3 space-y-2" data-testid="property-form">
                  <div className="text-sm font-medium">新建追踪属性</div>
                  <input className="input" aria-label="属性名称" placeholder="属性名称"
                         value={propertyForm.name}
                         onChange={(e) => setPropertyForm((prev) => ({ ...prev, name: e.target.value }))} />
                  <input className="input" aria-label="允许域名" placeholder="example.com, shop.example.com"
                         value={propertyForm.domains}
                         onChange={(e) => setPropertyForm((prev) => ({ ...prev, domains: e.target.value }))} />
                  <button className="btn" type="button" onClick={() => void createProperty()}
                          data-testid="create-property">
                    创建属性
                  </button>
                </div>
              )}
            </section>
          )}

          {tab === "traffic" && (
            <section className="space-y-4" data-testid="tracking-traffic">
              {!overview || overview.data_state === "not_installed" ? (
                <div className="card">
                  <EmptyState label="尚未安装追踪" hint={overview?.note || "先创建追踪属性并安装 SDK"} />
                </div>
              ) : (
                <>
                  <div className="grid gap-3 md:grid-cols-4">
                    <div className="card">
                      <div className="text-xs text-slate-500">页面浏览</div>
                      <div className="text-2xl font-bold mt-1">{formatNumber(overview.metrics?.page_views)}</div>
                    </div>
                    <div className="card">
                      <div className="text-xs text-slate-500">访客</div>
                      <div className="text-2xl font-bold mt-1">{formatNumber(overview.metrics?.visitors)}</div>
                    </div>
                    <div className="card">
                      <div className="text-xs text-slate-500">会话</div>
                      <div className="text-2xl font-bold mt-1">{formatNumber(overview.metrics?.sessions)}</div>
                    </div>
                    <div className="card">
                      <div className="text-xs text-slate-500">转化 / 转化价值</div>
                      <div className="text-2xl font-bold mt-1">
                        {formatNumber(overview.metrics?.conversions)} / {formatMoney(overview.metrics?.conversion_value)}
                      </div>
                    </div>
                  </div>
                  <div className="card text-xs text-slate-600" data-testid="tracking-data-state">
                    数据状态：{DATA_STATE_LABEL[overview.data_state] || overview.data_state} · {overview.note}
                    {overview.metrics?.last_event_at && ` · 最近事件 ${overview.metrics.last_event_at}`}
                  </div>

                  <div className="grid gap-3 md:grid-cols-2">
                    <div className="card">
                      <h3 className="font-semibold mb-2">页面访问排行</h3>
                      {overview.top_pages.length === 0 ? <EmptyState label="暂无页面浏览数据" /> : (
                        <table className="w-full text-xs">
                          <thead className="text-left text-slate-500">
                            <tr><th className="p-1">页面</th><th className="p-1">浏览</th><th className="p-1">访客</th></tr>
                          </thead>
                          <tbody>
                            {overview.top_pages.map((row) => (
                              <tr key={row.page_path} className="border-t border-slate-100">
                                <td className="p-1 break-all">{row.page_path}</td>
                                <td className="p-1">{row.page_views}</td>
                                <td className="p-1">{row.visitors}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      )}
                    </div>
                    <div className="card">
                      <h3 className="font-semibold mb-2">入口页面</h3>
                      {overview.entry_pages.length === 0 ? <EmptyState label="暂无会话数据" /> : (
                        <table className="w-full text-xs">
                          <thead className="text-left text-slate-500"><tr><th className="p-1">入口</th><th className="p-1">会话</th></tr></thead>
                          <tbody>
                            {overview.entry_pages.map((row) => (
                              <tr key={row.landing_page} className="border-t border-slate-100">
                                <td className="p-1 break-all">{row.landing_page}</td>
                                <td className="p-1">{row.sessions}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      )}
                    </div>
                    <div className="card">
                      <h3 className="font-semibold mb-2">来源域名</h3>
                      {overview.referrers.length === 0 ? <EmptyState label="暂无来源数据" /> : (
                        <ul className="text-xs space-y-1">
                          {overview.referrers.map((row) => (
                            <li key={row.referrer_host} className="flex justify-between">
                              <span className="break-all">{row.referrer_host}</span><span>{row.sessions}</span>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                    <div className="card">
                      <h3 className="font-semibold mb-2">UTM 来源 / 媒介</h3>
                      {overview.utm_sources.length === 0 ? <EmptyState label="暂无 UTM 数据" /> : (
                        <ul className="text-xs space-y-1">
                          {overview.utm_sources.map((row) => (
                            <li key={`${row.utm_source}-${row.utm_medium}`} className="flex justify-between">
                              <span>{row.utm_source}{row.utm_medium ? ` / ${row.utm_medium}` : ""}</span>
                              <span>{row.sessions}</span>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  </div>
                  {overview.technical_note && (
                    <p className="text-xs text-slate-500">{overview.technical_note}</p>
                  )}
                </>
              )}
            </section>
          )}

          {tab === "conversions" && (
            <section className="card space-y-3" data-testid="tracking-conversions">
              <h2 className="font-semibold">转化目标</h2>
              {definitions.length === 0 ? (
                <EmptyState label="尚未配置转化目标" hint="页面浏览不会被当作业务转化" />
              ) : (
                <table className="w-full text-sm">
                  <thead className="text-left text-slate-500">
                    <tr>
                      <th className="p-2">事件名</th>
                      <th className="p-2">显示名称</th>
                      <th className="p-2">类型</th>
                      <th className="p-2">价值配置</th>
                      <th className="p-2">状态</th>
                      <th className="p-2">操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {definitions.map((item) => (
                      <tr key={item.id} className="border-t border-slate-100" data-testid={`definition-${item.event_name}`}>
                        <td className="p-2">{item.event_name}</td>
                        <td className="p-2">{item.display_name}</td>
                        <td className="p-2">{CONVERSION_TYPE_LABEL[item.conversion_type] || item.conversion_type}</td>
                        <td className="p-2 text-xs">
                          {item.value_configuration.mode === "fixed"
                            ? `固定 ${formatMoney(item.value_configuration.fixed_value)}`
                            : item.value_configuration.mode === "from_event"
                              ? "取事件提供值"
                              : "未配置（价值为空）"}
                        </td>
                        <td className="p-2">{item.is_active ? "启用" : "停用"}</td>
                        <td className="p-2">
                          {canEdit && (
                            <button className="btn-ghost" type="button" onClick={() => void toggleDefinition(item)}>
                              {item.is_active ? "停用" : "启用"}
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}

              {canEdit && (
                <div className="rounded border border-slate-200 p-3 space-y-2" data-testid="definition-form">
                  <div className="text-sm font-medium">新建转化目标</div>
                  <div className="grid gap-2 md:grid-cols-5">
                    <input className="input" aria-label="事件名" placeholder="signup"
                           value={definitionForm.event_name}
                           onChange={(e) => setDefinitionForm((p) => ({ ...p, event_name: e.target.value }))} />
                    <input className="input" aria-label="显示名称" placeholder="注册"
                           value={definitionForm.display_name}
                           onChange={(e) => setDefinitionForm((p) => ({ ...p, display_name: e.target.value }))} />
                    <select className="input" aria-label="转化类型" value={definitionForm.conversion_type}
                            onChange={(e) => setDefinitionForm((p) => ({ ...p, conversion_type: e.target.value }))}>
                      {Object.entries(CONVERSION_TYPE_LABEL).map(([code, label]) => (
                        <option key={code} value={code}>{label}</option>
                      ))}
                    </select>
                    <select className="input" aria-label="价值模式" value={definitionForm.mode}
                            onChange={(e) => setDefinitionForm((p) => ({ ...p, mode: e.target.value }))}>
                      <option value="none">未配置价值</option>
                      <option value="fixed">固定价值</option>
                      <option value="from_event">取事件提供值</option>
                    </select>
                    <input className="input" aria-label="固定价值" placeholder="固定价值" type="number"
                           value={definitionForm.fixed_value}
                           disabled={definitionForm.mode !== "fixed"}
                           onChange={(e) => setDefinitionForm((p) => ({ ...p, fixed_value: e.target.value }))} />
                  </div>
                  <button className="btn" type="button" onClick={() => void createDefinition()}
                          data-testid="create-definition">
                    创建转化目标
                  </button>
                </div>
              )}
            </section>
          )}

          {tab === "attribution" && (
            <section className="card space-y-3" data-testid="tracking-attribution">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="font-semibold">渠道归因</h2>
                <label className="label mb-0">
                  归因模型
                  <select className="input mt-1" aria-label="归因模型" value={model}
                          onChange={(e) => setModel(e.target.value)}>
                    {Object.entries(MODEL_LABEL).map(([code, label]) => (
                      <option key={code} value={code}>{label}</option>
                    ))}
                  </select>
                </label>
              </div>
              {!attribution ? (
                <LoadingState label="正在加载归因数据…" />
              ) : attribution.items.length === 0 ? (
                <EmptyState label="该区间没有归因数据" hint="需要先采集带 UTM 的访问与转化事件" />
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead className="text-left text-slate-500">
                      <tr>
                        <th className="p-2">来源</th>
                        <th className="p-2">媒介</th>
                        <th className="p-2">活动</th>
                        <th className="p-2">访问</th>
                        <th className="p-2">转化</th>
                        <th className="p-2">转化率</th>
                        <th className="p-2">转化价值</th>
                      </tr>
                    </thead>
                    <tbody>
                      {attribution.items.map((row) => (
                        <tr key={`${row.attributed_source}-${row.attributed_medium}-${row.attributed_campaign}`}
                            className="border-t border-slate-100">
                          <td className="p-2">{row.attributed_source}</td>
                          <td className="p-2">{row.attributed_medium || "—"}</td>
                          <td className="p-2">{row.attributed_campaign || "—"}</td>
                          <td className="p-2">{row.visits}</td>
                          <td className="p-2">{row.conversions}</td>
                          <td className="p-2">{formatRate(row.conversion_rate)}</td>
                          <td className="p-2">{formatMoney(row.conversion_value)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              <p className="text-xs text-slate-500" data-testid="attribution-note">
                {MODEL_LABEL[model]} · 该模型转化 {formatNumber(attribution?.total_conversions)} 个 ·
                未归因 {formatNumber(attribution?.unattributed_conversions)} 个 · 访问 {formatNumber(attribution?.total_visits)}
              </p>
              <p className="text-xs text-amber-700">{attribution?.note}</p>
            </section>
          )}

          {tab === "content" && (
            <section className="space-y-3" data-testid="tracking-content">
              <div className="card">
                <h2 className="font-semibold mb-2">内容转化表现</h2>
                {contentRows.length === 0 ? (
                  <EmptyState label="暂无可关联的内容数据" hint="只统计已确认页面映射的内容资产" />
                ) : (
                  <table className="w-full text-sm">
                    <thead className="text-left text-slate-500">
                      <tr>
                        <th className="p-2">内容</th><th className="p-2">会话</th><th className="p-2">访客</th>
                        <th className="p-2">浏览</th><th className="p-2">转化</th><th className="p-2">转化率</th>
                        <th className="p-2">转化价值</th>
                      </tr>
                    </thead>
                    <tbody>
                      {contentRows.map((row) => (
                        <tr key={row.content_asset_id} className="border-t border-slate-100">
                          <td className="p-2">{row.asset_title || row.content_asset_id}</td>
                          <td className="p-2">{row.sessions}</td>
                          <td className="p-2">{row.visitors}</td>
                          <td className="p-2">{row.page_views}</td>
                          <td className="p-2">{row.conversions}</td>
                          <td className="p-2">{formatRate(row.conversion_rate)}</td>
                          <td className="p-2">{formatMoney(row.conversion_value)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
                <p className="text-xs text-slate-500 mt-2">未匹配内容的事件：{contentUnattributed}</p>
              </div>

              <div className="card">
                <h2 className="font-semibold mb-2">增长活动转化表现</h2>
                {campaignRows.length === 0 ? (
                  <EmptyState label="暂无可关联的活动数据" hint="只统计与真实 UTM 追踪链接匹配的活动" />
                ) : (
                  <table className="w-full text-sm">
                    <thead className="text-left text-slate-500">
                      <tr>
                        <th className="p-2">活动</th><th className="p-2">状态</th><th className="p-2">会话</th>
                        <th className="p-2">浏览</th><th className="p-2">转化</th><th className="p-2">转化率</th>
                        <th className="p-2">转化价值</th>
                      </tr>
                    </thead>
                    <tbody>
                      {campaignRows.map((row) => (
                        <tr key={row.campaign_id} className="border-t border-slate-100">
                          <td className="p-2">{row.campaign_name || row.campaign_id}</td>
                          <td className="p-2">{row.campaign_status || "—"}</td>
                          <td className="p-2">{row.sessions}</td>
                          <td className="p-2">{row.page_views}</td>
                          <td className="p-2">{row.conversions}</td>
                          <td className="p-2">{formatRate(row.conversion_rate)}</td>
                          <td className="p-2">{formatMoney(row.conversion_value)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
                <p className="text-xs text-slate-500 mt-2">未匹配活动的事件：{campaignUnattributed}</p>
              </div>
            </section>
          )}

          {tab === "privacy" && (
            <section className="card space-y-3" data-testid="tracking-privacy">
              <h2 className="font-semibold">隐私与数据管理</h2>
              <div className="text-xs text-slate-600 space-y-1">
                {(privacyInfo?.items || []).map((item) => (
                  <div key={item.property_id}>
                    {item.property_name} · 保留 {item.effective_config.retention_days} 天 ·
                    {item.effective_config.require_consent ? " 需要同意" : " 不强制同意"} ·
                    {item.effective_config.cross_session_attribution ? " 允许跨会话归因" : " 关闭跨会话归因"} ·
                    {item.tracking_status === "active" ? " 追踪中" : " 已停用"}
                  </div>
                ))}
                {(!privacyInfo || privacyInfo.items.length === 0) && <p>尚未创建追踪属性</p>}
              </div>
              <ul className="text-xs text-slate-600 list-disc pl-4 space-y-1">
                {(privacyInfo?.principles || []).map((line) => <li key={line}>{line}</li>)}
              </ul>

              {canAdmin && (
                <>
                  <div className="rounded border border-slate-200 p-3 space-y-2">
                    <div className="text-sm font-medium">删除指定访客的追踪数据</div>
                    <div className="flex flex-wrap gap-2">
                      <input className="input max-w-sm" aria-label="访客标识" placeholder="visitor_id"
                             value={visitorToDelete}
                             onChange={(e) => setVisitorToDelete(e.target.value)} />
                      <button className="btn" type="button" onClick={() => void deleteVisitor()}
                              data-testid="delete-visitor">
                        删除
                      </button>
                    </div>
                  </div>
                  <div className="rounded border border-slate-200 p-3 space-y-2">
                    <div className="text-sm font-medium">按保留期清理过期数据</div>
                    <p className="text-xs text-slate-500">
                      过期数据也会由后台任务每日自动清理；这里是立即执行一次。
                    </p>
                    <button className="btn-ghost" type="button" onClick={() => void purgeRetention()}
                            data-testid="purge-retention">
                      立即清理
                    </button>
                  </div>
                </>
              )}
              {!canAdmin && (
                <p className="text-xs text-slate-500">删除访客数据与保留期清理需要发布级权限。</p>
              )}
            </section>
          )}
        </>
      )}

      {activeProperty && tab !== "properties" && (
        <p className="text-xs text-slate-400">
          当前生效属性：{activeProperty.property_name} · key {activeProperty.public_tracking_key}
        </p>
      )}
    </div>
  );
}
