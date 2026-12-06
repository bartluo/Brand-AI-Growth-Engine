# Stage 17 — T4 / P2 Auth 测试建设：Phase 0 只读调查与技术设计报告

- 阶段：Stage 17 / T4 / P2 / Phase 0（只读调查，不修改任何代码、依赖、配置、Git 状态）
- 调查日期：2026-12-03
- 基线：P0+P1 已验收（Vitest 48/48、node:test 10/10、tsc 0 错、next build 22/22）；BUG-1 已修复验收
- Git 基线：branch `master`，HEAD `45b773b`；工作区存在 P0+P1 与 BUG-1 未提交变更，本阶段未触碰
- 最终结论：**READY WITH FOLLOW-UP**（理由见 §9、§13）

---

## 1. Auth 模块现状与实际代码位置

### 1.1 代码分布（基于当前实际代码，非历史行号）

| 职责 | 文件 | 关键内容 |
|---|---|---|
| Token 存储/读取/清理、JWT 解码、登录态 payload、logout、fetchMe、RBAC 纯函数 | `frontend/src/lib/auth.ts` | LS keys `bage.access_token` / `bage.refresh_token` / `bage.user`；cookie `bage_access` |
| 统一 API Client（JWT 注入、主动/被动刷新、singleflight、401 清登录态跳转） | `frontend/src/lib/api.ts` | 内部 import auth 的 5 个方法；BUG-1 修复后 headers 合并安全 |
| Edge 路由守卫 | `frontend/src/middleware.ts` | 自带一份 `decodeJwtPayload` 副本，读 cookie `bage_access` |
| 登录页（Client Component） | `frontend/src/app/login/page.tsx` | apiFetch 登录 → storeAuth → `router.push(next)` |
| 注册页（注册即自动登录） | `frontend/src/app/register/page.tsx` | storeAuth 后固定 `router.push("/")` |
| 退出按钮 + 菜单权限过滤 + 登录态监听 | `frontend/src/components/side-nav.tsx` | 全仓唯一 `logout()` 调用点 |
| 服务端布局壳（cookie 决定是否渲染 SideNav） | `frontend/src/app/layout.tsx` | Server Component，`cookies().has("bage_access")` |
| 真实浏览器认证 E2E（既有资产） | `e2e/browser_auth.py` | E2E-01..05、11、12 共 7 例 |

### 1.2 架构事实（全量穷举搜索结论）

1. **不存在 AuthContext / AuthProvider / useAuth**：全仓 `createContext` 零命中。认证状态是"纯函数 + 组件本地 state"模式，无全局 Provider。
2. **存储入口唯一**：业务代码中仅 `lib/auth.ts` 直接操作 localStorage / cookie；无任何页面自行读写，无 sessionStorage。
3. **两套登录态真值源**：客户端用 localStorage（`getCurrentPayload`/`getAccessToken`），服务端 middleware 与 layout 用 cookie `bage_access`；二者由 `storeAuth` 在写入时同步。
4. **无后端 logout 端点**：`logout()` 仅做前端清理 + 整页跳 `/login`，服务端 JWT/refresh token 不失效（无状态令牌）。
5. **死代码**：`fetchMe()`（auth.ts）全仓无调用点；`bage.user`（USER_KEY）只在 `clearAuth` 被 remove，全仓无 setItem 写入点。
6. **品牌上下文与认证解耦**：`use-brands.ts` 仅 React 内存 state，不持久化；JWT payload 内 `brand_ids` 字段前端无消费。
7. **业务页面不做认证重定向**：页面只做角色判断（`payloadCanAction`/`canAccess`），路由守卫收敛在 middleware 与 api.ts 两处。

---

## 2. Access Token / Refresh Token 生命周期图

