// === JWT 存储 & 读取（localStorage） ===
const TOKEN_KEY = "bage.access_token";
const REFRESH_KEY = "bage.refresh_token";
const USER_KEY = "bage.user";

export function getAccessToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem(TOKEN_KEY);
}

export function getRefreshToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem(REFRESH_KEY);
}

export function hasToken(): boolean {
  return !!getAccessToken();
}

export function clearAuth(): void {
  if (typeof window === "undefined") return;
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(REFRESH_KEY);
  localStorage.removeItem(USER_KEY);
  document.cookie = "bage_access=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT";
}

export function storeAuth(access: string, refresh: string): void {
  if (typeof window === "undefined") return;
  localStorage.setItem(TOKEN_KEY, access);
  localStorage.setItem(REFRESH_KEY, refresh);
  // 同步 cookie — 给 Next.js middleware 做路由守卫用
  // 注意：document.cookie 无法设 HttpOnly，middleware 从 request.cookies 读不到 HttpOnly 的
  // 这是刻意的：前端权限判断（payloadCanAction）走 localStorage，middleware 只是路由守卫
  const isSecure = typeof window !== "undefined" && window.location.protocol === "https:";
  const secureFlag = isSecure ? "; Secure" : "";
  document.cookie = `bage_access=${encodeURIComponent(access)}; path=/; max-age=${7 * 24 * 3600}; SameSite=Strict${secureFlag}`;
}

// === 解析 JWT payload（不校验签名，签名由后端做） ===
export type JwtPayload = {
  sub: string;           // user_id
  type: "access" | "refresh";
  role_code: string;
  brand_ids: string[];
  org_id: string | null;
  org_role: string | null;
  is_super_admin: boolean;
  iat: number;
  exp: number;
};

export function decodeJwt(token: string): JwtPayload | null {
  try {
    const parts = token.split(".");
    if (parts.length !== 3) return null;
    const base64 = parts[1].replace(/-/g, "+").replace(/_/g, "/");
    const padded = base64 + "=".repeat((4 - (base64.length % 4)) % 4);
    const json = typeof atob === "function"
      ? atob(padded)
      : Buffer.from(padded, "base64").toString("binary");
    return JSON.parse(json) as JwtPayload;
  } catch {
    return null;
  }
}

export function getCurrentPayload(): JwtPayload | null {
  const token = getAccessToken();
  if (!token) return null;
  const payload = decodeJwt(token);
  if (!payload) return null;
  // 过期检查（提前 30s 判过期）
  if (payload.exp * 1000 - 30000 < Date.now()) return null;
  return payload;
}

export function logout(): void {
  clearAuth();
  if (typeof window !== "undefined") {
    window.location.href = "/login";
  }
}

// === 用户快照 /api/v1/auth/me 的返回结构 ===
export type MeResponse = {
  user: {
    id: string;
    username: string;
    email: string;
    full_name: string | null;
    is_super_admin: boolean;
    status: string;
  };
  roles: string[];
  accessible_brands_count: number;
  total_permissions: number;
  brand_roles: Record<string, string>;
  org_roles: Record<string, string>;
};

export async function fetchMe(): Promise<MeResponse | null> {
  const token = getAccessToken();
  if (!token) return null;
  try {
    const BASE = process.env.NEXT_PUBLIC_API_BASE || "http://127.0.0.1:8000";
    const resp = await fetch(`${BASE}/api/v1/auth/me`, {
      headers: { Authorization: `Bearer ${token}` },
      cache: "no-store",
    });
    if (!resp.ok) return null;
    return resp.json();
  } catch {
    return null;
  }
}

// === 基于角色的菜单可见性 ===
// super_admin → 全菜单
// org_admin   → 大部分业务菜单，缺：growth、ai-tests、ai-metrics、competitors
// brand_manager → 品牌/产品/事实/知识/审计/内容/报告
// content_editor → 知识/事实/内容（创建+编辑）
// analyst     → 只读：仪表盘/报告/可见性指标
// viewer      → 只读：仪表盘 + 系统总览

