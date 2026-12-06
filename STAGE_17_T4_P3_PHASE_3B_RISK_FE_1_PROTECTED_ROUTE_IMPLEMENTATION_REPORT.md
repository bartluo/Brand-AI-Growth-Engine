# Stage 17 / T4 / P3 / Phase 3B — RISK-FE-1 统一页面级访问守卫实施报告

- 任务编号：Stage 17 / T4 / P3 / Phase 3B（RISK-FE-1）
- 实施日期：2026-12-04（Asia/Shanghai）
- 基线分支 / HEAD：`master` @ `45b773ba0f0733ca12df2576ddf35191796b83b6`
- 设计依据：`STAGE_17_T4_P3_PHASE_3A_RISK_FE_1_PAGE_GUARD_READONLY_DESIGN_REPORT.md`（方案 C：统一 `ProtectedRoute` + 四态状态机 + `canAccess` 单一事实源）
- 最终结论：**PASS WITH FOLLOW-UP**
  - 代码实施与全部本地自动化门禁（Vitest 353、两套 tsc、next build、node:test 10/10、git diff --check）全部通过；
  - 真实浏览器 E2E 因环境隔离 6 项条件无法确认，按任务书规定 **BLOCKED**，未执行、未伪造、未连接生产/开发库。

> 全程未执行任何 Git 写操作（无 add / commit / push / reset / checkout / clean / stash / restore）。暂存区始终为空，历史未提交文件原样保留。

---

## 1. 最终结论

| 维度 | 结论 | 证据 |
| --- | --- | --- |
| 统一守卫组件 | PASS | 新增 `protected-route.tsx`，四态状态机，复用 `canAccess` 单一授权源 |
| children 授权后才挂载 | PASS | G1/G6/G8 等用例证明非 authorized 态首帧即不挂载、零请求、零定时器 |
| 15 页接入 | PASS | 15 个页面逐页包裹，path 与路由首段全部一致，业务逻辑零改动 |
| 组件测试 | PASS | 21/21 通过 |
| 页面接入测试 | PASS | 32/32 通过（含 5 个轮询页阻断断言） |
| 全量回归 | PASS | Vitest 353 passed（11 files），历史 300 个用例零删除 |
| 类型检查 | PASS | 生产 tsc、测试 tsc 均退出 0 |
| 生产构建 | PASS | next build 成功，22 路由，Middleware 34.5 kB |
| node:test 独立套件 | PASS | 10 pass / 0 fail |
| 空白/冲突标记检查 | PASS | `git diff --check` 退出 0（仅 LF→CRLF 提示） |
| 真实浏览器 E2E | **BLOCKED** | 后端 8000 / 前端 3000 未运行，无独立隔离测试库，6 项隔离条件无法验证 |

**PASS WITH FOLLOW-UP**：本阶段交付的前端 UX 层访问守卫及其自动化验证全部达标；唯一未闭环项是真实服务链路下的浏览器 E2E，受环境隔离前置条件限制按规程 BLOCKED，转为后续人工授权的跟进项（见第 17、19 节）。

---

## 2. Git 基线前后对比

实施前（阶段 A）与实施后（阶段 G 复核）完全一致，未发生任何 Git 写操作。

| 项 | 实施前 | 实施后复核 |
| --- | --- | --- |
| 分支 | `master` | `master` |
| HEAD | `45b773ba0f0733ca12df2576ddf35191796b83b6` | `45b773ba0f0733ca12df2576ddf35191796b83b6` |
| 暂存区（staged） | 空 | 空（`git diff --cached --name-only` 无输出） |
| 工作树 | 历史未提交修改 + 未跟踪文件 | 同左，仅新增本阶段文件，历史文件原样 |

复核命令与退出码：

```powershell
git status --porcelain
git rev-parse --abbrev-ref HEAD   # -> master
git rev-parse HEAD                # -> 45b773ba0f0733ca12df2576ddf35191796b83b6
git diff --cached --name-only     # -> (空)
```

退出码：`0`。

---

## 3. 新增 / 修改文件清单

### 3.1 本阶段新增（3 个，均为未跟踪 `??`）

| 文件 | 职责 |
| --- | --- |
| `frontend/src/components/protected-route.tsx` | 统一页面级访问守卫组件（四态状态机） |
| `frontend/src/components/__tests__/protected-route.test.tsx` | 守卫组件测试（21 用例，编号 G1–G18） |
| `frontend/src/app/__tests__/protected-pages.test.tsx` | 15 页接入测试（32 用例，编号 P0–P3） |

