"use client";

import { useCallback, useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";
import { payloadCanAction } from "@/lib/auth";
import ProtectedRoute from "@/components/protected-route";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";

type Brand = { id: string; name: string };

type Connection = {
  id: string;
  brand_id: string;
  platform: string;
  name: string;
  site_url: string;
  username: string;
  status: string;
  last_test_status: string;
  last_test_at: string | null;
  last_test_error: string | null;
  default_publish_mode: string;
  credential_configured: boolean;
  credential_fingerprint: string | null;
  created_at: string;
};

type Publishable = {
  content_id: string;
  title: string;
  status: string;
  current_version: number;
  updated_at: string | null;
  last_publish_status: string | null;
  last_external_url: string | null;
};

type PublishRecord = {
  id: string;
  content_asset_id: string | null;
  content_title: string | null;
  publishing_connection_id: string | null;
  connection_name: string | null;
  connection_site_url: string | null;
  platform: string;
  publish_mode: string;
  external_post_id: string | null;
  external_url: string | null;
  publish_status: string;
  published_at: string | null;
  last_error_code: string | null;
  last_error_message: string | null;
  attempts: number;
  created_at: string;
};

const STATUS_STYLE: Record<string, string> = {
  pending: "bg-slate-100 text-slate-700",
  publishing: "bg-amber-100 text-amber-700",
  published: "bg-green-100 text-green-700",
  draft_created: "bg-blue-100 text-blue-700",
  unknown: "bg-orange-100 text-orange-700",
  failed: "bg-red-100 text-red-700",
};
const STATUS_LABEL: Record<string, string> = {
  pending: "排队中",
  publishing: "发布中",
  published: "已发布",
  draft_created: "已建草稿",
  unknown: "结果不确定",
  failed: "失败",
};

const emptyForm = {
  name: "",
  site_url: "",
  username: "",
  application_password: "",
  default_publish_mode: "draft",
};

function PublishingPageContent() {
  const [brands, setBrands] = useState<Brand[]>([]);
  const [brandId, setBrandId] = useState("");
  const [tab, setTab] = useState<"sites" | "publish" | "records">("sites");
  const [connections, setConnections] = useState<Connection[]>([]);
  const [records, setRecords] = useState<PublishRecord[]>([]);
  const [publishable, setPublishable] = useState<Publishable[]>([]);
  const [form, setForm] = useState({ ...emptyForm });
  const [editingId, setEditingId] = useState("");
  const [selectedContent, setSelectedContent] = useState("");
  const [selectedConnection, setSelectedConnection] = useState("");
  const [publishMode, setPublishMode] = useState<"draft" | "publish">("draft");
  const [confirmed, setConfirmed] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");

  const canPublish = payloadCanAction("publish_content");

  const loadConnections = useCallback(async (id: string) => {
    const data = await apiFetch<{ items: Connection[] }>(
      `/api/v1/publishing/connections?brand_id=${id}&page_size=100`,
    );
    setConnections(data.items);
    setSelectedConnection((prev) => prev || data.items[0]?.id || "");
  }, []);

  const loadRecords = useCallback(async (id: string) => {
    const data = await apiFetch<{ items: PublishRecord[] }>(
      `/api/v1/publishing/records?brand_id=${id}&page_size=50`,
    );
    setRecords(data.items);
  }, []);

  const loadPublishable = useCallback(async (id: string) => {
    setPublishable(await apiFetch<Publishable[]>(`/api/v1/publishing/content/publishable?brand_id=${id}`));
  }, []);

  const loadAll = useCallback(async (id: string) => {
    setLoading(true);
    setError("");
    try {
      await Promise.all([loadConnections(id), loadRecords(id), loadPublishable(id)]);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, [loadConnections, loadPublishable, loadRecords]);

  useEffect(() => {
    apiFetch<{ items: Brand[] }>("/api/v1/brands?page_size=100")
      .then((data) => {
        setBrands(data.items);
        if (data.items[0]) setBrandId(data.items[0].id);
        else setLoading(false);
      })
      .catch((e) => {
        setError((e as Error).message);
        setLoading(false);
      });
  }, []);

  useEffect(() => {
    if (!brandId) return;
    loadAll(brandId);
    // 发布是异步任务：轮询记录与可发布列表，刷新页面后仍可从服务端恢复状态
    const timer = setInterval(() => {
      loadRecords(brandId).catch(() => undefined);
      loadPublishable(brandId).catch(() => undefined);
    }, 5000);
    return () => clearInterval(timer);
  }, [brandId, loadAll, loadPublishable, loadRecords]);

  async function submitSite(e: React.FormEvent) {
    e.preventDefault();
    setBusy("site");
    setMessage("");
    try {
      if (editingId) {
        const body: Record<string, unknown> = {
          name: form.name,
          site_url: form.site_url,
          username: form.username,
          default_publish_mode: form.default_publish_mode,
        };
        if (form.application_password) body.application_password = form.application_password;
        await apiFetch(`/api/v1/publishing/connections/${editingId}`, {
          method: "PATCH",
          body: JSON.stringify(body),
        });
        setMessage("站点已更新");
      } else {
        await apiFetch("/api/v1/publishing/connections", {
          method: "POST",
          body: JSON.stringify({ brand_id: brandId, ...form }),
        });
        setMessage("站点已添加，请测试连接");
      }
      setForm({ ...emptyForm });
      setEditingId("");
      await loadConnections(brandId);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy("");
    }
  }

  async function testConnection(id: string) {
    setBusy(`test-${id}`);
    setMessage("");
    try {
      const result = await apiFetch<{ ok: boolean; message: string; site_user: string | null }>(
        `/api/v1/publishing/connections/${id}/test`,
        { method: "POST" },
      );
      setMessage(result.ok ? `连接成功（站点用户：${result.site_user || "-"}）` : `连接失败：${result.message}`);
      await loadConnections(brandId);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy("");
    }
  }

  async function toggleConnection(item: Connection) {
    setBusy(`status-${item.id}`);
    try {
      await apiFetch(`/api/v1/publishing/connections/${item.id}`, {
        method: "PATCH",
        body: JSON.stringify({ status: item.status === "active" ? "disabled" : "active" }),
      });
      await loadConnections(brandId);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy("");
    }
  }

  async function removeConnection(item: Connection) {
    if (!window.confirm(`确认删除站点「${item.name}」？历史发布记录会保留。`)) return;
    setBusy(`delete-${item.id}`);
    try {
      await apiFetch(`/api/v1/publishing/connections/${item.id}`, { method: "DELETE" });
      setMessage("站点已删除（历史发布记录保留）");
      await loadConnections(brandId);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy("");
    }
  }

  function startEdit(item: Connection) {
    setEditingId(item.id);
    setForm({
      name: item.name,
      site_url: item.site_url,
      username: item.username,
      application_password: "",
      default_publish_mode: item.default_publish_mode,
    });
  }

  async function publish(contentId: string) {
    if (!selectedConnection) {
      setError("请先选择 WordPress 站点");
      return;
    }
    if (publishMode === "publish" && !confirmed) {
      setError("正式发布前请勾选风险确认");
      return;
    }
    setBusy(`publish-${contentId}`);
    setMessage("发布任务已提交，Worker 正在处理…");
    try {
      await apiFetch(`/api/v1/publishing/content/${contentId}`, {
        method: "POST",
        body: JSON.stringify({
          publishing_connection_id: selectedConnection,
          publish_mode: publishMode,
        }),
      });
      await Promise.all([loadRecords(brandId), loadPublishable(brandId)]);
      setTab("records");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy("");
      setConfirmed(false);
    }
  }

  async function retry(recordId: string) {
    setBusy(`retry-${recordId}`);
    try {
      await apiFetch(`/api/v1/publishing/records/${recordId}/retry`, { method: "POST" });
      setMessage("已提交重试任务");
      await loadRecords(brandId);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy("");
    }
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">WordPress 发布管理</h1>

      <div className="card flex flex-wrap gap-4 items-center">
        <select className="input max-w-sm" value={brandId} onChange={(e) => setBrandId(e.target.value)}>
          {brands.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
        </select>
        <div className="flex gap-2">
          <button className={`btn-ghost ${tab === "sites" ? "bg-brand text-white" : ""}`}
            onClick={() => setTab("sites")}>站点管理（{connections.length}）</button>
          <button className={`btn-ghost ${tab === "publish" ? "bg-brand text-white" : ""}`}
            onClick={() => setTab("publish")}>内容发布（{publishable.length}）</button>
          <button className={`btn-ghost ${tab === "records" ? "bg-brand text-white" : ""}`}
            onClick={() => setTab("records")}>发布记录（{records.length}）</button>
        </div>
        {message && <span className="text-sm text-slate-500">{message}</span>}
      </div>

      {error && <ErrorState message={error} onRetry={() => { setError(""); if (brandId) loadAll(brandId); }} />}

      {loading && <LoadingState label="正在加载发布配置…" />}

      {!loading && tab === "sites" && (
        <div className="space-y-4">
          <form className="card space-y-3" onSubmit={submitSite}>
            <div className="font-semibold">{editingId ? "编辑站点" : "新增 WordPress 站点"}</div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <input className="input" placeholder="站点名称（如：品牌官网）" required
                value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
              <input className="input" placeholder="站点地址 https://example.com" required
                value={form.site_url} onChange={(e) => setForm({ ...form, site_url: e.target.value })} />
              <input className="input" placeholder="WordPress 用户名" required
                value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} />
              <input className="input" type="password" autoComplete="new-password"
                placeholder={editingId ? "应用密码（留空表示不修改）" : "WordPress 应用密码"}
                required={!editingId}
                value={form.application_password}
                onChange={(e) => setForm({ ...form, application_password: e.target.value })} />
              <select className="input" value={form.default_publish_mode}
                onChange={(e) => setForm({ ...form, default_publish_mode: e.target.value })}>
                <option value="draft">默认先存草稿</option>
                <option value="publish">默认正式发布</option>
              </select>
            </div>
            <p className="text-xs text-slate-500">
              应用密码只在提交时使用，服务端加密保存，前端与日志均不会回显。
            </p>
            <div className="flex gap-2">
              <button className="btn" type="submit" disabled={!canPublish || busy === "site"}>
                {editingId ? "保存修改" : "添加站点"}
              </button>
              {editingId && (
                <button className="btn-ghost" type="button"
                  onClick={() => { setEditingId(""); setForm({ ...emptyForm }); }}>取消编辑</button>
              )}
            </div>
          </form>

          {connections.length === 0 ? (
            <EmptyState label="尚未配置 WordPress 站点" hint="添加站点后即可测试连接并发布已审批内容" />
          ) : (
            <div className="card space-y-3">
              {connections.map((item) => (
                <div key={item.id} className="border rounded-lg p-4 text-sm space-y-2">
                  <div className="flex justify-between gap-3 flex-wrap">
                    <div>
                      <div className="font-semibold">{item.name}</div>
                      <div className="text-slate-500 break-all">{item.site_url}</div>
                      <div className="mt-1 flex gap-2 flex-wrap">
                        <span className={`badge ${item.status === "active" ? "bg-green-100 text-green-700" : "bg-slate-200 text-slate-600"}`}>
                          {item.status === "active" ? "已启用" : "已禁用"}
                        </span>
                        <span className="badge bg-slate-100">
                          凭证：{item.credential_configured ? "已配置" : "未配置"}
                        </span>
                        <span className="badge bg-slate-100">
                          连接测试：{item.last_test_status === "ok" ? "成功" : item.last_test_status === "failed" ? "失败" : "未测试"}
                        </span>
                        <span className="badge bg-slate-100">
                          默认：{item.default_publish_mode === "publish" ? "正式发布" : "先存草稿"}
                        </span>
                      </div>
                      {item.last_test_error && (
                        <div className="text-xs text-red-600 break-all">最近错误：{item.last_test_error}</div>
                      )}
                    </div>
                    <div className="flex gap-2 shrink-0">
                      <button className="btn-ghost" disabled={!canPublish || busy === `test-${item.id}`}
                        onClick={() => testConnection(item.id)}>测试连接</button>
                      <button className="btn-ghost" disabled={!canPublish} onClick={() => startEdit(item)}>编辑</button>
                      <button className="btn-ghost" disabled={!canPublish || busy === `status-${item.id}`}
                        onClick={() => toggleConnection(item)}>
                        {item.status === "active" ? "禁用" : "启用"}
                      </button>
                      <button className="btn-ghost text-red-600" disabled={!canPublish || busy === `delete-${item.id}`}
                        onClick={() => removeConnection(item)}>删除</button>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {!loading && tab === "publish" && (
        <div className="space-y-4">
          <div className="card space-y-3">
            <div className="font-semibold">发布选项</div>
            <div className="flex flex-wrap gap-3 items-center">
              <select className="input max-w-sm" value={selectedConnection}
                onChange={(e) => setSelectedConnection(e.target.value)}>
                <option value="">选择 WordPress 站点</option>
                {connections.filter((c) => c.status === "active").map((c) => (
                  <option key={c.id} value={c.id}>{c.name}（{c.site_url}）</option>
                ))}
              </select>
              <select className="input max-w-xs" value={publishMode}
                onChange={(e) => setPublishMode(e.target.value as "draft" | "publish")}>
                <option value="draft">先创建 WordPress 草稿</option>
                <option value="publish">正式发布（对外可见）</option>
              </select>
            </div>
            {publishMode === "publish" && (
              <div className="border border-amber-300 bg-amber-50 rounded-lg p-3 text-sm text-amber-800 space-y-2">
                <div className="font-semibold">正式发布风险提示</div>
                <p>
                  正式发布后文章将立即对搜索引擎与访客公开，并写入品牌官网。请确认内容已通过审批、
                  事实核验无误、站点正确。发布结果不确定时系统不会自动重复创建文章。
                </p>
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
                  我确认以上风险，按当前内容版本正式发布
                </label>
              </div>
            )}
          </div>

          {publishable.length === 0 ? (
            <EmptyState label="暂无可发布内容" hint="内容需在内容工厂通过审批后才会出现在这里" />
          ) : (
            <div className="card space-y-3">
              {publishable.map((item) => (
                <div key={item.content_id} className="border rounded-lg p-4 text-sm">
                  <div className="flex justify-between gap-3 flex-wrap">
                    <div>
                      <div className="font-semibold">{item.title}</div>
                      <div className="mt-1 flex gap-2 flex-wrap">
                        <span className="badge bg-blue-100 text-blue-700">已审批</span>
                        <span className="badge bg-slate-100">版本 v{item.current_version}</span>
                        {item.last_publish_status && (
                          <span className={`badge ${STATUS_STYLE[item.last_publish_status] || "bg-slate-100"}`}>
                            最近：{STATUS_LABEL[item.last_publish_status] || item.last_publish_status}
                          </span>
                        )}
                      </div>
                      {item.last_external_url && (
                        <a className="text-xs text-brand underline break-all" href={item.last_external_url}
                          target="_blank" rel="noopener noreferrer">查看已发布文章</a>
                      )}
                    </div>
                    <button className="btn shrink-0"
                      disabled={!canPublish || !selectedConnection || busy === `publish-${item.content_id}`}
                      title={!canPublish ? "无发布权限" : ""}
                      onClick={() => publish(item.content_id)}>
                      发起发布
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {!loading && tab === "records" && (
        records.length === 0 ? (
          <EmptyState label="暂无发布记录" hint="发起发布后任务进度会显示在这里" />
        ) : (
          <div className="card space-y-3">
            {records.map((item) => (
              <div key={item.id} className="border rounded-lg p-4 text-sm space-y-1">
                <div className="flex justify-between gap-3 flex-wrap">
                  <div>
                    <div className="font-semibold">{item.content_title || "（内容已删除）"}</div>
                    <div className="text-slate-500">
                      站点：{item.connection_name || "（站点已删除）"}
                      {item.connection_site_url ? `（${item.connection_site_url}）` : ""}
                    </div>
                    <div className="mt-1 flex gap-2 flex-wrap">
                      <span className={`badge ${STATUS_STYLE[item.publish_status] || "bg-slate-100"}`}>
                        {STATUS_LABEL[item.publish_status] || item.publish_status}
                      </span>
                      <span className="badge bg-slate-100">
                        {item.publish_mode === "publish" ? "正式发布" : "草稿"}
                      </span>
                      <span className="badge bg-slate-100">尝试 {item.attempts} 次</span>
                      <span className="badge bg-slate-100">{item.created_at.slice(0, 19).replace("T", " ")}</span>
                    </div>
                    {item.external_url && (
                      <a className="text-brand underline break-all" href={item.external_url}
                        target="_blank" rel="noopener noreferrer">
                        {item.external_url}
                      </a>
                    )}
                    {(item.last_error_code || item.last_error_message) && (
                      <div className="text-xs text-red-600 break-all">
                        失败原因：{item.last_error_code} — {item.last_error_message}
                      </div>
                    )}
                  </div>
                  <div className="shrink-0">
                    {item.publish_status === "failed" && (
                      <button className="btn-ghost" disabled={!canPublish || busy === `retry-${item.id}`}
                        onClick={() => retry(item.id)}>安全重试</button>
                    )}
                    {item.publish_status === "unknown" && (
                      <span className="text-xs text-orange-700">请先到站点确认是否已创建，再决定是否重试</span>
                    )}
                  </div>
                </div>
              </div>
            ))}
          </div>
        )
      )}
    </div>
  );
}

export default function PublishingPage() {
  return (
    <ProtectedRoute path="publishing">
      <PublishingPageContent />
    </ProtectedRoute>
  );
}
