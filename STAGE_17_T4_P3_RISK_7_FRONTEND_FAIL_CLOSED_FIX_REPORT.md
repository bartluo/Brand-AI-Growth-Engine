# Stage 17 / T4 / P3 — RISK-7 前端 canAccess Fail-Closed 修复实施与验收报告

- 阶段：Stage 17 / T4 / P3 / Phase 2A（**独立实施阶段**，仅修复 RISK-7，不扩大范围）
- 报告日期：2026-12-04
- 工作目录：`D:\Brand AI Growth Engine`
- 修复目标：`frontend/src/lib/auth.ts` `canAccess()` 函数对空角色和未知角色默认放行（fail-open）的安全缺陷，改为 fail-closed
- 约束：不修改后端、不修改 ROLE_MENUS、不修改 hasAction、不修改业务页面、不修改 middleware、不修改依赖文件、不执行 Git 写操作

---

## 1. 修复前问题与根因

Phase 0 只读调查发现，`frontend/src/lib/auth.ts` L140-147 `canAccess()` 存在两处 fail-open 缺陷：

```typescript
// 修复前（auth.ts L140-147）
export function canAccess(path: string, role_code?: string, is_super_admin?: boolean): boolean {
  if (is_super_admin) return true;
  if (!role_code) return true;     // ← fail-open 点 1：空角色（null/undefined/空串）默认放行
  const allowList = ROLE_MENUS[role_code];
  if (!allowList) return true;     // ← fail-open 点 2：未知角色默认放行
  const key = path.replace(/^\//, "").split("/")[0];
  return allowList.includes(key);
}
```

- **根因**：两处 `return true` 的 fail-open 行为，源代码行内注释自述为"开发期默认放行"。
- **影响链**：`canAccess()` 唯一生产调用点为 `side-nav.tsx` L50 的菜单过滤（`ALL_NAV.filter((item) => canAccess(item.href, role_code, is_super))`）。空角色或未知角色用户登录后，SideNav 会渲染全部 17 个导航项，且 11 个无页面级守卫的业务页面可被直接输入 URL 访问。
- **实际风险**：仅影响 UI 层，后端有独立强制鉴权（JWT 验签 + 每请求查库 + RBAC strict），用户拿不到越权数据。但它是明确的 fail-open 安全缺陷，且与同文件内 `hasAction()` 的 fail-closed 策略不一致。

---

## 2. canAccess() 原始行为（修复前实测）

| 输入 | 修复前 canAccess | 修复后 canAccess | 修复前 hasAction |
|---|---|---|---|
| `is_super_admin=true`（任何 role_code） | **true**（全放行） | **true**（不变） | **true**（不变） |
| role_code=`null` | **true**（放行） | **false**（拒绝） | **false**（不变） |
| role_code=`undefined` | **true**（放行） | **false**（拒绝） | **false**（不变） |
| role_code=`""`（空串） | **true**（放行） | **false**（拒绝） | **false**（不变） |
| role_code=`"   "`（纯空白） | **true**（放行） | **false**（拒绝） | **false**（不变） |
| role_code=`"unknown"` | **true**（放行） | **false**（拒绝） | **false**（不变） |
| role_code=`"root"` | **true**（放行） | **false**（拒绝） | **false**（不变） |
| role_code=`"super_admin"` 非 is_super_admin | 按 ROLE_MENUS（本身全量） | **不变** | **不变** |
| role_code=合法角色 + 允许路径 | **true**（白名单） | **true**（不变） | **不变** |
| role_code=合法角色 + 禁止路径 | **false**（白名单） | **false**（不变） | **不变** |
| role_code=合法角色 + 未知路径 key | **false**（includes miss） | **false**（不变） | **不变** |

---

## 3. 修复后的授权语义