type RoleCode = string;

const ROLE_MENUS: Record<RoleCode, string[]> = {
  super_admin:  ["dashboard", "", "brands", "products", "facts", "knowledge", "search", "audits",
                 "questions", "ai-tests", "ai-metrics", "content", "calendar", "campaigns", "analytics", "seo-optimization", "tracking", "growth-performance", "growth-execution", "growth-loop", "growth-automation", "experiments", "publishing", "authority", "competitors", "growth", "reports", "audit-logs", "ops-dashboard"],
  org_admin:    ["dashboard", "", "brands", "products", "facts", "knowledge", "search", "audits",
                 "questions", "content", "calendar", "campaigns", "analytics", "seo-optimization", "tracking", "growth-performance", "growth-execution", "growth-loop", "growth-automation", "experiments", "publishing", "authority", "competitors", "reports"],
  brand_manager:["dashboard", "", "brands", "products", "facts", "knowledge", "search", "audits",
                 "content", "calendar", "campaigns", "analytics", "seo-optimization", "tracking", "growth-performance", "growth-execution", "growth-loop", "growth-automation", "experiments", "publishing", "authority", "reports"],
  content_editor:["dashboard", "", "facts", "knowledge", "search", "content", "calendar", "campaigns", "analytics", "seo-optimization", "tracking", "growth-performance", "growth-execution", "growth-loop", "growth-automation", "experiments", "publishing"],
  analyst:      ["dashboard", "", "analytics", "reports", "ai-metrics"],
  viewer:       ["dashboard", ""],
};

