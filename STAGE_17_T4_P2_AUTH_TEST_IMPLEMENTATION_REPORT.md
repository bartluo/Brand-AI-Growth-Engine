# Stage 17 — T4 / P2 Auth 测试建设实施报告

- 阶段：T4 前端测试体系 / P2 Auth 模块单元测试与组件测试
- 范围：只新增测试，不修改任何生产认证逻辑、依赖、配置
- 日期：2026-12-03
- 结论：**PASS**

---

## 1. 任务目标与最终结论

### 目标
1. 为 `auth.ts` 的 JWT 解析、Token 存储、登出相关函数建立自动化测试。
2. 为 SideNav 的认证状态、角色菜单、登出交互建立组件测试。
3. 验证 SSR 环境下认证工具不会因访问浏览器 API 崩溃。
4. 保护 P1 API Client 测试与 RISK-1 登录开放重定向修复（不回归、不重复建设）。
5. 为 P6 真实浏览器 E2E 记录清晰缺口。

### 最终结论：PASS
- 新增 4 个测试文件、共 **32 个用例，全部通过**。
- 全量 Vitest **8 文件 98/98 通过**（原 66 + 新增 32）。
- Wave2.3 node:test **10/10 通过**。
- 生产 `tsc --noEmit` 0 错误、测试 `tsc -p tsconfig.test.json` 0 错误。
- `next build` 成功，22 routes，Middleware 34.5 kB 未变。
- **零生产代码改动、零新增依赖、零 Git 写操作、零历史工作覆盖**。
- RISK-1 登录测试 18 例、BUG-1 API Client 测试 48 例均原样保留且通过。

---

## 2. 实施前 Git 基线

| 项 | 实施前实测 | 任务书预期 | 一致性 |
|---|---|---|---|
| branch | `master` | master | ✅ |
| HEAD | `45b773ba0f0733ca12df2576ddf35191796b83b6` | 同左 | ✅ |
| 暂存区 | 空 | 空 | ✅ |
| 已跟踪改动 | `package-lock.json` / `package.json`（P0+P1）、`lib/api.ts`（BUG-1）、`app/login/page.tsx`（RISK-1） | 历史未提交工作 | ✅ |

实施后 HEAD 与 branch 均未变化，暂存区仍为空。本阶段未对上述任何已跟踪文件产生新的 diff。

---

## 3. 实施前测试基线

| 测试集 | 实施前 | 实施后 |
|---|---|---|
| Vitest | 4 文件 / 66 用例全绿 | 8 文件 / 98 用例全绿 |
| └ login.page（RISK-1） | 18 | 18（未改） |
| └ api.fetch + api.refresh + api.blob（P1+BUG-1） | 25 + 14 + 9 = 48 | 48（未改） |
| Wave2.3 node:test | 10/10 | 10/10 |
| `tsc -p tsconfig.test.json` | 0 错误 | 0 错误 |
| `tsc --noEmit` | 0 错误 | 0 错误 |
| `next build` | 成功 / 22 routes | 成功 / 22 routes |

基线与任务书完全一致，未触发"先停止输出差异报告"条件。

---

## 4. 实际新增文件清单

| 文件 | 类型 | 用例数 |
|---|---|---|
| `frontend/src/lib/__tests__/auth.jwt.test.ts` | 新建 | 8 |
| `frontend/src/lib/__tests__/auth.storage.test.ts` | 新建 | 10 |
| `frontend/src/lib/__tests__/auth.logout.test.ts` | 新建 | 6 |
| `frontend/src/components/__tests__/side-nav.test.tsx` | 新建 | 8 |

- 未修改、未新增 `helpers.ts`：既有 `frontend/src/lib/__tests__/helpers.ts` 保持原样；四个新文件各自定义文件内私有 helper（`b64url` / `makeJwt` / `readCookie` / `captureCookieWrites` 等），不跨文件耦合状态，每个文件可独立执行。
- 未修改 `vitest.config.ts`、`src/test/setup.ts`、任何 `tsconfig*.json`、`package.json` / lock。
- 未引入任何新 npm 依赖（仅使用既有 vitest / @testing-library/react / happy-dom）。

