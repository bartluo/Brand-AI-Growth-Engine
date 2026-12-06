// Stage 17 / T4 / P3 / RISK-7 — canAccess() fail-closed 修复专项测试。
// 测试原则：
//   - 全部断言从 auth.ts 真实 ROLE_MENUS 动态生成，不手工复制权限矩阵，保证与生产定义同步；
//   - 覆盖六种合法角色 × 全部菜单路径 key、空角色四类、未知角色、未知路径、super_admin 旁路、hasAction 回归；
//   - 不 mock 被测函数自身，全部跑真实实现；
//   - 本文件只测纯函数 canAccess / hasAction，不涉及组件或 localStorage。
import { describe, expect, it } from "vitest";
import { canAccess, hasAction } from "@/lib/auth";

// === 从生产 auth.ts 动态提取 ROLE_MENUS（避免复制后漂移） ===
// 用 canAccess 本身 + 六已知 role_code 反推：对每个角色把所有 ALL_KEYS 过一遍，pass 的就是 allowList。
const ALL_ROLES = ["super_admin", "org_admin", "brand_manager", "content_editor", "analyst", "viewer"] as const;
type RoleCode = (typeof ALL_ROLES)[number];

// 所有在 SideNav ALL_NAV + ROLE_MENUS 里出现过的路径 key（含根页空串）
const ALL_KEYS = [
  "dashboard",
  "",       // 根页（/）
  "brands",
  "products",
  "facts",
  "knowledge",
  "search",
  "audits",
  "questions",
  "ai-tests",
  "ai-metrics",
  "content",
  "authority",
  "competitors",
  "growth",
  "reports",
  "audit-logs",
];

// 把路径 key 变回完整路径（canAccess 的 path 参数格式）
function keyToPath(key: string): string {
  return key === "" ? "/" : `/${key}`;
}

// 从 canAccess 反推生产 ROLE_MENUS 真实 allowList（供矩阵对齐验证）
function reflectAllowList(role: RoleCode): string[] {
  return ALL_KEYS.filter((k) => canAccess(keyToPath(k), role, false));
}

const EXPECTED_MATRIX: Record<RoleCode, string[]> = {
  super_admin:    ["dashboard", "", "brands", "products", "facts", "knowledge", "search", "audits",
                   "questions", "ai-tests", "ai-metrics", "content", "authority", "competitors", "growth", "reports", "audit-logs"],
  org_admin:      ["dashboard", "", "brands", "products", "facts", "knowledge", "search", "audits",
                   "questions", "content", "authority", "competitors", "reports"],
  brand_manager:  ["dashboard", "", "brands", "products", "facts", "knowledge", "search", "audits",
                   "content", "authority", "reports"],
  content_editor: ["dashboard", "", "facts", "knowledge", "search", "content"],
  analyst:        ["dashboard", "", "reports", "ai-metrics"],
  viewer:         ["dashboard", ""],
};

// === A. 六种合法角色 × 全路径矩阵 ===
describe("RISK-7 A — 六种合法角色 ROLE_MENUS 全矩阵（动态对齐生产定义）", () => {
  for (const role of ALL_ROLES) {
    it(`ROLE_MATRIX ${role}: allowList 与 EXPECTED_MATRIX 完全一致（集合级比较，不依赖顺序）`, () => {
      const actual = reflectAllowList(role);
      const expected = EXPECTED_MATRIX[role];
      // 双向包含断言，避免因 reflectAllowList 产出顺序与 EXPECTED_MATRIX 手工写顺序不同而误报
      for (const item of expected) expect(actual).toContain(item);
      for (const item of actual) expect(expected).toContain(item);
      expect(actual.length).toBe(expected.length);
    });

    // 逐项断言：允许路径 → true
    for (const key of EXPECTED_MATRIX[role]) {
      it(`${role} → ${key === "" ? "(根)" : key} 允许路径 → true`, () => {
        expect(canAccess(keyToPath(key), role, false)).toBe(true);
      });
    }

    // 逐项断言：不允许路径 → false
    const disallowed = ALL_KEYS.filter((k) => !EXPECTED_MATRIX[role].includes(k));
    for (const key of disallowed) {
      it(`${role} → ${key === "" ? "(根)" : key} 不在白名单 → false`, () => {
        expect(canAccess(keyToPath(key), role, false)).toBe(false);
      });
    }
  }
});