```typescript
// 修复后（auth.ts L140-154）
export function canAccess(path: string, role_code?: string, is_super_admin?: boolean): boolean {
  // A. super_admin：全路径放行（保持既有语义，不由本阶段改变超管来源）
  if (is_super_admin) return true;

  // B. 空角色：null / undefined / 空串 / 纯空白 → fail-closed
  if (role_code == null || role_code.trim() === "") return false;

  // C. 未知角色：不在 ROLE_MENUS 六种合法角色白名单 → fail-closed
  if (!(role_code in ROLE_MENUS)) return false;

  // D. 合法角色 → 严格按 ROLE_MENUS 白名单匹配
  const allowList = ROLE_MENUS[role_code];
  const key = path.replace(/^\//, "").split("/")[0];
  return allowList.includes(key); // allowList 中找不到的路径 key 天然 false（fail-closed）
}
```

语义分四层（严格按顺序）：

| 层级 | 条件 | 结果 | 备注 |
|---|---|---|---|
| A | `is_super_admin === true` | **true** | 保持既有 super_admin 全放行语义。不改变超管身份来源或 AuthContext 数据结构 |
| B | `role_code == null \|\| role_code.trim() === ""` | **false** | 覆盖 null / undefined / 空串 / 纯空白四类空角色 |
| C | `role_code in ROLE_MENUS === false` | **false** | 未知角色（不在六种合法角色中）一律拒绝，不映射到默认角色 |
| D | 合法角色 + allowList includes key | **true/false** | 严格按白名单匹配；合法角色的 allowList 内找不到的路径天然 false（fail-closed） |

**路径规范化规则保持不变**：`key = path.replace(/^\//, "").split("/")[0]`，根页为 `""`，取 URL 首段。

---

## 4. ROLE_MENUS 实际角色与路径矩阵（生产 auth.ts L128-138）

> 本阶段未修改 ROLE_MENUS，仅完整列出供对齐验证。✔＝允许，–＝禁止。

| 路径 key | 页面 | super_admin | org_admin | brand_manager | content_editor | analyst | viewer |
|---|---|:-:|:-:|:-:|:-:|:-:|:-:|
| `dashboard` | 仪表盘 | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| `""` | 系统总览（根） | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| `brands` | 品牌档案 | ✔ | ✔ | ✔ | – | – | – |
| `products` | 产品管理 | ✔ | ✔ | ✔ | – | – | – |
| `facts` | 品牌事实 | ✔ | ✔ | ✔ | ✔ | – | – |
| `knowledge` | 知识文档 | ✔ | ✔ | ✔ | ✔ | – | – |
| `search` | 检索测试 | ✔ | ✔ | ✔ | ✔ | – | – |
| `audits` | 官网诊断 | ✔ | ✔ | ✔ | – | – | – |
| `questions` | 问题库 | ✔ | ✔ | – | – | – | – |
| `ai-tests` | AI 测试 | ✔ | – | – | – | – | – |
| `ai-metrics` | 可见性指标 | ✔ | – | – | – | ✔ | – |
| `content` | GEO 内容 | ✔ | ✔ | ✔ | ✔ | – | – |
| `authority` | 权威信源 | ✔ | ✔ | ✔ | – | – | – |
| `competitors` | 竞品情报 | ✔ | ✔ | – | – | – | – |
| `growth` | 增长主控 | ✔ | – | – | – | – | – |
| `reports` | 报告中心 | ✔ | ✔ | ✔ | – | ✔ | – |
| `audit-logs` | 审计日志 | ✔ | – | – | – | – | – |

---

## 5. 六种角色完整测试结果

来源：`frontend/src/lib/__tests__/auth.canAccess.test.ts`（动态从 ROLE_MENUS 反射生成，不复制矩阵）

| 角色 | 测试数 | 允许路径断言 | 禁止路径断言 | ROLE_MATRIX 对齐 |
|---|---:|---:|---:|---:|
| super_admin | 20 | 17 条全 allowList 路径 → **全 true** | 0（白名单本身就是全量） | ✅ exact match |
| org_admin | 18 | 13 条 allowList → **全 true** | 4 条禁止路径 → **全 false** | ✅ exact match |
| brand_manager | 17 | 11 条 allowList → **全 true** | 6 条禁止路径 → **全 false** | ✅ exact match |
| content_editor | 17 | 6 条 allowList → **全 true** | 11 条禁止路径 → **全 false** | ✅ exact match |
| analyst | 17 | 4 条 allowList → **全 true** | 13 条禁止路径 → **全 false** | ✅ exact match（集合级比较，不依赖顺序） |
| viewer | 17 | 2 条 allowList → **全 true** | 15 条禁止路径 → **全 false** | ✅ exact match |

