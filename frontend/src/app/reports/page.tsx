"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";
import { useBrands } from "@/components/use-brands";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";

const REPORT_TYPES = [
  { value: "growth", label: "增长报告" },
  { value: "ai_visibility", label: "AI 可见性报告" },
  { value: "website_diagnosis", label: "品牌诊断报告" },
  { value: "competitor", label: "竞品分析报告" },
  { value: "content", label: "内容表现报告" },
];
const PERIODS = [
  { value: "daily", label: "日报" },
  { value: "weekly", label: "周报" },
  { value: "monthly", label: "月报" },
];

export default function ReportsPage() {
  const { brands, brandId, setBrandId, loading: bLoading, error: bError } = useBrands();
  const [reportType, setReportType] = useState("growth");
  const [period, setPeriod] = useState("weekly");
  const [data, setData] = useState<Record<string, unknown> | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!brandId) return;
    setLoading(true);
    setError("");
    apiFetch<Record<string, unknown>>(
      `/api/v1/reports?brand_id=${brandId}&report_type=${reportType}&period=${period}`
    ).then(setData).catch((e) => setError(e.message)).finally(() => setLoading(false));
  }, [brandId, reportType, period]);

  const exportUrl = (format: string) =>
    `http://127.0.0.1:8000/api/v1/reports/export?brand_id=${brandId}` +
    `&report_type=${reportType}&period=${period}&format=${format}`;

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">增长报告中心</h1>
      <div className="card flex flex-col md:flex-row gap-3 md:items-center">
        <select className="input md:max-w-xs" value={brandId} onChange={(e) => setBrandId(e.target.value)}>
          {brands.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
        </select>
        <select className="input" value={reportType} onChange={(e) => setReportType(e.target.value)}>
          {REPORT_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
        </select>
        <div className="flex gap-2">
          {PERIODS.map((p) => (
            <button key={p.value}
              className={`btn-ghost ${period === p.value ? "bg-brand text-white" : ""}`}
              onClick={() => setPeriod(p.value)}>{p.label}</button>
          ))}
        </div>
        <div className="flex gap-2 md:ml-auto">
          {(["markdown", "csv", "json"] as const).map((f) => (
            <a key={f} href={exportUrl(f)}
              className="btn-ghost text-xs uppercase"
              target="_blank" rel="noreferrer">导出 {f}</a>
          ))}
        </div>
      </div>

      {bLoading || loading ? <LoadingState label="正在生成报告…" /> :
        bError || error ? <ErrorState message={bError || error} /> :
        !data ? <EmptyState label="暂无报告数据" /> : (
        <div className="card space-y-3">
          <div className="text-sm text-slate-500">
            窗口起点：{String(data.window_start || "-")} · 生成于 {String(data.generated_at || "-")}
          </div>
          <pre className="bg-slate-50 rounded-lg p-4 text-xs overflow-auto max-h-[60vh]">
            {JSON.stringify(data, null, 2)}
          </pre>
        </div>
      )}
    </div>
  );
}
