import type { Metadata } from "next";
import SideNav from "@/components/side-nav";
import "./globals.css";

export const metadata: Metadata = {
  title: "品牌 AI 增长引擎",
  description: "品牌 AI 可发现性与推荐增长系统",
};

// 需要完整布局的路由前缀（侧边栏 + 主内容区）
const WITH_LAYOUT_PREFIXES = [
  "/dashboard", "/brands", "/products", "/facts", "/knowledge",
  "/search", "/audits", "/questions", "/ai-tests", "/ai-metrics",
  "/content", "/calendar", "/campaigns", "/analytics", "/seo-optimization", "/tracking", "/growth-performance", "/growth-execution", "/experiments", "/authority", "/competitors", "/growth", "/reports",
];

// 根路径 "/" 也需要布局，除了 /login /register
function needsLayout(pathname: string): boolean {
  if (pathname === "/login" || pathname === "/register") return false;
  if (pathname === "/") return true;
  return WITH_LAYOUT_PREFIXES.some((p) => pathname.startsWith(p));
}

// Server Component：用 cookie 判断是否显示布局（避免已登录用户被 middleware 拦截前看到空白）
import { cookies } from "next/headers";

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  // 从 cookie 读 token — Server Component 里 cookies() 可以访问当前请求的 cookie
  const cookieStore = await cookies();
  const hasCookie = cookieStore.has("bage_access");

  return (
    <html lang="zh-CN">
      <body>
        <LayoutShell hasCookie={hasCookie}>{children}</LayoutShell>
      </body>
    </html>
  );
}

// 分离 shell 让 SideNav 客户端组件可以正常工作
function LayoutShell({ children, hasCookie }: { children: React.ReactNode; hasCookie: boolean }) {
  return (
    <div className="min-h-screen flex">
      {hasCookie && <SideNav />}
      <main className={`flex-1 p-8 ${hasCookie ? "max-w-6xl" : ""}`}>{children}</main>
    </div>
  );
}