**说明**：ROLE_MATRIX 断言用"双向集合包含 + length"避免因测试中 `reflectAllowList` 按 ALL_KEYS 顺序产出与 EXPECTED_MATRIX 手工写顺序不同而误报。

---

## 6. 空角色与未知角色测试结果

### 空角色（12 个测试，全部 PASS）

| role_code 形式 | /dashboard | /authority | /（根页） |
|---|:-:|:-:|:-:|
| `null` | ✅ false | ✅ false | ✅ false |
| `undefined` | ✅ false | ✅ false | ✅ false |
| `""` 空串 | ✅ false | ✅ false | ✅ false |
| `"   "` 纯空白 | ✅ false | ✅ false | ✅ false |

### 未知角色（24 个测试，全部 PASS）

覆盖 8 种未知 role_code 字符串：`unknown`、`root`、`administrator`、`hacker`、`superadmin`、`ORG_ADMIN`（大小写变体）、`12345`、`role_that_does_not_exist`。每个未知角色 × 3 个路径（/dashboard、/audit-logs、/）→ 全部 **false**。

**关键验证点**：未知角色不会被"映射"为 org_admin、viewer 或其他任何合法角色——fail-closed 语义严格成立。

---

## 7. 未知路径测试结果

覆盖 9 种未知路径 key（首段不在 ALL_KEYS 中）：`/nonexistent`、`/super-secret`、`/authority-extra`、`/x-authority`、`/authority2`、`/AUTHORITY`（大小写不同）、`/secret-brand`、`/xyz/foo/bar`。5 个普通合法角色（viewer/analyst/content_editor/brand_manager/org_admin） × 9 路径 = 45 个测试，**全部 false**。

**说明**：`/authority/test` 虽含 authority 段，但其首段规范化后就是 `authority`（合法 key），不属于"未知路径"范畴——它是生产代码正确行为，不被列为未知路径测试样例。

**路径规范化额外断言（1 测试）**：
- `/authority/sub/1` → key=authority → ✅ org_admin true（子路径首段匹配）
- `/` → key="" → ✅ viewer true
- `authority/sub`（不带 / 前缀）→ ✅ org_admin true
- `/authority/secret-sub` → key=authority → viewer false（viewer 无 authority 权限）

---

## 8. super_admin 兼容性测试（3 测试 + 隐含覆盖）

| 场景 | 预期 | 结果 |
|---|---|---|
| `is_super_admin=true` + `role_code=undefined` + 任意路径 | **true**（超管标志优先） | ✅ |
| `is_super_admin=true` + `role_code="ghost"`（未知）+ 任意路径 | **true**（超管标志优先） | ✅ |
| `role_code="super_admin"`（非 is_super_admin 标志）× 17 路径 | 按 ROLE_MENUS 白名单（本身全量）→ 全 true | ✅ |

**结论**：super_admin 现有语义（is_super_admin 标志优先放行、super_admin 角色白名单本身全量）完全保持不变。

---

## 9. hasAction 回归结果（5 测试，全部 PASS）

| 断言组 | 断言数 | 结果 |
|---|---:|---|
| 空角色 → false（与修复前一致） | 4 | ✅ 全部 false |
| 未知角色 → false（与修复前一致） | 2 | ✅ 全部 false |
| 未知 ActionCode → false（与修复前一致） | 1 | ✅ false |
| super_admin 旁路保持不变 | 2 | ✅ 全 true |
| 合法角色白名单行为不变 | 4 | ✅ create_brand org_admin true / viewer false；start_ai_test super_admin true / org_admin false |

**结论**：hasAction() 既有 fail-closed 行为完全未变，未被本次 canAccess 修复影响。

---

## 10. 旧测试断言调整清单

### `frontend/src/components/__tests__/side-nav.test.tsx` — N4 用例