---

## 5. 各测试文件用例编号、目标与结果

### 5.1 `auth.jwt.test.ts`（8/8 通过）

被测真实函数：`decodeJwt`、`getCurrentPayload`（`auth.ts`，不验签，签名由后端负责）。

| 编号 | 测试目标 | 结果 |
|---|---|---|
| J1 | 结构合法 JWT 的 payload 字段（sub/type/role_code/brand_ids/org_id/is_super_admin/exp）正确解析 | PASS |
| J2 | 非法字符串（非 JWT、两段、四段、空串）返回 `null` 且不抛异常 | PASS |
| J3 | 空入参 / 本地无 token 时 `decodeJwt("")` 与 `getCurrentPayload()` 返回安全值 `null` | PASS |
| J4 | payload 段非法 Base64URL 或非 JSON 时，解码异常被吞掉返回 `null`，无未处理异常 | PASS |
| J5 | 未过期 token（exp 在 1 小时后）被识别有效，返回完整 payload | PASS |
| J6 | 已过期 token（exp 在 60 秒前）返回 `null` | PASS |
| J7 | 剩余 10 秒（< 30 秒缓冲）判过期返回 `null`；剩余 120 秒仍有效——固化 `exp*1000 - 30000 < now` 规则 | PASS |
| J8 | 缺 `exp`、`exp` 为非数字字符串两种异常类型的**当前实际行为**（见下"发现"） | PASS |

J8 发现（只记录，不修复）：当 `exp` 缺失或类型异常时，`payload.exp * 1000` 得到 `NaN`，`NaN < Date.now()` 恒为 `false`，因此**当前实现把"无/非法 exp"视为不过期**并返回 payload。测试固化该真实行为，列入本报告第 14 节风险登记，不在本阶段修改。

### 5.2 `auth.storage.test.ts`（10/10 通过）

被测真实函数：`storeAuth`、`getAccessToken`、`getRefreshToken`、`hasToken`、`clearAuth`，全程不 mock，使用 happy-dom 真实 `localStorage` / `document.cookie`。

| 编号 | 测试目标 | 结果 |
|---|---|---|
| S1 | `storeAuth` 写入 `bage.access_token` | PASS |
| S2 | `storeAuth` 写入 `bage.refresh_token` | PASS |
| S3 | HTTP 源下 `bage_access` cookie：赋值字符串含 `path=/`、`max-age=604800`、`SameSite=Strict`、无 `Secure`，且回读名值对真实可见 | PASS |
| S4 | HTTPS 源下 cookie 赋值字符串含 `; Secure` | PASS（含环境限制说明，见下） |
| S5 | HTTP 源下不添加 `Secure` 且 cookie 真实可读 | PASS |
| S6 | `getAccessToken` 正确读取已写入 token | PASS |
| S7 | `hasToken` 正确反映存在 / 缺失 | PASS |
| S8 | `clearAuth` 清理三个 localStorage 键，并以 `expires=Thu, 01 Jan 1970 ...` 使 cookie 失效、回读为空 | PASS |
| S9 | 无认证状态下重复 `clearAuth` 不抛异常 | PASS |
| S10 | 模拟重新加载后（同一持久 localStorage 重新读取）token 仍可读，验证持久化语义 | PASS |

**happy-dom 环境限制（如实说明，未篡改生产代码）**：
- `document.cookie` 回读 API 只暴露名值对，**不暴露 Secure / SameSite / max-age 等属性**。因此 S3/S4/S5/S8 对属性的断言通过 `vi.spyOn(document, "cookie", "set")` 捕获生产代码**实际下发的赋值字符串**作为可观察证据；名值对可读性仍用真实回读单独断言。
- S4 中把 `window.location.protocol` 模拟为 `https:` 后，happy-dom 的测试源（`http://localhost`）不是安全上下文，带 `Secure` 的 cookie 会被运行时丢弃（`document.cookie` 回读为空）。测试据此断言"Secure 指令存在于赋值字符串、但安全上下文落地需真实浏览器复核"，未通过改生产代码绕过。真实 Secure 落地列入 P6（第 13 节）。