### 3.2 本阶段修改（15 个已跟踪页面，每页统一 +12/-1 模式）

`frontend/src/app/{brands,products,facts,knowledge,questions,authority,competitors,audits,content,ai-tests,growth,search,ai-metrics,dashboard,reports}/page.tsx`

每页改动严格限定为：

1. 新增 `import ProtectedRoute from "@/components/protected-route";`
2. `export default function XxxPage()` 重命名为内部 `function XxxPageContent()`（函数体、hooks、请求、轮询一字未动）
3. 文件尾追加默认导出包裹：

```tsx
// Stage 17 / T4 / P3 / Phase 3B — RISK-FE-1：统一页面级访问守卫（path 与路由首段一致）。
export default function XxxPage() {
  return (
    <ProtectedRoute path="/xxx">
      <XxxPageContent />
    </ProtectedRoute>
  );
}
```

### 3.3 明确未触及（禁改项保持原样）

- 后端：`backend/**` 全部未改（历史已修改的 `backend/app/auth/middleware.py`、`backend/app/auth/resolver.py` 为前序阶段遗留，本阶段原样保留）。
- 前端禁改文件：`src/lib/auth.ts`、`src/lib/api.ts`、`middleware.ts`、登录刷新 JWT 流程、`src/app/login/page.tsx`、`package.json` / `package-lock.json`（均为历史遗留修改，本阶段零改动，无新增 npm 依赖）。
- 排除页：根页 `src/app/page.tsx`、`src/app/audit-logs/page.tsx` 未接入守卫。`audit-logs` 保留其 `payload?.is_super_admin` 特判（`audit-logs/page.tsx:93,97`），根页行为不变。
- 未引入 React Context / 新全局状态；未复制 `ROLE_MENUS`；未自行解析 JWT；未建第二套权限矩阵。

---

## 4. 15 页逐页接入表

实测 `ProtectedRoute path=` 与文件路由首段逐一比对，15 个全部一致（`Grep` 命中 15 行 / 15 文件）。

| # | 页面文件 | 路由 path | 接入行 | 允许角色（测试正向） | 拒绝角色（测试反向） | 挂载即轮询 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | brands/page.tsx | `/brands` | 141 | brand_manager | viewer | 否 |
| 2 | products/page.tsx | `/products` | 132 | brand_manager | content_editor | 否 |
| 3 | facts/page.tsx | `/facts` | 176 | content_editor | viewer | 否 |
| 4 | knowledge/page.tsx | `/knowledge` | 127 | content_editor | viewer | **是（4s）** |
| 5 | questions/page.tsx | `/questions` | 130 | org_admin | viewer | 否 |
| 6 | authority/page.tsx | `/authority` | 168 | org_admin | analyst | 否 |
| 7 | competitors/page.tsx | `/competitors` | 169 | org_admin | brand_manager | 否 |
| 8 | audits/page.tsx | `/audits` | 179 | brand_manager | content_editor | 条件（见第 9 节） |
| 9 | content/page.tsx | `/content` | 272 | content_editor | viewer | **是（5s）** |
| 10 | ai-tests/page.tsx | `/ai-tests` | 199 | super_admin | org_admin | 条件（见第 9 节） |
| 11 | growth/page.tsx | `/growth` | 211 | super_admin | org_admin | 条件（见第 9 节） |
| 12 | search/page.tsx | `/search` | 106 | content_editor | viewer | 否 |
| 13 | ai-metrics/page.tsx | `/ai-metrics` | 175 | analyst | viewer | 否 |
| 14 | dashboard/page.tsx | `/dashboard` | 130 | viewer（最低角色） | 未知角色 `role_that_does_not_exist` | 否 |
| 15 | reports/page.tsx | `/reports` | 137 | analyst | viewer | 否 |

> 表中「允许/拒绝角色」为页面测试用例的角色假设，P0 用例已对照真实 `canAccess` 白名单校验全部成立（见第 11 节）。dashboard 因所有已知角色皆可访问，反向用例采用未知角色验证 fail-closed。

---

## 5. 四态状态机实际行为

守卫组件 `protected-route.tsx` 导出 `GuardStatus = "initializing" | "unauthenticated" | "forbidden" | "authorized"`，判定逻辑：

