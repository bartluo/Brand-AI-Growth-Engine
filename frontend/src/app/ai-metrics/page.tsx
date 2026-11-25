"use client";

import { useEffect, useMemo, useState } from "react";
import dynamic from "next/dynamic";
import { apiFetch } from "@/lib/api";

const ReactECharts = dynamic(() => import("echarts-for-react"), { ssr: false });

type Brand = { id: string; name: string };
type TrendPoint = {
  run_id: string;
  created_at: string;
  model: string | null;
  metrics: {
    sample_size: number;
    mention_rate: number | null;
    recommend_rate: number | null;
    citation_rate: number | null;
    accuracy_rate: number | null;
    competitor_cooccurrence_rate: number | null;
    avg_recommendation_level: number | null;
    note: string;
  };
};

const METRICS: { key: string; label: string; percent: boolean }[] = [
  { key: "mention_rate", label: "品牌提及率", percent: true },
  { key: "recommend_rate", label: "品牌推荐率", percent: true },
  { key: "citation_rate", label: "品牌引用率", percent: true },
  { key: "accuracy_rate", label: "信息准确率", percent: true },
  { key: "competitor_cooccurrence_rate", label: "竞品共现率", percent: true },
  { key: "avg_recommendation_level", label: "平均推荐等级(L0-L5)", percent: false },
];

export default function MetricsPage() {
  const [brands, setBrands] = useState<Brand[]>([]);
  const [brandId, setBrandId] = useState("");
  const [trends, setTrends] = useState<TrendPoint[]>([]);
  const [message, setMessage] = useState("");

  useEffect(() => {
    apiFetch<{ items: Brand[] }>("/api/v1/brands?page_size=100").then((data) => {
      setBrands(data.items);
      if (data.items[0]) setBrandId(data.items[0].id);
    }).catch((e) => setMessage(e.message));
  }, []);

  useEffect(() => {
    if (brandId) {
      apiFetch<TrendPoint[]>(`/api/v1/ai-tests/trends?brand_id=${brandId}&limit=20`)
        .then(setTrends)
        .catch((e) => setMessage(e.message));
    }
  }, [brandId]);

  const latest = trends[trends.length - 1];

  const chartOption = useMemo(() => ({
    tooltip: { trigger: "axis" },
    legend: { data: ["提及率", "推荐率", "引用率"], bottom: 0 },
    grid: { left: 50, right: 20, top: 30, bottom: 50 },
    xAxis: {
      type: "category",
      data: trends.map((t) => new Date(t.created_at).toLocaleString("zh-CN", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" })),
    },
    yAxis: [{ type: "value", min: 0, max: 1, axisLabel: { formatter: (v: number) => `${v * 100}%` } }],
    series: [
      { name: "提及率", type: "line", smooth: true, data: trends.map((t) => t.metrics.mention_rate) },
      { name: "推荐率", type: "line", smooth: true, data: trends.map((t) => t.metrics.recommend_rate) },
      { name: "引用率", type: "line", smooth: true, data: trends.map((t) => t.metrics.citation_rate) },
    ],
  }), [trends]);

  const levelOption = useMemo(() => ({
    tooltip: { trigger: "axis" },
    grid: { left: 50, right: 20, top: 30, bottom: 40 },
    xAxis: { type: "category", data: trends.map((_, i) => `第${i + 1}次`) },
    yAxis: { type: "value", min: 0, max: 5 },
    series: [{
      name: "平均推荐等级", type: "bar", itemStyle: { color: "#2563eb" },
      data: trends.map((t) => t.metrics.avg_recommendation_level),
    }],
  }), [trends]);

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">品牌可见性指标</h1>
      <div className="card">
        <select className="input max-w-sm" value={brandId} onChange={(e) => setBrandId(e.target.value)}>
          {brands.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
        </select>
        {message && <p className="text-sm text-red-600 mt-2">{message}</p>}
      </div>

      {!latest ? (
        <div className="card text-slate-500">暂无成功的测试运行，完成一次 AI 测试后此处显示指标。</div>
      ) : (
        <>
          <div className="bg-amber-50 border border-amber-200 rounded-lg p-3 text-sm text-amber-800">
            样本量 {latest.metrics.sample_size} · {latest.metrics.note}
            （测试模型：{latest.model || "默认"}；指标按平台/模型/类别/语言/联网状态在接口中拆分）
          </div>
          <div className="grid grid-cols-3 gap-3">
            {METRICS.map((m) => {
              const value = latest.metrics[m.key as keyof typeof latest.metrics] as number | null;
              return (
                <div key={m.key} className="card text-center">
                  <div className="text-2xl font-bold text-brand">
                    {value === null ? "-" : m.percent ? `${(value * 100).toFixed(1)}%` : value}
                  </div>
                  <div className="text-xs text-slate-500 mt-1">{m.label}</div>
                </div>
              );
            })}
          </div>
          <div className="card">
            <h2 className="font-semibold mb-3">历史趋势（{trends.length} 次运行）</h2>
            <ReactECharts option={chartOption} style={{ height: 320 }} />
          </div>
          <div className="card">
            <h2 className="font-semibold mb-3">平均内部推荐等级（L0–L5，内部分析标准，非平台官方评级）</h2>
            <ReactECharts option={levelOption} style={{ height: 260 }} />
          </div>
        </>
      )}
    </div>
  );
}