```text
                         登录/注册成功（login、register 页面）
                                      │
                                      ▼
                         storeAuth(access, refresh)
              ┌───────────────────────┼────────────────────────┐
              ▼                        ▼                        ▼
   localStorage.bage.access_token   LS.bage.refresh_token   cookie bage_access
   （api.ts/SideNav 读取）           （仅 doRefresh 读取）    （middleware/layout 读取）
                                                          SameSite=Strict; path=/
                                                          max-age=7天; https 下加 Secure
                                      │
        ┌─────────────────────────────┼──────────────────────────────┐
        ▼                             ▼                              ▼
 页面刷新恢复：                 主动刷新（api.ts）：             被动刷新（api.ts）：
 getAccessToken 直接读 LS       剩余有效期 < 5 分钟             业务请求收到 401
 getCurrentPayload 解码 exp     且有 refresh token →            且非 AUTH_PATHS 且本地有 token
 （提前 30s 视为过期→null）     doRefresh 单次（singleflight）  → doRefresh 最多 1 次 → 重试 1 次
                                      │                              │
                                      ▼                              ▼
                            storeAuth 回写新双 token          成功：重试带新 token
                            （LS + cookie 同步更新）          失败/再 401：clearAuth()
                                      │                       + window.location 跳 /login?next=...
                                      ▼
                              正常续期，旧 token 被覆盖
                                      │
                            用户主动退出（SideNav → logout）
                                      ▼
                         clearAuth：移除 3 个 LS key
                         + 过期 bage_access cookie
                                      ▼
                         window.location.href = "/login"
```

关键边界：

- `getCurrentPayload` 的过期判定是 `exp*1000 - 30000 < now`（客户端提前 30s 判失效）；middleware 是硬过期 `exp*1000 < now`，两者口径不同（见 RISK-5）。
- cookie `max-age=7 天` 与 JWT 实际 exp 脱钩，但 middleware 每次解码 exp 兜底，过期 cookie 会被清并重定向。
- SSR 阶段所有 auth 函数因 `typeof window === "undefined"` 守卫返回 null / no-op。

---

## 3. 登录流程图

```text
访问受保护页面
      │
      ├─ middleware：无 cookie / cookie 解码失败 / 已过期
      │        → 302 /login?next=<encodeURIComponent(pathname+search)>
      │
      └─ 有有效 cookie → 放行 → layout 据 cookie 渲染 SideNav
                                      │
/login 页面（login/page.tsx）          │
      │                               │
      │  next = useSearchParams().get("next") || "/"
      │  （★ 无任何白名单/同源校验 → RISK-1 开放重定向）
      │
      ▼
 用户填写 → submit（preventDefault）
      │  setLoading(true)，按钮 disabled（防重复提交）
      ▼
 apiFetch POST /api/v1/auth/login {username,password}
      │
      ├─ 成功 {access_token, refresh_token}
      │     → storeAuth（LS 双 token + cookie）
      │     → router.push(next)
      │
      └─ 失败（apiFetch reject，含 detail/message/HTTP <status>）
            → setError(message) 渲染红色提示框
            → finally setLoading(false)
            → 不跳转、不写任何凭据
```

事实核对：

- 登录表单**无默认账号/密码**（E2E-01 已固化断言输入框初值为空）。
- 防重复提交仅靠 `loading` state 禁用按钮，无请求令牌；快速双击在 React 批处理下只产生一次提交，但 P2 需用 RTL 实测固化。
- 登录页与注册页是仅有的两个 `useRouter` 使用点。

---

## 4. 退出登录流程图

```text
SideNav「退出登录」按钮（全仓唯一出口）
      │
      ▼
 logout()（auth.ts）
      │
      ├─ clearAuth()
      │     ├─ localStorage.removeItem ×3（access/refresh/user）
      │     └─ document.cookie 过期 bage_access（expires=1970）
      │
      └─ window.location.href = "/login"（整页导航，无 next 参数）
```

事实与风险：

