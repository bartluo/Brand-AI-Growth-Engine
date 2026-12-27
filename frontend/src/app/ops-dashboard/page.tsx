"use client";

// P4-M35：生产运维工作台（服务健康 / Worker / 队列 / n8n / 迁移版本 / 备份 /
//         安全事件 / 系统任务 / 外部连接器）。
// 全部数据来自真实 API（/api/v1/ops/status、/api/v1/ops/backups、
// /api/v1/ops/alerts、/api/v1/ops/system-tasks），无 Mock。
// 管理接口由后端 super_admin 权限 + 审计二次校验，前端仅展示。

import { useCallback, useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";
import { LoadingState, ErrorState, EmptyState, MetricCard } from "@/components/states";

type Metrics = {
  timestamp?: string;
  app_env?: string;
  postgres?: Record<string, unknown>;
  redis?: Record<string, unknown>;
  queue?: Record<string, unknown>;
  workers?: Record<string, unknown>;
  security?: Record<string, unknown>;
  backup?: Record<string, unknown>;
};

type Status = {
  app_env?: string;
  n8n_configured?: boolean;
  n8n_api_url?: string | null;
  metrics?: Metrics;
};

type AlertRow = {
  id: string;
  rule_code: string;
  severity: string;
  title: string;
  status: string;
  notification_channel: string;
  created_at: string | null;
};

type BackupRow = {
  backup_id: string;
  kind: string;
  size_bytes: number | null;
  alembic_version: string | null;
  status: string;
  rpo_seconds: number | null;
  rto_seconds: number | null;
  created_at: string | null;
};

type TaskRow = {
  jti: string;
  subject: string;
  task_type: string;
  state: string;
  fencing_version: number;
  brand_id: string | null;
  created_at: string | null;
};

const SEV_CLASS: Record<string, string> = {
  critical: "bg-red-600 text-white",
  warning: "bg-amber-400 text-slate-900",
  info: "bg-slate-500 text-white",
};

function fmtBytes(n: number | null | undefined): string {
  if (n == null) return "未采集";
  if (n > 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  return `${n} B`;
}

function fmtTime(s: string | null | undefined): string {
  if (!s) return "未采集";
  try {
    return new Date(s).toLocaleString();
  } catch {
    return s;
  }
}

export default function OpsDashboardPage() {
  const [status, setStatus] = useState<Status | null>(null);
  const [alerts, setAlerts] = useState<AlertRow[]>([]);
  const [backups, setBackups] = useState<BackupRow[]>([]);
  const [tasks, setTasks] = useState<TaskRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setError("");
    try {
      const [s, a, b, t] = await Promise.all([
        apiFetch<Status>("/api/v1/ops/status"),
        apiFetch<AlertRow[]>("/api/v1/ops/alerts?status=firing&limit=20"),
        apiFetch<BackupRow[]>("/api/v1/ops/backups?limit=10"),
        apiFetch<TaskRow[]>("/api/v1/ops/system-tasks?limit=20"),
      ]);
      setStatus(s);
      setAlerts(a);
      setBackups(b);
      setTasks(t);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const m = status?.metrics;
  const pg = m?.postgres ?? {};
  const redis = m?.redis ?? {};
  const workers = m?.workers ?? {};
  const queue = m?.queue ?? {};
  const security = m?.security ?? {};
  const backup = m?.backup ?? {};

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-bold text-brand">生产运维工作台</h1>
        <button
          onClick={() => { setLoading(true); void load(); }}
          className="btn btn-primary btn-sm"
        >
          刷新
        </button>
      </div>

      {loading && <LoadingState label="加载运行指标…" />}
      {error && <ErrorState message={error} onRetry={() => { setLoading(true); void load(); }} />}
      {!loading && !error && (
        <>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <MetricCard
              label="PostgreSQL"
              value={pg.available === true ? "可用" : "不可用"}
              hint={`迁移 ${(pg.alembic_version as string) ?? "未知"} · 连接 ${String(pg.connections ?? "未采集")}`}
            />
            <MetricCard
              label="Redis"
              value={redis.available === true ? "可用" : "不可用"}
              hint={`内存 ${String(redis.used_memory_human ?? "未采集")}`}
            />
            <MetricCard
              label="Worker 存活"
              value={String(workers.active_workers ?? "未采集")}
              hint={`陈旧 ${String(workers.stale_workers ?? 0)} · 1h失败 ${String(workers.recent_job_failures ?? 0)}`}
            />
            <MetricCard
              label="ARQ 队列"
              value={String(queue["arq:queue"] ?? 0)}
              hint={`执行中 ${String(queue["arq:in_progress"] ?? 0)}`}
            />
            <MetricCard
              label="n8n 编排"
              value={status?.n8n_configured ? "已配置" : "未配置"}
              hint={status?.n8n_api_url ?? "无实例地址"}
            />
            <MetricCard
              label="Outbox 积压"
              value={String(workers.outbox_pending ?? "未采集")}
              hint={`失败 ${String(workers.outbox_failed ?? 0)}`}
            />
            <MetricCard
              label="认证失败/越权"
              value={String(security.auth_failures_1h ?? "未采集")}
              hint={`限流 1h ${String(security.rate_limited_1h ?? 0)}`}
            />
            <MetricCard
              label="最近备份"
              value={String(backup.latest_status ?? "无")}
              hint={`RTO ${String(backup.latest_rto_seconds ?? "未采集")}s · 共 ${String(backup.total_backups ?? 0)} 次`}
            />
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <section>
              <h2 className="text-lg font-semibold mb-2">Firing 告警</h2>
              {alerts.length === 0 ? (
                <EmptyState label="当前无 firing 告警" hint="告警事件持久化于 ops_alert_events（可读取）" />
              ) : (
                <ul className="space-y-2">
                  {alerts.map((a) => (
                    <li key={a.id} className="card p-3 flex items-center gap-3">
                      <span className={`px-2 py-0.5 rounded text-xs font-medium ${SEV_CLASS[a.severity] ?? "bg-slate-500 text-white"}`}>
                        {a.severity}
                      </span>
                      <div className="flex-1">
                        <div className="text-sm font-medium">{a.title}</div>
                        <div className="text-[10px] text-slate-400">
                          {a.rule_code} · {a.notification_channel} · {fmtTime(a.created_at)}
                        </div>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section>
              <h2 className="text-lg font-semibold mb-2">最近备份</h2>
              {backups.length === 0 ? (
                <EmptyState label="暂无备份记录" hint="运行 scripts/m35_backup_restore.sh 生成" />
              ) : (
                <ul className="space-y-2">
                  {backups.map((b) => (
                    <li key={b.backup_id} className="card p-3 flex items-center justify-between">
                      <div>
                        <div className="text-sm font-medium">{b.backup_id}</div>
                        <div className="text-[10px] text-slate-400">
                          {b.kind} · {fmtBytes(b.size_bytes)} · alembic {b.alembic_version ?? "未知"}
                        </div>
                      </div>
                      <div className="text-right">
                        <div className="text-xs">{b.status}</div>
                        <div className="text-[10px] text-slate-400">
                          RPO {b.rpo_seconds ?? "?"}s · RTO {b.rto_seconds ?? "?"}s
                        </div>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>

          <section>
            <h2 className="text-lg font-semibold mb-2">系统任务执行审计</h2>
            {tasks.length === 0 ? (
              <EmptyState label="暂无系统任务凭证记录" hint="系统身份签发后记录于 system_task_executions" />
            ) : (
              <div className="card overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="text-left text-xs text-slate-400 border-b">
                    <tr>
                      <th className="p-2">Subject</th>
                      <th className="p-2">任务类型</th>
                      <th className="p-2">状态</th>
                      <th className="p-2">Fencing</th>
                      <th className="p-2">品牌</th>
                      <th className="p-2">创建时间</th>
                    </tr>
                  </thead>
                  <tbody>
                    {tasks.map((t) => (
                      <tr key={t.jti} className="border-b last:border-0">
                        <td className="p-2">{t.subject}</td>
                        <td className="p-2">{t.task_type}</td>
                        <td className="p-2">{t.state}</td>
                        <td className="p-2">{t.fencing_version}</td>
                        <td className="p-2">{t.brand_id ? t.brand_id.slice(0, 8) : "-"}</td>
                        <td className="p-2 text-xs text-slate-400">{fmtTime(t.created_at)}</td>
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