```tsx
function resolveStatus(path, payload) {
  if (!hasToken() || !payload) return "unauthenticated";
  return canAccess(path, payload.role_code, payload.is_super_admin)
    ? "authorized" : "forbidden";
}
```

| 状态 | 触发条件 | 实际渲染 | 是否跳转 | 监听 |
| --- | --- | --- | --- | --- |
| initializing | 首帧 / `mounted === false` / effect 未刷新 | `<LoadingState label="正在校验访问权限…" />` | 否 | effect 尚未注册 |
| unauthenticated | `hasToken()` 为假，或 token 过期/损坏致 payload 为空 | 标题「需要登录」+ 说明 + `<Link href="/login">前往登录</Link>` | **否**（仅普通链接，不写 location、不 router.push） | storage/focus |
| forbidden | 有合法 token 但 `canAccess` 返回 false | 标题「无访问权限」+ 说明 + `<Link href="/dashboard">返回仪表盘</Link>` | **否**（不送回登录页） | storage/focus |
| authorized | `canAccess` 返回 true | `<>{children}</>`（唯一挂载业务主体的分支） | 否 | storage/focus |

关键设计落点：

- **mounted 门控**：localStorage 仅客户端 effect 后可读，首帧/SSR 一律 initializing，规避 hydration 不一致。
- **守卫自身零跳转**：认证跳转交给既有 middleware 与 `api.ts` 的 401 流程，杜绝重定向循环（G5/G10/G17 专项验证）。
- **storage/focus 重评估**：多标签页登录/登出、窗口回焦、token 刷新后自动重判；卸载时完整 `removeEventListener`（G14 验证清理）。
- **单一授权源**：仅 import `hasToken / getCurrentPayload / canAccess`，不解析 JWT、不复制矩阵；空角色/未知角色/原型链成员的 fail-closed 全部由 `canAccess` 内部承担（承接 RISK-7 的 hasOwnProperty 修复）。

---

## 6. 各态 children 挂载对照表

| 状态 | children 是否挂载 | 业务组件 useState/useEffect | 业务 API 请求 | 轮询定时器 | 证据用例 |
| --- | --- | --- | --- | --- | --- |
| initializing | 否（首帧即拦截） | 不运行 | 0 | 0 | G1 |
| unauthenticated | 否 | 不运行 | 0 | 0 | G2、G3、G4 |
| forbidden | 否 | 不运行 | 0 | 0 | G6（参数化）、G7、G8、G9；页面 P1×15、P3 |
| authorized | **是** | 正常运行 | 正常发起原初始请求 | 按原业务语义 | G11、G12、G13；页面 P2×15 |

G1 用裸 `createRoot` + `useLayoutEffect` 帧探针（FrameProbe）捕获真实首帧，断言：首帧文本含「正在校验访问权限」、业务探针 `business-probe` 数量为 0、`fetch` 调用 0 次。证明不存在「先渲染后判断」或 CSS 隐藏。

---

## 7. forbidden 态业务 API 请求数（核心阻断证据）

**结论：forbidden / unauthenticated / initializing 三态下，业务 API 请求数恒为 0。**

- 组件层：Probe 子组件在自身 `useEffect` 内 `fetch("/api/v1/brands?page_size=100")`。G2–G9 断言非授权态 `fetchSpy` 调用 0 次；G11 授权态才断言 `toHaveBeenCalledWith("/api/v1/brands?page_size=100")`。
- 页面层：P1 对 15 个页面逐个以无权限角色渲染，断言 mock `apiFetch` 的 `fetchCount === 0`（守卫判定 forbidden，业务主体 `XxxPageContent` 根本未挂载，其首个 `/api/v1/brands` 请求不会发出）。
- 这是「挂载门控」而非「请求拦截」：因为 children 未挂载，页面内 `useBrands` 及各 `useEffect` 均未执行，请求在源头就不会产生，而非发出后再取消。

---

## 8. 轮询阻断证据

针对 5 个含轮询的页面，测试用 `vi.spyOn(globalThis, "setInterval")` 包裹计数（返回假 id 0，不产生真实计时）。

- **P1（15 页反向）**：每页 forbidden 下同时断言 `fetchCount === 0` 与 `intervalCount === 0`。
- **P3（专项）**：对 `knowledge / growth / ai-tests / content / audits` 五个轮询页，在 forbidden 态统一断言 **setInterval 调用次数 = 0 且 fetch 次数 = 0**，证明无权限时轮询定时器不被创建。