### 5.3 `auth.logout.test.ts`（6/6 通过）

项目无独立后端登出端点；`logout()` 是 `clearAuth()` + `window.location.href="/login"` 的薄封装。测试不声称其等价于服务端 JWT 吊销。

| 编号 | 测试目标 | 结果 |
|---|---|---|
| L1 | 登出后 access_token 被清除（localStorage 与 `getAccessToken` 均为 null） | PASS |
| L2 | 登出后 refresh_token 被清除 | PASS |
| L3 | 登出后认证 cookie `bage_access` 被清除、`document.cookie` 为空 | PASS |
| L4 | 重复 `clearAuth` / `logout` 不抛异常且保持已登出 | PASS |
| L5 | 清理后再发 `apiFetch`，请求头不再注入旧 token（清理前断言带 `Bearer <token>`，清理后 `Authorization` 为 null 且头中无旧 token 字面值，`cache:"no-store"` 保留） | PASS |
| L6 | SSR（`vi.stubGlobal("window", undefined)`）下 store/get/has/clear/logout 全部走守卫返回安全值，不崩溃 | PASS |

L5 通过 `vi.stubGlobal("fetch", ...)` 拦截真实 `apiFetch` 发起的请求，配合 `new Headers(init.headers)` 校验鉴权头，串联验证了 `auth.ts` 清理与 `api.ts` 注入机制的协作，且未 mock 任一被测函数。

SSR 测试方式说明：采用 `vi.stubGlobal("window", undefined)` 在单用例内模拟 `typeof window === "undefined"`，并在 `afterEach` 用 `vi.unstubAllGlobals()` 还原，不破坏其他用例 / 文件的 happy-dom 环境。

### 5.4 `side-nav.test.tsx`（8/8 通过）

被测组件 `SideNav` 与 `auth.ts`（`canAccess` / `getCurrentPayload` / `hasToken` / `storeAuth` / `logout`）全部跑真实实现；仅 mock Next 的 `next/navigation`（useRouter/usePathname）与 `next/link` 外部上下文。

| 编号 | 测试目标 | 结果 |
|---|---|---|
| N1 | 已登录且 effect 提交后，组件读到真实 payload，退出按钮与角色徽标（`ROLE_LABELS.analyst`=数据分析师）正确 | PASS |
| N2 | 未登录不渲染受保护用户菜单（无退出按钮、无任何角色徽标） | PASS |
| N3a | org_admin 可见权威信源/报告中心，看不到仅超管的审计日志、增长主控 | PASS |
| N3b | viewer 仅可见仪表盘、系统总览，报告中心/权威信源/品牌档案被过滤 | PASS |
| N3c | `is_super_admin=true` 经 `canAccess` 超管旁路看到全部菜单（含审计日志、增长主控），徽标渲染"超级管理员" | PASS |
| N4 | 未知角色 / 无角色命中 `canAccess` 默认 `return true`（默认放行技术债，固化当前行为）；对照 viewer 仍按白名单收敛 | PASS |
| N5 | 点击退出登录经真实 `logout` 清理 localStorage token 与认证 cookie | PASS |
| N6 | 登出执行组件**真实**的整页跳转 `window.location.href = "/login"`（拦截 location.href setter 断言真实参数），且不使用 router.push | PASS |

实现期校正的两处认知（均以生产真实代码为准，未改生产代码）：
1. SideNav 在 `useEffect` 内才 `setPayload(getCurrentPayload())`，首帧 payload 为 null。角色菜单断言用 `findBy*` / `waitFor` 等待 effect 提交后的真实状态。
2. 登出跳转用的是 `window.location.href = "/login"`（整页跳转），**不是** `router.push`。N6 据此拦截 `window.location.href` setter 断言，并显式断言 `router.push` 未被用于登出。
3. 超管徽标真实文案为"超级管理员"（`is_super` 分支），非"超管"。

