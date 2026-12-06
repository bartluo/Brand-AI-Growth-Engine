"use client";

// Stage 17 / T4 / P3 / Phase 3B — RISK-FE-1 统一页面级访问守卫。
//
// 定位：前端 UX 层访问控制，不是安全边界。真实授权仍由后端每请求查库 + RBAC strict 强制执行；
// 前端 JWT 不验签，本地篡改角色只能影响本组件的显示，无法获得后端真实权限。
//
// 设计约束（与 Phase 3A 设计一致）：
//   - 四态状态机：initializing / unauthenticated / forbidden / authorized；
//   - 仅复用现有认证原语 hasToken / getCurrentPayload / canAccess，不自行解析 JWT、不复制 ROLE_MENUS；
//   - children 只有在 authorized 状态才真正挂载，保证无权限时业务组件、其 effect、API 请求与轮询均不启动；
//   - 守卫自身不做任何 router.push / window.location 跳转，认证跳转交给 middleware 与 api.ts 的既有 401 流程，杜绝重定向循环；
//   - 不引入 React Context / 全局状态；storage/focus 监听与 SideNav 同范式并完整清理。
import { useEffect, useState } from "react";
import Link from "next/link";
import { canAccess, getCurrentPayload, hasToken, type JwtPayload } from "@/lib/auth";
import { LoadingState } from "@/components/states";

export type GuardStatus =
  | "initializing"
  | "unauthenticated"
  | "forbidden"
  | "authorized";

export type ProtectedRouteProps = {
  /** 路由首段，与 SideNav ALL_NAV 的 href、ROLE_MENUS 的 key 同源，例如 "/brands"。 */
  path: string;
  children: React.ReactNode;
};

// 身份已读取后的三态判定（initializing 由调用方在 mounted 前保留）。
// 委托 canAccess 统一授权：空角色/未知角色/原型链成员均已在 canAccess 内 fail-closed，本组件不绕过它。
function resolveStatus(path: string, payload: JwtPayload | null): Exclude<GuardStatus, "initializing"> {
  // 无 token、token 过期、payload 无法解析 → 未认证（与"已认证但无权限"严格区分）
  if (!hasToken() || !payload) return "unauthenticated";
  return canAccess(path, payload.role_code, payload.is_super_admin)
    ? "authorized"
    : "forbidden";
}

export default function ProtectedRoute({ path, children }: ProtectedRouteProps) {
  // mounted 门控：localStorage 仅在客户端 effect 后可读，首帧/SSR 一律保持 initializing，避免 hydration 不一致。
  const [mounted, setMounted] = useState(false);
  const [status, setStatus] = useState<GuardStatus>("initializing");

  useEffect(() => {
    setMounted(true);
    const evaluate = () => setStatus(resolveStatus(path, getCurrentPayload()));
    // 挂载后立即评估一次；之后跟随 storage（多标签页）/ focus（窗口回焦、token 刷新）变化重新评估。
    evaluate();
    window.addEventListener("storage", evaluate);
    window.addEventListener("focus", evaluate);
    return () => {
      window.removeEventListener("storage", evaluate);
      window.removeEventListener("focus", evaluate);
    };
  }, [path]);

  // initializing：不渲染 children、不挂载业务组件、不发任何业务请求、不跳转。
  if (!mounted || status === "initializing") {
    return <LoadingState label="正在校验访问权限…" />;
  }

  // unauthenticated：仅给出登录入口（普通链接），不主动 router.push / window.location，避免与既有 401 流程冲突成循环。
  if (status === "unauthenticated") {
    return (
      <div className="space-y-6">
        <h1 className="text-2xl font-bold">需要登录</h1>
        <div className="card text-center py-12">
          <p className="text-slate-600">当前未登录或登录已过期，请先登录后再访问该页面。</p>
          <Link href="/login" className="btn inline-block mt-4">前往登录</Link>
        </div>
      </div>
    );
  }

  // forbidden：已认证但角色无权。不送回登录页，仅提示并提供返回仪表盘的普通链接。
  if (status === "forbidden") {
    return (
      <div className="space-y-6">
        <h1 className="text-2xl font-bold">无访问权限</h1>
        <div className="card text-center py-12">
          <p className="text-slate-600">当前账号没有访问此页面的权限，请联系组织管理员。</p>
          <Link href="/dashboard" className="btn-ghost inline-block mt-4">返回仪表盘</Link>
        </div>
      </div>
    );
  }

  // authorized：唯一挂载 children 的分支。业务页面的 useState/useEffect/轮询在此之后才会运行。
  return <>{children}</>;
}
