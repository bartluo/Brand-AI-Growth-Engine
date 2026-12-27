"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { canAccess, getCurrentPayload, logout, ROLE_LABELS, hasToken } from "@/lib/auth";

const ALL_NAV = [
  { href: "/dashboard", label: "仪表盘" },
  { href: "/", label: "系统总览" },
  { href: "/brands", label: "品牌档案" },
  { href: "/products", label: "产品管理" },
  { href: "/facts", label: "品牌事实" },
  { href: "/knowledge", label: "知识文档" },
  { href: "/search", label: "检索测试" },
  { href: "/audits", label: "官网诊断" },
  { href: "/questions", label: "问题库" },
  { href: "/ai-tests", label: "AI 测试" },
  { href: "/ai-metrics", label: "可见性指标" },
  { href: "/content", label: "GEO 内容" },
  { href: "/calendar", label: "内容日历" },
  { href: "/campaigns", label: "增长活动" },
  { href: "/analytics", label: "SEO/GEO 分析" },
  { href: "/seo-optimization", label: "内容优化" },
  { href: "/tracking", label: "追踪归因" },
  { href: "/growth-performance", label: "增长表现" },
  { href: "/growth-execution", label: "增长执行" },
  { href: "/growth-loop", label: "增长闭环工作台" },
  { href: "/growth-automation", label: "执行自动化" },
  { href: "/growth-automation/governance", label: "规则治理与预警" },
  { href: "/growth-automation/operations", label: "执行运维工作台" },
  // P4-M35 生产运维工作台（服务健康 / Worker / 队列 / n8n / 迁移 / 备份 / 安全事件）
  { href: "/ops-dashboard", label: "生产运维工作台" },
  // P2 增长实验工作台（A/B 实验、证据与复盘决策）
  { href: "/experiments", label: "增长实验" },
  { href: "/publishing", label: "内容发布" },
  { href: "/authority", label: "权威信源" },
  { href: "/competitors", label: "竞品情报" },
  { href: "/growth", label: "增长主控" },
  { href: "/reports", label: "报告中心" },
  { href: "/audit-logs", label: "审计日志" },
];

export default function SideNav() {
  const pathname = usePathname();
  const [mounted, setMounted] = useState(false);
  const [payload, setPayload] = useState<ReturnType<typeof getCurrentPayload> | null>(null);

  useEffect(() => {
    setMounted(true);
    setPayload(getCurrentPayload());
    const handler = () => setPayload(getCurrentPayload());
    window.addEventListener("storage", handler);
    window.addEventListener("focus", handler);
    return () => {
      window.removeEventListener("storage", handler);
      window.removeEventListener("focus", handler);
    };
  }, []);

  const role_code = payload?.role_code;
  const is_super = payload?.is_super_admin;
  const tokenPresent = mounted && hasToken();

  const visibleNav = useMemo(
    () => ALL_NAV.filter((item) => canAccess(item.href, role_code, is_super)),
    [role_code, is_super],
  );

  const activeKey = pathname.replace(/^\//, "") || "dashboard";

  // 仅在客户端确认没有 token 时才渲染"未登录" — SSR 阶段由 LayoutShell 通过 cookie 决定
  if (mounted && !tokenPresent) {
    return (
      <aside className="w-56 bg-slate-900 text-slate-200 p-4">
        <div className="text-base font-bold text-white mb-6">品牌 AI 增长引擎</div>
        <div className="text-xs text-slate-400">未登录</div>
      </aside>
    );
  }

  return (
    <aside className="w-56 bg-slate-900 text-slate-200 p-4 space-y-1 flex flex-col">
      <div className="text-base font-bold text-white mb-4">品牌 AI 增长引擎</div>

      {/* 用户信息 */}
      <div className="mb-4 pb-3 border-b border-slate-700">
        <div className="text-sm font-medium text-white">
          {payload?.sub?.slice(0, 8) || "用户"}
        </div>
        <div className="text-xs text-slate-400">
          {is_super ? "超级管理员" : ROLE_LABELS[role_code || ""] || role_code || "—"}
        </div>
      </div>

      {/* 导航菜单 */}
      <div className="space-y-1 flex-1">
        {visibleNav.map((item) => {
          const key = item.href.replace(/^\//, "") || "dashboard";
          const isActive =
            key === activeKey ||
            (item.href !== "/" &&
              (pathname === item.href || pathname.startsWith(`${item.href}/`)) &&
              // 子路由优先匹配更长前缀，避免父级入口同时高亮
              !ALL_NAV.some(
                (other) =>
                  other.href !== item.href &&
                  other.href.startsWith(`${item.href}/`) &&
                  pathname.startsWith(other.href),
              ));
          return (
            <Link
              key={item.href}
              href={item.href}
              className={`block rounded-lg px-3 py-2 text-sm transition-colors ${
                isActive ? "bg-slate-700 text-white" : "hover:bg-slate-800"
              }`}
            >
              {item.label}
            </Link>
          );
        })}
      </div>

      {/* 登出按钮 */}
      <button
        onClick={() => logout()}
        className="mt-4 text-xs text-slate-400 hover:text-white text-left px-3 py-2 rounded-lg hover:bg-slate-800"
      >
        退出登录
      </button>
    </aside>
  );
}