授权态的轮询语义经源码实测，区分两类（测试字段 `intervalOnMount` 如实建模，未夸大）：

| 页面 | 轮询间隔 | 定时器创建条件 | 授权后测试断言 |
| --- | --- | --- | --- |
| knowledge | 4s | 挂载 effect 内**无条件** setInterval | `intervalCount > 0` |
| content | 5s | 挂载 effect 内**无条件** setInterval | `intervalCount > 0` |
| ai-tests | 5s | 仅当返回数据含 `queued/running` 才 setInterval | 空 mock 下不创建（不做 >0 断言） |
| growth | 4s | 仅当存在进行中任务才 setInterval | 同上 |
| audits | 3s | 仅当存在 queued/running 记录才 setInterval | 同上 |

核心安全断言（forbidden 下 5 页定时器与请求双 0）不受上述差异影响，全部通过。

---

## 9. 组件测试明细（21 项，文件 `protected-route.test.tsx`）

运行结果：`✓ src/components/__tests__/protected-route.test.tsx (21 tests)`，全绿。

| 编号 | 分组 | 场景 |
| --- | --- | --- |
| G1 | initializing | 首次提交（passive effect 未刷新前）显示 loading、不渲染 children、不发请求 |
| G2 | unauthenticated | 无 Token → 不渲染 children、显示登录入口、零业务请求 |
| G3 | unauthenticated | 过期 Token → 判未认证、不渲染 children、零请求 |
| G4 | unauthenticated | 损坏/无法解析 Token → 判未认证、零请求 |
| G5 | unauthenticated | 未认证态不主动跳转（不写 window.location.href） |
| G6 | forbidden | 参数化多角色 → forbidden、children 不挂载、零请求、轮询不创建 |
| G7 | forbidden | 未知角色 → forbidden（fail-closed），不抛异常 |
| G8 | forbidden | 空角色（空串/null）绝不放行、零请求 |
| G9 | forbidden | 原型链成员名角色 → forbidden 且不抛 TypeError（承接 RISK-7） |
| G10 | forbidden | forbidden 不把已登录用户送回登录页（无 location 跳转） |
| G11 | authorized | 有权限角色渲染 children，子组件 effect 运行并发起业务请求 |
| G12 | authorized | analyst 可访问 `/ai-metrics`（白名单正向用例） |
| G13 | authorized | super_admin 按既有 canAccess 语义全路径放行 |
| G14 | 生命周期 | 卸载时正确移除 storage/focus 事件监听 |
| G15 | 生命周期 | storage 事件触发身份重评估（viewer 被拒 → 升级 org_admin 后放行） |
| G16 | 生命周期 | 切换 path prop 后重新判断权限（同一组件实例） |
| G17 | 生命周期 | 整个生命周期不主动写 window.location.href |
| G18 | 生命周期 | 重复 storage/focus 事件下状态稳定、无重复挂载、无无限更新 |

> G6 为参数化用例（覆盖多角色），G1–G18 编号共展开为 21 个实际测试断言，与 Vitest 报告的 21 tests 一致。
>
> 工程要点：测试文件顶部置 `globalThis.IS_REACT_ACT_ENVIRONMENT = true` 以适配 React 19 的 `act`（从 `"react"` 导出）；G1 用 `useLayoutEffect` 帧探针解决 concurrent root 下首帧异步调度、同步读不到 DOM 的问题，并在 finally 显式 `root.unmount()` + 容器移除，避免裸 createRoot 跨用例 DOM 污染。

---

## 10. 页面接入测试明细（32 项，文件 `protected-pages.test.tsx`）

运行结果：`✓ src/app/__tests__/protected-pages.test.tsx (32 tests)`，全绿，无渲染期 TypeError。

| 编号 | 数量 | 内容 |
| --- | --- | --- |
| P0 | 1 | 用例角色假设与真实 `canAccess` 白名单一致（15 页 allowed/denied 角色全部对照校验） |
| P1 | 15 | 每页：传入守卫的 path 正确 + 无权限角色出现 `guard-forbidden` 占位、业务主体不挂载 + `fetchCount=0` + `intervalCount=0` |
| P2 | 15 | 每页：有权限角色挂载业务主体并发起原有初始请求（首个请求命中 `/api/v1/brands?page_size=100`）；knowledge/content 另断言 `intervalCount>0` |
| P3 | 1 | 五个轮询页在 forbidden 下定时器确认未创建、请求为 0 |
| 合计 | **32** | 1 + 15 + 15 + 1 |

