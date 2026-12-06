# Stage 17 / T4 / P3 / Phase 2A-F1 — RISK-7 ROLE_MENUS 原型链边界补充验证与修正报告

- 阶段：Stage 17 / T4 / P3 / Phase 2A-F1（针对 Phase 2A fail-closed 修复的定向安全补充检查）
- 报告日期：2026-12-04
- 工作目录：`D:\Brand AI Growth Engine`
- 触发原因：Phase 2A 的 `canAccess()` 使用 `if (!(role_code in ROLE_MENUS))` 判断角色合法性，需确认 `in` 是否会把对象原型链继承成员误判为合法角色
- 执行约束：仅修改 `canAccess()` 中角色存在性检查的最小代码 + 新增定向测试；不改 ROLE_MENUS / hasAction / 业务页面 / 后端 / middleware / 依赖 / AuthContext；零 Git 写操作

---

## 1. ROLE_MENUS 的实际数据结构

来源：[frontend/src/lib/auth.ts](file:///d:/Brand%20AI%20Growth%20Engine/frontend/src/lib/auth.ts#L128-L138) L128-138（运行实测 + 源码双证据）

| 维度 | 实测结果 |
|---|---|
| 声明形式 | **普通对象字面量**：`const ROLE_MENUS: Record<RoleCode, string[]> = { super_admin: [...], ... }` |
| 原型 | `Object.getPrototypeOf(ROLE_MENUS) === Object.prototype`（运行实测：同构对象 `true`） |
| 是否 null-prototype | **否**（未使用 `Object.create(null)`） |
| 是否 Map / Set | **否**，是 plain object |
| 自身合法角色 | 6 个：super_admin / org_admin / brand_manager / content_editor / analyst / viewer |
| 原型链 | 继承 `Object.prototype` 的全部成员（toString、constructor、hasOwnProperty、__proto__、valueOf、isPrototypeOf、propertyIsEnumerable 等） |

结论：因原型是 `Object.prototype`，`in` 运算符（遍历整条原型链）对继承成员名会返回 `true`，存在被误判的语言层条件。

---

## 2. 原型链测试结果（真实运行证据）

### 2.1 探测方法

先 `npx tsc -p tsconfig.test.json` 编译生产 `auth.ts`，再用临时脚本调用**真实编译产物 `canAccess`**（非模拟、非复制实现），对 7 个原型链名字逐一记录四元组。临时脚本放在 gitignored 构建产物目录 `.test-build/`，运行后已删除（`Glob probe*` 复测无残留）。

### 2.2 四元组结果（普通对象字面量，与 ROLE_MENUS 同构）

| role_code 输入 | `role_code in ROLE_MENUS` | `hasOwnProperty.call(...)` | `ROLE_MENUS[role_code]` 类型 | 修复前 `canAccess("/dashboard", role)` |
|---|:-:|:-:|---|---|
| `"toString"` | **true** | false | function | **抛 TypeError** |
| `"constructor"` | **true** | false | function | **抛 TypeError** |
| `"hasOwnProperty"` | **true** | false | function | **抛 TypeError** |
| `"__proto__"` | **true** | false | object（原型对象） | **抛 TypeError** |
| `"valueOf"` | **true** | false | function | **抛 TypeError** |
| `"isPrototypeOf"` | **true** | false | function | **抛 TypeError** |
| `"propertyIsEnumerable"` | **true** | false | function | **抛 TypeError** |

### 2.3 缺陷确认（真实运行，非推断）

修复前对 7 个名字 × 3 个路径共 21 次调用，**全部抛出同一个异常**：

```
TypeError: allowList.includes is not a function
```

调用链：`"toString" in ROLE_MENUS` 为 true（命中原型链）→ 角色检查被通过 → `ROLE_MENUS["toString"]` 取到的是 **Object.prototype.toString 函数**而非数组 → 对函数调用 `.includes()` → TypeError。

同时确认生产编译产物确实含 `in` 检查（探测脚本输出 `PRODUCTION_USES_IN_OPERATOR: true`）。

### 2.4 影响评估

- 这比 Phase 0 设想的"误判为合法角色"更严重：不是静默放行，而是**未捕获运行时异常**。
- `canAccess` 唯一生产调用点 [side-nav.tsx](file:///d:/Brand%20AI%20Growth%20Engine/frontend/src/components/side-nav.tsx#L49-L52) L50 在 `ALL_NAV.filter(item => canAccess(...))` 回调中调用；一旦 JWT 的 role_code 被污染为这些名字（本地篡改、异常后端返回、脏数据），filter 回调抛错会导致整个 SideNav React 渲染崩溃（白屏/错误边界），属可用性 + 安全边界缺陷。
- 触发前提：role_code 等于原型链成员名。正常后端只签发 6 个合法角色，故真实利用面有限，但 fail-closed 函数对任何输入都不应抛异常。
- 普通未知字符串（如 `"ghost"`、`"root"`）修复前已正确返回 false——缺陷仅存在于原型链继承成员名这一特定集合。

---

## 3. 是否发现缺陷：**是**

| 项 | 结论 |
|---|---|
| 缺陷性质 | `in` 运算符遍历原型链，把 Object.prototype 继承成员误判为合法角色，进而对非数组值调用 `.includes()` 抛 TypeError |
| 严重性 | 中（fail-closed 函数对特定输入抛未捕获异常，可导致菜单组件渲染崩溃；正常 6 角色不受影响） |
| 与 RISK-7 关系 | 属 RISK-7 fail-closed 修复的遗留边界：Phase 2A 堵住了空角色和普通未知角色，但 `in` 检查残留原型链缺口 |
| 是否静默放行 | 否（实际表现为抛异常而非放行；`__proto__` 因取到原型对象同样在 `.includes` 处抛错） |

---

## 4. 是否实施修正：**是（最小修正，单点替换）**

[frontend/src/lib/auth.ts](file:///d:/Brand%20AI%20Growth%20Engine/frontend/src/lib/auth.ts#L147-L151) L147-151，仅替换角色存在性检查一行：

```diff
-  // 未知角色：不在 ROLE_MENUS 合法角色白名单 → fail-closed
-  if (!(role_code in ROLE_MENUS)) return false;
+  // 未知角色：不是 ROLE_MENUS 自身属性（六种合法角色）→ fail-closed。
+  // 必须用 hasOwnProperty 自身属性检查而非 `in`：普通对象字面量的原型链上存在
+  // toString/constructor/__proto__ 等继承成员，`in` 会将它们误判为合法角色，
+  // 随后对函数类型的继承成员调用 .includes 会抛 TypeError。
+  if (!Object.prototype.hasOwnProperty.call(ROLE_MENUS, role_code)) return false;
```

修正要点与合规性：

- 用 `Object.prototype.hasOwnProperty.call(...)` 而非 `ROLE_MENUS.hasOwnProperty(...)`：即使对象自身存在名为 `hasOwnProperty` 的键也不受影响，且不依赖对象原型上的方法被覆盖。
- **不修改** ROLE_MENUS（未改为 null-prototype 对象，矩阵零变动）。
- **不修改** hasAction、super_admin 分支、空角色分支、路径规范化规则。
- 修正后复测（真实编译产物）：
  - `PRODUCTION_USES_IN_OPERATOR: false`（生产已无 `in` 检查）
  - 7 个原型链名字 × 3 路径共 21 次调用 **全部稳定返回 `false`，零异常**。
  - 合法角色对照不变：viewer /dashboard → true、viewer /audit-logs → false、超管标志 → true、空角色 → false、普通未知角色 → false。

---

## 5. 新增测试

在 [auth.canAccess.test.ts](file:///d:/Brand%20AI%20Growth%20Engine/frontend/src/lib/__tests__/auth.canAccess.test.ts#L124-L165) 新增 `RISK-7 C2` describe 块，共 **9 个测试**：

| 测试 | 数量 | 断言内容 |
|---|---:|---|
| 7 个原型链名字逐个验证 | 7 | `expect(() => canAccess(...)).not.toThrow()`（不抛异常）+ 对 `/dashboard`、`/`、`/audit-logs`、`/reports/sub/1` 四路径全部 `.toBe(false)` |
| 语言语义取证 | 1 | 同构普通对象上 `name in probe === true` 而 `hasOwnProperty(probe, name) === false`，守护"为什么必须用 hasOwnProperty"的修复必要性，防回归 |
| 合法角色回归护栏 | 1 | hasOwnProperty 收紧后 6 个合法角色对 /dashboard 仍全部 true |

覆盖输入：`toString`、`constructor`、`hasOwnProperty`、`__proto__`、`valueOf`、`isPrototypeOf`、`propertyIsEnumerable`（任务书 7 个全覆盖）。

`auth.canAccess.test.ts` 测试总数：193（Phase 2A）→ **202**（本阶段 +9）。

---

## 6. 完整回归结果

| # | 验证项 | 命令 | 退出码 | 结果 |
|---|---|---|---:|---|
| 1 | RISK-7 专项 + 全量 Vitest | `npm run test:unit` | 0 | **9 文件 / 300 测试全部 PASS**（Phase 2A 为 291，+9 原型链测试） |
| 2 | 生产 TypeScript 检查 | `npx tsc --noEmit` | 0 | **0 错误** |
| 3 | 测试 TypeScript 检查 | `npx tsc -p tsconfig.test.json` | 0 | **0 错误**（编译成功） |
| 4 | node:test 套件 | `node --test .test-build/src/lib/__tests__/api.content-disposition.test.js` | 0 | **10/10 PASS** |
| 5 | Next.js production build | `npm run build` | 0 | **22 routes 全部成功**，Middleware 34.5 kB，内置 lint/类型检查通过 |
| 6 | git diff 空白检查 | `git diff --check HEAD` | 0 | 通过（无 whitespace 错误，仅既存 CRLF/LF 提示） |

既有测试全部保持通过，无回归：

- 六合法角色全矩阵（A 块）：PASS
- 空角色四类（B 块）：PASS
- 普通未知角色 8 种（C 块）：PASS
- 未知路径 × 5 角色 + 路径规范化（D 块）：PASS
- super_admin 旁路（E 块）：PASS
- hasAction fail-closed 回归（F 块）：PASS
- side-nav 组件测试 8 个（含 N4 fail-closed）：PASS
- auth.jwt / auth.storage / auth.logout / api.* / login.page：全部 PASS

---

## 7. 文件变更清单

| 文件 | 变更类型 | 具体改动 |
|---|---|---|
| `frontend/src/lib/auth.ts` | 修改（生产代码，1 处） | `canAccess()` 角色存在性检查由 `!(role_code in ROLE_MENUS)` 改为 `!Object.prototype.hasOwnProperty.call(ROLE_MENUS, role_code)`，含 3 行解释注释；函数其余分支、ROLE_MENUS、hasAction 均未动 |
| `frontend/src/lib/__tests__/auth.canAccess.test.ts` | 修改（测试，+1 describe 块） | 新增 C2 原型链边界测试 9 个；既有 A/B/C/D/E/F 块断言零改动 |

**明确未修改**：ROLE_MENUS 矩阵、hasAction、side-nav.tsx、middleware.ts、AuthContext/登录登出/JWT、全部业务页面、后端任何文件、package.json / package-lock.json、Docker / 数据库 / 迁移。

**临时文件清理**：探测脚本 `.test-build/probe_proto.cjs` 已删除（`.test-build/` 本身为 gitignored 编译产物目录，非源码、非历史未提交文件；`Glob probe*` 复测无残留）。

---

## 8. Git 前后状态

### 执行前

| 项 | 值 |
|---|---|
| 分支 | `master` |
| HEAD | `45b773ba0f0733ca12df2576ddf35191796b83b6` |
| 暂存区 | 空 |
| 已跟踪修改 | 7 文件（backend 2 + frontend 5，含 Phase 2A 已修改的 auth.ts） |
| 未跟踪 | 历史报告/测试/e2e 工件等（含 Phase 2A 报告与 auth.canAccess.test.ts） |

### 执行后

| 项 | 值 | 变化 |
|---|---|---|
| 分支 | `master` | **不变** |
| HEAD | `45b773ba0f0733ca12df2576ddf35191796b83b6` | **不变**（零 Git 写操作） |
| 暂存区 | 空 | **不变** |
| 已跟踪修改 | 仍为同样 7 文件（auth.ts 在 Phase 2A 基础上追加本次单点修改，条目数不增） | 无新增已跟踪条目 |
| 未跟踪 | 原集合 + 本报告 | 仅 +1 报告文件 |

本阶段执行的 Git 命令仅 `rev-parse`、`status`、`diff`、`diff --check`、`ls-files`（全部只读）。未执行 add / commit / push / reset / checkout / clean / stash，历史未提交工作原样保留。

---

## 9. 未解决问题及后续风险

| 编号 | 描述 | 严重性 | 处置 |
|---|---|---|---|
| FUP-F1-1 | `ROLE_LABELS`（同文件 L156）也是普通对象字面量，side-nav.tsx L76 用 `ROLE_LABELS[role_code \|\| ""]` 读取标签；原型链名字会取到函数而非字符串，但该处有 `\|\| role_code \|\| "—"` 兜底且仅用于展示，不产生安全决策，不会崩。 | 低 | 不在本阶段范围；如需彻底统一可后续将 ROLE_MENUS/ROLE_LABELS 改为 `Object.create(null)` 或抽 `hasOwn` 工具，属可选硬化 |
| FUP-F1-2 | `ACTION_ROLES`（hasAction 使用）同为普通对象，但 hasAction 用 `ACTION_ROLES[action]` 后判 `if (!allow) return false`——函数/对象均为 truthy 不会被 `!allow` 拦截，随后 `allow.includes(role_code)` 对函数调用理论上也会抛 TypeError（若 action 名为原型链成员）。但 action 入参是受 TypeScript ActionCode 联合类型约束的内部常量，调用方不接受任意字符串，实际触发面远小于 role_code（role_code 来自外部 JWT）。 | 低（类型护栏 + 内部调用） | 本阶段授权明确禁止改 hasAction，仅记录；如后续硬化可对 ACTION_ROLES 同样加自身属性检查，需另行授权 |
| 既存项 | RISK-FE-1（11 页面无页面级守卫）、RISK-BE-1/2/3/4（后端） | — | 后续阶段，本阶段不触碰 |

---

## 最终结论：**PASS**

判定依据：

1. ✅ 已用真实运行证据确认缺陷：普通对象字面量 ROLE_MENUS 的 `in` 检查把 7 个原型链继承成员误判为合法角色，导致 `canAccess` 抛 TypeError（21/21 复现），而非稳定拒绝。
2. ✅ 已实施最小修正：`in` → `Object.prototype.hasOwnProperty.call`，单点替换，未改矩阵、未改 hasAction、未改任何授权范围外代码。
3. ✅ 修正后 7 个原型链名字全部稳定返回 `false` 且零异常（真实编译产物复测 21/21）。
4. ✅ 六合法角色、空角色、普通未知角色、未知路径、super_admin、hasAction 既有行为全部不变。
5. ✅ 新增 9 个定向测试固化边界（含防回归的语言语义取证测试）。
6. ✅ 全量回归：Vitest 300/300、两套 tsc 0 错误、node:test 10/10、Next build 22 routes、git diff --check 通过。
7. ✅ Git 基线完整：HEAD 未变、零 Git 写操作、历史未提交文件原样保留、临时探测文件已清理。

---

**本阶段到此停止。未提交 Git，未启动 RISK-FE-1，未修改 hasAction / ROLE_MENUS / 后端 / middleware，等待人工验收与下一阶段授权。**