- **不调用后端 logout API**，refresh token 在服务端仍有效至自然过期（RISK-4，无状态 JWT 架构的固有取舍）。
- 清凭据后旧 access token 在 exp 前理论上仍可被直接拿去打 API（服务端无黑名单）；前端侧已无法再发送（LS/cookie 均空）。
- `clearAuth` 幂等（重复调用不抛错），SSR 下整体 no-op。
- api.ts 401 彻底失败路径也走 `clearAuth`，但跳转带 `?next=` 且已在 `/login` 时不重复跳；与 `logout()` 是两条不同退出路径，P2 都要覆盖。

---

## 5. Auth 方法与调用方映射表

| auth.ts 导出 | 调用方（排除测试） | 用途 |
|---|---|---|
| `storeAuth` | api.ts（refresh 回写）、login/page、register/page | 写双 token + 同步 cookie |
| `getAccessToken` | api.ts（JWT 注入/401 判据）、auth.ts 内部、`hasToken` | 读 access |
| `getRefreshToken` | api.ts（主动/被动刷新判据） | 读 refresh |
| `hasToken` | side-nav.tsx | 挂载后判断未登录态 |
| `clearAuth` | api.ts（401 失败）、auth.ts `logout` | 清全部凭据 |
| `getCurrentPayload` | side-nav、audit-logs 页、`payloadCanAction` | 解码+过期判断 |
| `decodeJwt` | 仅 auth.ts 内部（middleware 有独立副本） | JWT payload 解析 |
| `logout` | 仅 side-nav | 退出登录 |
| `fetchMe` | **无调用点（死代码）** | — |
| `canAccess` / `hasAction` / `payloadCanAction` / ROLE_* / ACTION_* | side-nav、11 个业务页 | RBAC，**属 P3 范围，P2 不测** |

---

## 6. P1 已覆盖与 P2 待覆盖对照表

P1 的 48 例中，认证相关行为已通过 api.ts 黑盒间接覆盖，**P2 不得重复计算**：

| 行为 | P1 现有覆盖（api.*.test.ts） | P2 是否新增 |
|---|---|---|
| 主动刷新（5 分钟窗口、白名单不刷新、无 refresh 不刷新） | api.refresh.test.ts 4 例 | 否 |
| 401 被动刷新 + 单次重试 + 再 401 不循环 | api.refresh.test.ts 5 例 | 否 |
| singleflight 并发只刷一次 | api.refresh.test.ts 1 例 | 否 |
| 刷新失败 clearAuth + 跳 `/login?next=` | api.refresh.test.ts 3 例 | 否（logout 直测属新增） |
| JWT Bearer 注入/无 token 不伪造/BUG-1 headers 合并 | api.fetch.test.ts | 否 |
| storeAuth/clearAuth 的存储细节（LS key、cookie 属性） | 仅间接经过，**无直接断言** | **是** |
| decodeJwt / getCurrentPayload 解析与畸形输入 | 无 | **是** |
| logout() 函数本身 | 无 | **是** |
| 登录页组件（成功/失败/防重提/next） | 无（E2E 有浏览器级，但无组件级） | **是（RTL）** |
| SideNav 登录态/事件监听/退出按钮 | 无 | **是（RTL）** |
| middleware cookie 守卫 | 无 Vitest（Edge Runtime） | 否，留 Playwright |
| 刷新后认证状态恢复（页面 reload 语义） | 无 | **是（存储级）+ E2E 复核** |

既有 Playwright 资产（`e2e/browser_auth.py`）：E2E-01 正常登录/无默认凭据、E2E-02 错误密码、E2E-03 主动刷新、E2E-04 被动刷新+失败清理、E2E-05 singleflight。**P2 的 Vitest/RTL 用例不得与这些 E2E 重复断言同一浏览器行为**。

---

## 7. P2 测试用例清单

分层：L1 = Vitest + happy-dom 纯函数/存储测试（`.test.ts`）；L2 = Vitest + RTL 组件测试（`.test.tsx`）；L3 = Playwright 真实浏览器（仅列缺口，不在 P2 单元测试阶段实现）。

