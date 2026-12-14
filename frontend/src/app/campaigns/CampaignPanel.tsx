"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { apiFetch } from "@/lib/api";
import { payloadCanAction } from "@/lib/auth";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";

type Brand = { id: string; name: string };

type Campaign = {
  id: string;
  brand_id: string;
  brand_name?: string | null;
  name: string;
  description?: string;
  campaign_type: string;
  objective?: string;
  target_audience?: string;
  start_at: string;
  end_at: string;
  timezone?: string;
  status: string;
  budget_amount?: string | number | null;
  currency?: string | null;
  planned_content_count?: number;
  platforms?: string[];
  created_at: string;
  content_count?: number;
  completion_rate?: number;
};

type CampaignMetric = {
  id?: string;
  metric_name: string;
  metric_type: string;
  target_value?: string | number | null;
  actual_value?: string | number | null;
  statistics_period?: string | null;
  source_kind: string;
  data_source: string;
  notes?: string;
  recorded_at?: string | null;
};

type ScheduleDetail = {
  schedule_status?: string | null;
  publish_status?: string | null;
  external_url?: string | null;
  last_error_message?: string | null;
};

type CampaignContent = {
  id: string;
  asset_title?: string | null;
  content_asset_id: string;
  content_version?: number | null;
  content_version_id?: string;
  content_role: string;
  status: string;
  planned_publish_at?: string | null;
  platform?: string | null;
  schedule?: ScheduleDetail | null;
};

type ScheduleOption = {
  id: string;
  content_asset_id: string | null;
  content_version_id: string | null;
  platform: string;
  scheduled_at: string;
  schedule_status: string;
  publish_status: string;
  last_error_code: string | null;
};

type TrackingLink = {
  id: string;
  base_url?: string;
  generated_url: string;
  utm_source: string;
  utm_medium: string;
  utm_campaign?: string | null;
  utm_content?: string | null;
  utm_term?: string | null;
  platform?: string | null;
  created_at?: string;
};

type ActivityItem = {
  id?: string;
  method?: string;
  path?: string;
  status_code?: number;
  actor?: string;
  created_at?: string;
};

type CampaignOverview = {
  campaign_id: string;
  plan: Record<string, unknown>;
  actual: Record<string, unknown>;
  metrics?: CampaignMetric[];
  platform_distribution?: unknown[];
};

type CampaignDetail = Campaign & {
  overview?: CampaignOverview;
  contents?: CampaignContent[];
  metrics?: CampaignMetric[];
  tracking_links?: TrackingLink[];
  activity?: ActivityItem[];
};

type PublishableAsset = {
  content_id?: string;
  id?: string;
  title: string;
  status?: string;
  current_version?: number;
};

type AssetVersion = {
  id: string;
  version: number;
  status?: string;
  is_current?: boolean;
};

type UtmForm = {
  base_url: string;
  utm_source: string;
  utm_medium: string;
  utm_campaign: string;
  utm_content: string;
  utm_term: string;
  platform: string;
};

const CAMPAIGN_TYPE_LABEL: Record<string, string> = {
  brand_awareness: "品牌曝光",
  product_promotion: "产品推广",
  lead_conversion: "获客转化",
  seo_geo_growth: "SEO/GEO 内容增长",
  seasonal: "节日营销",
  brand_event: "品牌活动",
  custom: "自定义活动",
};

const STATUS_LABEL: Record<string, string> = {
  draft: "草稿",
  planned: "已计划",
  active: "进行中",
  paused: "已暂停",
  completed: "已完成",
  cancelled: "已取消",
  archived: "已归档",
};

const CONTENT_ROLE_LABEL: Record<string, string> = {
  primary: "主内容",
  supporting: "辅助内容",
  social: "社交分发",
  faq: "FAQ",
  product_knowledge: "产品知识",
  landing_page: "活动落地页",
  other: "其他",
};

const SOURCE_LABEL: Record<string, string> = {
  system: "系统",
  manual: "人工",
  external: "外部",
};

const PLAN_LABEL: Record<string, string> = {
  objective: "活动目标",
  target_audience: "目标受众",
  start_at: "开始时间",
  end_at: "结束时间",
  timezone: "时区",
  planned_content_count: "计划内容数",
  platforms: "计划平台",
  metric_targets: "指标目标",
};

const ACTUAL_LABEL: Record<string, string> = {
  planned_content_count: "计划内容数",
  linked_content_count: "已关联内容",
  approved_content_count: "审核通过内容",
  adapted_content_count: "平台适配内容",
  scheduled_content_count: "已排期内容",
  published_content_count: "已发布内容",
  failed_content_count: "发布失败内容",
  needs_manual_count: "待人工处理",
  completion_rate: "计划完成率",
  publish_success_rate: "发布成功率",
  role_distribution: "内容角色分布",
  asset_status_distribution: "内容状态分布",
  platform_distribution: "平台分布",
};

