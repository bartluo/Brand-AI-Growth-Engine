"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { apiFetch } from "@/lib/api";
import { payloadCanAction } from "@/lib/auth";
import ProtectedRoute from "@/components/protected-route";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import PlatformAdaptationPanel from "./PlatformAdaptationPanel";

type Brand = { id: string; name: string };
type Topic = {
  id: string;
  title: string;
  content_type: string;
  target_audience: string;
  target_question: string;
  search_intent: string;
  keywords: string[];
  outline: string[];
  platform_suggestions: string[];
  priority_score: number;
  expected_effect: string;
  planned_date: string | null;
  status: string;
};
type FactItem = { sentence: string; reason: string; severity: string };
type QualityCategory = { score: number; rule: string; evidence: Record<string, unknown> };
type PublishLink = {
  record_id: string;
  connection_id: string | null;
  connection_name: string | null;
  site_url: string | null;
  publish_mode: string;
  publish_status: string;
  external_url: string | null;
  published_at: string | null;
  last_error_code: string | null;
  last_error_message: string | null;
  attempts: number;
  retry_allowed: boolean;
  needs_manual_review: boolean;
  created_at: string;
};
type Asset = {
  id: string;
  brand_id: string;
  topic_id: string | null;
  title: string;
  content_type: string;
  target_audience: string;
  target_question: string;
  keywords: string[];
  outline: string[];
  body: string;
  status: string;
  current_version: number;
  generation_meta: { status?: string; error?: string; model?: string; sources?: unknown[] };
  fact_check_report: {
    passed?: boolean;
    unverifiable_items?: FactItem[];
    warnings?: { code: string; message: string }[];
    citations_used?: string[];
  };
  quality_scores: {
    overall?: number;
    categories?: Record<string, QualityCategory>;
    threshold?: { review_ready?: number; fact_check_required?: boolean };
  };
  reviewer_note: string | null;
  published_at: string | null;
  canonical_url: string | null;
  primary_platform: string | null;
  created_at: string;
  updated_at: string;
  last_publish: PublishLink | null;
};
type Version = {
  id: string;
  version: number;
  title: string;
  status: string;
  change_note: string | null;
  created_by: string;
  created_at: string;
  quality_overall: number | null;
  unverifiable_count: number | null;
  is_current: boolean;
};
type VersionDetail = Version & { asset_id: string; body: string; outline: string[] };
type LineDiff = { kind: string; base_line: number | null; target_line: number | null; text: string };
type FieldDiff = { field: string; base: string | null; target: string | null; changed: boolean };
type CompareResult = {
  asset_id: string;
  base_version: number;
  target_version: number;
  fields: FieldDiff[];
  body_diff: LineDiff[];
};
type ReviewEntry = {
  version_id: string;
  version: number;
  status: string;
  action: string;
  created_by: string;
  created_at: string;
  note: string | null;
  quality_overall: number | null;
  unverifiable_count: number | null;
};
type ReviewInfo = {
  asset_id: string;
  asset_status: string;
  current_version: number;
  reviewer_note: string | null;
  publish_blockers: string[];
  entries: ReviewEntry[];
};
type Page<T> = { items: T[]; total: number; page: number; page_size: number };

const TYPE_LABELS: Record<string, string> = {
  brand_intro: "品牌介绍", product_intro: "产品介绍", guide: "使用指南",
  industry_article: "行业知识", solution: "场景方案", faq: "FAQ",
  comparison: "对比文章", tutorial: "教程", case_study: "案例文章", release_note: "更新说明",
};
const STATUS_LABEL: Record<string, string> = {
  draft: "草稿", reviewing: "审核中", approved: "已批准", rejected: "已驳回", published: "已发布",
};
const STATUS_STYLE: Record<string, string> = {
  draft: "bg-slate-100 text-slate-700",
  reviewing: "bg-amber-100 text-amber-700",
  approved: "bg-blue-100 text-blue-700",
  rejected: "bg-red-100 text-red-700",
  published: "bg-green-100 text-green-700",
  planned: "bg-slate-100",
  generating: "bg-amber-100 text-amber-700",
};
const STATUS_FILTERS = ["draft", "reviewing", "approved", "rejected", "published"] as const;
const CATEGORY_LABELS: Record<string, string> = {
  information_accuracy: "信息准确",
  completeness: "内容完整",
  original_value: "原创价值",
  user_value: "用户价值",
  structure_clarity: "结构清晰",
  search_intent_match: "意图匹配",
  source_credibility: "来源可信",
};
const PUBLISH_STATUS_LABEL: Record<string, string> = {
  pending: "排队中", publishing: "发布中", published: "已发布",
  draft_created: "已建草稿", unknown: "结果不确定", failed: "失败",
};
const PUBLISH_STATUS_STYLE: Record<string, string> = {
  pending: "bg-slate-100 text-slate-700",
  publishing: "bg-amber-100 text-amber-700",
  published: "bg-green-100 text-green-700",
  draft_created: "bg-blue-100 text-blue-700",
  unknown: "bg-orange-100 text-orange-700",
  failed: "bg-red-100 text-red-700",
};
const GENERATION_LABEL: Record<string, string> = {
  queued: "排队中", generating: "生成中", completed: "已生成", failed: "生成失败",
};