### 7.1 L1：`src/lib/__tests__/auth.jwt.test.ts`（新增，约 8 例）

| # | 测试对象 | 输入条件 | 预期 | mock |
|---|---|---|---|---|
| J1 | decodeJwt | 合法 b64url 三端 JWT（虚拟签名） | 完整解析 payload 字段 | 无 |
| J2 | decodeJwt | 仅 2 段/4 段畸形串 | null | 无 |
| J3 | decodeJwt | payload 段非法 base64/JSON | null（不抛异常） | 无 |
| J4 | getCurrentPayload | LS 有 30 分钟有效期 token | 返回 payload | LS 预置 |
| J5 | getCurrentPayload | LS 无 token | null | 清空 LS |
| J6 | getCurrentPayload | 已过期 token（exp 在过去） | null | 虚拟 JWT |
| J7 | getCurrentPayload | 剩余 <30s 边界 token | null（30s 窗口口径） | fake timers 或构造 exp |
| J8 | getCurrentPayload | LS 中是损坏字符串 | null | LS 预置脏值 |

### 7.2 L1：`src/lib/__tests__/auth.storage.test.ts`（新增，约 8 例）

| # | 测试对象 | 输入条件 | 预期 | mock |
|---|---|---|---|---|
| S1 | storeAuth | 双虚拟 token | LS 两个 key 值正确；document.cookie 含 `bage_access=`、`path=/`、`SameSite=Strict`、`max-age` | 无（happy-dom 真实存储） |
| S2 | storeAuth | http 协议环境 | cookie 不含 Secure | 无（默认 http://localhost） |
| S3 | storeAuth | https 协议环境 | cookie 含 Secure（实现期若 happy-dom location.protocol 只读，用 Object.defineProperty 受控重定义并在用例后还原；不可行则标 PARTIAL 并降级为注释固化） | 受控 location |
| S4 | getAccessToken / getRefreshToken | 预置 LS | 正确读值；缺失返回 null | LS |
| S5 | hasToken | 有/无 access 两态 | true/false | LS |
| S6 | clearAuth | 预置 3 个 LS key + cookie | 3 key 全移除；cookie 被置过期（1970） | LS + cookie 断言 |
| S7 | clearAuth | 空存储重复调用两次 | 不抛异常（幂等） | 无 |
| S8 | 刷新恢复语义 | storeAuth 后重新调用 getCurrentPayload（模拟 reload 后首调） | 无需模块内存状态即可恢复登录态，证明状态持久化在 LS 而非内存 | LS |

### 7.3 L1：`src/lib/__tests__/auth.logout.test.ts`（新增，约 3 例）

| # | 测试对象 | 输入条件 | 预期 | mock |
|---|---|---|---|---|
| L1 | logout | 已登录态 | LS/cookie 清空 且 `window.location.href` 变为 `/login` | history.pushState 预置路径，不做危险全局 location 重定义 |
| L2 | logout 后凭据不可用 | logout 后直接调 apiFetch（fetch mock） | 请求头无 Authorization（跨 auth.ts/api.ts 一致性集成断言） | fetch spy |
| L3 | SSR 守卫 | 受控模拟 `window` 未定义环境下调用 store/clear/get | 均 no-op / 返回 null，不抛错（若 happy-dom 无法安全移除 window，降级为对 `typeof window` 分支的最小化验证并注明） | vi.stubGlobal 受控 |

### 7.4 L2：`src/app/login/__tests__/login.page.test.tsx`（新增，约 7 例）

mock 策略：`vi.mock("@/lib/api")` 拦截 apiFetch；`vi.mock("next/navigation", ...)` 提供 `useRouter`（push spy）与 `useSearchParams`；`storeAuth` 用**真实模块**（不 mock auth），通过 LS 断言副作用。

