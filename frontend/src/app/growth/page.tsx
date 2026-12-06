"use client";

import { useEffect, useRef, useState } from "react";
import { apiFetch } from "@/lib/api";
import { payloadCanAction, ActionCode } from "@/lib/auth";
import ProtectedRoute from "@/components/protected-route";

type Brand = { id: string; name: string };
type Run = {
  id: string; mode: string; goal: string; status: string; steps: { name: string; ok: boolean; error: string | null }[];
  results: Record<string, unknown>; error_detail: string | null; created_at: string;
};
type Task = {
  id: string; title: string; category: string; suggested_action: string;
  priority_score: number; requires_approval: boolean; status: string;
  score_reasons: { formula?: string; impact: number; confidence: number; urgency: number; effort: number };
  result_summary: string | null;
};
type Log = { level: string; event: string; message: string; created_at: string };
type Report = Record<string, Record<string, unknown>>;

const MODE_STYLE: Record<string, string> = {
  INIT: "bg-blue-100 text-blue-700", AUDIT: "bg-cyan-100 text-cyan-700",
  GROWTH: "bg-green-100 text-green-700", MONITOR: "bg-purple-100 text-purple-700",
};

const MODE_LABELS: Record<string, string> = {
  INIT: "初始化", AUDIT: "诊断", GROWTH: "增长优化", MONITOR: "持续监测",
};

const RUN_STATUS_MAP: Record<string, string> = {
  queued: "排队中", running: "执行中", completed: "已完成", failed: "失败", cancelled: "已取消",
};

const TASK_STATUS_MAP: Record<string, string> = {
  open: "待处理", running: "执行中", completed: "已完成",
  failed: "失败", blocked: "受阻", cancelled: "已取消", approved: "已审批",
};