N4 安全技术债（只记录，不修复）：`canAccess` 在 `role_code` 为空或角色不在 `ROLE_MENUS` 矩阵时默认放行（`auth.ts` 第 142、144 行 `return true`，注释标为"开发期"）。测试仅固化该行为，未将其描述为安全授权策略，登记见第 14 节。

---

## 6. 新增测试数量及通过数量

- 新增用例：**32**（JWT 8 + 存储 10 + 登出 6 + 组件 8）
- 通过：**32 / 32**
- 无 `test.skip` / `it.only` / `describe.skip` / 吞异常宽 catch（已 grep 验证 `.(skip|only)(` 与 `.catch(` 无匹配）。
- 无未覆盖的计划项：任务书 J1-J8、S1-S10、L1-L6、N1-N6 全部落地（N3/N4 按真实权限模型拆为更细的 a/b/c 子用例，故组件文件为 8 例）。

---

## 7. Vitest 全量回归结果

命令：`npm run test:unit`（frontend 目录）

```
 Test Files  8 passed (8)
      Tests  98 passed (98)
```

分文件计数：

| 文件 | 用例数 |
|---|---|
| auth.jwt.test.ts | 8 |
| auth.storage.test.ts | 10 |
| auth.logout.test.ts | 6 |
| side-nav.test.tsx | 8 |
| api.blob.test.ts | 9（未改） |
| api.refresh.test.ts | 14（未改） |
| api.fetch.test.ts | 25（未改） |
| login.page.test.tsx | 18（未改，RISK-1 完整保留） |
| **合计** | **98** |

原 66 个用例零回归；BUG-1 的 API Client 48 例与 RISK-1 的 18 例全部原样通过。

---

## 8. node:test 回归结果

命令：`npx tsc -p tsconfig.test.json` 后 `node --test .test-build/src/lib/__tests__/api.content-disposition.test.js`

```
# tests 10
# pass 10
# fail 0
```

Wave2.3 资产未迁移、未改动，与 Vitest 保持隔离。

---

## 9. TypeScript 检查结果

| 命令 | 结果 |
|---|---|
| `npx tsc -p tsconfig.test.json` | exit 0，0 错误 |
| `npx tsc --noEmit` | exit 0，0 错误（生产类型无新增错误） |

---

## 10. Next.js 构建结果

命令：`npm run build`

- `✓ Compiled successfully`
- `✓ Generating static pages (22/22)`
- 22 routes，`ƒ Middleware 34.5 kB`（与基线一致，middleware 未改）
- exit 0

---

## 11. Git diff 与工作区状态

- `git diff --check`：exit 0（仅历史文件 LF→CRLF 提示，无空白错误）。
- HEAD 仍为 `45b773b`，branch `master`，暂存区空。
- 已跟踪 diff 仍只有 4 个历史文件：`package-lock.json`、`package.json`、`lib/api.ts`、`app/login/page.tsx`——本阶段对它们 **0 改动**。
- 本阶段新增的 4 个测试文件均为**未跟踪**状态，未 add / commit。
- 禁改路径核查：`auth.ts`、`api.ts`、`middleware.ts`、`login/page.tsx`、`login/__tests__`、`register/**`、`components/` 生产组件、`package*.json`、`vitest.config.ts`、`setup.ts`、`tsconfig*`、`backend/**`、`e2e/**`、`.github/**` 均无本阶段产生的修改。
- 全程仅使用只读 Git 命令（status/diff/diff --check/diff --name-only/rev-parse/branch），无任何 Git 写操作。

---

## 12. 未解决问题

无阻断性问题。以下为本阶段无法在 happy-dom 组件 / 单元层闭环、需 P6 真实浏览器复核的环境性限制（非缺陷）：

1. **Secure cookie 真实落地**：happy-dom 非安全上下文会丢弃 Secure cookie，S4 仅能验证赋值字符串含 `; Secure`，真实 HTTPS 落地需浏览器复核。
2. **整页跳转落点**：N6 拦截 `window.location.href` setter 验证了赋值目标，但 happy-dom 不发生真实文档卸载与导航，最终页面落点需浏览器复核。
3. **middleware 302 链路、cookie 过期、跨标签页 storage 事件、SSR 注水**：属 Edge runtime / 真实浏览器行为，不在 Vitest 能力范围，统一列入 P6。
4. SideNav 注册了 `storage` / `focus` 事件监听器以跨标签页同步认证状态，其真实跨标签页触发需双标签页浏览器场景验证。