| # | 输入条件 | 预期 | RTL |
|---|---|---|---|
| P1 | apiFetch resolve 双 token，URL 无 next | storeAuth 写入 LS；router.push 被调用且参数为 `/` | 是 |
| P2 | URL 带 `?next=/reports` | router.push("/reports")，LS 已写入 | 是 |
| P3 | apiFetch reject（detail 文案） | 红色错误框出现文案；停留页面；LS 无凭据；push 未调用 | 是 |
| P4 | 提交中再次点击提交按钮 | apiFetch 仅 1 次（按钮 disabled 防重提） | 是 + user-event |
| P5 | 加载态 | 提交后按钮文案切到"登录中…"且 disabled | 是 |
| P6 | `next` 为协议相对 URL `//evil.example/x` | **特征化用例**：固化当前 `router.push` 原样接收该值的行为，注释关联 RISK-1，不把危险行为断言成期望；修复立项后反转 | 是 |
| P7 | `next` 为绝对外链 `https://evil.example` | 同 P6，记录现状作为 RISK-1 证据 | 是 |

### 7.5 L2：`src/components/__tests__/side-nav.test.tsx`（新增，约 6 例）

mock 策略：`vi.mock("next/navigation")` 的 `usePathname`；auth 模块用真实实现 + LS 预置 token（不 mock，顺带做集成验证）。

| # | 输入条件 | 预期 | RTL |
|---|---|---|---|
| N1 | 首次渲染（mounted=false） | 不立即渲染"未登录"块（SSR/hydration 保护） | 是 |
| N2 | effect 后 LS 无 token | 出现"未登录"，无导航链接 | 是 |
| N3 | LS 有 brand_manager token | 出现角色标签与按 canAccess 过滤后的菜单子集 | 是 |
| N4 | 挂载后派发 `window` storage 事件（另一标签页登录） | payload 重新读取，菜单刷新 | 是 + fireEvent |
| N5 | 派发 focus 事件 | 同上触发重读 | 是 |
| N6 | 点击"退出登录" | logout 生效：LS 清空 + location 变为 /login | 是 + user-event |

### 7.6 L3：必须留给真实 Playwright 的行为（P2 不实现，仅登记缺口）

| 行为 | 原因 | 现状 |
|---|---|---|
| middleware 无 cookie → 302 跳登录且带 next | Edge Runtime、真实 cookie 与 HTTP 重定向，Vitest 无法模拟 | 部分由手工/E2E 间接覆盖，建议 P6 补专项 |
| cookie 过期被 middleware 清除并重定向 | 真实浏览器 cookie 存储 + 网络栈 | 缺口 |
| 跨标签页 logout 的 storage 事件联动 | N4 只能模拟事件，真实多标签需浏览器 | 缺口 |
| RISK-1 开放重定向的真实外跳后果 | router.push 对外链的真实导航行为取决于 Next 运行时 | 缺口，修复时必须 E2E 验收 |
| SSR 注水一致性（layout cookie 判定 vs 客户端 LS） | 真实 Server Component 渲染 | 缺口 |

用例合计：P2 新增 Vitest/RTL **32 例**（J 8 + S 8 + L 3 + P 7 + N 6），与 P1 的 48 例零重复，与 E2E-01..05 零重复。

---

## 8. Vitest / RTL / Playwright 分层建议

```text
L1  Vitest + happy-dom（无 React 渲染）
    auth.ts 纯函数 / localStorage / cookie / 过期窗口 / logout
    特点：毫秒级、确定性、可跑 fake timers；不依赖 Next 运行时
    文件：src/lib/__tests__/auth.*.test.ts

L2  Vitest + RTL + user-event（happy-dom）
    登录页、SideNav 的交互与渲染分支
    特点：vi.mock 隔离 next/navigation 与 @/lib/api；auth.ts 尽量用真实实现
    文件：src/app/login/__tests__/、src/components/__tests__/
    依赖：P1 已装好 @testing-library/react 16 / user-event 14 / jest-dom 6，无需新增依赖

L3  Playwright（真实 Chromium + 真实后端）
    middleware 重定向、cookie 生命周期、跨标签页、SSR 注水、开放重定向外跳
    原则：现有 E2E-01..05 保持权威，P2 不在单元层复制；新增项排入 P6 E2E 规范化
```

