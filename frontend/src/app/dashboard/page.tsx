"use client";

import { useEffect, useState } from "react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { apiFetch } from "@/lib/api";
import { useBrands } from "@/components/use-brands";
import { EmptyState, ErrorState, LoadingState, MetricCard } from "@/components/states";
import ProtectedRoute from "@/components/protected-route";

const ReactECharts = dynamic(() => import("echarts-for-react"), { ssr: false });

type Dashboard = Awaited<ReturnType<typeof load>>;

async function load(id: string) {
  return apiFetch<any>(`/api/v1/dashboard/summary?brand_id=${id}`);
}

function DashboardPageContent() {
  const { brands, brandId, setBrandId, loading: brandLoading, error: brandError } = useBrands();
  const [data, setData] = useState<Dashboard | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!brandId) return;
    setLoading(true);
    load(brandId).then(setData).catch((e) => setError(e.message)).finally(() => setLoading(false));
  }, [brandId]);

  const ai = data?.ai_visibility?.overall;
  const trendOption = {
    tooltip: { trigger: "axis" },
    grid: { left: 40, right: 20, top: 20, bottom: 30 },
    xAxis: { type: "category", data: (data?.growth_trend_14d || []).map((t: any) => t.date) },
    yAxis: { type: "value", minInterval: 1 },
    series: [{
      name: "完成任务", type: "line", smooth: true, areaStyle: {},
      data: (data?.growth_trend_14d || []).map((t: any) => t.done_tasks),
    }],
  };
  const levelOption = {
    tooltip: { trigger: "item" },
    xAxis: { type: "category", data: (data?.level_distribution || []).map((x: any) => `L${x.level}`) },
    yAxis: { type: "value", minInterval: 1 },
    series: [{ type: "bar", itemStyle: { color: "#2563eb" },
      data: (data?.level_distribution || []).map((x: any) => x.count) }],
  };
  const platformOption = {
    tooltip: { trigger: "axis" },
    legend: { bottom: 0, textStyle: { fontSize: 10 } },
    grid: { left: 40, right: 15, top: 20, bottom: 45 },
    xAxis: { type: "category",
      data: (data?.platform_comparison || []).map((x: any) => x.platform_code),
      axisLabel: { fontSize: 10 } },
    yAxis: { type: "value", minInterval: 1 },
    series: [
      { name: "样本数", type: "bar", data: (data?.platform_comparison || []).map((x: any) => x.samples) },
      { name: "提及数", type: "bar", data: (data?.platform_comparison || []).map((x: any) => x.mentioned) },
    ],
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <h1 className="text-2xl font-bold">增长仪表盘</h1>
        <select className="input sm:max-w-xs" value={brandId} onChange={(e) => setBrandId(e.target.value)}>
          {brands.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
        </select>
      </div>

      {brandLoading || loading ? <LoadingState label="正在汇总各模块真实数据…" /> :
        brandError || error ? <ErrorState message={brandError || error} onRetry={() => brandId && load(brandId).then(setData)} /> :
        !data ? <EmptyState label="暂无品牌数据" hint="请先创建品牌并完成初始化" /> : (
        <>
          <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-5 gap-3">
            <MetricCard label="品牌总数" value={data.total_brands} />
            <MetricCard label="知识完整度" value={data.knowledge_completeness ? `${data.knowledge_completeness.score}%` : null}
              hint={data.knowledge_completeness?.missing?.length ? `缺：${data.knowledge_completeness.missing.join("、")}` : "完整"} />
            <MetricCard label="官网技术得分" value={data.website_score} />
            <MetricCard label="AI 提及率" value={ai?.mention_rate != null ? `${(ai.mention_rate * 100).toFixed(1)}%` : null}
              hint={ai ? `n=${ai.sample_size}` : "未采集"} />
            <MetricCard label="AI 推荐率" value={ai?.recommend_rate != null ? `${(ai.recommend_rate * 100).toFixed(1)}%` : null} />
            <MetricCard label="AI 引用率" value={ai?.citation_rate != null ? `${(ai.citation_rate * 100).toFixed(1)}%` : null} />
            <MetricCard label="信息准确率" value={ai?.accuracy_rate != null ? `${(ai.accuracy_rate * 100).toFixed(1)}%` : null} />
            <MetricCard label="内容资产" value={data.content_assets} />
            <MetricCard label="权威信源" value={data.authority_sources} />
            <MetricCard label="待处理任务" value={data.open_tasks} />
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div className="card">
              <h2 className="font-semibold mb-2">近 14 天增长任务趋势</h2>
              {data.growth_trend_14d.length ? <ReactECharts option={trendOption} style={{ height: 260 }} /> :
                <EmptyState label="暂无完成任务" hint="执行增长任务后显示趋势" />}
            </div>
            <div className="card">
              <h2 className="font-semibold mb-2">AI 推荐等级分布（L0–L5）</h2>
              {data.level_distribution.length ? <ReactECharts option={levelOption} style={{ height: 260 }} /> :
                <EmptyState label="暂无 AI 测试结果" hint="运行 AI 可见性测试后显示" />}
            </div>
            <div className="card">
              <h2 className="font-semibold mb-2">平台表现对比</h2>
              {data.platform_comparison.length ? <ReactECharts option={platformOption} style={{ height: 260 }} /> :
                <EmptyState label="暂无平台数据" />}
            </div>
            <div className="card">
              <h2 className="font-semibold mb-2">快捷入口</h2>
              <div className="grid grid-cols-2 gap-2 text-sm">
                {[
                  ["/growth", "增长主控"], ["/ai-tests", "AI 测试"], ["/content", "内容中心"],
                  ["/authority", "信源中心"], ["/competitors", "竞品分析"], ["/reports", "报告中心"],
                ].map(([href, label]) => (
                  <Link key={href} href={href}
                    className="border rounded-lg p-3 hover:bg-slate-50 text-center">{label}</Link>
                ))}
              </div>
              {ai && <p className="text-xs text-amber-600 mt-3">⚠ {ai.note}</p>}
            </div>
          </div>
        </>
      )}
    </div>
  );
}

// Stage 17 / T4 / P3 / Phase 3B — RISK-FE-1：统一页面级访问守卫（path 与路由首段一致）。
export default function DashboardPage() {
  return (
    <ProtectedRoute path="/dashboard">
      <DashboardPageContent />
    </ProtectedRoute>
  );
}