测试设施要点（均为测试侧 mock，不碰业务代码）：

- 用 `vi.hoisted` 维护单一 `testState`（role/isSuper/lastPath/fetchCount/fetchUrls/intervalCount），规避 `vi.mock` 工厂提升引用外部变量的限制。
- mock 的 `ProtectedRoute` 工厂内**动态 import 真实 `canAccess`** 做放行/拒绝判定，保证测试授权口径与生产一致，而非另造一套判断。
- mock `@/lib/api`：`/api/v1/brands` 返回 1 条品牌（保证 brandId 非空、后续业务请求链路可触发）；各端点按真实返回形状造数（裸数组 / 带数组字段对象），消除 `map`/`.length` 类渲染期 TypeError。
- mock `next/link`（渲染为 `<a>`）、`next/navigation`、`echarts`，隔离路由与图表副作用。

---

## 11. 全量 Vitest 结果（353 全保留）

命令（cwd `frontend`）：

```powershell
npm.cmd run test:unit
```

退出码：`0`。输出摘要：

```text
RUN  v3.2.7  D:/Brand AI Growth Engine/frontend
 ✓ src/lib/__tests__/auth.jwt.test.ts (8 tests)
 ✓ src/lib/__tests__/auth.logout.test.ts (6 tests)
 ✓ src/lib/__tests__/auth.storage.test.ts (10 tests)
 ✓ src/lib/__tests__/api.blob.test.ts (9 tests)
 ✓ src/lib/__tests__/auth.canAccess.test.ts (202 tests)
 ✓ src/lib/__tests__/api.fetch.test.ts (25 tests)
 ✓ src/lib/__tests__/api.refresh.test.ts (14 tests)
 ✓ src/components/__tests__/side-nav.test.tsx (8 tests)
 ✓ src/components/__tests__/protected-route.test.tsx (21 tests)
 ✓ src/app/__tests__/protected-pages.test.tsx (32 tests)
 ✓ src/app/login/__tests__/login.page.test.tsx (18 tests)
 Test Files  11 passed (11)
      Tests  353 passed (353)
```

历史用例零删除：原有 300 个 + 本阶段新增 53 个（组件 21 + 页面 32）= 353。无 skip / todo / fail。

---

## 12. 两套 TypeScript 检查结果

命令（cwd `frontend`）：

```powershell
npx.cmd tsc --noEmit -p tsconfig.json       # 生产
npx.cmd tsc --noEmit -p tsconfig.test.json   # 测试
```

输出：

```text
PROD_TSC_EXIT=0
TEST_TSC_EXIT=0
```

两套均零错误退出。严格模式（strict）下通过；项目未开启 `noUnusedLocals`，未引入任何未使用符号问题。

---

## 13. Next.js 生产构建结果（22 路由）

命令（cwd `frontend`）：

```powershell
npm.cmd run build
```

退出码：`BUILD_EXIT=0`。输出摘要：

```text
✓ Compiled successfully
✓ Generating static pages (22/22)
Route (app)                        Size   First Load JS
┌ ƒ /                            3.28 kB   113 kB
├ ƒ /ai-metrics                  3.68 kB   120 kB
├ ƒ /ai-tests                    3.13 kB   119 kB
├ ƒ /audit-logs                  2.2 kB    115 kB
├ ƒ /audits                      2.77 kB   119 kB
├ ƒ /authority                   2.69 kB   119 kB
├ ƒ /brands                      1.98 kB   118 kB
├ ƒ /competitors                 2.51 kB   119 kB
├ ƒ /content                     3.58 kB   120 kB
├ ƒ /dashboard                   3.87 kB   120 kB
├ ƒ /facts                       2.35 kB   119 kB
├ ƒ /growth                      3.17 kB   119 kB
├ ƒ /knowledge                   2.27 kB   118 kB
├ ƒ /login                       3.37 kB   117 kB
├ ƒ /products                    1.85 kB   118 kB
├ ƒ /questions                   2.33 kB   119 kB
├ ƒ /register                    3.42 kB   117 kB
├ ƒ /reports                     2.39 kB   119 kB
└ ƒ /search                      1.95 kB   118 kB
ƒ Middleware                     34.5 kB
```