middleware 的可测性说明：其 `decodeJwtPayload` 与 auth.ts 的 `decodeJwt` 是重复实现，且依赖 `next/server` 的 NextRequest/NextResponse。P2 白名单不含 middleware 改造，故不建议为测试抽离纯函数（那将构成生产重构），维持 E2E 守护；重复代码问题登记 RISK-6。

---

## 9. 发现的风险与潜在缺陷（只记录证据，不改代码）

| 编号 | 级别 | 证据 | 说明与建议 |
|---|---|---|---|
| RISK-1 | 高（安全） | login/page.tsx：`const next = params.get("next") \|\| "/"; router.push(next)`，无同源/白名单校验 | **开放重定向**：`//evil.example`、`https://evil.example` 可经 `?next=` 传入。middleware 与 api.ts 只做 encode 不做校验。建议立项修复（仅允许相对路径、拒绝协议相对/绝对 URL），P2 先写特征化用例 P6/P7 固化现状，修复后反转。注册页固定跳 `/` 不受影响 |
| RISK-2 | 中 | auth.ts USER_KEY `bage.user` 全仓无写入点 | 遗留死 key，clearAuth 仍清理它。无功能危害，建议后续清理时一并处理 |
| RISK-3 | 中 | `fetchMe()` 全仓无调用 | 死代码，增加维护面；建议后续删除或接入用户信息展示，P2 不为它写测试 |
| RISK-4 | 中（架构取舍） | logout 无后端调用，JWT 无状态、无黑名单 | 退出后 refresh token 在服务端仍有效至 exp。若威胁模型要求服务端可吊销，需后端 token 版本号/黑名单机制，超出前端测试范围，登记安全 FOLLOW-UP |
| RISK-5 | 低 | getCurrentPayload 提前 30s 判 null；middleware 硬 exp 判过期 | 两端"过期"口径不一致，30s 窗口内可能出现 SideNav 显示未登录但路由仍放行的短暂错位。P2 用 J7 固化客户端口径 |
| RISK-6 | 低 | middleware 内嵌 decodeJwtPayload 与 auth.ts decodeJwt 重复 | 两份 base64 解析逻辑需手工保持同步；受禁改限制 P2 不动，登记技术债 |
| RISK-7 | 测试技术 | happy-dom 的 `window.location.protocol` 可能只读 | S3（Secure 分支）与 L3（SSR window 守卫）存在环境限制风险；实施时优先受控 defineProperty/stubGlobal，失败则按任务书规则标 PARTIAL 并说明，禁止污染全局影响其他用例 |
| 观察 | 信息 | cookie max-age 固定 7 天，与 JWT exp 脱钩 | middleware 逐次 exp 校验兜底，未发现可利用缺口，记录备查 |

未发现 JWT/RBAC/canAccess/hasAction/brand_id/CORS 相关的新增缺陷；本阶段不评估 RBAC 矩阵本身（P3 范围）。

---

## 10. P2 实施顺序与依赖