| 项 | 修改前 | 修改后 | 修改原因 |
|---|---|---|---|
| 测试标题 | `"未知角色/无角色命中 canAccess 默认 allow（安全技术债，仅固化当前行为）"` | `"N4：RISK-7 修复后 — 未知角色/空角色 canAccess 默认拒绝（fail-closed）"` | 描述目标态而非当前态 |
| canAccess("/authority", 未知角色) | `.toBe(true)` | `.toBe(false)` | fail-open → fail-closed |
| canAccess("/reports", 未知角色) | `.toBe(true)` | `.toBe(false)` | fail-open → fail-closed |
| canAccess("/reports", undefined) | `.toBe(true)` | `.toBe(false)` | fail-open → fail-closed |
| SideNav 组件层 | 期望渲染全部 17 个菜单（权威信源、审计日志等全存在） | 期望权威信源/审计日志/增长主控全部 **not.toBeInTheDocument()** | 未知角色 fail-closed 后所有菜单被过滤 |
| 对照断言（已知角色） | viewer false / viewer dashboard true（保留） | 保留不变 + 新增 org_admin authority true | 确认合法角色白名单未被修复误伤 |

**原则**：只修改与 RISK-7 直接相关的断言，不删除测试、不降低断言强度、不修改无关测试。

---

## 11. 完整 Vitest 结果

```
Test Files  9 passed (9)
     Tests  291 passed (291)
  Duration  9.26s
```

| 测试文件 | 测试数 | 结果 | 备注 |
|---|---:|---|---|
| auth.jwt.test.ts | 8 | ✅ PASS | 未修改 |
| auth.logout.test.ts | 6 | ✅ PASS | 未修改 |
| auth.storage.test.ts | 10 | ✅ PASS | 未修改 |
| **auth.canAccess.test.ts** | **193** | ✅ PASS | **本阶段新增** |
| api.blob.test.ts | 9 | ✅ PASS | 未修改 |
| api.fetch.test.ts | 25 | ✅ PASS | 未修改 |
| api.refresh.test.ts | 14 | ✅ PASS | 未修改 |
| side-nav.test.tsx | 8 | ✅ PASS | 仅 N4 用例改为 fail-closed |
| login.page.test.tsx | 18 | ✅ PASS | 未修改 |

**对比 P2 基线**：Vitest 从 P2 的 98 测试（P0+P1 新建的 39 测试 + P2 新建的 59 测试）增长到 291 测试，新增的 193 个全部来自本阶段 auth.canAccess.test.ts 专项测试。既有 98 个（不含 P2 后来新增的）全部保持通过。

---

## 12. node:test 结果

```
# tests 10
# pass 10
# fail 0
```

运行方式（既有 Wave 2.3 编译链，本阶段未修改）：
1. `npx.cmd tsc -p tsconfig.test.json` — 编译 auth.ts + api.ts + content-disposition 测试到 `.test-build/`
2. `node --test .test-build/src/lib/__tests__/api.content-disposition.test.js`

编译退出码 0，运行退出码 0，10/10 T1-T10 全部 PASS。

---

## 13. TypeScript 检查结果

| 检查项 | 命令 | 退出码 | 错误数 |
|---|---|---:|---:|
| 生产代码 | `npx.cmd tsc --noEmit` | 0 | **0** |
| 测试编译 | `npx.cmd tsc -p tsconfig.test.json` | 0 | **0**（编译成功） |

本阶段 auth.ts 修改未引入任何新的 TypeScript 类型错误。EXPECTED_MATRIX 的类型与 reflectAllowList 返回的类型完全兼容（都是 `string[]`）。

---

## 14. Next.js 构建结果

```
✓ Compiled successfully in 7.0s
✓ Collecting page data ...
✓ Generating static pages (22/22)
✓ Finalizing page optimization ...
```

- **22 routes 全部构建成功**（与 Phase 0 报告中的 22 routes 一致，本阶段未增减任何路由）
- **Middleware**：34.5 kB，未修改
- **Linting and checking validity of types**：构建内置 lint + 类型检查均通过
- **构建退出码 0**

---

## 15. 文件变更清单

