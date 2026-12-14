"use client";

// P4-M09：多平台内容适配工作台（挂在 /content 内容详情内，全部走真实 API）
import { useCallback, useEffect, useState } from "react";
import { apiFetch, apiFetchBlob } from "@/lib/api";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";

const BASE = "/api/v1/content/platform-adaptation";

type PlatformRule = {
  platform: string;
  target_length: number[];
  title_max_len: number;
  format: string;
  paragraph_max: number | null;
  needs_citations: boolean;
  needs_disclaimer: boolean;
  call_to_action: boolean;
  meta: Record<string, unknown>;
  publish_connector: string | null;
};

type RuleItem = {
  pass: boolean;
  note?: string;
  value?: number;
  min?: number;
  max?: number;
};

type RuleCheck = {
  all_passed?: boolean;
  scope?: string;
  checks?: Record<string, RuleItem>;
  failed_checks?: string[];
  disclaimer?: string | null;
};

type VariantVersion = {
  id: string;
  variant_id: string;
  asset_id: string;
  platform: string;
  version: number;
  source_version: number;
  source_title: string | null;
  adapted_title: string;
  adapted_body: string;
  adapted_summary: string | null;
  platform_meta: Record<string, unknown>;
  rule_check: RuleCheck;
  review_status: string;
  review_note: string | null;
  reviewed_by: string | null;
  reviewed_at: string | null;
  change_note: string | null;
  origin: string;
  created_by: string;
  created_at: string;
  is_current: boolean;
};

type VariantSummary = {
  variant_id: string;
  asset_id: string;
  platform: string;
  current_version: number;
  review_status: string;
  review_note: string | null;
  adapted_title: string;
  adapted_summary: string | null;
  source_version: number;
  rule_all_passed: boolean;
  rule_failed_checks: string[];
  created_at: string;
  updated_at: string;
};

type VariantDetail = {
  variant_id: string;
  asset_id: string;
  platform: string;
  current_version: number;
  review_status: string;
  current: VariantVersion;
  asset_title: string;
  asset_status: string;
  asset_version: number;
};

type LineDiff = { kind: string; text: string };
type CompareResult = {
  variant_id: string;
  base_version: number;
  target_version: number;
  fields: { field: string; base: string; target: string; changed: boolean }[];
  body_diff: LineDiff[];
  rule_check_changed: boolean;
  review_status: { base?: string | null; target?: string | null } & Record<string, unknown>;
};

const REVIEW_LABEL: Record<string, string> = {
  draft: "草稿", reviewing: "审核中", approved: "已审核通过", rejected: "已驳回",
};
const REVIEW_STYLE: Record<string, string> = {
  draft: "bg-slate-100 text-slate-700",
  reviewing: "bg-amber-100 text-amber-700",
  approved: "bg-green-100 text-green-700",
  rejected: "bg-red-100 text-red-700",
};
const FORMAT_LABEL: Record<string, string> = {
  markdown: "Markdown 导出", plain: "纯文本导出", html: "HTML 导出",
};
const EXPORTS: { format: string; label: string }[] = [
  { format: "markdown", label: "Markdown" },
  { format: "txt", label: "纯文本" },
  { format: "html", label: "HTML" },
];

function fmtTime(value: string | null): string {
  if (!value) return "-";
  return value.slice(0, 19).replace("T", " ");
}

const CHECK_LABEL: Record<string, string> = {
  title_length: "标题长度",
  body_length: "正文长度",
  paragraph_count: "段落数量",
  paragraph_length: "单段最大长度",
  has_citations: "必要引用",
  has_disclaimer: "免责声明",
  call_to_action: "行动引导",
  hashtag_count: "话题标签数量",
  xiaohongshu_tags: "小红书话题标签",
  qa_structure: "问答对结构",
  question_answer_structure: "问答结构",
};

function checkLabel(name: string): string {
  return CHECK_LABEL[name] || name;
}

function checkDetail(item: RuleItem): string {
  const parts: string[] = [];
  if (item.note) parts.push(item.note);
  if (typeof item.value === "number") {
    if (typeof item.min === "number" && typeof item.max === "number") {
      parts.push(`${item.value}/${item.min}-${item.max}`);
    } else if (typeof item.max === "number") {
      parts.push(`${item.value}/${item.max}`);
    }
  }
  return parts.join(" · ");
}

