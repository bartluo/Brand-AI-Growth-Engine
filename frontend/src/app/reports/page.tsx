"use client";

import { useEffect, useState } from "react";
import { apiFetch, apiFetchBlob } from "@/lib/api";
import { useBrands } from "@/components/use-brands";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import ProtectedRoute from "@/components/protected-route";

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
const EXPORT_FORMATS = ["markdown", "csv", "json"] as const;
type ExportFormat = (typeof EXPORT_FORMATS)[number];

// 触发浏览器下载并确保临时 ObjectURL 被释放
function triggerDownload(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.rel = "noopener";
  document.body.appendChild(link);
  try {
    link.click();
  } finally {
    link.remove();
    // 下载已触发，及时回收，不保留对 blob 的引用
    URL.revokeObjectURL(url);
  }
}

function ReportsPageContent() {
  const { brands, brandId, setBrandId, loading: bLoading, error: bError } = useBrands();
  const [reportType, setReportType] = useState("growth");
  const [period, setPeriod] = useState("weekly");
  const [data, setData] = useState<Record<string, unknown> | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  // 每个导出格式独立的下载状态，防止重复点击并发下载
  const [exporting, setExporting] = useState<ExportFormat | null>(null);
  const [exportError, setExportError] = useState("");

  useEffect(() => {
    if (!brandId) return;
    setLoading(true);
    setError("");
    apiFetch<Record<string, unknown>>(
      `/api/v1/reports?brand_id=${brandId}&report_type=${reportType}&period=${period}`
    ).then(setData).catch((e) => setError(e.message)).finally(() => setLoading(false));
  }, [brandId, reportType, period]);

  async function handleExport(format: ExportFormat) {
    if (!brandId || exporting) return;
    setExporting(format);
    setExportError("");
    try {
      const path = `/api/v1/reports/export?brand_id=${brandId}` +
        `&report_type=${reportType}&period=${period}&format=${format}`;
      const { blob, filename } = await apiFetchBlob(path);
      triggerDownload(blob, filename);
    } catch (e) {
      // 非 2xx（含 401/403/500）会走到这里：明确提示，绝不把错误响应当文件下载
      setExportError(e instanceof Error ? e.message : "导出失败，请稍后重试");
    } finally {
      setExporting(null);
    }
  }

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
          {EXPORT_FORMATS.map((f) => {
            const isExporting = exporting === f;
            return (
              <button key={f}
                type="button"
                className="btn-ghost text-xs uppercase disabled:opacity-50 disabled:cursor-not-allowed"
                onClick={() => handleExport(f)}
                disabled={!brandId || exporting !== null}
                aria-busy={isExporting}>
                {isExporting ? `导出中… ${f}` : `导出 ${f}`}
              </button>
            );
          })}
        </div>
      </div>

      {exportError ? (
        <div className="card border border-red-200 bg-red-50 text-sm text-red-700" role="alert">
          报告导出失败：{exportError}
        </div>
      ) : null}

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

// Stage 17 / T4 / P3 / Phase 3B — RISK-FE-1：统一页面级访问守卫（path 与路由首段一致）。
export default function ReportsPage() {
  return (
    <ProtectedRoute path="/reports">
      <ReportsPageContent />
    </ProtectedRoute>
  );
}