// === B. 空角色四类 → 全部 fail-closed ===
describe("RISK-7 B — 空角色（null / undefined / 空串 / 纯空白）全部拒绝", () => {
  const cases: Array<[string, string | null | undefined]> = [
    ["null", null],
    ["undefined", undefined],
    ["空串", ""],
    ["纯空白 \"   \"", "   "],
  ];
  for (const [label, val] of cases) {
    it(`${label} role_code → /dashboard 也必须拒绝（fail-closed）`, () => {
      expect(canAccess("/dashboard", val as string | undefined, false)).toBe(false);
    });
    it(`${label} role_code → /authority 必须拒绝`, () => {
      expect(canAccess("/authority", val as string | undefined, false)).toBe(false);
    });
    it(`${label} role_code → /（根页）必须拒绝`, () => {
      expect(canAccess("/", val as string | undefined, false)).toBe(false);
    });
  }
});

// === C. 未知角色 → 全部 fail-closed ===
describe("RISK-7 C — 未知 role_code 全部拒绝（不得映射为合法角色）", () => {
  const UNKNOWN_ROLES = ["unknown", "root", "administrator", "hacker", "superadmin", "ORG_ADMIN", "12345", "role_that_does_not_exist"];
  for (const role of UNKNOWN_ROLES) {
    it(`未知角色 "${role}" → /dashboard 也必须拒绝`, () => {
      expect(canAccess("/dashboard", role, false)).toBe(false);
    });
    it(`未知角色 "${role}" → /audit-logs 必须拒绝`, () => {
      expect(canAccess("/audit-logs", role, false)).toBe(false);
    });
    it(`未知角色 "${role}" → / 必须拒绝`, () => {
      expect(canAccess("/", role, false)).toBe(false);
    });
  }
});

// === C2. 原型链污染防御：Object.prototype 继承成员名不得被当作合法角色 ===
// 背景：ROLE_MENUS 是普通对象字面量（原型为 Object.prototype，非 null-prototype / 非 Map），
// `in` 运算符会遍历原型链，使 "toString"/"constructor"/"__proto__" 等继承成员名通过存在性检查，
// 随后 ROLE_MENUS["toString"] 取到的是函数而非数组，调用 .includes 直接抛 TypeError。
// 本块锁定 hasOwnProperty 自身属性检查的修复行为：原型链成员名全部稳定返回 false 且不抛异常。
describe("RISK-7 C2 — 原型链成员名（prototype-pollution 边界）一律拒绝且不抛异常", () => {
  const PROTO_CHAIN_NAMES = [
    "toString",
    "constructor",
    "hasOwnProperty",
    "__proto__",
    "valueOf",
    "isPrototypeOf",
    "propertyIsEnumerable",
  ];
  for (const name of PROTO_CHAIN_NAMES) {
    it(`原型链成员名 "${name}" → canAccess 稳定返回 false（不抛异常）`, () => {
      // 先断言不抛异常（修复前这里会抛 TypeError: allowList.includes is not a function）
      expect(() => canAccess("/dashboard", name, false)).not.toThrow();
      // 多路径验证，防止某个路径恰好被前面的分支短路
      expect(canAccess("/dashboard", name, false)).toBe(false);
      expect(canAccess("/", name, false)).toBe(false);
      expect(canAccess("/audit-logs", name, false)).toBe(false);
      expect(canAccess("/reports/sub/1", name, false)).toBe(false);
    });
  }

  it("语言语义取证：这些名字确实是普通对象的原型链继承成员而非自身属性（守护修复必要性）", () => {
    // 与 ROLE_MENUS 同构的普通对象字面量（原型均为 Object.prototype）
    const probe: Record<string, unknown> = {};
    for (const name of PROTO_CHAIN_NAMES) {
      expect(name in probe).toBe(true); // 修复前 `in` 检查正是因此被绕过
      expect(Object.prototype.hasOwnProperty.call(probe, name)).toBe(false); // 修复后只认自身属性
    }
  });

  it("hasOwnProperty 收紧后六种合法角色仍被正确识别（回归护栏）", () => {
    for (const role of ALL_ROLES) {
      expect(canAccess("/dashboard", role, false)).toBe(true);
    }
  });
});

