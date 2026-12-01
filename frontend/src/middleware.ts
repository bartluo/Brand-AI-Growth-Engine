// Next.js middleware：路由守卫 —— 未登录用户访问业务页 → 重定向 /login
import { NextRequest, NextResponse } from "next/server";

// 公开路径（不需要登录）
const PUBLIC_PATHS = ["/login", "/register", "/ready", "/_next", "/favicon.ico"];

// 解码 JWT payload（Edge Runtime 兼容：纯 base64 解码）
function decodeJwtPayload(token: string): { exp?: number } | null {
  try {
    const parts = token.split(".");
    if (parts.length !== 3) return null;
    const base64 = parts[1].replace(/-/g, "+").replace(/_/g, "/");
    const padded = base64 + "=".repeat((4 - (base64.length % 4)) % 4);
    // Edge Runtime 自带 atob
    const json = atob(padded);
    return JSON.parse(json);
  } catch {
    return null;
  }
}

export function middleware(request: NextRequest) {
  const { pathname, search } = request.nextUrl;

  // 公开路径直接放行
  if (PUBLIC_PATHS.some((p) => pathname.startsWith(p))) {
    return NextResponse.next();
  }

  // 从 cookie 取 token
  const cookie = request.cookies.get("bage_access");
  const token = cookie?.value;

  // 无 token → 跳登录，带上 next 参数
  if (!token) {
    const next = encodeURIComponent(pathname + search);
    return NextResponse.redirect(new URL(`/login?next=${next}`, request.url));
  }

  // 有 token 但过期 → 清 cookie + 跳登录
  const payload = decodeJwtPayload(decodeURIComponent(token));
  if (!payload || (payload.exp && payload.exp * 1000 < Date.now())) {
    const next = encodeURIComponent(pathname + search);
    const resp = NextResponse.redirect(new URL(`/login?next=${next}`, request.url));
    resp.cookies.set("bage_access", "", { path: "/", expires: new Date(0) });
    return resp;
  }

  return NextResponse.next();
}

// 排除静态资源
export const config = {
  matcher: ["/((?!_next/static|_next/image|.*\\..*).*)"],
};