22 个路由全部成功生成（含本阶段接入守卫的 15 页与未触及的 `/`、`/audit-logs`），全部为 `ƒ (Dynamic) server-rendered on demand`。构建同时完成 ESLint 与类型校验，无报错。

---

## 14. node:test 独立套件结果（10/10）

该套件（`src/lib/__tests__/api.content-disposition.test.ts`）使用 Node 22 内置 `node:test`，被 Vitest 显式排除、独立运行。按历史经验须先用专用 tsconfig 编译再跑产物。

命令（cwd `frontend`）：

```powershell
npx.cmd tsc -p tsconfig.test.json
node --test .test-build/src/lib/__tests__/api.content-disposition.test.js
```

退出码：`TSC_TESTBUILD_EXIT=0`、`NODE_TEST_EXIT=0`。输出摘要：

```text
ok 1 - T1 filename* 优先于普通 filename ...
ok 9 - T9 RFC 5987 charset/language 前缀跳过 ...
ok 10 - T10 异常输入与空值边界 ...
1..10
# tests 10
# pass 10
# fail 0
# cancelled 0
# skipped 0
```

运行后已删除临时编译目录：`Remove-Item -Recurse -Force .test-build`，复核 `Test-Path .test-build = False`，工作树无残留。

---

## 15. git diff --check 结果

命令（cwd `frontend`）：

```powershell
git diff --check
```

退出码：`DIFF_CHECK_EXIT=0`。输出仅含 Git 的换行符提示（`LF will be replaced by CRLF the next time Git touches it`），**无任何尾随空白/冲突标记类错误**。该 CRLF 提示为 Windows 工作区常态，非本阶段引入的问题。

---

## 16. E2E 隔离评估：BLOCKED（如实记录，未伪造）

### 16.1 端口探测证据

命令（cwd 仓库根）：

```powershell
foreach ($p in 5434,8000,3000,6380) {
  $r = Test-NetConnection -ComputerName 127.0.0.1 -Port $p -WarningAction SilentlyContinue
  Write-Output ("PORT {0} TcpTestSucceeded={1}" -f $p, $r.TcpTestSucceeded)
}
```

退出码 `0`，实测结果：

| 端口 | 服务 | 结果 |
| --- | --- | --- |
| 5434 | PostgreSQL | **True（在线）** |
| 8000 | 后端 API | **False（未运行）** |
| 3000 | Next 前端 | **False（未运行）** |
| 6380 | Redis | **True（在线）** |

### 16.2 数据库隔离情况

根 `.env` 仅配置唯一数据库：`POSTGRES_HOST=127.0.0.1` / `POSTGRES_PORT=5434` / `POSTGRES_DB=bage` / `APP_ENV=dev`。**不存在独立的 E2E 测试库**，在线的 5434 即本地 dev 库 `bage`。

### 16.3 六项隔离条件逐条裁决

| # | 隔离条件 | 能否确认 | 说明 |
| --- | --- | --- | --- |
| 1 | 明确数据库地址 | 部分 | 仅知 dev 库 127.0.0.1:5434，无专用 E2E 地址 |
| 2 | 独立测试库名 | **否** | 仅有 `bage`（dev），无独立测试库 |
| 3 | E2E 标识账号 | 设施具备 | `helpers.py` 的 `register_user` 生成 `e2e_<时间戳>_<hex>` + `@e2e.test.local`，标识完备 |
| 4 | 不连接生产库 | 无法验证 | 无独立环境边界，dev 库与潜在数据无法在运行栈层面证明隔离 |
| 5 | 清理范围可控 | 无法验证 | 前后端服务未运行，无法演练注册/品牌/降级数据的创建与回收 |
| 6 | 不覆盖历史数据 | 无法验证 | 直接对 dev 库 `bage` 写入存在污染历史数据风险 |

### 16.4 处置

按任务书「如果无法确认隔离：立即停止 E2E，报告 BLOCKED，不得尝试连接或清理数据库」执行：

- **未启动**后端/前端服务去强行打通链路；
- **未连接、未写入、未清理**任何数据库；
- **未使用** `route.fulfill` 等手段伪造浏览器响应；
- **未将 E2E 记为 PASS**，亦未用 Vitest/jsdom 结果冒充真实浏览器实测。

E2E 测试设施本身已就绪（`e2e/helpers.py` 具备带标识注册、短寿命/过期 token 铸造、localStorage+cookie 注入、viewer 三层级降级、429 退避等能力），缺的是满足隔离前提的真实运行环境。