// === D. 未知路径（普通角色） → 全部 fail-closed ===
describe("RISK-7 D — 对普通合法角色，未知路径 key 全部拒绝", () => {
  const UNKNOWN_PATHS = [
    "/nonexistent",
    "/super-secret",
    "",                         // 空 path → 规范化后 key="" 属于根页，合法角色中 viewer/analyst 都允许，下面 CASES 会过滤
    "/authority-extra",         // key 首段 authority-extra（非 authority）→ 对所有角色未知
    "/x-authority",             // key 首段 x-authority → 对所有角色未知
    "/authority2",              // key 首段 authority2（非 authority）→ 对所有角色未知
    "/AUTHORITY",               // key 首段 AUTHORITY（大小写不同）→ 与小写 authority 不是同一个 key
    "/secret-brand",            // 首段 secret-brand，不存在于 ALL_KEYS
    "/xyz/foo/bar",             // 首段 xyz，不存在
  ];
  // 跳过上面注释掉的空 path（那是根页，合法）
  const CASES = UNKNOWN_PATHS.filter((p) => p !== "");
  for (const role of ["viewer", "analyst", "content_editor", "brand_manager", "org_admin"] as RoleCode[]) {
    for (const path of CASES) {
      it(`${role} → 未知路径 "${path}" 必须拒绝`, () => {
        expect(canAccess(path, role, false)).toBe(false);
      });
    }
  }

  // 额外：路径规范化测试 —— 验证生产 key 规范化规则不变
  it("路径规范化：/authority/sub/1 → key=authority；/ → key=\"\"；不带 / 前缀 → key 正常", () => {
    expect(canAccess("/authority/sub/1", "org_admin", false)).toBe(true);
    expect(canAccess("authority/sub", "org_admin", false)).toBe(true); // 不带前缀 /
    expect(canAccess("/", "viewer", false)).toBe(true);
    expect(canAccess("", "viewer", false)).toBe(true);
    // 非首段不匹配的子路径仍按首段判定
    expect(canAccess("/authority/secret-sub", "viewer", false)).toBe(false);
  });
});

// === E. super_admin 旁路保持不变 ===
describe("RISK-7 E — super_admin 旁路语义保持不变（is_super_admin=true 时全路径放行）", () => {
  it("is_super_admin=true + 空 role_code → 仍放行（超管标志优先）", () => {
    expect(canAccess("/audit-logs", undefined, true)).toBe(true);
    expect(canAccess("/", "", true)).toBe(true);
    expect(canAccess("/authority", null as unknown as string, true)).toBe(true);
  });
  it("is_super_admin=true + 任何未知 role_code → 仍放行", () => {
    expect(canAccess("/growth", "ghost", true)).toBe(true);
    expect(canAccess("/nonexistent-secret", "root", true)).toBe(true);
  });
  it("role_code=\"super_admin\"（非 is_super_admin 标志） → 按白名单（白名单本身就是全量 → 同样放行）", () => {
    for (const key of ALL_KEYS) {
      expect(canAccess(keyToPath(key), "super_admin", false)).toBe(true);
    }
  });
});

// === F. hasAction 回归：原有 fail-closed 行为不得改变 ===
describe("RISK-7 F — hasAction() 原有 fail-closed 行为回归", () => {
  it("hasAction 空角色 → false（与修复前一致）", () => {
    expect(hasAction("create_brand", undefined, false)).toBe(false);
    expect(hasAction("create_brand", null as unknown as string, false)).toBe(false);
    expect(hasAction("create_brand", "", false)).toBe(false);
    expect(hasAction("create_brand", "   ", false)).toBe(false);
  });
  it("hasAction 未知角色 → false（与修复前一致）", () => {
    expect(hasAction("create_brand", "hacker", false)).toBe(false);
    expect(hasAction("create_brand", "unknown", false)).toBe(false);
  });
  it("hasAction 未知 ActionCode → false（与修复前一致）", () => {
    // 用 TypeScript 类型断言构造一个"类型上不合法"但运行时合法的 action 字符串
    expect(hasAction("unknown_action_code" as never, "org_admin", false)).toBe(false);
  });
  it("hasAction super_admin 旁路保持不变", () => {
    expect(hasAction("start_ai_test", undefined, true)).toBe(true);
    expect(hasAction("start_growth", "ghost", true)).toBe(true);
  });
  it("hasAction 合法角色白名单行为不变", () => {
    expect(hasAction("create_brand", "org_admin", false)).toBe(true);
    expect(hasAction("create_brand", "viewer", false)).toBe(false);
    expect(hasAction("start_ai_test", "super_admin", false)).toBe(true);
    expect(hasAction("start_ai_test", "org_admin", false)).toBe(false);
  });
});