1. **前置（无依赖变更）**：P1 安装的 RTL 三件套已满足 L2 需要，`vitest.config.ts` 的 `include: src/**/*.test.{ts,tsx}` 天然收纳新测试，**无需改配置、无需装包**。
2. 第一批 L1：`auth.jwt.test.ts` → 立即 `vitest run src/lib/__tests__/auth.jwt.test.ts` 定位。
3. 第二批 L1：`auth.storage.test.ts`（先验证 S3 可行性，决定 PARTIAL 标记）→ `auth.logout.test.ts`。
4. 第三批 L2：`login.page.test.tsx`（先跑通 navigation/api mock 脚手架，P6/P7 特征化用例最后写）。
5. 第四批 L2：`side-nav.test.tsx`（storage/focus 事件用例）。
6. 全量回归：`test:unit` → Wave2.3 node:test 10 例 → `tsc --noEmit` → `next build` → `git diff --check`。
7. 门槛建议：P2 不设覆盖率硬门槛（沿用 P1 决策），目标 auth.ts 语句覆盖率 ≥90%（当前 75%，未覆盖部分主要是 P3 的 RBAC 纯函数与死代码 fetchMe）。
8. 依赖项：RISK-1 修复立项是 P6/P7 反转的前置，但**不阻塞** P2 实施；RISK-7 的两个环境验证点在第二批早期就要探路。

---

## 11. 明确的文件修改白名单（供下一阶段实施任务书引用）

仅允许新增/修改以下文件：

```text
frontend/src/lib/__tests__/auth.jwt.test.ts        （新增）
frontend/src/lib/__tests__/auth.storage.test.ts    （新增）
frontend/src/lib/__tests__/auth.logout.test.ts     （新增）
frontend/src/app/login/__tests__/login.page.test.tsx（新增，目录可随项目惯例调整到 src/components/__tests__ 或就近放置）
frontend/src/components/__tests__/side-nav.test.tsx（新增）
frontend/src/lib/__tests__/helpers.ts              （仅允许追加测试辅助，不改既有导出签名）
STAGE_17_T4_P2_AUTH_TEST_IMPLEMENTATION_REPORT.md  （实施阶段交付物，名称以实施任务书为准）
```

说明：不新增依赖、不改 vitest.config.ts、不改 package.json/lock；所有测试文件必须 TypeScript、显式 import（globals:false 现状不变）。

---

## 12. 明确的禁止修改清单

```text
frontend/src/lib/auth.ts            （本阶段仅黑盒测试，发现缺陷只登记）
frontend/src/lib/api.ts             （BUG-1 已收尾，P2 不再改）
frontend/src/middleware.ts
frontend/src/app/**（除新增 __tests__ 外的任何生产页面，含 login/register/layout）
frontend/src/components/**（side-nav 等生产组件本身）
frontend/vitest.config.ts、frontend/src/test/setup.ts（除非实施任务书单独批准）
frontend/package.json、frontend/package-lock.json
backend/**、e2e/**、.github/**
RBAC（canAccess/hasAction/ACTION_ROLES/ROLE_MENUS）、品牌上下文、CORS、安全配置、数据库迁移、Docker
Git：禁止 add/commit/push/checkout/restore/reset/clean/rebase/merge/tag，禁止清理 P0+P1/BUG-1 未提交变更
```

另：P2 不得把 RBAC 用例提前混入；不得删除/跳过/弱化 P1 既有 48 例与 Wave2.3 的 10 例；不得把 mock 单测描述为真实浏览器验收；特征化用例（P6/P7）必须显式注释关联 RISK-1，禁止伪装成期望行为。

---

## 13. Phase 0 最终结论

**READY WITH FOLLOW-UP**

- 调查无阻塞项：Auth 模块结构清晰、存储入口唯一、P1 测试基建（Vitest + RTL + happy-dom + helpers）可直接承接 P2 全部 32 个拟议用例，无需新依赖与配置改动。
- 附带 follow-up（不阻塞 P2 实施，但须在实施任务书中显式承接）：
  1. **RISK-1 开放重定向**需独立立项修复，P2 仅以特征化用例固化证据；
  2. RISK-7 的 Secure cookie / SSR 守卫两个 happy-dom 环境验证点须早期探路，不可行则按规标 PARTIAL；
  3. RISK-2/3/6 死代码与重复解码逻辑登记技术债，不在 P2 处理；
  4. L3 五项浏览器级缺口排入 P6 E2E 规范化，P2 不越界实现。

Phase 0 到此停止，不开始 P2 实施，等待人工审查。