| 文件 | 变更类型 | 具体改动 | 行数变化 |
|---|---|---|---|
| `frontend/src/lib/auth.ts` | **修改（生产代码）** | `canAccess()` 函数体重写，两处 fail-open `return true` 改为 fail-closed，增加空角色和未知角色显式拒绝分支 | +7 / -3 |
| `frontend/src/lib/__tests__/auth.canAccess.test.ts` | **新增（测试）** | 193 个专项测试，六角色全矩阵 + 空角色四类 + 8 未知角色 + 9 未知路径 × 5 角色 + super_admin 旁路 + hasAction 回归 | 新建 ~185 行 |
| `frontend/src/components/__tests__/side-nav.test.tsx` | **修改（测试）** | N4 用例从"固化 fail-open 当前行为"改为"断言 fail-closed 目标态" | 标题改 + 断言翻转 |

**明确未修改（按授权范围）：**
- ✅ 后端任何文件（backend/ 全程未触碰）
- ✅ ROLE_MENUS 角色路径映射表（保持原样）
- ✅ hasAction() 函数（保持原样）
- ✅ middleware.ts（Edge 路由守卫，未触碰）
- ✅ AuthProvider / 登录登出 / JWT 逻辑（未触碰）
- ✅ 业务页面（brands/products/content 等 11 个，未触碰）
- ✅ package.json / package-lock.json（未触碰）
- ✅ Docker / alembic 迁移（未触碰）
- ✅ RISK-FE-1 页面级守卫（本阶段授权明确禁止，未实施）

---

## 16. Git 前后状态

### 执行前（Phase 0 基线快照）

| 项 | 值 |
|---|---|
| 分支 | `master` |
| HEAD | `45b773ba0f0733ca12df2576ddf35191796b83b6` |
| 暂存区 | 空 |
| 工作区已跟踪变更 | 5 文件：backend 2 + frontend 3（历史 P0+P1/BUG-1/RISK-1 工作） |
| 未跟踪文件 | 35+（历史报告、测试脚本、e2e 工件等） |

### 执行后（本阶段结束）

| 项 | 值 | 变化 |
|---|---|---|
| 分支 | `master` | **不变** |
| HEAD | `45b773ba0f0733ca12df2576ddf35191796b83b6` | **不变**（本阶段零 Git 写操作） |
| 暂存区 | 空 | **不变** |
| 工作区已跟踪变更 | 6 文件：backend 2 + frontend 4（+ frontend/src/lib/auth.ts） | **+1（本阶段唯一已跟踪文件）** |
| 未跟踪文件 | 36+（新增 auth.canAccess.test.ts） | **+1（本阶段唯一未跟踪新文件）** |

**本阶段执行过的 Git 命令**：仅 `git rev-parse`、`git status`、`git diff`、`git diff --check`（全部只读，无 add/commit/push/checkout/reset/clean/stash）。

**历史未提交文件**：原样保留，未触碰、未清理、未覆盖、未回滚。

---

## 17. 未解决问题及后续风险

### 与本阶段直接相关（非阻断）

| 编号 | 描述 | 严重性 | 处置建议 |
|---|---|---|---|
| FUP-7-1 | **未知角色登录后 SideNav 零菜单**：用户持未知 role_code（如手工改了 JWT 的 role_code 字段）登录，修复后 SideNav 会渲染空菜单壳（仅剩系统总览根页？否——根页 "" 也是合法 key，但未知角色先被第二层检查拦截了，所以连根页都不会显示）。这是 fail-closed 的预期行为，但用户可能困惑。 | 低（预期行为） | 前端可考虑给空角色/未知角色加一条"无权限访问任何菜单"的轻提示。**不在本阶段修复范围内**。 |
| FUP-7-2 | **is_super_admin=true 但 role_code 为空时的语义**：当前 `if (is_super_admin) return true` 先于空角色检查执行，即 `is_super_admin=true` 时空 role_code 仍全放行。这是 super_admin 旁路的显式设计（与修复前一致），不是本阶段引入的。 | 无（既存设计） | 可考虑在 AuthContext 层保证 is_super_admin=true 和 role_code 非空不冲突，但不在本阶段范围。 |

### 不在本阶段范围但仍存在

