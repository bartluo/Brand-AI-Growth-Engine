"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { apiFetch } from "@/lib/api";
import { payloadCanAction } from "@/lib/auth";

type ViewMode = "month" | "week" | "day";

type Brand = { id: string; name: string };
type Publishable = {
  content_id: string;
  title: string;
  status: string;
  current_version: number;
};
type PlatformRule = { platform: string; publish_connector: string | null };
type Variant = { variant_id: string; current_version: number; review_status: string; adapted_title: string };
type Connection = { id: string; name: string; site_url: string; status: string };
type CalendarEvent = {
  id: string;
  asset_id: string | null;
  title: string;
  platform: string;
  scheduled_at: string;
  timezone: string;
  review_status: string;
  schedule_status: string;
  publish_status: string;
  publish_mode: string;
  needs_manual_publish: boolean;
  publishing_record_id: string | null;
  external_url: string | null;
  last_error_code: string | null;
  last_error_message: string | null;
};
type ScheduleDetail = CalendarEvent & {
  content_version: number;
  publishing_connection_id: string | null;
  can_retry: boolean;
  auto_publish_supported: boolean;
  execution_attempt: number;
};
type BatchResult = {
  index: number;
  success: boolean;
  error_code: string | null;
  error_message: string | null;
  schedule?: ScheduleDetail;
};

const REVIEW_LABEL: Record<string, string> = {
  approved: "审核通过",
  reviewing: "审核中",
  draft: "草稿",
  rejected: "已驳回",
  missing: "版本缺失",
};
const SCHEDULE_LABEL: Record<string, string> = {
  scheduled: "已排期/等待执行",
  dispatching: "正在领取任务",
  publishing: "正在发布",
  published: "发布成功",
  failed: "发布失败",
  cancelled: "已取消",
  needs_review: "等待人工处理",
};
const SCHEDULE_STYLE: Record<string, string> = {
  scheduled: "bg-indigo-50 text-indigo-700",
  dispatching: "bg-sky-50 text-sky-700",
  publishing: "bg-amber-50 text-amber-700",
  published: "bg-emerald-50 text-emerald-700",
  failed: "bg-red-50 text-red-700",
  cancelled: "bg-slate-100 text-slate-500",
  needs_review: "bg-orange-50 text-orange-700",
};

function startOfDay(value: Date): Date {
  return new Date(value.getFullYear(), value.getMonth(), value.getDate());
}

function addDays(value: Date, days: number): Date {
  const next = new Date(value);
  next.setDate(next.getDate() + days);
  return next;
}

function mondayOf(value: Date): Date {
  const day = startOfDay(value);
  return addDays(day, -((day.getDay() + 6) % 7));
}