function isMissing(name: string, item: RuleItem): boolean {
  return !item.pass && (name === "has_citations" || name === "has_disclaimer");
}

export default function PlatformAdaptationPanel({
  assetId,
  assetStatus,
  canEdit,
  canReview,
  onNotify,
}: {
  assetId: string;
  assetStatus: string;
  canEdit: boolean;
  canReview: boolean;
  onNotify: (message: string) => void;
}) {
  const [rules, setRules] = useState<PlatformRule[]>([]);
  const [variants, setVariants] = useState<VariantSummary[]>([]);
  const [platform, setPlatform] = useState("");
  const [selected, setSelected] = useState<string>("");
  const [detail, setDetail] = useState<VariantDetail | null>(null);
  const [history, setHistory] = useState<VariantVersion[]>([]);
  const [compare, setCompare] = useState<CompareResult | null>(null);
  const [compareBase, setCompareBase] = useState<number | null>(null);
  const [compareTarget, setCompareTarget] = useState<number | null>(null);

  const [editTitle, setEditTitle] = useState("");
  const [editBody, setEditBody] = useState("");
  const [editSummary, setEditSummary] = useState("");
  const [changeNote, setChangeNote] = useState("");
  const [reviewNote, setReviewNote] = useState("");

  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState("");
  const [panelError, setPanelError] = useState("");
  const [busy, setBusy] = useState("");

  const approved = assetStatus === "approved";

  const fillEditor = useCallback((version: VariantVersion) => {
    setEditTitle(version.adapted_title);
    setEditBody(version.adapted_body);
    setEditSummary(version.adapted_summary || "");
    setChangeNote("");
    setReviewNote("");
  }, []);

  const loadList = useCallback(async () => {
    const rows = await apiFetch<VariantSummary[]>(`${BASE}/assets/${assetId}/variants`);
    setVariants(rows);
    return rows;
  }, [assetId]);

  const loadDetail = useCallback(async (variantId: string) => {
    setDetailLoading(true);
    try {
      const [data, hist] = await Promise.all([
        apiFetch<VariantDetail>(`${BASE}/variants/${variantId}`),
        apiFetch<VariantVersion[]>(`${BASE}/variants/${variantId}/versions`),
      ]);
      setDetail(data);
      setHistory(hist);
      fillEditor(data.current);
      setCompare(null);
      setCompareBase(null);
      setCompareTarget(null);
    } finally {
      setDetailLoading(false);
    }
  }, [fillEditor]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError("");
    Promise.all([
      apiFetch<PlatformRule[]>(`${BASE}/platforms`),
      apiFetch<VariantSummary[]>(`${BASE}/assets/${assetId}/variants`),
    ])
      .then(([ruleList, rows]) => {
        if (cancelled) return;
        setRules(ruleList);
        setVariants(rows);
        setPlatform((prev) => prev || ruleList[0]?.platform || "");
        const first = rows[0];
        if (first) {
          setSelected(first.variant_id);
          return loadDetail(first.variant_id);
        }
        setDetail(null);
        setHistory([]);
      })
      .catch((e) => { if (!cancelled) setError((e as Error).message); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [assetId, loadDetail]);

  async function generate() {
    if (!platform) {
      setPanelError("请先选择平台");
      return;
    }
    setBusy("generate");
    setPanelError("");
    try {
      const data = await apiFetch<VariantDetail>(
        `${BASE}/assets/${assetId}/variants/${encodeURIComponent(platform)}`,
        { method: "POST" },
      );
      await loadList();
      setSelected(data.variant_id);
      await loadDetail(data.variant_id);
      onNotify(`已生成「${platform}」适配版本 v${data.current_version}`);
    } catch (e) {
      setPanelError((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  async function generateBatch() {
    if (rules.length === 0) return;
    setBusy("batch");
    setPanelError("");
    try {
      const rows = await apiFetch<VariantSummary[]>(`${BASE}/assets/${assetId}/variants/batch`, {
        method: "POST",
        body: JSON.stringify({ platforms: rules.map((r) => r.platform) }),
      });
      await loadList();
      if (rows[0]) {
        setSelected(rows[0].variant_id);
        await loadDetail(rows[0].variant_id);
      }
      onNotify(`已批量生成 ${rows.length} 个平台版本`);
    } catch (e) {
      setPanelError((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  async function saveVersion() {
    if (!detail) return;
    if (!editTitle.trim() || !editBody.trim()) {
      setPanelError("标题与正文不能为空");
      return;
    }
    setBusy("save");
    setPanelError("");
    try {
      await apiFetch<VariantVersion>(`${BASE}/variants/${detail.variant_id}/versions`, {
        method: "PUT",
        body: JSON.stringify({
          base_version: detail.current_version,
          title: editTitle,
          body: editBody,
          summary: editSummary,
          change_note: changeNote.trim() || undefined,
        }),
      });
      await loadList();
      await loadDetail(detail.variant_id);
      onNotify("已保存为新的平台版本，审核状态重置为草稿");
    } catch (e) {
      setPanelError((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  async function review(action: "submit" | "approve" | "reject") {
    if (!detail) return;
    if (action !== "submit" && !reviewNote.trim()) {
      setPanelError("批准或驳回必须填写审核说明");
      return;
    }
    setBusy(action);
    setPanelError("");
    try {
      await apiFetch<VariantVersion>(`${BASE}/variants/${detail.variant_id}/reviews`, {
        method: "POST",
        body: JSON.stringify({ action, note: reviewNote.trim() || undefined }),
      });
      await loadList();
      await loadDetail(detail.variant_id);
      onNotify(`平台版本审核动作已提交：${action}`);
    } catch (e) {
      setPanelError((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  async function viewVersion(version: number) {
    if (!detail) return;
    setBusy(`view-${version}`);
    setPanelError("");
    try {
      const snapshot = await apiFetch<VariantVersion>(
        `${BASE}/variants/${detail.variant_id}/versions/${version}`,
      );
      fillEditor(snapshot);
      setChangeNote("");
      setDetail({ ...detail, current: snapshot });
    } catch (e) {
      setPanelError((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  async function runCompare() {
    if (!detail || !compareBase || !compareTarget) {
      setPanelError("请选择两个要对比的版本");
      return;
    }
    setBusy("compare");
    setPanelError("");
    try {
      const params = new URLSearchParams({
        base: String(compareBase), target: String(compareTarget),
      });
      setCompare(await apiFetch<CompareResult>(
        `${BASE}/variants/${detail.variant_id}/compare?${params.toString()}`,
      ));
    } catch (e) {
      setPanelError((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  async function exportVersion(format: string) {
    if (!detail) return;
    setBusy(`export-${format}`);
    setPanelError("");
    try {
      const params = new URLSearchParams({ format, version: String(detail.current.version) });
      const { blob, filename } = await apiFetchBlob(
        `${BASE}/variants/${detail.variant_id}/export?${params.toString()}`,
      );
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      onNotify(`已导出 ${filename}`);
    } catch (e) {
      setPanelError((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  async function copyBody() {
    if (!detail) return;
    try {
      await navigator.clipboard.writeText(detail.current.adapted_body);
      onNotify("平台正文已复制到剪贴板");
    } catch {
      setPanelError("复制失败：浏览器未授予剪贴板权限");
    }
  }

  if (loading) return <LoadingState label="正在加载平台适配规则与版本…" />;
  if (error) {
    return <ErrorState message={error} onRetry={() => window.location.reload()} />;
  }

  const rule = detail?.current.rule_check || {};
  const checks = rule.checks || [];
  const platformRule = rules.find((r) => r.platform === detail?.platform) || null;
  const reviewStatus = detail?.review_status || "draft";
  const canSubmitReview = reviewStatus === "draft" || reviewStatus === "rejected";
  const canDecide = reviewStatus === "reviewing";

  return (
    <div className="space-y-4 text-sm">
      {!approved && (
        <p className="text-xs text-amber-700">
          原始内容状态为「{assetStatus}」，只有已批准的内容才能生成平台适配版本。
        </p>
      )}
      {panelError && <p className="text-sm text-red-600">操作失败：{panelError}</p>}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        {/* 平台选择 + 版本列表 */}
        <div className="space-y-3">
          <div className="border rounded-lg p-3 space-y-2">
            <h3 className="font-semibold">平台选择</h3>
            <select className="input" aria-label="选择平台" value={platform} onChange={(e) => setPlatform(e.target.value)}>
              {rules.map((r) => (
                <option key={r.platform} value={r.platform}>
                  {r.platform}（{FORMAT_LABEL[r.format] || r.format}）
                </option>
              ))}
            </select>
            <div className="flex gap-2 flex-wrap">
              <button className="btn" disabled={!canEdit || !approved || busy === "generate"}
                title={!canEdit ? "无编辑权限" : !approved ? "原始内容未批准" : ""}
                onClick={generate}>{busy === "generate" ? "生成中…" : "生成适配版本"}</button>
              <button className="btn-ghost" disabled={!canEdit || !approved || busy === "batch"}
                onClick={generateBatch}>{busy === "batch" ? "批量生成中…" : "批量生成全部平台"}</button>
            </div>
            <p className="text-[11px] text-slate-500">
              规则适配仅代表格式规范检查，不代表事实准确或人工审核通过。
            </p>
          </div>

          <div className="border rounded-lg p-3 space-y-2">
            <h3 className="font-semibold">平台版本（{variants.length}）</h3>
            {variants.length === 0 && (
              <EmptyState label="暂无平台版本" hint="选择平台后生成适配版本" />
            )}
            {variants.map((v) => (
              <button key={v.variant_id}
                className={`w-full text-left border rounded p-2 hover:bg-slate-50 ${selected === v.variant_id ? "border-brand" : ""}`}
                onClick={() => { setSelected(v.variant_id); loadDetail(v.variant_id).catch((e) => setPanelError((e as Error).message)); }}>
                <div className="flex justify-between gap-2 flex-wrap">
                  <span className="font-medium">{v.platform}</span>
                  <span className="flex gap-1">
                    <span className={`badge ${REVIEW_STYLE[v.review_status] || "bg-slate-100"}`}>
                      {REVIEW_LABEL[v.review_status] || v.review_status}
                    </span>
                    <span className="badge bg-slate-100">v{v.current_version}</span>
                  </span>
                </div>
                <div className="text-[11px] text-slate-500 truncate">{v.adapted_title}</div>
                <div className="text-[11px] text-slate-500">
                  来源内容 v{v.source_version} · 规则
                  <span className={v.rule_all_passed ? "text-green-700" : "text-amber-700"}>
                    {v.rule_all_passed ? "全部通过" : `未通过 ${v.rule_failed_checks.length} 项`}
                  </span>
                  {v.platform === "官网博客" && <span className="ml-1 text-slate-500">· 可走 WordPress 发布</span>}
                </div>
              </button>
            ))}
          </div>
        </div>

        {/* 预览 / 编辑器 */}
        <div className="lg:col-span-2 space-y-3">
          {!detail && !detailLoading && (
            <EmptyState label="尚未选择平台版本" hint="在左侧生成或选择平台版本后即可预览与编辑" />
          )}
          {detailLoading && <LoadingState label="正在加载平台版本…" />}
          {detail && !detailLoading && (
            <>
              <div className="border rounded-lg p-3 space-y-2">
                <div className="flex justify-between gap-2 flex-wrap items-center">
                  <div>
                    <span className="font-semibold">{detail.platform}</span>
                    <span className={`badge ml-2 ${REVIEW_STYLE[reviewStatus] || "bg-slate-100"}`}>
                      {REVIEW_LABEL[reviewStatus] || reviewStatus}
                    </span>
                    <span className="badge bg-slate-100 ml-2">v{detail.current.version}</span>
                    {detail.current.is_current && <span className="text-[11px] text-slate-500 ml-2">当前版本</span>}
                    {!detail.current.is_current && <span className="text-[11px] text-amber-700 ml-2">历史版本（只读）</span>}
                  </div>
                  <span className="text-[11px] text-slate-500">
                    来源内容 v{detail.current.source_version} · 原始内容 {detail.asset_status}
                  </span>
                </div>
                <div className="flex gap-2 flex-wrap">
                  {EXPORTS.map((e) => (
                    <button key={e.format} className="btn-ghost" disabled={busy === `export-${e.format}`}
                      onClick={() => exportVersion(e.format)}>导出 {e.label}</button>
                  ))}
                  <button className="btn-ghost" onClick={copyBody}>复制正文</button>
                  {detail.platform === "官网博客" && (
                    <span className="text-[11px] text-slate-500 self-center">
                      WordPress 正式发布请在内容发布流程中执行（需原内容与平台版本均已审核）
                    </span>
                  )}
                </div>
              </div>

              <div className="border rounded-lg p-3 space-y-2">
                <label className="label">平台标题</label>
                <input className="input" value={editTitle} disabled={!canEdit}
                  onChange={(e) => setEditTitle(e.target.value)} />
                <label className="label">平台正文</label>
                <textarea className="input h-72 font-mono text-xs" value={editBody} disabled={!canEdit}
                  onChange={(e) => setEditBody(e.target.value)} />
                <label className="label">平台摘要</label>
                <textarea className="input h-20 text-xs" value={editSummary} disabled={!canEdit}
                  onChange={(e) => setEditSummary(e.target.value)} />
                <label className="label">变更说明</label>
                <input className="input" value={changeNote} placeholder="例如：压缩正文至平台上限"
                  disabled={!canEdit} onChange={(e) => setChangeNote(e.target.value)} />
                <button className="btn" disabled={!canEdit || busy === "save"} onClick={saveVersion}>
                  {busy === "save" ? "保存中…" : "保存为新平台版本（重置为草稿）"}
                </button>
              </div>

              {/* 规则检查 */}
              <div className="border rounded-lg p-3 space-y-2">
                <div className="flex justify-between gap-2 flex-wrap items-center">
                  <h3 className="font-semibold">规则检查</h3>
                  <span className={`badge ${rule.all_passed ? "bg-green-100 text-green-700" : "bg-amber-100 text-amber-700"}`}>
                    {rule.all_passed ? "格式规则全部通过" : `未通过 ${(rule.failed_checks || []).length} 项`}
                  </span>
                </div>
                {platformRule && (
                  <p className="text-[11px] text-slate-500">
                    标题上限 {platformRule.title_max_len} · 正文目标 {platformRule.target_length[0]}–{platformRule.target_length[1]} 字
                    · 段落上限 {platformRule.paragraph_max ?? "无"} · 格式 {FORMAT_LABEL[platformRule.format] || platformRule.format}
                    · 必要引用 {platformRule.needs_citations ? "需要" : "不需要"}
                    · 免责声明 {platformRule.needs_disclaimer ? "需要" : "不需要"}
                  </p>
                )}
                <div className="space-y-1">
                  {Object.entries(checks).map(([name, item]) => (
                    <div key={name} className="flex gap-2 items-start text-xs">
                      <span className={item.pass ? "text-green-700" : isMissing(name, item) ? "text-red-600" : "text-amber-700"}>
                        {item.pass ? "✓" : isMissing(name, item) ? "缺失" : "✗"}
                      </span>
                      <span className="font-medium">{checkLabel(name)}</span>
                      <span className="text-slate-500">{checkDetail(item)}</span>
                    </div>
                  ))}
                  {Object.keys(checks).length === 0 && <p className="text-xs text-slate-500">暂无规则检查结果</p>}
                </div>
                {rule.disclaimer && (
                  <p className="text-[11px] text-slate-500">{rule.disclaimer}</p>
                )}
              </div>

              {/* 审核 */}
              <div className="border rounded-lg p-3 space-y-2">
                <h3 className="font-semibold">平台版本审核</h3>
                <p className="text-xs text-slate-600">
                  当前状态：{REVIEW_LABEL[reviewStatus] || reviewStatus}
                  {detail.current.reviewed_by ? ` · 最近审核人 ${detail.current.reviewed_by} · ${fmtTime(detail.current.reviewed_at)}` : ""}
                </p>
                {detail.current.review_note && (
                  <p className="text-xs text-slate-500">审核说明：{detail.current.review_note}</p>
                )}
                <textarea className="input h-20 text-xs" value={reviewNote} onChange={(e) => setReviewNote(e.target.value)}
                  placeholder="提交审核可选；批准/驳回必须填写说明；规则未通过时批准需注明「例外」原因" />
                <div className="flex gap-2 flex-wrap">
                  {canSubmitReview && (
                    <button className="btn-ghost" disabled={!canEdit || busy === "submit"} onClick={() => review("submit")}>提交审核</button>
                  )}
                  {canDecide && (
                    <>
                      <button className="btn" disabled={!canReview || busy === "approve"}
                        title={!canReview ? "无审核权限" : ""} onClick={() => review("approve")}>批准</button>
                      <button className="btn-ghost text-red-600" disabled={!canReview || busy === "reject"}
                        title={!canReview ? "无审核权限" : ""} onClick={() => review("reject")}>驳回</button>
                    </>
                  )}
                  {reviewStatus === "approved" && <span className="text-xs text-green-700">已通过人工审核，可进入发布流程</span>}
                </div>
              </div>

              {/* 历史与对比 */}
              <div className="border rounded-lg p-3 space-y-2">
                <h3 className="font-semibold">版本历史（{history.length}）</h3>
                <p className="text-[11px] text-slate-500">历史版本只读；每次保存都会生成新的平台版本。</p>
                {history.map((h) => (
                  <div key={h.id} className="border-b py-1 flex justify-between gap-2 flex-wrap text-xs">
                    <span>
                      v{h.version} · {h.origin === "edited" ? "人工编辑" : "规则生成"} · 来源内容 v{h.source_version} ·
                      <span className={`badge ml-1 ${REVIEW_STYLE[h.review_status] || "bg-slate-100"}`}>
                        {REVIEW_LABEL[h.review_status] || h.review_status}
                      </span>
                      <span className="text-slate-500 ml-1">{fmtTime(h.created_at)} · {h.created_by}</span>
                    </span>
                    <span className="flex gap-2">
                      <button className="btn-ghost" disabled={busy === `view-${h.version}`} onClick={() => viewVersion(h.version)}>查看</button>
                      <button className="btn-ghost" onClick={() => setCompareBase(h.version)}>设为对比基准</button>
                      <button className="btn-ghost" onClick={() => setCompareTarget(h.version)}>设为对比目标</button>
                    </span>
                  </div>
                ))}
                <div className="flex gap-2 items-center flex-wrap text-xs">
                  <span>基准 v{compareBase ?? "-"} vs 目标 v{compareTarget ?? "-"}</span>
                  <button className="btn-ghost" disabled={busy === "compare"} onClick={runCompare}>对比版本</button>
                </div>
                {compare && (
                  <div className="border rounded p-2 space-y-1">
                    <div className="text-xs font-semibold">v{compare.base_version} → v{compare.target_version}</div>
                    {compare.fields.map((f) => (
                      <p key={f.field} className="text-xs text-slate-600">{f.field}：{f.changed ? "有差异" : "一致"}</p>
                    ))}
                    <p className="text-xs text-slate-600">规则检查：{compare.rule_check_changed ? "有变化" : "无变化"}</p>
                    <p className="text-xs text-slate-600">
                      审核状态：{REVIEW_LABEL[compare.review_status.base || ""] || compare.review_status.base || "-"}
                      → {REVIEW_LABEL[compare.review_status.target || ""] || compare.review_status.target || "-"}
                    </p>
                    <pre className="text-xs whitespace-pre-wrap bg-slate-50 p-2 rounded max-h-72 overflow-auto">
                      {compare.body_diff.map((line, i) => (
                        <div key={i} className={line.kind === "added" ? "text-green-700" : line.kind === "removed" ? "text-red-600" : "text-slate-500"}>
                          {line.kind === "added" ? "+ " : line.kind === "removed" ? "- " : "  "}{line.text}
                        </div>
                      ))}
                    </pre>
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