| 编号 | 描述 | 关联 |
|---|---|---|
| RISK-FE-1 | 11 个业务页面缺少页面级访问控制（仅隐藏菜单，直输 URL 可进） | 下一阶段 |
| RISK-BE-1 | `require_role` 使用 JWT 角色快照而非查库角色，存在角色降级残留窗口 | 下一阶段（后端） |
| RISK-BE-2 | 宽松模式 rbac_strict=false 匿名放行（但生产 fail-closed 阻断） | 已知 |
| RISK-BE-3 | 超管授予端点缺少二次约束 | 已知 |
| RISK-BE-4 | API Key 创建期不校验未知 role_code | 下一阶段（后端） |

---

## 最终结论

### 结论：**PASS**

**依据**：

1. ✅ **RISK-7 核心缺陷已修复**：`canAccess()` 对空角色（null/undefined/空串/纯空白）、未知角色、未知路径全部 fail-closed（返回 false）
2. ✅ **六种合法角色 ROLE_MENUS 行为完全保持不变**：矩阵全量 17×6 交叉验证通过
3. ✅ **super_admin 旁路语义完全保持不变**：is_super_admin 标志优先放行
4. ✅ **hasAction() 行为完全未变**：回归测试全绿
5. ✅ **Vitest 291/291 全绿**（P2 基线 98 全部保持 + 本阶段新增 193 全部 PASS）
6. ✅ **node:test 10/10 全绿**（编译链 + 运行）
7. ✅ **生产 TypeScript 0 错误**
8. ✅ **Next.js build 22 routes 成功**
9. ✅ **git diff --check 通过**（仅 CRLF/LF 警告，无 whitespace 错误）
10. ✅ **变更范围严格受控**：仅修改 `frontend/src/lib/auth.ts`（生产代码 1 处函数体）+ 1 个测试文件更新 + 1 个测试文件新增，未触碰任何授权范围禁止修改的文件
11. ✅ **Git 历史完整保留**：HEAD 未变、历史未提交文件原样保留、本阶段零 Git 写操作
12. ✅ **无后端改动**、无 middleware 改动、无依赖改动、无数据库改动、无 RISK-FE-1 实施

---

## 附录 A：完整验证命令记录

| # | 命令 | 退出码 | 结果 |
|---|---|---:|---|
| 1 | `git rev-parse --abbrev-ref HEAD` | 0 | `master` |
| 2 | `git rev-parse HEAD` | 0 | `45b773ba0f0733ca12df2576ddf35191796b83b6` |
| 3 | `git status --porcelain=v1` | 0 | 6 已跟踪 + 36+ 未跟踪（含历史 + 本阶段） |
| 4 | `git diff --check HEAD` | 0 | 通过（仅 CRLF 警告） |
| 5 | `cd frontend && npm run test:unit` | 0 | **291/291 Vitest** |
| 6 | `cd frontend && npx tsc -p tsconfig.test.json` | 0 | 编译成功（node:test 资产） |
| 7 | `cd frontend && node --test .test-build/src/lib/__tests__/api.content-disposition.test.js` | 0 | **10/10 node:test** |
| 8 | `cd frontend && npx tsc --noEmit` | 0 | **0 TypeScript 错误** |
| 9 | `cd frontend && npm run build` | 0 | **22 routes Next.js build** |

## 附录 B：本阶段未触碰的生产文件（按 Phase 0 调查清单交叉）

`backend/` 全部路由、auth 模块、middleware、resolver、dependencies、resource_guard、rbac、Alembic 迁移、测试；`frontend/src/middleware.ts`；`frontend/src/app/{brands,products,facts,knowledge,questions,authority,competitors,audits,content,ai-tests,growth,audit-logs,dashboard,reports,ai-metrics,questions}/page.tsx`；`frontend/src/lib/api.ts`；`frontend/src/app/login/page.tsx`；所有 Docker / 数据库 / 配置文件；`package.json` / `package-lock.json`。

---

**本阶段到此完成并停止。未提交 Git，未启动 RISK-FE-1，未实施前端页面守卫，未修改后端 RBAC，未修改 middleware，未改变 AuthContext 数据结构。等待人工验收和下一阶段授权。**