---

## 17. 后端安全边界保持说明

本守卫定位为**前端 UX 层访问控制，不是安全边界**：

- 前端 JWT 不验签，本地篡改 `role_code` 只能影响本组件的显示，无法获得后端真实权限。
- 真正的强制授权仍由后端**每请求查库 + RBAC strict** 执行：无权角色即便绕过前端直接调 API，后端依旧返回 403。
- 本阶段对 `backend/**`、`auth.ts`、`api.ts`、`middleware.ts`、`canAccess/hasAction` 语义、登录刷新 JWT 流程零改动，后端强制边界与前序 Phase 2A/2A-F1 的 fail-closed 修复完整保留。
- 守卫的价值是体验与纵深防御：在业务组件挂载前拦截，避免无权用户触发无谓的 API 请求、轮询与界面闪烁，降低后端噪声与信息泄漏面，但不替代后端鉴权。

---

## 18. 未解决问题 / 风险

1. **真实浏览器 E2E 未执行（BLOCKED）**：当前环境无独立隔离测试库，且后端 8000 / 前端 3000 未运行。组件与页面行为已由 Vitest（happy-dom + Testing Library）充分覆盖，但「真实 Next 服务 + 真实后端 + 真实浏览器」整链路尚缺一次端到端实证。
2. **守卫为 UX 层**：不应用其替代后端 RBAC；任何后续新页面接入时仍须确保后端端点鉴权到位。
3. **轮询条件分支**：ai-tests/growth/audits 的定时器仅在 queued/running 数据下创建，授权态正向测试未覆盖「进行中数据 → 定时器创建」路径（mock 数据为空）；forbidden 阻断路径已完整覆盖，安全断言不受影响。
4. **CRLF 提示**：`git diff --check` 的 LF→CRLF 为 Windows 工作区通用提示，非缺陷，无需处理。

---

## 19. 后续建议（Follow-up，需人工授权）

1. **搭建隔离 E2E 环境后补测**：新建独立测试库（如 `bage_e2e`，独立库名/账号），通过环境变量注入 `E2E_FRONTEND_BASE` / `E2E_BACKEND_BASE` / `E2E_TEST_PASSWORD`，启动真实前后端后用既有 Python Playwright（`e2e/run_e2e.py` + `helpers.py`）执行，并在确认六项隔离条件全部满足、定义好数据清理范围后再运行。
2. **E2E 最小验收场景建议**：viewer 登录访问 `/growth` 应见「无访问权限」且 Network 面板零业务请求、无轮询；org_admin 正常访问授权页；未登录访问受保护页见「需要登录」；多标签页登出后 storage 事件触发重评估。
3. **新页面纳入规范**：后续新增受保护页面统一用 `ProtectedRoute path="/首段"` 包裹，并在 `protected-pages.test.tsx` 的 `PAGE_CASES` 增补正反两向用例，保持单一授权源与零请求阻断的回归保障。
4. **轮询正向覆盖（可选增强）**：为 ai-tests/growth/audits 增加「进行中数据」mock，验证授权态定时器创建与清理，补全非安全类行为覆盖。

---

## 附：本阶段门禁命令与退出码汇总

| 门禁 | 命令（cwd） | 退出码 | 结果 |
| --- | --- | --- | --- |
| 全量单测 | `npm run test:unit`（frontend） | 0 | 353 passed / 11 files |
| 生产类型 | `npx tsc --noEmit -p tsconfig.json` | 0 | 无错误 |
| 测试类型 | `npx tsc --noEmit -p tsconfig.test.json` | 0 | 无错误 |
| 生产构建 | `npm run build`（frontend） | 0 | 22 路由，Middleware 34.5 kB |
| node:test 编译 | `npx tsc -p tsconfig.test.json` | 0 | 产物在 .test-build（已清理） |
| node:test 运行 | `node --test .test-build/.../api.content-disposition.test.js` | 0 | 10 pass / 0 fail |
| 空白检查 | `git diff --check` | 0 | 仅 CRLF 提示 |
| E2E 端口探测 | `Test-NetConnection 127.0.0.1 -Port {5434,8000,3000,6380}` | 0 | 5434/6380 True，8000/3000 False → E2E BLOCKED |
| Git 写操作 | — | — | 全程零次，暂存区为空 |