export function canAccess(path: string, role_code?: string, is_super_admin?: boolean): boolean {
  // super_admin：全路径放行（保持既有语义，不由本阶段改变超管来源）
  if (is_super_admin) return true;

  // 空角色：null / undefined / 空串 / 纯空白 → fail-closed
  if (role_code == null || role_code.trim() === "") return false;

  // 未知角色：不是 ROLE_MENUS 自身属性（六种合法角色）→ fail-closed。
  // 必须用 hasOwnProperty 自身属性检查而非 `in`：普通对象字面量的原型链上存在
  // toString/constructor/__proto__ 等继承成员，`in` 会将它们误判为合法角色，
  // 随后对函数类型的继承成员调用 .includes 会抛 TypeError。
  if (!Object.prototype.hasOwnProperty.call(ROLE_MENUS, role_code)) return false;

  // 合法角色 → 严格按 ROLE_MENUS 白名单匹配
  const allowList = ROLE_MENUS[role_code];
  const key = path.replace(/^\//, "").split("/")[0]; // "" 表示根页
  return allowList.includes(key); // allowList 中找不到的路径 key 天然 false（fail-closed）
}

export const ROLE_LABELS: Record<string, string> = {
  super_admin: "超级管理员",
  org_admin: "组织管理员",
  brand_manager: "品牌管理员",
  content_editor: "内容编辑",
  analyst: "数据分析师",
  viewer: "只读访客",
};

// === 按钮级权限（动作 → 允许的 role_code 列表） ===
// 基于后端 6 角色 seed + 31 权限码推导。super_admin 无条件放行。
// 说明：
//   create_brand / create_product / create_org — brand_manager 也可操作（单个品牌范围）
//   start_growth / start_ai_test — 仅 super_admin（影响范围大）
//   content_publish / audit_content — brand_manager 可做
//   读操作（view/search）所有人都可以

export type ActionCode =
  | "create_brand" | "create_product" | "delete_brand" | "delete_product"
  | "create_org" | "manage_team"
  | "create_fact" | "verify_fact"
  | "upload_knowledge" | "delete_knowledge"
  | "create_question" | "archive_question"
  | "start_audit"
  | "start_ai_test" | "review_ai_level"
  | "start_growth" | "execute_growth_task"
  | "create_competitor"
  | "create_authority" | "check_authority"
  | "generate_content" | "audit_content" | "publish_content"
  | "run_report"
  | "approve_monitoring_policy"
  | "all_writes"; // 所有写操作的超集

const ACTION_ROLES: Record<ActionCode, string[]> = {
  create_brand:    ["super_admin", "org_admin", "brand_manager"],
  create_product:  ["super_admin", "org_admin", "brand_manager"],
  delete_brand:    ["super_admin", "org_admin"],
  delete_product:  ["super_admin", "org_admin", "brand_manager"],
  create_org:      ["super_admin", "org_admin"],
  manage_team:     ["super_admin", "org_admin"],

  create_fact:     ["super_admin", "org_admin", "brand_manager", "content_editor"],
  verify_fact:     ["super_admin", "org_admin", "brand_manager"],

  upload_knowledge: ["super_admin", "org_admin", "brand_manager", "content_editor"],
  delete_knowledge: ["super_admin", "org_admin", "brand_manager"],

  create_question:  ["super_admin", "org_admin", "brand_manager"],
  archive_question: ["super_admin", "org_admin", "brand_manager"],

  start_audit:     ["super_admin", "org_admin", "brand_manager"],

  start_ai_test:   ["super_admin"],
  review_ai_level: ["super_admin"],

  start_growth:        ["super_admin"],
  execute_growth_task: ["super_admin"],

  create_competitor: ["super_admin", "org_admin", "brand_manager"],

  create_authority:  ["super_admin", "org_admin", "brand_manager"],
  check_authority:   ["super_admin", "org_admin", "brand_manager"],

  generate_content:  ["super_admin", "org_admin", "brand_manager", "content_editor"],
  audit_content:     ["super_admin", "org_admin", "brand_manager"],
  publish_content:   ["super_admin", "org_admin", "brand_manager"],

  run_report:        ["super_admin", "org_admin", "brand_manager", "analyst"],

  approve_monitoring_policy: ["super_admin", "org_admin", "brand_manager"],

  all_writes:        ["super_admin", "org_admin", "brand_manager", "content_editor"],
};

export function hasAction(action: ActionCode, role_code?: string, is_super_admin?: boolean): boolean {
  if (is_super_admin) return true;
  if (!role_code) return false; // 未登录 → 一律拒绝写操作
  const allow = ACTION_ROLES[action];
  if (!allow) return false;
  return allow.includes(role_code);
}

// 一键从 payload 取 role_code + is_super_admin 并判断
export function payloadCanAction(action: ActionCode): boolean {
  const p = getCurrentPayload();
  return hasAction(action, p?.role_code, p?.is_super_admin);
}

// 常见操作的中文提示（按钮无权限时用 tooltip 或 disabled 文案）
export const ACTION_HINTS: Record<ActionCode, string> = {
  create_brand:    "创建品牌",
  create_product:  "创建产品",
  delete_brand:    "删除品牌",
  delete_product:  "删除产品",
  create_org:      "创建组织",
  manage_team:     "管理团队",
  create_fact:     "创建事实",
  verify_fact:     "验证事实",
  upload_knowledge: "上传知识",
  delete_knowledge: "删除知识",
  create_question:  "添加问题",
  archive_question: "归档问题",
  start_audit:     "启动审计",
  start_ai_test:   "启动 AI 测试",
  review_ai_level: "AI 等级复核",
  start_growth:    "启动增长智能体",
  execute_growth_task: "执行增长任务",
  create_competitor: "创建竞品档案",
  create_authority:  "登记权威信源",
  check_authority:   "检查公开页面",
  generate_content:  "生成内容",
  audit_content:     "内容审核",
  publish_content:   "发布内容",
  run_report:        "运行报告",
  approve_monitoring_policy: "审批实验监控策略",
  all_writes:        "写操作",
};