function fmtTime(value: string | null): string {
  if (!value) return "-";
  return value.slice(0, 19).replace("T", " ");
}

function splitLines(text: string): string[] {
  return text.split("\n").map((x) => x.trim()).filter(Boolean);
}

function ContentPageContent() {
  const [brands, setBrands] = useState<Brand[]>([]);
  const [brandId, setBrandId] = useState("");
  const [tab, setTab] = useState<"topics" | "assets">("assets");
  const [topics, setTopics] = useState<Topic[]>([]);
  const [assets, setAssets] = useState<Asset[]>([]);
  const [total, setTotal] = useState(0);
  const [statusFilter, setStatusFilter] = useState("");
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const [asset, setAsset] = useState<Asset | null>(null);
  const [detailTab, setDetailTab] = useState<"edit" | "quality" | "versions" | "review" | "platforms">("edit");
  const [versions, setVersions] = useState<Version[]>([]);
  const [reviews, setReviews] = useState<ReviewInfo | null>(null);
  const [draftTitle, setDraftTitle] = useState("");
  const [draftBody, setDraftBody] = useState("");
  const [draftOutline, setDraftOutline] = useState("");
  const [draftKeywords, setDraftKeywords] = useState("");
  const [changeNote, setChangeNote] = useState("");
  const [saveError, setSaveError] = useState("");
  const [reviewNote, setReviewNote] = useState("");
  const [preview, setPreview] = useState<VersionDetail | null>(null);
  const [compare, setCompare] = useState<CompareResult | null>(null);
  const [compareVersion, setCompareVersion] = useState<number | null>(null);
  const [busy, setBusy] = useState("");

  const canEdit = payloadCanAction("generate_content");
  const canReview = payloadCanAction("audit_content");
  const canPublish = payloadCanAction("publish_content");

  const loadBrands = useCallback(async () => {
    const data = await apiFetch<Page<Brand>>("/api/v1/brands?page_size=100");
    setBrands(data.items);
    if (data.items[0]) setBrandId((prev) => prev || data.items[0].id);
    else setLoading(false);
  }, []);

  const loadTopics = useCallback(async (id: string) => {
    const data = await apiFetch<Page<Topic>>(`/api/v1/content/topics?brand_id=${id}&page_size=100`);
    setTopics(data.items);
  }, []);

  const loadAssets = useCallback(async (id: string, opts?: { silent?: boolean }) => {
    if (!opts?.silent) setLoading(true);
    const params = new URLSearchParams({
      brand_id: id,
      page: String(page),
      page_size: String(pageSize),
    });
    if (statusFilter) params.set("status", statusFilter);
    const data = await apiFetch<Page<Asset>>(`/api/v1/content/assets?${params.toString()}`);
    setAssets(data.items);
    setTotal(data.total);
    if (!opts?.silent) setLoading(false);
  }, [page, pageSize, statusFilter]);

  const loadCounts = useCallback(async (id: string) => {
    setCounts(await apiFetch<Record<string, number>>(`/api/v1/content/assets/status-counts?brand_id=${id}`));
  }, []);

  const refreshList = useCallback(async () => {
    if (!brandId) return;
    try {
      setError("");
      await Promise.all([loadAssets(brandId), loadCounts(brandId)]);
    } catch (e) {
      setError((e as Error).message);
      setLoading(false);
    }
  }, [brandId, loadAssets, loadCounts]);

  useEffect(() => {
    loadBrands().catch((e) => {
      setError((e as Error).message);
      setLoading(false);
    });
  }, [loadBrands]);

  useEffect(() => {
    if (!brandId) return;
    loadTopics(brandId).catch((e) => setError((e as Error).message));
  }, [brandId, loadTopics]);

  useEffect(() => {
    if (!brandId) return;
    let cancelled = false;
    const tick = () => {
      if (cancelled) return;
      // 生成中/排队中的内容需要自动刷新状态，其余保持稳定不打断编辑
      loadAssets(brandId, { silent: true })
        .then(() => loadCounts(brandId))
        .catch(() => undefined);
    };
    setLoading(true);
    loadAssets(brandId)
      .then(() => loadCounts(brandId))
      .catch((e) => setError((e as Error).message));
    const timer = setInterval(tick, 8000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [brandId, loadAssets, loadCounts]);

  const running = useMemo(
    () => assets.some((x) => x.generation_meta.status === "queued" || x.generation_meta.status === "generating"),
    [assets],
  );

  function fillEditor(item: Asset) {
    setDraftTitle(item.title);
    setDraftBody(item.body);
    setDraftOutline(item.outline.join("\n"));
    setDraftKeywords(item.keywords.join("\n"));
    setChangeNote("");
    setSaveError("");
    setPreview(null);
    setCompare(null);
    setCompareVersion(null);
    setReviewNote("");
  }

  async function openAsset(item: Asset) {
    setBusy("open");
    setError("");
    try {
      const full = await apiFetch<Asset>(`/api/v1/content/assets/${item.id}`);
      setAsset(full);
      fillEditor(full);
      setDetailTab("edit");
      const [versionList, reviewInfo] = await Promise.all([
        apiFetch<Version[]>(`/api/v1/content/assets/${item.id}/versions`),
        apiFetch<ReviewInfo>(`/api/v1/content/assets/${item.id}/reviews`),
      ]);
      setVersions(versionList);
      setReviews(reviewInfo);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  async function reloadDetail(id: string) {
    const [full, versionList, reviewInfo] = await Promise.all([
      apiFetch<Asset>(`/api/v1/content/assets/${id}`),
      apiFetch<Version[]>(`/api/v1/content/assets/${id}/versions`),
      apiFetch<ReviewInfo>(`/api/v1/content/assets/${id}/reviews`),
    ]);
    setAsset(full);
    fillEditor(full);
    setVersions(versionList);
    setReviews(reviewInfo);
    await refreshList();
  }

  async function generate(topicId: string) {
    setMessage("已提交生成任务，Worker 正在检索知识库并调用 LLM…");
    try {
      await apiFetch("/api/v1/content/assets/generate", {
        method: "POST",
        body: JSON.stringify({ topic_id: topicId }),
      });
      setTab("assets");
      setPage(1);
      await refreshList();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function saveEdit() {
    if (!asset) return;
    setBusy("save");
    setSaveError("");
    setMessage("");
    const body: Record<string, unknown> = { change_note: changeNote.trim() || undefined };
    const nextOutline = splitLines(draftOutline);
    const nextKeywords = splitLines(draftKeywords);
    if (draftTitle !== asset.title) body.title = draftTitle.trim();
    if (draftBody !== asset.body) body.body = draftBody;
    if (nextOutline.join("\n") !== asset.outline.join("\n")) body.outline = nextOutline;
    if (nextKeywords.join("\n") !== asset.keywords.join("\n")) body.keywords = nextKeywords;
    if (Object.keys(body).length === 1) {
      setSaveError("没有需要保存的修改");
      setBusy("");
      return;
    }
    try {
      await apiFetch<Asset>(`/api/v1/content/assets/${asset.id}`, {
        method: "PATCH",
        body: JSON.stringify(body),
      });
      await reloadDetail(asset.id);
      setMessage("已保存为新版本，并重新执行事实核验与质量评分");
    } catch (e) {
      setSaveError((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  async function action(path: string, payload?: unknown) {
    if (!asset) return;
    setBusy(path);
    setError("");
    setMessage("");
    try {
      await apiFetch(`/api/v1/content/assets/${asset.id}${path}`, {
        method: "POST",
        body: payload ? JSON.stringify(payload) : undefined,
      });
      await reloadDetail(asset.id);
      setMessage("状态已更新");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  async function rerunFactCheck() {
    if (!asset) return;
    setBusy("fact");
    setError("");
    try {
      await apiFetch(`/api/v1/content/assets/${asset.id}/fact-check`, { method: "POST" });
      await reloadDetail(asset.id);
      setMessage("已重新核验");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  async function viewVersion(version: number) {
    if (!asset) return;
    setBusy(`view-${version}`);
    try {
      setPreview(await apiFetch<VersionDetail>(`/api/v1/content/assets/${asset.id}/versions/${version}`));
      setCompare(null);
      setCompareVersion(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  async function compareVersionWith(version: number) {
    if (!asset) return;
    setBusy(`compare-${version}`);
    try {
      const result = await apiFetch<CompareResult>(
        `/api/v1/content/assets/${asset.id}/versions/${version}/compare?against=${asset.current_version}`,
      );
      setCompare(result);
      setCompareVersion(version);
      setPreview(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  async function restoreVersion(version: number) {
    if (!window.confirm(`将 v${version} 的内容恢复为新的当前版本（需重新审核）？历史版本会保留。`)) return;
    await action(`/versions/${version}/restore`);
  }

  async function submitReview() {
    if (!asset) return;
    if (asset.fact_check_report.unverifiable_items && asset.fact_check_report.unverifiable_items.length > 0 && !reviewNote.trim()) {
      setError("存在无法核验的事实，审核通过前必须填写人工处理说明");
      return;
    }
    await action("/approve", { note: reviewNote.trim() || undefined });
  }

  async function rejectReview() {
    if (!asset) return;
    if (!reviewNote.trim()) {
      setError("驳回必须填写原因");
      return;
    }
    await action("/reject", { note: reviewNote.trim() });
  }

  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const qualityEntries = useMemo(
    () => Object.entries(asset?.quality_scores.categories || {}),
    [asset],
  );
  const unverifiable = asset?.fact_check_report.unverifiable_items || [];
  const warnings = asset?.fact_check_report.warnings || [];
  const structureIssues = (asset?.quality_scores.categories?.structure_clarity?.evidence?.reasons as string[] | undefined) || [];
  const completeness = asset?.quality_scores.categories?.completeness;
  const suggestions = useMemo(() => {
    const list: string[] = [];
    if (unverifiable.length) list.push(`修正或标注 ${unverifiable.length} 个无法核验的事实表述，并补充来源编号`);
    structureIssues.forEach((s) => list.push(`结构问题：${s}`));
    if (completeness && Number(completeness.evidence?.outline_covered || 0) < Number(completeness.evidence?.outline_total || 0)) {
      list.push(`大纲未完全覆盖（${completeness.evidence.outline_covered}/${completeness.evidence.outline_total}）`);
    }
    warnings.forEach((w) => list.push(w.message));
    return list;
  }, [unverifiable, structureIssues, completeness, warnings]);

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <h1 className="text-2xl font-bold">内容工作台</h1>
        <span className="text-xs text-slate-500">GEO 内容工厂 · 编辑 / 版本 / 审核 / 发布联动</span>
      </div>

      <div className="card flex flex-wrap gap-4 items-center">
        <select className="input max-w-sm" value={brandId} onChange={(e) => { setBrandId(e.target.value); setAsset(null); setPage(1); }}>
          {brands.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
        </select>
        <div className="flex gap-2">
          <button className={`btn-ghost ${tab === "assets" ? "bg-brand text-white" : ""}`}
            onClick={() => setTab("assets")}>内容资产（{total}）</button>
          <button className={`btn-ghost ${tab === "topics" ? "bg-brand text-white" : ""}`}
            onClick={() => setTab("topics")}>选题规划（{topics.length}）</button>
        </div>
        <button className="btn-ghost" onClick={() => refreshList()}>刷新</button>
        {running && <span className="text-xs text-amber-600">有内容正在生成，状态将自动刷新</span>}
        {message && <span className="text-sm text-slate-500">{message}</span>}
      </div>

      {error && <ErrorState message={error} onRetry={() => { setError(""); refreshList(); }} />}

      {tab === "topics" && (
        <div className="card space-y-3">
          {topics.length === 0 && <p className="text-slate-500">暂无选题，请先在内容策略中规划选题。</p>}
          {topics.map((t) => (
            <div key={t.id} className="border rounded-lg p-4 text-sm">
              <div className="flex justify-between gap-3">
                <div>
                  <div className="font-semibold">{t.title}</div>
                  <div className="mt-1 flex gap-2 flex-wrap">
                    <span className="badge bg-blue-50 text-blue-700">{TYPE_LABELS[t.content_type] || t.content_type}</span>
                    <span className="badge bg-slate-100">{t.search_intent}</span>
                    <span className="badge bg-purple-100 text-purple-700">优先级 {t.priority_score}</span>
                    {t.planned_date && <span className="badge bg-slate-100">{t.planned_date.slice(0, 10)}</span>}
                  </div>
                </div>
                <button className="btn shrink-0" disabled={!canEdit} title={!canEdit ? "无权限执行此操作" : ""} onClick={() => generate(t.id)}>生成内容</button>
              </div>
              <div className="mt-2 text-slate-600">目标问题：{t.target_question}</div>
              <div className="text-slate-500">受众：{t.target_audience}</div>
              <div className="text-slate-500">关键词：{t.keywords.join(" / ")}</div>
              <div className="text-slate-500">发布建议：{t.platform_suggestions.join("、")}</div>
            </div>
          ))}
        </div>
      )}

      {tab === "assets" && !asset && (
        <div className="space-y-4">
          <div className="card flex flex-wrap gap-2 items-center">
            <button className={`btn-ghost ${statusFilter === "" ? "bg-brand text-white" : ""}`}
              onClick={() => { setStatusFilter(""); setPage(1); }}>全部（{Object.values(counts).reduce((a, b) => a + b, 0)}）</button>
            {STATUS_FILTERS.map((s) => (
              <button key={s} className={`btn-ghost ${statusFilter === s ? "bg-brand text-white" : ""}`}
                onClick={() => { setStatusFilter(s); setPage(1); }}>{STATUS_LABEL[s]}（{counts[s] || 0}）</button>
            ))}
            <span className="ml-auto text-xs text-slate-500">共 {total} 条 · 第 {page}/{totalPages} 页</span>
          </div>

          {loading && <LoadingState label="正在加载内容资产…" />}

          {!loading && assets.length === 0 && (
            <EmptyState label={statusFilter ? `暂无「${STATUS_LABEL[statusFilter]}」状态的内容` : "暂无内容资产"}
              hint="在选题规划中选择选题生成内容，或切换品牌查看" />
          )}

          {!loading && assets.length > 0 && (
            <div className="card space-y-3">
              {assets.map((a) => {
                const gen = a.generation_meta.status || "-";
                return (
                  <button key={a.id} onClick={() => openAsset(a)}
                    className="w-full text-left border rounded-lg p-4 text-sm hover:bg-slate-50">
                    <div className="flex justify-between gap-3 flex-wrap">
                      <span className="font-semibold">{a.title}</span>
                      <span className="flex gap-2 flex-wrap">
                        <span className={`badge ${STATUS_STYLE[a.status] || "bg-slate-100"}`}>{STATUS_LABEL[a.status] || a.status}</span>
                        <span className="badge bg-slate-100">v{a.current_version}</span>
                      </span>
                    </div>
                    <div className="text-slate-500 mt-1 flex gap-2 flex-wrap">
                      <span>{TYPE_LABELS[a.content_type] || a.content_type}</span>
                      <span>· 更新 {fmtTime(a.updated_at)}</span>
                      <span>· 质量 {a.quality_scores.overall ?? "未评分"}</span>
                      <span>· 生成 {GENERATION_LABEL[gen] || gen}</span>
                    </div>
                    {gen === "failed" && (
                      <div className="text-xs text-red-600 mt-1 break-all">生成失败：{a.generation_meta.error || "未返回原因"}</div>
                    )}
                    {a.last_publish && (
                      <div className="mt-1 flex gap-2 flex-wrap items-center text-xs">
                        <span className={`badge ${PUBLISH_STATUS_STYLE[a.last_publish.publish_status] || "bg-slate-100"}`}>
                          发布：{PUBLISH_STATUS_LABEL[a.last_publish.publish_status] || a.last_publish.publish_status}
                        </span>
                        {a.last_publish.connection_name && <span className="text-slate-500">{a.last_publish.connection_name}</span>}
                        {a.last_publish.external_url && <span className="text-brand break-all">{a.last_publish.external_url}</span>}
                        {a.last_publish.needs_manual_review && <span className="text-orange-700">需人工核对站点</span>}
                      </div>
                    )}
                  </button>
                );
              })}
            </div>
          )}

          {totalPages > 1 && (
            <div className="card flex gap-2 items-center justify-center">
              <button className="btn-ghost" disabled={page <= 1} onClick={() => setPage(page - 1)}>上一页</button>
              <span className="text-sm text-slate-500">{page} / {totalPages}</span>
              <button className="btn-ghost" disabled={page >= totalPages} onClick={() => setPage(page + 1)}>下一页</button>
              <select className="input max-w-[120px]" value={pageSize} onChange={(e) => { setPageSize(Number(e.target.value)); setPage(1); }}>
                {[10, 20, 50].map((n) => <option key={n} value={n}>{n} 条/页</option>)}
              </select>
            </div>
          )}
        </div>
      )}

      {asset && (
        <div className="space-y-4">
          <div className="flex gap-2 items-center flex-wrap">
            <button className="btn-ghost" onClick={() => { setAsset(null); refreshList(); }}>← 返回列表</button>
            <span className={`badge ${STATUS_STYLE[asset.status]}`}>{STATUS_LABEL[asset.status] || asset.status}</span>
            <span className="badge bg-slate-100">当前版本 v{asset.current_version}</span>
            {asset.status === "published" && <span className="text-xs text-amber-700">已发布内容不可直接覆盖，编辑请创建新版本流程</span>}
          </div>

          <div className="card space-y-3">
            <div className="flex justify-between items-start gap-3 flex-wrap">
              <div>
                <h2 className="font-bold text-lg">{asset.title}</h2>
                <div className="text-sm text-slate-500">
                  {TYPE_LABELS[asset.content_type] || asset.content_type} · 更新 {fmtTime(asset.updated_at)}
                  {asset.generation_meta.model ? ` · 模型 ${asset.generation_meta.model}` : ""}
                </div>
              </div>
              <div className="flex gap-2 flex-wrap">
                <button className="btn-ghost" disabled={!canEdit || busy === "fact"} onClick={rerunFactCheck}>重新核验</button>
                {(asset.status === "draft" || asset.status === "rejected") && (
                  <button className="btn-ghost" disabled={!canEdit} onClick={() => action("/submit")}>提交审核</button>
                )}
                {asset.status === "reviewing" && (
                  <>
                    <button className="btn" disabled={!canReview} title={!canReview ? "无审核权限" : ""} onClick={submitReview}>批准</button>
                    <button className="btn-ghost text-red-600" disabled={!canReview} onClick={rejectReview}>驳回</button>
                  </>
                )}
                {asset.status === "approved" && (
                  <button className="btn" disabled={!canPublish} title={!canPublish ? "无发布权限" : ""} onClick={() => action("/publish")}>系统内标记发布</button>
                )}
              </div>
            </div>

            <div className="flex gap-2 flex-wrap">
              {([["edit", "编辑器"], ["quality", "质量评估"], ["versions", `版本历史（${versions.length}）`], ["review", "审核记录"], ["platforms", "平台适配"]] as const).map(([key, label]) => (
                <button key={key} className={`btn-ghost ${detailTab === key ? "bg-brand text-white" : ""}`}
                  onClick={() => setDetailTab(key)}>{label}</button>
              ))}
            </div>

            {detailTab === "platforms" && (
              <PlatformAdaptationPanel
                assetId={asset.id}
                assetStatus={asset.status}
                canEdit={canEdit}
                canReview={canReview}
                onNotify={setMessage}
              />
            )}

            {detailTab === "edit" && (
              <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
                <div className="lg:col-span-2 space-y-2">
                  <label className="label">标题</label>
                  <input className="input" value={draftTitle} disabled={asset.status === "published"}
                    onChange={(e) => setDraftTitle(e.target.value)} />
                  <label className="label">正文（Markdown）</label>
                  <textarea className="input h-96 font-mono text-xs" value={draftBody}
                    disabled={asset.status === "published"} onChange={(e) => setDraftBody(e.target.value)} />
                  <label className="label">大纲（每行一条）</label>
                  <textarea className="input h-24 text-xs" value={draftOutline}
                    disabled={asset.status === "published"} onChange={(e) => setDraftOutline(e.target.value)} />
                  <label className="label">关键词（每行一个）</label>
                  <textarea className="input h-20 text-xs" value={draftKeywords}
                    disabled={asset.status === "published"} onChange={(e) => setDraftKeywords(e.target.value)} />
                  <label className="label">变更说明</label>
                  <input className="input" value={changeNote} placeholder="例如：补充来源标注"
                    disabled={asset.status === "published"} onChange={(e) => setChangeNote(e.target.value)} />
                  {saveError && <p className="text-sm text-red-600">保存失败：{saveError}</p>}
                  <button className="btn" disabled={!canEdit || busy === "save" || asset.status === "published"}
                    title={!canEdit ? "无编辑权限" : asset.status === "published" ? "已发布内容不可直接覆盖" : ""}
                    onClick={saveEdit}>保存（生成新版本）</button>
                </div>
                <div className="space-y-2 text-sm">
                  <div>
                    <h3 className="font-semibold">目标受众</h3>
                    <p className="text-slate-600">{asset.target_audience || "未设置"}</p>
                  </div>
                  <div>
                    <h3 className="font-semibold">目标问题</h3>
                    <p className="text-slate-600">{asset.target_question || "未设置"}</p>
                  </div>
                  <div>
                    <h3 className="font-semibold">发布状态</h3>
                    <PublishPanel link={asset.last_publish} canonical={asset.canonical_url} />
                  </div>
                </div>
              </div>
            )}

            {detailTab === "quality" && (
              <div className="space-y-3 text-sm">
                <div className="flex items-center gap-4 flex-wrap">
                  <div className="border rounded-lg p-3 text-center">
                    <div className="text-2xl font-bold text-brand">{asset.quality_scores.overall ?? "未评分"}</div>
                    <div className="text-xs text-slate-500">总体质量评分</div>
                  </div>
                  <div className="text-slate-600">
                    {asset.quality_scores.overall === undefined
                      ? "该内容尚无评分结果，请先重新核验或保存内容。"
                      : `通过阈值 ${asset.quality_scores.threshold?.review_ready ?? 70} 分${(asset.quality_scores.overall || 0) >= (asset.quality_scores.threshold?.review_ready ?? 70) ? "（达标）" : "（未达标）"}`}
                  </div>
                </div>
                <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-7 gap-2">
                  {qualityEntries.map(([key, q]) => (
                    <div key={key} className="border rounded p-2 text-center" title={q.rule}>
                      <div className="font-bold text-brand">{q.score}</div>
                      <div className="text-[10px] text-slate-500">{CATEGORY_LABELS[key] || key}</div>
                    </div>
                  ))}
                </div>
                <div>
                  <h3 className="font-semibold">事实核验</h3>
                  <p className={unverifiable.length === 0 ? "text-green-600" : "text-amber-600"}>
                    {asset.fact_check_report.passed === undefined
                      ? "尚未执行事实核验"
                      : unverifiable.length === 0
                        ? "未发现未验证的高风险表述"
                        : `${unverifiable.length} 个无法核验的事实`}
                  </p>
                  <ul className="list-disc ml-5 text-xs text-slate-600 mt-1 space-y-1">
                    {unverifiable.map((item, i) => <li key={i}>{item.reason}：{item.sentence}</li>)}
                  </ul>
                </div>
                <div>
                  <h3 className="font-semibold">结构与完整性</h3>
                  {structureIssues.length === 0 && <p className="text-xs text-slate-600">未发现结构问题</p>}
                  <ul className="list-disc ml-5 text-xs text-slate-600 space-y-1">
                    {structureIssues.map((s, i) => <li key={i}>{s}</li>)}
                  </ul>
                  {completeness && (
                    <p className="text-xs text-slate-600">
                      大纲覆盖 {String(completeness.evidence.outline_covered ?? "-")}/{String(completeness.evidence.outline_total ?? "-")}，正文 {String(completeness.evidence.chars ?? "-")} 字
                    </p>
                  )}
                </div>
                <div>
                  <h3 className="font-semibold">优化建议</h3>
                  {suggestions.length === 0 ? <p className="text-xs text-slate-600">暂无优化建议</p> : (
                    <ul className="list-disc ml-5 text-xs text-slate-600 space-y-1">
                      {suggestions.map((s, i) => <li key={i}>{s}</li>)}
                    </ul>
                  )}
                </div>
                <div>
                  <h3 className="font-semibold">评分依据</h3>
                  <div className="text-xs text-slate-600 space-y-1">
                    {qualityEntries.map(([key, q]) => <p key={key}>{CATEGORY_LABELS[key] || key}：{q.rule}</p>)}
                  </div>
                </div>
              </div>
            )}

            {detailTab === "versions" && (
              <div className="space-y-3 text-sm">
                <p className="text-xs text-slate-500">历史版本只读；恢复历史内容会创建新的当前版本，不覆盖任何历史记录。</p>
                {versions.map((v) => (
                  <div key={v.id} className="border rounded-lg p-3">
                    <div className="flex justify-between gap-3 flex-wrap">
                      <div>
                        <span className="font-semibold">v{v.version}</span>
                        {v.is_current && <span className="badge bg-brand text-white ml-2">当前版本</span>}
                        <span className={`badge ml-2 ${STATUS_STYLE[v.status] || "bg-slate-100"}`}>{STATUS_LABEL[v.status] || v.status}</span>
                        <span className="text-xs text-slate-500 ml-2">{fmtTime(v.created_at)} · {v.created_by}</span>
                      </div>
                      <div className="flex gap-2">
                        <button className="btn-ghost" disabled={busy === `view-${v.version}`} onClick={() => viewVersion(v.version)}>查看</button>
                        {!v.is_current && (
                          <button className="btn-ghost" disabled={busy === `compare-${v.version}`} onClick={() => compareVersionWith(v.version)}>与当前对比</button>
                        )}
                        {!v.is_current && asset.status !== "published" && (
                          <button className="btn-ghost text-amber-700" disabled={!canEdit} onClick={() => restoreVersion(v.version)}>恢复为新版本</button>
                        )}
                      </div>
                    </div>
                    <div className="text-xs text-slate-600 mt-1">
                      变更说明：{v.change_note || "-"} · 质量 {v.quality_overall ?? "-"} · 待核实 {v.unverifiable_count ?? "-"}
                    </div>
                  </div>
                ))}
                {preview && (
                  <div className="border rounded-lg p-3 space-y-2">
                    <div className="font-semibold">v{preview.version} 只读正文</div>
                    <div className="text-xs text-slate-500">大纲：{preview.outline.join(" / ") || "-"}</div>
                    <pre className="text-xs whitespace-pre-wrap bg-slate-50 p-2 rounded max-h-80 overflow-auto">{preview.body}</pre>
                  </div>
                )}
                {compare && compareVersion !== null && (
                  <div className="border rounded-lg p-3 space-y-2">
                    <div className="font-semibold">v{compare.base_version}（当前） vs v{compare.target_version}（历史）</div>
                    <div className="text-xs text-slate-600">
                      {compare.fields.map((f) => (
                        <p key={f.field}>{f.field}：{f.changed ? "有差异" : "一致"}</p>
                      ))}
                    </div>
                    <pre className="text-xs whitespace-pre-wrap bg-slate-50 p-2 rounded max-h-80 overflow-auto">
                      {compare.body_diff.map((line, i) => (
                        <div key={i} className={line.kind === "added" ? "text-green-700" : line.kind === "removed" ? "text-red-600" : "text-slate-500"}>
                          {line.kind === "added" ? "+ " : line.kind === "removed" ? "- " : "  "}{line.text}
                        </div>
                      ))}
                    </pre>
                  </div>
                )}
              </div>
            )}

            {detailTab === "review" && (
              <div className="space-y-3 text-sm">
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div className="space-y-2">
                    <div>当前状态：<span className={`badge ${STATUS_STYLE[asset.status]}`}>{STATUS_LABEL[asset.status] || asset.status}</span></div>
                    <div className="text-slate-600">事实核验：{unverifiable.length === 0 ? "无待核实项" : `${unverifiable.length} 项待核实`}</div>
                    <div className="text-slate-600">质量评分：{asset.quality_scores.overall ?? "未评分"}</div>
                    {reviews && reviews.publish_blockers.length > 0 && (
                      <div className="text-xs text-amber-700">发布闸门未通过：{reviews.publish_blockers.join("；")}</div>
                    )}
                  </div>
                  <div className="space-y-2">
                    <label className="label">审核说明 / 驳回原因</label>
                    <textarea className="input h-24 text-sm" value={reviewNote}
                      onChange={(e) => setReviewNote(e.target.value)}
                      placeholder="驳回必须填写原因；存在待核实事实时批准需填写人工处理说明" />
                    {asset.status === "reviewing" && (
                      <div className="flex gap-2">
                        <button className="btn" disabled={!canReview} onClick={submitReview}>批准</button>
                        <button className="btn-ghost text-red-600" disabled={!canReview} onClick={rejectReview}>驳回</button>
                      </div>
                    )}
                    {asset.reviewer_note && <p className="text-xs text-slate-500">最近审核说明：{asset.reviewer_note}</p>}
                  </div>
                </div>
                <div>
                  <h3 className="font-semibold">审核记录</h3>
                  {(reviews?.entries || []).map((e) => (
                    <div key={e.version_id} className="border-b py-1 text-xs flex justify-between gap-2 flex-wrap">
                      <span>v{e.version} · {e.action} · {STATUS_LABEL[e.status] || e.status} · {e.created_by} · {fmtTime(e.created_at)}</span>
                      <span className="text-slate-500">{e.note || "-"}</span>
                    </div>
                  ))}
                  {reviews && reviews.entries.length === 0 && <p className="text-xs text-slate-500">暂无审核记录</p>}
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function PublishPanel({ link, canonical }: { link: PublishLink | null; canonical: string | null }) {
  if (!link) {
    return <p className="text-xs text-slate-500">尚未提交发布{canonical ? `（外部地址 ${canonical}）` : ""}</p>;
  }
  return (
    <div className="text-xs space-y-1">
      <span className={`badge ${PUBLISH_STATUS_STYLE[link.publish_status] || "bg-slate-100"}`}>
        {PUBLISH_STATUS_LABEL[link.publish_status] || link.publish_status}
      </span>
      <p className="text-slate-600">
        模式：{link.publish_mode === "publish" ? "正式发布" : "草稿"}
        {link.connection_name ? ` · 站点：${link.connection_name}` : ""}
        {link.site_url ? `（${link.site_url}）` : ""}
      </p>
      {link.external_url && (
        <a className="text-brand underline break-all" href={link.external_url} target="_blank" rel="noopener noreferrer">{link.external_url}</a>
      )}
      {link.last_error_code && (
        <p className="text-red-600 break-all">失败原因：{link.last_error_code} — {link.last_error_message}</p>
      )}
      {link.needs_manual_review && (
        <p className="text-orange-700">发布结果不确定：请先到站点确认是否已创建该文章，再决定是否重试（系统不会自动重复创建）。</p>
      )}
    </div>
  );
}

// Stage 17 / T4 / P3 / Phase 3B — RISK-FE-1：统一页面级访问守卫（path 与路由首段一致）。
export default function ContentPage() {
  return (
    <ProtectedRoute path="/content">
      <ContentPageContent />
    </ProtectedRoute>
  );
}