function assetIdOf(asset: PublishableAsset): string {
  return asset.content_id || asset.id || "";
}

function formatDate(value?: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleString("zh-CN", { hour12: false });
}

function formatListRate(value?: number): string {
  const rate = Number(value || 0);
  if (!Number.isFinite(rate)) return "0%";
  return `${Math.round(rate > 1 ? rate : rate * 100)}%`;
}

function localInput(value: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${value.getFullYear()}-${pad(value.getMonth() + 1)}-${pad(value.getDate())}T${pad(value.getHours())}:${pad(value.getMinutes())}`;
}

function parsePlatforms(value: string): string[] {
  return value.split(/[,，\n]/).map((item) => item.trim()).filter(Boolean);
}

function statValue(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (Array.isArray(value)) return value.map((item) => statValue(item)).join("、") || "—";
  if (typeof value === "object") {
    return Object.entries(value as Record<string, unknown>)
      .map(([key, item]) => `${key}: ${statValue(item)}`)
      .join("，") || "—";
  }
  if (typeof value === "number" && value <= 1 && value >= 0) {
    return `${Math.round(value * 100)}%`;
  }
  return String(value);
}

function errorMessage(error: unknown): string {
  if (error instanceof Error) return error.message;
  return String(error || "请求失败");
}

function isForbiddenError(error: unknown): boolean {
  const err = error as { status?: number; code?: string; message?: string } | null;
  const text = `${err?.status ?? ""} ${err?.code ?? ""} ${err?.message ?? errorMessage(error)}`.toLowerCase();
  return err?.status === 403 || text.includes("403") || text.includes("forbidden") || text.includes("权限") || text.includes("无权");
}

function buildUtmUrl(form: UtmForm): URL {
  const raw = form.base_url.trim();
  if (!raw) throw new Error("请输入落地页地址");
  if (/\s|\\/.test(raw)) throw new Error("链接不能包含空格或反斜杠");
  const url = new URL(raw);
  if (url.protocol !== "http:" && url.protocol !== "https:") {
    throw new Error("链接必须以 http:// 或 https:// 开头");
  }
  if (url.username || url.password) throw new Error("链接不能包含账号密码");
  if (!form.utm_source.trim() || !form.utm_medium.trim()) {
    throw new Error("UTM 来源和媒介为必填项");
  }
  url.searchParams.set("utm_source", form.utm_source.trim());
  url.searchParams.set("utm_medium", form.utm_medium.trim());
  url.searchParams.set("utm_campaign", form.utm_campaign.trim());
  if (form.utm_content.trim()) url.searchParams.set("utm_content", form.utm_content.trim());
  if (form.utm_term.trim()) url.searchParams.set("utm_term", form.utm_term.trim());
  return url;
}

function StatPairs({ data, labels, testId }: {
  data?: Record<string, unknown>;
  labels: Record<string, string>;
  testId: string;
}) {
  const entries = Object.entries(data || {});
  return (
    <div className="space-y-1 text-sm" data-testid={testId}>
      {entries.length === 0 && <div className="text-slate-400">暂无统计</div>}
      {entries.map(([key, value]) => (
        <div key={key} className="flex flex-wrap justify-between gap-2 border-b border-slate-100 py-1">
          <span className="text-slate-500">{labels[key] || key}</span>
          <strong className="text-slate-800">{statValue(value)}</strong>
        </div>
      ))}
    </div>
  );
}

export default function CampaignPanel() {
  const [brands, setBrands] = useState<Brand[]>([]);
  const [filters, setFilters] = useState({ brand_id: "", status: "", campaign_type: "" });
  const [page, setPage] = useState(1);
  const [pageSize] = useState(20);
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [forbidden, setForbidden] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [showCreate, setShowCreate] = useState(false);
  const [createForm, setCreateForm] = useState({
    brand_id: "",
    name: "",
    campaign_type: "custom",
    objective: "",
    target_audience: "",
    start_at: localInput(new Date()),
    end_at: localInput(new Date(Date.now() + 7 * 86400_000)),
    timezone: "Asia/Shanghai",
    status: "draft",
    planned_content_count: "0",
    platforms: "",
  });

  const [selectedId, setSelectedId] = useState("");
  const [detail, setDetail] = useState<CampaignDetail | null>(null);
  const [overview, setOverview] = useState<CampaignOverview | null>(null);
  const [contents, setContents] = useState<CampaignContent[]>([]);
  const [metrics, setMetrics] = useState<CampaignMetric[]>([]);
  const [links, setLinks] = useState<TrackingLink[]>([]);
  const [activity, setActivity] = useState<ActivityItem[]>([]);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState("");

  const [assets, setAssets] = useState<PublishableAsset[]>([]);
  const [versions, setVersions] = useState<AssetVersion[]>([]);
  const [schedules, setSchedules] = useState<ScheduleOption[]>([]);
  const [contentAssetId, setContentAssetId] = useState("");
  const [contentVersionId, setContentVersionId] = useState("");
  const [contentScheduleId, setContentScheduleId] = useState("");
  const [contentRole, setContentRole] = useState("primary");
  const [plannedPublishAt, setPlannedPublishAt] = useState("");
  const [utmForm, setUtmForm] = useState<UtmForm>({
    base_url: "",
    utm_source: "",
    utm_medium: "",
    utm_campaign: "",
    utm_content: "",
    utm_term: "",
    platform: "",
  });

  const canEdit = payloadCanAction("generate_content");
  const canPublish = payloadCanAction("publish_content");

  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const utmPreview = useMemo(() => {
    try {
      return buildUtmUrl(utmForm).toString();
    } catch {
      return "";
    }
  }, [utmForm]);

  const loadBrands = useCallback(async () => {
    try {
      const data = await apiFetch<{ items?: Brand[] }>("/api/v1/brands?page_size=100");
      const items = Array.isArray(data?.items) ? data.items : [];
      setBrands(items);
      setCreateForm((prev) => prev.brand_id ? prev : { ...prev, brand_id: items[0]?.id || "" });
    } catch (e) {
      if (isForbiddenError(e)) setForbidden(true);
      else setError(errorMessage(e));
    }
  }, []);

  const loadCampaigns = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const params = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
      if (filters.brand_id) params.set("brand_id", filters.brand_id);
      if (filters.status) params.set("status", filters.status);
      if (filters.campaign_type) params.set("campaign_type", filters.campaign_type);
      const data = await apiFetch<{ items?: Campaign[]; total?: number }>(`/api/v1/campaigns?${params.toString()}`);
      setCampaigns(Array.isArray(data?.items) ? data.items : []);
      setTotal(Number(data?.total) || 0);
    } catch (e) {
      if (isForbiddenError(e)) setForbidden(true);
      else setError(errorMessage(e));
      setCampaigns([]);
      setTotal(0);
    } finally {
      setLoading(false);
    }
  }, [filters.brand_id, filters.status, filters.campaign_type, page, pageSize]);

  const loadAssets = useCallback(async (brandId: string) => {
    setAssets([]);
    setVersions([]);
    setSchedules([]);
    setContentAssetId("");
    setContentVersionId("");
    setContentScheduleId("");
    if (!brandId) return;
    try {
      const encoded = encodeURIComponent(brandId);
      const publishable = await apiFetch<PublishableAsset[]>(`/api/v1/publishing/content/publishable?brand_id=${encoded}`);
      let items = Array.isArray(publishable) ? publishable : [];
      if (items.length === 0) {
        const fallback = await apiFetch<{ items?: PublishableAsset[] }>(`/api/v1/content/assets?brand_id=${encoded}&page_size=100`);
        items = Array.isArray(fallback?.items) ? fallback.items : [];
      }
      setAssets(items);
      setContentAssetId(assetIdOf(items[0]) || "");
    } catch {
      setAssets([]);
    }
  }, []);

  const loadVersions = useCallback(async (assetId: string, expectedVersion?: number) => {
    setVersions([]);
    setContentVersionId("");
    setContentScheduleId("");
    if (!assetId) return;
    try {
      const list = await apiFetch<AssetVersion[]>(`/api/v1/content/assets/${encodeURIComponent(assetId)}/versions`);
      const safe = Array.isArray(list) ? list : [];
      setVersions(safe);
      const chosen = safe.find((v) => v.is_current)
        || safe.find((v) => expectedVersion !== undefined && v.version === expectedVersion)
        || safe[0];
      setContentVersionId(chosen?.id || "");
    } catch {
      setVersions([]);
    }
  }, []);

  const loadSchedules = useCallback(async (brandId: string, startAt?: string, endAt?: string) => {
    setSchedules([]);
    setContentScheduleId("");
    if (!brandId) return;
    try {
      const params = new URLSearchParams({ brand_id: brandId });
      if (startAt) params.set("start", startAt);
      if (endAt) params.set("end", endAt);
      const list = await apiFetch<ScheduleOption[]>(`/api/v1/content/calendar?${params.toString()}`);
      setSchedules(Array.isArray(list) ? list : []);
    } catch {
      setSchedules([]);
    }
  }, []);

  const loadDetail = useCallback(async (id: string) => {
    setDetailLoading(true);
    setDetailError("");
    try {
      const encoded = encodeURIComponent(id);
      const [base, ov, cs, ms, ls] = await Promise.all([
        apiFetch<CampaignDetail>(`/api/v1/campaigns/${encoded}`),
        apiFetch<CampaignOverview>(`/api/v1/campaigns/${encoded}/overview`),
        apiFetch<CampaignContent[]>(`/api/v1/campaigns/${encoded}/contents`),
        apiFetch<CampaignMetric[]>(`/api/v1/campaigns/${encoded}/metrics`),
        apiFetch<TrackingLink[]>(`/api/v1/campaigns/${encoded}/tracking-links`),
      ]);
      setDetail(base || null);
      setOverview(ov || null);
      setContents(Array.isArray(cs) ? cs : []);
      setMetrics(Array.isArray(ms) ? ms : []);
      setLinks(Array.isArray(ls) ? ls : []);
      setActivity(Array.isArray(base?.activity) ? base.activity : []);
      setUtmForm((prev) => ({ ...prev, utm_campaign: prev.utm_campaign || base?.name || "" }));
      await loadAssets(base?.brand_id || "");
      await loadSchedules(base?.brand_id || "", base?.start_at, base?.end_at);
    } catch (e) {
      if (isForbiddenError(e)) setForbidden(true);
      else setDetailError(errorMessage(e));
    } finally {
      setDetailLoading(false);
    }
  }, [loadAssets, loadSchedules]);

  useEffect(() => {
    void loadBrands();
  }, [loadBrands]);

  useEffect(() => {
    void loadCampaigns();
  }, [loadCampaigns]);

  useEffect(() => {
    const expected = assets.find((item) => assetIdOf(item) === contentAssetId)?.current_version;
    void loadVersions(contentAssetId, expected);
  }, [contentAssetId, assets, loadVersions]);

  function updateFilter(key: keyof typeof filters, value: string) {
    setFilters((prev) => ({ ...prev, [key]: value }));
    setPage(1);
  }

  function retry() {
    setForbidden(false);
    setError("");
    setDetailError("");
    void loadBrands();
    void loadCampaigns();
    if (selectedId) void loadDetail(selectedId);
  }

  async function createCampaign() {
    setError("");
    setMessage("");
    if (!createForm.brand_id) {
      setError("请选择活动所属品牌");
      return;
    }
    if (!createForm.name.trim()) {
      setError("请填写活动名称");
      return;
    }
    const payload = {
      brand_id: createForm.brand_id,
      name: createForm.name.trim(),
      description: "",
      campaign_type: createForm.campaign_type,
      objective: createForm.objective.trim(),
      target_audience: createForm.target_audience.trim(),
      start_at: new Date(createForm.start_at).toISOString(),
      end_at: new Date(createForm.end_at).toISOString(),
      timezone: createForm.timezone,
      status: createForm.status,
      planned_content_count: Number(createForm.planned_content_count) || 0,
      platforms: parsePlatforms(createForm.platforms),
    };
    try {
      const created = await apiFetch<Campaign>("/api/v1/campaigns", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      setMessage(`活动「${created?.name || createForm.name.trim()}」已创建`);
      setShowCreate(false);
      await loadCampaigns();
    } catch (e) {
      if (isForbiddenError(e)) setForbidden(true);
      else setError(errorMessage(e));
    }
  }

  async function changeStatus(action: "activate" | "pause" | "complete" | "cancel") {
    if (!selectedId) return;
    setDetailError("");
    setMessage("");
    try {
      await apiFetch(`/api/v1/campaigns/${encodeURIComponent(selectedId)}/${action}`, { method: "POST" });
      setMessage(`活动操作已提交：${action}`);
      await Promise.all([loadDetail(selectedId), loadCampaigns()]);
    } catch (e) {
      if (isForbiddenError(e)) setForbidden(true);
      else setDetailError(errorMessage(e));
    }
  }

  async function linkContent() {
    if (!selectedId) return;
    if (!contentAssetId || !contentVersionId) {
      setDetailError("请选择内容资产及具体版本");
      return;
    }
    setDetailError("");
    setMessage("");
    const payload = {
      content_asset_id: contentAssetId,
      content_version_id: contentVersionId,
      content_role: contentRole,
      planned_publish_at: plannedPublishAt ? new Date(plannedPublishAt).toISOString() : null,
      status: "planned",
      ...(contentScheduleId ? { content_schedule_id: contentScheduleId } : {}),
    };
    try {
      await apiFetch(`/api/v1/campaigns/${encodeURIComponent(selectedId)}/contents`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      setMessage("内容已加入活动计划");
      setPlannedPublishAt("");
      await Promise.all([loadDetail(selectedId), loadCampaigns()]);
    } catch (e) {
      if (isForbiddenError(e)) setForbidden(true);
      else setDetailError(errorMessage(e));
    }
  }

  async function createTrackingLink() {
    if (!selectedId) return;
    setDetailError("");
    setMessage("");
    let preview: URL;
    try {
      preview = buildUtmUrl(utmForm);
    } catch (e) {
      setDetailError(errorMessage(e));
      return;
    }
    const payload = {
      base_url: utmForm.base_url.trim(),
      utm_source: utmForm.utm_source.trim(),
      utm_medium: utmForm.utm_medium.trim(),
      utm_campaign: utmForm.utm_campaign.trim(),
      utm_content: utmForm.utm_content.trim() || null,
      utm_term: utmForm.utm_term.trim() || null,
      content_asset_id: contentAssetId || null,
      platform: utmForm.platform || null,
    };
    try {
      const created = await apiFetch<TrackingLink>(`/api/v1/campaigns/${encodeURIComponent(selectedId)}/tracking-links`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      setMessage("UTM 链接已生成");
      setUtmForm((prev) => ({ ...prev, base_url: created?.base_url || preview.toString() }));
      await loadDetail(selectedId);
    } catch (e) {
      if (isForbiddenError(e)) setForbidden(true);
      else setDetailError(errorMessage(e));
    }
  }

  async function copyLink(url: string) {
    try {
      if (!navigator.clipboard) throw new Error("当前环境不支持剪贴板");
      await navigator.clipboard.writeText(url);
      setMessage("链接已复制");
    } catch {
      setMessage("复制失败，请手动复制链接");
    }
  }

  if (forbidden) {
    return (
      <div className="space-y-4" data-testid="campaign-forbidden">
        <h1 className="text-xl font-semibold">无访问权限</h1>
        <div className="card space-y-3 p-6 text-sm text-slate-600">
          <p>当前账号无权访问增长活动或所选品牌，请联系组织管理员。</p>
          <button className="btn-ghost" onClick={retry}>重新加载</button>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4" data-testid="campaign-panel">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">增长活动</h1>
          <p className="text-xs text-slate-500">统一管理活动目标、内容计划、真实 KPI 与 UTM 追踪链接</p>
        </div>
        <button className="btn" disabled={!canEdit} onClick={() => setShowCreate((v) => !v)}>新建活动</button>
      </div>

      <div className="panel flex flex-wrap items-center gap-3 p-3">
        <select className="input" aria-label="品牌筛选" value={filters.brand_id} onChange={(e) => updateFilter("brand_id", e.target.value)}>
          <option value="">全部可见品牌</option>
          {brands.map((brand) => <option key={brand.id} value={brand.id}>{brand.name}</option>)}
        </select>
        <select className="input" aria-label="状态筛选" value={filters.status} onChange={(e) => updateFilter("status", e.target.value)}>
          <option value="">全部状态</option>
          {Object.entries(STATUS_LABEL).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
        <select className="input" aria-label="类型筛选" value={filters.campaign_type} onChange={(e) => updateFilter("campaign_type", e.target.value)}>
          <option value="">全部类型</option>
          {Object.entries(CAMPAIGN_TYPE_LABEL).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
      </div>

      {error && (
        <div className="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-700" role="alert" data-testid="campaign-error">
          {error}
        </div>
      )}
      {message && (
        <div className="rounded border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-700">{message}</div>
      )}

      {showCreate && canEdit && (
        <div className="panel grid gap-3 p-4 md:grid-cols-2" data-testid="create-campaign-form">
          <label className="text-sm">所属品牌
            <select className="input mt-1" aria-label="活动品牌" value={createForm.brand_id} onChange={(e) => setCreateForm({ ...createForm, brand_id: e.target.value })}>
              <option value="">请选择品牌</option>
              {brands.map((brand) => <option key={brand.id} value={brand.id}>{brand.name}</option>)}
            </select>
          </label>
          <label className="text-sm">活动名称
            <input className="input mt-1" aria-label="活动名称" value={createForm.name} onChange={(e) => setCreateForm({ ...createForm, name: e.target.value })} />
          </label>
          <label className="text-sm">活动类型
            <select className="input mt-1" aria-label="活动类型" value={createForm.campaign_type} onChange={(e) => setCreateForm({ ...createForm, campaign_type: e.target.value })}>
              {Object.entries(CAMPAIGN_TYPE_LABEL).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </label>
          <label className="text-sm">初始状态
            <select className="input mt-1" aria-label="初始状态" value={createForm.status} onChange={(e) => setCreateForm({ ...createForm, status: e.target.value })}>
              <option value="draft">草稿</option>
              <option value="planned">已计划</option>
            </select>
          </label>
          <label className="text-sm">开始时间（{createForm.timezone}）
            <input className="input mt-1" type="datetime-local" aria-label="开始时间" value={createForm.start_at} onChange={(e) => setCreateForm({ ...createForm, start_at: e.target.value })} />
          </label>
          <label className="text-sm">结束时间（{createForm.timezone}）
            <input className="input mt-1" type="datetime-local" aria-label="结束时间" value={createForm.end_at} onChange={(e) => setCreateForm({ ...createForm, end_at: e.target.value })} />
          </label>
          <label className="text-sm">活动目标
            <input className="input mt-1" aria-label="活动目标" value={createForm.objective} onChange={(e) => setCreateForm({ ...createForm, objective: e.target.value })} />
          </label>
          <label className="text-sm">目标受众
            <input className="input mt-1" aria-label="目标受众" value={createForm.target_audience} onChange={(e) => setCreateForm({ ...createForm, target_audience: e.target.value })} />
          </label>
          <label className="text-sm">计划内容数
            <input className="input mt-1" type="number" min="0" aria-label="计划内容数" value={createForm.planned_content_count} onChange={(e) => setCreateForm({ ...createForm, planned_content_count: e.target.value })} />
          </label>
          <label className="text-sm">平台（逗号分隔）
            <input className="input mt-1" aria-label="平台" value={createForm.platforms} onChange={(e) => setCreateForm({ ...createForm, platforms: e.target.value })} placeholder="官网博客,小红书" />
          </label>
          <button className="btn md:col-span-2" onClick={createCampaign}>保存活动</button>
        </div>
      )}

      {loading ? (
        <LoadingState label="正在加载增长活动…" />
      ) : campaigns.length === 0 ? (
        <EmptyState label="暂无增长活动" hint="调整筛选条件或新建一场活动。" />
      ) : (
        <div className="panel overflow-hidden" data-testid="campaign-list">
          <table className="w-full text-left text-sm">
            <thead className="bg-slate-50 text-xs text-slate-500">
              <tr>
                <th className="p-3">活动名称</th>
                <th className="p-3">品牌</th>
                <th className="p-3">类型</th>
                <th className="p-3">起止时间</th>
                <th className="p-3">状态</th>
                <th className="p-3">内容数</th>
                <th className="p-3">进度</th>
                <th className="p-3">创建时间</th>
              </tr>
            </thead>
            <tbody>
              {campaigns.map((item) => (
                <tr key={item.id} className="border-t border-slate-100" data-testid={`campaign-row-${item.id}`}>
                  <td className="p-3">
                    <button className="text-blue-600 hover:underline" aria-label={`查看活动 ${item.name}`} onClick={() => {
                      setSelectedId(item.id);
                      void loadDetail(item.id);
                    }}>{item.name}</button>
                  </td>
                  <td className="p-3">{item.brand_name || item.brand_id}</td>
                  <td className="p-3">{CAMPAIGN_TYPE_LABEL[item.campaign_type] || item.campaign_type}</td>
                  <td className="p-3 text-xs">{formatDate(item.start_at)} — {formatDate(item.end_at)}</td>
                  <td className="p-3">{STATUS_LABEL[item.status] || item.status}</td>
                  <td className="p-3">{item.content_count || 0}</td>
                  <td className="p-3">{formatListRate(item.completion_rate)}</td>
                  <td className="p-3 text-xs">{formatDate(item.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="flex items-center justify-end gap-2 border-t border-slate-100 p-3 text-sm">
            <button className="btn-ghost" disabled={page <= 1} onClick={() => setPage((prev) => Math.max(1, prev - 1))}>上一页</button>
            <span>第 {page} / {totalPages} 页</span>
            <button className="btn-ghost" disabled={page >= totalPages} onClick={() => setPage((prev) => prev + 1)}>下一页</button>
          </div>
        </div>
      )}

      {selectedId && (
        <div className="space-y-4" data-testid="campaign-detail">
          {detailLoading ? (
            <LoadingState label="正在加载活动详情…" />
          ) : detailError ? (
            <ErrorState message={detailError} onRetry={() => void loadDetail(selectedId)} />
          ) : detail ? (
            <>
              <div className="panel flex flex-wrap items-start justify-between gap-3 p-4">
                <div>
                  <h2 className="text-lg font-semibold">{detail.name}</h2>
                  <p className="text-xs text-slate-500">{detail.description || "暂无活动描述"}</p>
                </div>
                <button className="btn-ghost" onClick={() => {
                  setSelectedId("");
                  setDetail(null);
                  setOverview(null);
                  setContents([]);
                  setMetrics([]);
                  setLinks([]);
                  setActivity([]);
                }}>关闭详情</button>
              </div>

              <section className="panel space-y-2 p-4" data-testid="detail-basic">
                <h3 className="font-semibold">基本信息</h3>
                <div className="grid gap-2 text-sm md:grid-cols-3">
                  <div>品牌：{detail.brand_name || detail.brand_id}</div>
                  <div>类型：{CAMPAIGN_TYPE_LABEL[detail.campaign_type] || detail.campaign_type}</div>
                  <div>状态：{STATUS_LABEL[detail.status] || detail.status}</div>
                  <div>开始：{formatDate(detail.start_at)}</div>
                  <div>结束：{formatDate(detail.end_at)}</div>
                  <div>时区：{detail.timezone || "—"}</div>
                  <div>预算：{detail.budget_amount === null || detail.budget_amount === undefined ? "—" : `${detail.budget_amount} ${detail.currency || ""}`.trim()}</div>
                  <div>平台：{(detail.platforms || []).join("、") || "—"}</div>
                  <div>创建时间：{formatDate(detail.created_at)}</div>
                </div>
              </section>

              <section className="panel space-y-2 p-4" data-testid="detail-goals">
                <h3 className="font-semibold">活动目标</h3>
                <div className="text-sm">目标：{detail.objective || String(overview?.plan?.objective || "未填写")}</div>
                <div className="text-sm">目标受众：{detail.target_audience || String(overview?.plan?.target_audience || "未填写")}</div>
                <div className="text-sm">计划内容数：{detail.planned_content_count ?? 0}</div>
              </section>

              <section className="panel space-y-3 p-4" data-testid="detail-stats">
                <h3 className="font-semibold">计划 vs 实际</h3>
                <div className="grid gap-4 md:grid-cols-2">
                  <div>
                    <h4 className="mb-1 text-sm font-medium text-slate-500">计划</h4>
                    <StatPairs data={overview?.plan} labels={PLAN_LABEL} testId="detail-plan-stats" />
                  </div>
                  <div>
                    <h4 className="mb-1 text-sm font-medium text-slate-500">实际</h4>
                    <StatPairs data={overview?.actual} labels={ACTUAL_LABEL} testId="detail-actual-stats" />
                  </div>
                </div>
              </section>

              <section className="panel space-y-3 p-4" data-testid="detail-contents">
                <h3 className="font-semibold">内容计划</h3>
                {contents.length === 0 ? (
                  <div className="text-sm text-slate-400">暂无关联内容</div>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-sm">
                      <thead className="text-xs text-slate-500">
                        <tr><th className="p-2">内容</th><th className="p-2">版本</th><th className="p-2">角色</th><th className="p-2">计划发布</th><th className="p-2">状态</th></tr>
                      </thead>
                      <tbody>
                        {contents.map((item) => (
                          <tr key={item.id} className="border-t border-slate-100">
                            <td className="p-2">{item.asset_title || item.content_asset_id}</td>
                            <td className="p-2">v{item.content_version || "—"}</td>
                            <td className="p-2">{CONTENT_ROLE_LABEL[item.content_role] || item.content_role}</td>
                            <td className="p-2">{formatDate(item.planned_publish_at)}</td>
                            <td className="p-2">{item.schedule?.schedule_status || item.status}{item.schedule?.external_url ? " · 已发布" : ""}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
                {canEdit && (
                  <div className="grid gap-2 rounded border border-slate-100 p-3 md:grid-cols-4">
                    <select className="input" aria-label="选择内容资产" value={contentAssetId} onChange={(e) => setContentAssetId(e.target.value)}>
                      <option value="">选择内容资产</option>
                      {assets.map((asset) => (
                        <option key={assetIdOf(asset)} value={assetIdOf(asset)}>{asset.title}</option>
                      ))}
                    </select>
                    <select className="input" aria-label="选择内容版本" value={contentVersionId} onChange={(e) => setContentVersionId(e.target.value)}>
                      <option value="">选择内容版本</option>
                      {versions.map((version) => (
                        <option key={version.id} value={version.id}>v{version.version}{version.is_current ? "（当前）" : ""}</option>
                      ))}
                    </select>
                    <select className="input" aria-label="内容角色" value={contentRole} onChange={(e) => setContentRole(e.target.value)}>
                      {Object.entries(CONTENT_ROLE_LABEL).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                    </select>
                    <input className="input" type="datetime-local" aria-label="计划发布时间" value={plannedPublishAt} onChange={(e) => setPlannedPublishAt(e.target.value)} />
                    <select className="input md:col-span-3" aria-label="关联已有排期" value={contentScheduleId} onChange={(e) => setContentScheduleId(e.target.value)}>
                      <option value="">不关联排期</option>
                      {schedules
                        .filter((item) => item.content_asset_id === contentAssetId && item.content_version_id === contentVersionId)
                        .map((item) => (
                          <option key={item.id} value={item.id}>
                            {`${formatDate(item.scheduled_at)} · ${item.platform} · ${item.schedule_status}${item.publish_status ? ` · 发布 ${item.publish_status}` : ""}`}
                          </option>
                        ))}
                    </select>
                    <button className="btn md:col-span-4" onClick={linkContent}>添加内容到计划</button>
                  </div>
                )}
              </section>

              <section className="panel space-y-2 p-4" data-testid="detail-metrics">
                <h3 className="font-semibold">KPI 指标</h3>
                {metrics.length === 0 ? (
                  <div className="text-sm text-slate-400">暂无 KPI 指标</div>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-sm">
                      <thead className="text-xs text-slate-500">
                        <tr><th className="p-2">指标</th><th className="p-2">来源</th><th className="p-2">目标</th><th className="p-2">实际</th><th className="p-2">数据来源</th></tr>
                      </thead>
                      <tbody>
                        {metrics.map((metric, index) => (
                          <tr key={metric.id || `${metric.metric_name}-${index}`} className="border-t border-slate-100">
                            <td className="p-2">{metric.metric_name}</td>
                            <td className="p-2"><span className="rounded bg-slate-100 px-2 py-0.5 text-xs">{SOURCE_LABEL[metric.source_kind] || metric.source_kind}</span></td>
                            <td className="p-2">{metric.target_value ?? "—"}</td>
                            <td className="p-2">{metric.actual_value ?? "—"}</td>
                            <td className="p-2">{metric.data_source}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>

              <section className="panel space-y-3 p-4" data-testid="detail-links">
                <h3 className="font-semibold">UTM 追踪链接</h3>
                {utmPreview && (
                  <div className="rounded bg-slate-50 p-2 text-xs break-all" data-testid="utm-preview">预览：{utmPreview}</div>
                )}
                {canEdit && (
                  <div className="grid gap-2 md:grid-cols-3">
                    <input className="input" aria-label="落地页地址" value={utmForm.base_url} onChange={(e) => setUtmForm({ ...utmForm, base_url: e.target.value })} placeholder="https://example.com/landing" />
                    <input className="input" aria-label="UTM 来源" value={utmForm.utm_source} onChange={(e) => setUtmForm({ ...utmForm, utm_source: e.target.value })} />
                    <input className="input" aria-label="UTM 媒介" value={utmForm.utm_medium} onChange={(e) => setUtmForm({ ...utmForm, utm_medium: e.target.value })} />
                    <input className="input" aria-label="UTM 活动" value={utmForm.utm_campaign} onChange={(e) => setUtmForm({ ...utmForm, utm_campaign: e.target.value })} />
                    <input className="input" aria-label="UTM 内容" value={utmForm.utm_content} onChange={(e) => setUtmForm({ ...utmForm, utm_content: e.target.value })} />
                    <input className="input" aria-label="UTM 关键词" value={utmForm.utm_term} onChange={(e) => setUtmForm({ ...utmForm, utm_term: e.target.value })} />
                    <select className="input" aria-label="追踪平台" value={utmForm.platform} onChange={(e) => setUtmForm({ ...utmForm, platform: e.target.value })}>
                      <option value="">不指定平台</option>
                      {parsePlatforms((detail.platforms || []).join(",")).map((platform) => (
                        <option key={platform} value={platform}>{platform}</option>
                      ))}
                    </select>
                    <button className="btn md:col-span-2" onClick={createTrackingLink}>生成链接</button>
                  </div>
                )}
                {links.length === 0 ? (
                  <div className="text-sm text-slate-400">暂无追踪链接</div>
                ) : (
                  <div className="space-y-2">
                    {links.map((link) => (
                      <div key={link.id} className="flex flex-wrap items-center gap-2 rounded border border-slate-100 p-2 text-sm">
                        <a className="text-blue-600 underline break-all" href={link.generated_url} target="_blank" rel="noreferrer">{link.generated_url}</a>
                        <button className="btn-ghost" onClick={() => void copyLink(link.generated_url)}>复制链接</button>
                      </div>
                    ))}
                  </div>
                )}
              </section>

              <section className="panel space-y-2 p-4" data-testid="detail-activity">
                <h3 className="font-semibold">操作审计</h3>
                {activity.length === 0 ? (
                  <div className="text-sm text-slate-400">暂无操作记录</div>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-sm">
                      <thead className="text-xs text-slate-500">
                        <tr><th className="p-2">时间</th><th className="p-2">操作人</th><th className="p-2">动作</th><th className="p-2">路径</th><th className="p-2">结果</th></tr>
                      </thead>
                      <tbody>
                        {activity.map((item, index) => (
                          <tr key={item.id || `${item.path}-${index}`} className="border-t border-slate-100">
                            <td className="p-2">{formatDate(item.created_at)}</td>
                            <td className="p-2">{item.actor || "—"}</td>
                            <td className="p-2">{item.method || "—"}</td>
                            <td className="p-2">{item.path || "—"}</td>
                            <td className="p-2">{item.status_code ?? "—"}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>

              <section className="panel flex flex-wrap gap-2 p-4" data-testid="detail-actions">
                <button className="btn" disabled={!canPublish} onClick={() => void changeStatus("activate")}>启动活动</button>
                <button className="btn-ghost" disabled={!canPublish} onClick={() => void changeStatus("pause")}>暂停活动</button>
                <button className="btn-ghost" disabled={!canPublish} onClick={() => void changeStatus("complete")}>完成活动</button>
                <button className="btn-ghost" disabled={!canPublish} onClick={() => void changeStatus("cancel")}>取消活动</button>
              </section>
            </>
          ) : null}
        </div>
      )}
    </div>
  );
}