function localInput(value: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${value.getFullYear()}-${pad(value.getMonth() + 1)}-${pad(value.getDate())}T${pad(value.getHours())}:${pad(value.getMinutes())}`;
}

function sameDay(a: Date, b: Date): boolean {
  return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
}

export default function CalendarPanel() {
  const [view, setView] = useState<ViewMode>("month");
  const [cursor, setCursor] = useState(() => new Date());
  const [timezone] = useState(() => Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC");
  const [brands, setBrands] = useState<Brand[]>([]);
  const [brandId, setBrandId] = useState("");
  const [platformFilter, setPlatformFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [platforms, setPlatforms] = useState<PlatformRule[]>([]);
  const [publishable, setPublishable] = useState<Publishable[]>([]);
  const [connections, setConnections] = useState<Connection[]>([]);
  const [variantsForForm, setVariantsForForm] = useState<Variant[]>([]);
  const [events, setEvents] = useState<CalendarEvent[]>([]);
  const [selected, setSelected] = useState<CalendarEvent | null>(null);
  const [detail, setDetail] = useState<ScheduleDetail | null>(null);
  const [showCreate, setShowCreate] = useState(false);
  const [showBatch, setShowBatch] = useState(false);
  const [editId, setEditId] = useState("");
  const [editTime, setEditTime] = useState("");
  const [batchIds, setBatchIds] = useState<string[]>([]);
  const [batchResults, setBatchResults] = useState<BatchResult[]>([]);
  const [batchPlatform, setBatchPlatform] = useState("官网博客");
  const [form, setForm] = useState({
    content_id: "",
    platform: "官网博客",
    variant_id: "",
    publishing_connection_id: "",
    publish_mode: "publish",
    scheduled_at: localInput(new Date(Date.now() + 3600_000)),
  });
  const [batchForm, setBatchForm] = useState({
    start_date: localInput(new Date(Date.now() + 86400_000)).slice(0, 10),
    daily_time: "09:00",
    interval_minutes: "",
  });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const canEdit = payloadCanAction("generate_content");
  const canPublish = payloadCanAction("publish_content");

  const range = useMemo(() => {
    const anchor = startOfDay(cursor);
    if (view === "day") return { start: anchor, end: addDays(anchor, 1), days: [anchor] };
    if (view === "week") {
      const start = mondayOf(anchor);
      return { start, end: addDays(start, 7), days: Array.from({ length: 7 }, (_, i) => addDays(start, i)) };
    }
    const first = new Date(anchor.getFullYear(), anchor.getMonth(), 1);
    const last = new Date(anchor.getFullYear(), anchor.getMonth() + 1, 0);
    const start = mondayOf(first);
    const end = addDays(mondayOf(last), 7);
    const days: Date[] = [];
    for (let d = new Date(start); d < end; d = addDays(d, 1)) days.push(d);
    return { start, end, days };
  }, [cursor, view]);

  const loadMeta = useCallback(async () => {
    const [brandData, ruleData] = await Promise.all([
      apiFetch<{ items: Brand[] }>("/api/v1/brands?page_size=100"),
      apiFetch<PlatformRule[]>("/api/v1/content/platform-adaptation/platforms"),
    ]);
    setBrands(brandData.items || []);
    setPlatforms(ruleData || []);
    setBrandId((prev) => prev || brandData.items?.[0]?.id || "");
  }, []);

  const loadSources = useCallback(async (id: string) => {
    if (!id) return;
    const [items, conns] = await Promise.all([
      apiFetch<Publishable[]>(`/api/v1/publishing/content/publishable?brand_id=${id}`),
      apiFetch<{ items: Connection[] }>(`/api/v1/publishing/connections?brand_id=${id}&page_size=100`),
    ]);
    setPublishable(items);
    setConnections(conns.items.filter((c) => c.status === "active"));
    setForm((prev) => ({
      ...prev,
      content_id: prev.content_id || items[0]?.content_id || "",
      publishing_connection_id: prev.publishing_connection_id || conns.items[0]?.id || "",
    }));
  }, []);

  const loadCalendar = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const params = new URLSearchParams({
        start: range.start.toISOString(),
        end: range.end.toISOString(),
        timezone,
        status: statusFilter,
      });
      if (brandId) params.set("brand_id", brandId);
      if (platformFilter) params.set("platform", platformFilter);
      const data = await apiFetch<{ events: CalendarEvent[] }>(`/api/v1/content/calendar?${params.toString()}`);
      setEvents(data.events || []);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, [range.start.getTime(), range.end.getTime(), brandId, platformFilter, statusFilter, timezone]);

  useEffect(() => {
    loadMeta().catch((e) => setError((e as Error).message));
  }, [loadMeta]);

  useEffect(() => {
    if (brandId) loadSources(brandId).catch((e) => setError((e as Error).message));
  }, [brandId, loadSources]);

  useEffect(() => {
    void loadCalendar();
  }, [loadCalendar]);

  useEffect(() => {
    if (!form.content_id) {
      setVariantsForForm([]);
      return;
    }
    apiFetch<Variant[]>(`/api/v1/content/platform-adaptation/assets/${form.content_id}/variants`)
      .then(setVariantsForForm)
      .catch(() => setVariantsForForm([]));
  }, [form.content_id]);

  const selectedContent = publishable.find((item) => item.content_id === form.content_id);
  const isManual = form.platform !== "官网博客" || form.publish_mode === "manual";

  async function openDetail(event: CalendarEvent) {
    setSelected(event);
    setMessage("");
    try {
      setDetail(await apiFetch<ScheduleDetail>(`/api/v1/content/calendar/${event.id}`));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function createSchedule() {
    if (!form.content_id || !selectedContent) return;
    setError("");
    setMessage("");
    try {
      const variant = variantsForForm.find((v) => v.variant_id === form.variant_id);
      await apiFetch("/api/v1/content/calendar", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          content_asset_id: form.content_id,
          content_version: selectedContent.current_version,
          platform: form.platform,
          platform_variant_id: variant?.variant_id || null,
          platform_variant_version: variant?.current_version || null,
          publishing_connection_id: form.publishing_connection_id || null,
          scheduled_at: new Date(form.scheduled_at).toISOString(),
          timezone,
          publish_mode: isManual ? "manual" : form.publish_mode,
        }),
      });
      setMessage("排期已创建，Worker 将在到期后自动扫描执行。");
      setShowCreate(false);
      await loadCalendar();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function batchSchedule() {
    setError("");
    setMessage("");
    if (batchIds.length === 0) {
      setError("请至少选择一篇内容");
      return;
    }
    try {
      const fallback = new Date(`${batchForm.start_date}T${batchForm.daily_time}:00`).toISOString();
      const data = await apiFetch<{ results: BatchResult[] }>("/api/v1/content/calendar/batch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          items: batchIds.map((id) => {
            const item = publishable.find((p) => p.content_id === id)!;
            return {
              content_asset_id: id,
              content_version: item.current_version,
              platform: batchPlatform,
              publish_mode: batchPlatform === "官网博客" ? form.publish_mode : "manual",
              publishing_connection_id: batchPlatform === "官网博客" ? connections[0]?.id || null : null,
              scheduled_at: fallback,
              timezone,
            };
          }),
          start_date: batchForm.start_date,
          daily_time: batchForm.daily_time,
          interval_minutes: batchForm.interval_minutes ? Number(batchForm.interval_minutes) : null,
        }),
      });
      setBatchResults(data.results || []);
      setMessage(`批量完成：成功 ${data.results.filter((r) => r.success).length} 条，失败 ${data.results.filter((r) => !r.success).length} 条`);
      await loadCalendar();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function scheduleAction(action: "cancel" | "retry") {
    if (!detail) return;
    setError("");
    try {
      await apiFetch(`/api/v1/content/calendar/${detail.id}/${action}`, { method: "POST" });
      setMessage(action === "cancel" ? "排期已取消" : "失败排期已重新排队");
      setDetail(await apiFetch<ScheduleDetail>(`/api/v1/content/calendar/${detail.id}`));
      await loadCalendar();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function saveEdit() {
    if (!editId || !editTime) return;
    setError("");
    try {
      const updated = await apiFetch<ScheduleDetail>(`/api/v1/content/calendar/${editId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ scheduled_at: new Date(editTime).toISOString(), timezone }),
      });
      setDetail(updated);
      setEditId("");
      setMessage("排期时间已更新");
      await loadCalendar();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const title = view === "month"
    ? `${cursor.getFullYear()} 年 ${cursor.getMonth() + 1} 月`
    : view === "week"
      ? `${range.start.getMonth() + 1}/${range.start.getDate()} - ${range.end.getMonth() + 1}/${range.end.getDate() - 1}`
      : `${cursor.getFullYear()}-${cursor.getMonth() + 1}-${cursor.getDate()}`;

  function shift(delta: number) {
    const next = new Date(cursor);
    if (view === "month") next.setMonth(next.getMonth() + delta);
    else next.setDate(next.getDate() + delta * (view === "week" ? 7 : 1));
    setCursor(next);
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">内容日历</h1>
          <p className="text-xs text-slate-500">时区：{timezone} · 数据库排期为事实来源，Worker 到期自动执行 WordPress 发布</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {(["month", "week", "day"] as ViewMode[]).map((item) => (
            <button key={item} className={view === item ? "btn" : "btn-ghost"} onClick={() => setView(item)}>
              {item === "month" ? "月视图" : item === "week" ? "周视图" : "日视图"}
            </button>
          ))}
        </div>
      </div>

      <div className="panel flex flex-wrap items-center gap-3 p-3">
        <button className="btn-ghost" onClick={() => shift(-1)}>上一周期</button>
        <strong className="min-w-28 text-center">{title}</strong>
        <button className="btn-ghost" onClick={() => shift(1)}>下一周期</button>
        <button className="btn-ghost" onClick={() => setCursor(new Date())}>今天</button>
        <select className="input" value={brandId} onChange={(e) => setBrandId(e.target.value)} aria-label="品牌筛选">
          <option value="">全部可见品牌</option>
          {brands.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
        </select>
        <select className="input" value={platformFilter} onChange={(e) => setPlatformFilter(e.target.value)} aria-label="平台筛选">
          <option value="">全部平台</option>
          {platforms.map((p) => <option key={p.platform} value={p.platform}>{p.platform}</option>)}
        </select>
        <select className="input" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} aria-label="排期状态筛选">
          <option value="">全部状态</option>
          {Object.entries(SCHEDULE_LABEL).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
        <button className="btn" disabled={!canEdit} onClick={() => setShowCreate((v) => !v)}>新建排期</button>
        <button className="btn-ghost" disabled={!canEdit} onClick={() => setShowBatch((v) => !v)}>批量排期</button>
      </div>

      {error && <div className="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}</div>}
      {message && <div className="rounded border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-700">{message}</div>}

      {showCreate && (
        <div className="panel grid gap-3 p-4 md:grid-cols-2">
          <label className="text-sm">内容
            <select className="input mt-1" value={form.content_id} onChange={(e) => setForm({ ...form, content_id: e.target.value, variant_id: "" })}>
              {publishable.filter((p) => p.status === "approved").map((p) => (
                <option key={p.content_id} value={p.content_id}>{p.title}（v{p.current_version}）</option>
              ))}
            </select>
          </label>
          <label className="text-sm">平台
            <select className="input mt-1" value={form.platform} onChange={(e) => setForm({ ...form, platform: e.target.value, publish_mode: e.target.value === "官网博客" ? form.publish_mode : "manual", variant_id: "" })}>
              {platforms.map((p) => <option key={p.platform} value={p.platform}>{p.platform}</option>)}
            </select>
          </label>
          <label className="text-sm">平台版本（可选，仅已审核版本可选）
            <select className="input mt-1" value={form.variant_id} onChange={(e) => setForm({ ...form, variant_id: e.target.value })}>
              <option value="">使用原始内容版本</option>
              {variantsForForm.filter((v) => v.review_status === "approved").map((v) => (
                <option key={v.variant_id} value={v.variant_id}>{v.adapted_title}（v{v.current_version}）</option>
              ))}
            </select>
          </label>
          <label className="text-sm">WordPress 站点
            <select className="input mt-1" value={form.publishing_connection_id} onChange={(e) => setForm({ ...form, publishing_connection_id: e.target.value })} disabled={isManual}>
              <option value="">{isManual ? "人工发布平台无需站点" : "请选择站点"}</option>
              {connections.map((c) => <option key={c.id} value={c.id}>{c.name}（{c.site_url}）</option>)}
            </select>
          </label>
          <label className="text-sm">发布时间（{timezone}）
            <input className="input mt-1" type="datetime-local" value={form.scheduled_at} onChange={(e) => setForm({ ...form, scheduled_at: e.target.value })} />
          </label>
          <label className="text-sm">发布模式
            <select className="input mt-1" value={isManual ? "manual" : form.publish_mode} onChange={(e) => setForm({ ...form, publish_mode: e.target.value })} disabled={form.platform !== "官网博客"}>
              <option value="publish">正式发布</option>
              <option value="draft">仅创建草稿</option>
              <option value="manual">待人工发布</option>
            </select>
          </label>
          <div className="md:col-span-2 text-xs text-slate-500">
            {isManual
              ? "该平台未接通真实发布连接器，到期后仅标记为待人工发布，不会伪装为自动发布成功。"
              : "到期后 Worker 将二次复核审核状态并复用 WordPress 幂等发布。"}
          </div>
          <button className="btn md:col-span-2" onClick={createSchedule}>保存排期</button>
        </div>
      )}

      {showBatch && (
        <div className="panel space-y-3 p-4">
          <h2 className="font-semibold">批量排期</h2>
          <div className="grid gap-2 md:grid-cols-4">
            <label className="text-sm">平台
              <select className="input mt-1" value={batchPlatform} onChange={(e) => setBatchPlatform(e.target.value)}>
                {platforms.map((p) => <option key={p.platform} value={p.platform}>{p.platform}</option>)}
              </select>
            </label>
            <label className="text-sm">起始日期
              <input className="input mt-1" type="date" value={batchForm.start_date} onChange={(e) => setBatchForm({ ...batchForm, start_date: e.target.value })} />
            </label>
            <label className="text-sm">每日时间
              <input className="input mt-1" type="time" value={batchForm.daily_time} onChange={(e) => setBatchForm({ ...batchForm, daily_time: e.target.value })} />
            </label>
            <label className="text-sm">统一间隔（分钟，可选）
              <input className="input mt-1" type="number" min="1" value={batchForm.interval_minutes} onChange={(e) => setBatchForm({ ...batchForm, interval_minutes: e.target.value })} />
            </label>
          </div>
          <div className="max-h-40 space-y-1 overflow-auto rounded border p-2 text-sm">
            {publishable.filter((p) => p.status === "approved").map((item) => (
              <label key={item.content_id} className="flex items-center gap-2">
                <input type="checkbox" checked={batchIds.includes(item.content_id)} onChange={(e) => setBatchIds((prev) => e.target.checked ? [...prev, item.content_id] : prev.filter((id) => id !== item.content_id))} />
                {item.title}（v{item.current_version}）
              </label>
            ))}
          </div>
          <button className="btn" onClick={batchSchedule}>执行批量排期</button>
          {batchResults.length > 0 && (
            <div className="space-y-1 text-sm">
              {batchResults.map((r) => (
                <div key={r.index} className={r.success ? "text-emerald-700" : "text-red-700"}>
                  第 {r.index + 1} 条：{r.success ? `成功（${r.schedule?.title || "已创建"}）` : `${r.error_code}: ${r.error_message}`}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      <div className="panel overflow-hidden">
        {loading ? <div className="p-6 text-sm text-slate-500">正在加载日历…</div> : (
          <div className={`grid ${view === "day" ? "grid-cols-1" : "grid-cols-7"}`}>
            {range.days.map((day) => {
              const dayEvents = events.filter((e) => sameDay(new Date(e.scheduled_at), day));
              return (
                <div key={day.toISOString()} className={`min-h-32 border-b border-r p-2 ${sameDay(day, new Date()) ? "bg-blue-50/50" : ""}`}>
                  <div className="mb-1 text-xs font-semibold text-slate-500">
                    {day.getMonth() + 1}/{day.getDate()} {view === "day" ? day.toLocaleDateString() : ""}
                  </div>
                  <div className="space-y-1">
                    {dayEvents.map((event) => (
                      <button key={event.id} onClick={() => openDetail(event)}
                        className={`block w-full rounded px-2 py-1 text-left text-xs ${SCHEDULE_STYLE[event.schedule_status] || "bg-slate-100"}`}>
                        <div className="truncate font-semibold">{event.title}</div>
                        <div>{new Date(event.scheduled_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} · {event.platform}</div>
                        <div>{REVIEW_LABEL[event.review_status] || event.review_status} · {SCHEDULE_LABEL[event.schedule_status] || event.schedule_status}</div>
                        <div>{event.needs_manual_publish ? "内容准备/待人工发布" : (event.publish_status || "未执行")}</div>
                      </button>
                    ))}
                    {dayEvents.length === 0 && <div className="text-xs text-slate-300">—</div>}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {selected && detail && (
        <div className="panel space-y-2 p-4">
          <div className="flex items-start justify-between gap-3">
            <div>
              <h2 className="font-semibold">{detail.title}</h2>
              <p className="text-xs text-slate-500">原始版本 v{detail.content_version} · 计划时间 {new Date(detail.scheduled_at).toLocaleString()}（{detail.timezone}）</p>
            </div>
            <button className="btn-ghost" onClick={() => { setSelected(null); setDetail(null); }}>关闭</button>
          </div>
          <div className="grid gap-2 text-sm md:grid-cols-2">
            <div>平台：{detail.platform}</div>
            <div>审核状态：{REVIEW_LABEL[detail.review_status] || detail.review_status}</div>
            <div>排期状态：{SCHEDULE_LABEL[detail.schedule_status] || detail.schedule_status}</div>
            <div>发布状态：{detail.needs_manual_publish ? "内容准备/待人工发布" : detail.publish_status}</div>
            <div>发布能力：{detail.auto_publish_supported ? "WordPress 定时发布" : "无真实连接器，仅人工发布"}</div>
            <div>执行尝试：第 {detail.execution_attempt} 次</div>
            {detail.external_url && <div>外部链接：<a className="text-blue-600 underline" href={detail.external_url}>{detail.external_url}</a></div>}
          </div>
          {detail.last_error_message && (
            <div className="rounded border border-red-200 bg-red-50 p-2 text-sm text-red-700">
              失败原因：{detail.last_error_code} · {detail.last_error_message}
            </div>
          )}
          <div className="flex flex-wrap gap-2">
            {detail.schedule_status === "scheduled" && (
              <>
                <input className="input" type="datetime-local" value={editId === detail.id ? editTime : localInput(new Date(detail.scheduled_at))}
                  onChange={(e) => { setEditId(detail.id); setEditTime(e.target.value); }} aria-label="修改排期时间" />
                <button className="btn" disabled={!canEdit} onClick={saveEdit}>保存时间</button>
              </>
            )}
            {["scheduled", "dispatching"].includes(detail.schedule_status) && (
              <button className="btn-ghost" disabled={!canEdit} onClick={() => scheduleAction("cancel")}>取消排期</button>
            )}
            {detail.can_retry && (
              <button className="btn" disabled={!canPublish} onClick={() => scheduleAction("retry")}>重新排队</button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