---

## 13. RISK-1 浏览器 E2E 后续事项（本阶段不实施）

移交 P6，禁止以 mock router 结果代替真实浏览器验收：

1. 使用真实浏览器访问登录页。
2. 构造恶意 `next=//evil.example` 参数（并建议覆盖 `https://evil.example`、`/\evil.example`、`javascript:` 等任务书列明的变体）。
3. 使用真实登录接口完成登录。
4. 验证最终页面停留在本站 `/`。
5. 验证最终 URL 未跳转到任意外部域名。
6. 验证 middleware 的登录重定向链路（无 / 过期 `bage_access` cookie → 302 `/login?next=...`）。
7. 验证跨标签页登出行为（SideNav 的 `storage` 事件监听是否令另一标签页同步退出，若当前实现支持）。
8. 补充：真实 HTTPS 下 `bage_access` cookie 的 `Secure` 属性落地复核（对应 S4 环境限制）。

---

## 14. 当前认证系统遗留风险登记（本阶段均未修复）

| 编号 | 风险 | 本阶段相关证据 | 处置 |
|---|---|---|---|
| RISK-2 | `bage.user` localStorage 键写入后无业务读取（死数据） | S8 仅验证 clearAuth 会清理该键 | 登记，待立项 |
| RISK-3 | `fetchMe()` 未被使用（死代码） | 本阶段未触达 | 登记，待立项 |
| RISK-4 | 客户端登出仅清理本地存储 + 整页跳转，**不等价于服务端 JWT 吊销**；项目无后端 logout 端点，无状态 JWT 在到期前仍可能有效 | L1-L6、N5/N6 仅验证客户端清理 | 登记，待立项；报告与测试均未声称服务端吊销 |
| RISK-5 | 客户端与 middleware 对过期判断口径不一致：`auth.ts` 提前 30 秒判过期（`exp*1000-30000<now`），middleware 另有独立判断 | J7 固化客户端 30 秒缓冲 | 登记，待立项 |
| RISK-6 | `auth.ts` 与 `middleware.ts` 存在重复 JWT 解码逻辑（两份 decode 实现，本阶段 JWT 测试只覆盖 auth.ts，未混入 middleware） | J1-J4 仅针对 auth.ts | 登记，待立项 |
| 新增观察 | `getCurrentPayload` 对缺失 / 非法 `exp` 因 `NaN` 比较恒 false 而**视为不过期**（J8 固化） | J8 | 登记为新增技术债，建议后续单独评估 |
| 新增观察 | `canAccess` 对空角色 / 未知角色默认放行（`return true`，开发期逻辑） | N4 固化 | 登记为安全技术债，后续 RBAC 阶段（P3）重点收敛 |

---

## 15. 完成标准自检

| 标准 | 结果 |
|---|---|
| 所有新增测试通过 | ✅ 32/32 |
| 原 66 个 Vitest 全部通过 | ✅（含于 98/98） |
| 原 10 个 node:test 全部通过 | ✅ 10/10 |
| RISK-1 的 18 个测试保持完整、未改 | ✅ |
| TypeScript 检查通过 | ✅ 两个 tsc 均 0 错误 |
| Next.js 构建通过 | ✅ 22 routes |
| 没有生产代码改动 | ✅ 仅新增 4 个测试文件 |
| 没有新增依赖 | ✅ package.json/lock 未改 |
| 没有 Git 写操作 | ✅ 全程只读 Git 命令 |
| 未覆盖 / 清理历史未提交工作 | ✅ HEAD、暂存区、历史 diff 均不变 |
| 交付报告完整 | ✅ 本报告 |

**总体结论：PASS。** 已按要求停止，不自行提交 Git、不开始 P6、不处理 RISK-2..6 及新增技术债，等待人工验收。
