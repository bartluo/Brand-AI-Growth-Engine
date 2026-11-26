"use client";

export function LoadingState({ label = "数据加载中…" }: { label?: string }) {
  return (
    <div className="card text-center text-slate-500 py-10">
      <div className="inline-block w-6 h-6 border-2 border-brand border-t-transparent rounded-full animate-spin mb-2" />
      <p className="text-sm">{label}</p>
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="card text-center py-10 border-red-200">
      <p className="text-red-600 font-medium">加载失败</p>
      <p className="text-sm text-slate-500 mt-1 break-all">{message}</p>
      {onRetry && (
        <button className="btn-ghost mt-3" onClick={onRetry}>重试</button>
      )}
    </div>
  );
}

export function EmptyState({ label = "暂无数据", hint }: { label?: string; hint?: string }) {
  return (
    <div className="card text-center py-10 border-dashed">
      <p className="text-slate-500 font-medium">{label}</p>
      {hint && <p className="text-xs text-slate-400 mt-1">{hint}</p>}
    </div>
  );
}

export function MetricCard({ label, value, hint }: {
  label: string;
  value: string | number | null | undefined;
  hint?: string;
}) {
  const empty = value === null || value === undefined || value === "";
  return (
    <div className="card text-center">
      <div className={`text-2xl font-bold ${empty ? "text-slate-300" : "text-brand"}`}>
        {empty ? "未采集" : value}
      </div>
      <div className="text-xs text-slate-500 mt-1">{label}</div>
      {hint && <div className="text-[10px] text-slate-400 mt-0.5">{hint}</div>}
    </div>
  );
}
