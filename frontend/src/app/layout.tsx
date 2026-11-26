import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";

export const metadata: Metadata = {
  title: "Brand AI Growth Engine",
  description: "品牌 AI 可发现性与推荐增长系统",
};

const NAV = [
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
  { href: "/content", label: "GEO内容" },
  { href: "/authority", label: "权威信源" },
  { href: "/competitors", label: "竞品情报" },
  { href: "/growth", label: "增长主控" },
  { href: "/reports", label: "报告中心" },
];

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>
        <div className="min-h-screen flex">
          <aside className="w-56 bg-slate-900 text-slate-200 p-4 space-y-1">
            <div className="text-base font-bold text-white mb-6">Brand AI Growth</div>
            {NAV.map((item) => (
              <Link
                key={item.href}
                href={item.href}
                className="block rounded-lg px-3 py-2 text-sm hover:bg-slate-800"
              >
                {item.label}
              </Link>
            ))}
          </aside>
          <main className="flex-1 p-8 max-w-6xl">{children}</main>
        </div>
      </body>
    </html>
  );
}