function GrowthPageContent() {
  const [brands, setBrands] = useState<Brand[]>([]);
  const [brandId, setBrandId] = useState("");
  const [mode, setMode] = useState("INIT");
  const [goal, setGoal] = useState("品牌初始化与资产盘点");
  const [runs, setRuns] = useState<Run[]>([]);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [report, setReport] = useState<Report | null>(null);
  const [logs, setLogs] = useState<Log[]>([]);
  const [message, setMessage] = useState("");
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => {
    apiFetch<{ items: Brand[] }>("/api/v1/brands?page_size=100").then((d) => {
      setBrands(d.items);
      if (d.items[0]) setBrandId(d.items[0].id);
    });
  }, []);

  async function load(id: string) {
    const [runData, taskData, rep] = await Promise.all([
      apiFetch<{ items: Run[] }>(`/api/v1/growth/runs?brand_id=${id}&page_size=10`),
      apiFetch<{ items: Task[] }>(`/api/v1/growth/tasks?brand_id=${id}&page_size=20`),
      apiFetch<Report>(`/api/v1/growth/report?brand_id=${id}`),
    ]);
    setRuns(runData.items);
    setTasks(taskData.items);
    setReport(rep);
    if (runData.items.some((r) => ["queued", "running"].includes(r.status))) {
      if (!timer.current) timer.current = setInterval(() => load(id), 4000);
    } else if (timer.current) {
      clearInterval(timer.current);
      timer.current = null;
    }
  }
  useEffect(() => {
    if (brandId) load(brandId);
    return () => { if (timer.current) clearInterval(timer.current); };
  }, [brandId]);

  async function startRun() {
    setMessage("智能体运行已入队…");
    await apiFetch("/api/v1/growth/runs", {
      method: "POST",
      body: JSON.stringify({ brand_id: brandId, mode, goal,
        target_url: mode === "AUDIT" ? "http://127.0.0.1:8765/index.html" : undefined,
        question_limit: 3 }),
    });
    load(brandId);
  }

  async function taskAction(id: string, action: string, approved = false) {
    await apiFetch(`/api/v1/growth/tasks/${id}/${action}?approved=${approved}`, { method: "POST" });
    load(brandId);
  }

  async function viewLogs(runId: string) {
    setLogs(await apiFetch<Log[]>(`/api/v1/growth/runs/${runId}/logs`));
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">品牌 AI 增长主控台</h1>
      <div className="card space-y-3">
        <div className="flex gap-3 flex-wrap">
          <select className="input max-w-xs" value={brandId} onChange={(e) => setBrandId(e.target.value)}>
            {brands.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
          </select>
          <select className="input" value={mode} onChange={(e) => setMode(e.target.value)}>
            <option value="INIT">INIT 初始化</option>
            <option value="AUDIT">AUDIT 诊断</option>
            <option value="GROWTH">GROWTH 增长优化</option>
            <option value="MONITOR">MONITOR 持续监测</option>
          </select>
          <input className="input flex-1" value={goal} onChange={(e) => setGoal(e.target.value)} />
          <button className="btn" disabled={!payloadCanAction("start_growth")} title={!payloadCanAction("start_growth") ? "无权限执行此操作" : ""} onClick={startRun}>启动智能体</button>
        </div>
        {message && <p className="text-sm text-slate-500">{message}</p>}
      </div>

      {report && (
        <div className="grid grid-cols-4 gap-3">
          {([
            ["就绪知识文档", report.knowledge?.ready_documents],
            ["官网最新分", report.website?.latest_score ?? "-"],
            ["竞品数", report.competitors],
            ["信源提及", `${report.authority?.mentioned}/${report.authority?.sources}`],
          ] as [string, unknown][]).map(([label, value]) => (
            <div key={label as string} className="card text-center">
              <div className="text-2xl font-bold text-brand">{String(value)}</div>
              <div className="text-xs text-slate-500 mt-1">{label}</div>
            </div>
          ))}
        </div>
      )}

      <div className="card">
        <h2 className="font-semibold mb-3">智能体运行记录</h2>
        <div className="space-y-2 text-sm">
          {runs.map((r) => (
            <div key={r.id} className="border rounded-lg p-3">
              <div className="flex justify-between">
                <span className={`badge ${MODE_STYLE[r.mode] || "bg-slate-100"}`}>{MODE_LABELS[r.mode] || r.mode}</span>
                <span className="badge bg-slate-100">{RUN_STATUS_MAP[r.status] || r.status}</span>
              </div>
              <p className="mt-1">{r.goal}</p>
              <div className="flex flex-wrap gap-1 mt-2">
                {r.steps.map((s, i) => (
                  <span key={i} className={`badge ${s.ok ? "bg-green-100 text-green-700" : "bg-red-100 text-red-700"}`}>
                    {s.name} {s.ok ? "✓" : "✗"}
                  </span>
                ))}
              </div>
              {r.error_detail && <p className="text-red-600 text-xs mt-1">{r.error_detail}</p>}
              <button className="btn-ghost text-xs mt-2" onClick={() => viewLogs(r.id)}>查看执行日志</button>
            </div>
          ))}
        </div>
      </div>

      <div className="card">
        <h2 className="font-semibold mb-3">增长任务（优先级 = 影响×信心×紧迫性/工作量）</h2>
        <div className="space-y-2 text-sm">
          {tasks.map((t) => (
            <div key={t.id} className="border rounded-lg p-3">
              <div className="flex justify-between">
                <span className="font-medium">{t.title}</span>
                <span className="badge bg-purple-100 text-purple-700">优先级 {t.priority_score} · {TASK_STATUS_MAP[t.status] || t.status}</span>
              </div>
              <p className="text-xs text-slate-500 mt-1">
                I={t.score_reasons.impact} C={t.score_reasons.confidence} U={t.score_reasons.urgency} E={t.score_reasons.effort}
                {" "}· 动作 {t.suggested_action}{t.requires_approval && " · 需审批"}
              </p>
              {t.result_summary && <p className="text-xs text-slate-400 mt-1">结果：{t.result_summary.slice(0, 120)}</p>}
              <div className="flex gap-2 mt-2">
                <button className="btn-ghost text-xs"
                  disabled={!payloadCanAction("execute_growth_task")} title={!payloadCanAction("execute_growth_task") ? "无权限执行此操作" : ""}
                  onClick={() => taskAction(t.id, "execute", t.requires_approval)}>
                  {t.requires_approval ? "审批后执行" : "执行"}
                </button>
                {["failed", "blocked", "cancelled"].includes(t.status) && (
                  <button className="btn-ghost text-xs" disabled={!payloadCanAction("execute_growth_task")} title={!payloadCanAction("execute_growth_task") ? "无权限执行此操作" : ""} onClick={() => taskAction(t.id, "retry")}>重试</button>
                )}
                {["open", "running", "blocked"].includes(t.status) && (
                  <button className="btn-ghost text-xs" disabled={!payloadCanAction("execute_growth_task")} title={!payloadCanAction("execute_growth_task") ? "无权限执行此操作" : ""} onClick={() => taskAction(t.id, "cancel")}>取消</button>
                )}
              </div>
            </div>
          ))}
        </div>
      </div>

      {logs.length > 0 && (
        <div className="card">
          <h2 className="font-semibold mb-3">执行日志（{logs.length}）</h2>
          <div className="space-y-1 text-xs font-mono">
            {logs.map((l) => (
              <div key={l.created_at} className={l.level === "error" ? "text-red-600" : "text-slate-600"}>
                [{l.level}] {l.event} — {l.message}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

// Stage 17 / T4 / P3 / Phase 3B — RISK-FE-1：统一页面级访问守卫（path 与路由首段一致）。
export default function GrowthPage() {
  return (
    <ProtectedRoute path="/growth">
      <GrowthPageContent />
    </ProtectedRoute>
  );
}
