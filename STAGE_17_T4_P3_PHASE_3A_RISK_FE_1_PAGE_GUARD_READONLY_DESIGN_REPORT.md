# Stage 17 / T4 / P3 / Phase 3A — RISK-FE-1 页面级访问守卫只读调查与实施设计报告

- 阶段：Stage 17 / T4 / P3 / Phase 3A（**纯只读代码调查 + 实施设计，未修改任何项目文件**）
- 报告日期：2026-12-04
- 工作目录：`D:\Brand AI Growth Engine`
- 风险编号：RISK-FE-1（11 个业务页面缺少页面级访问守卫，仅靠 SideNav 隐藏菜单）
- 证据等级图例：**【实测】**＝本阶段真实运行验证；**【源码】**＝当前仓库源码静态分析（带路径行号）；**【历史】**＝引用 Phase 0 等历史报告；**【设计】**＝本阶段提出的建议，尚未实现；**【未验证】**＝需运行时进一步确认

---

## 1. 执行摘要

1. **RISK-FE-1 仍然存在且比历史描述更宽。** 当前 19 个 App Router 页面全部是 `"use client"` 客户端组件；除 `audit-logs` 有一个 `is_super_admin` 特判外，**没有任何页面使用通用 `canAccess()` 做页面级访问判断**（全局 grep 确认页面层零 `canAccess` 调用）。Phase 0 点名的 11 个页面全部确认无守卫、挂载即发业务 GET 请求。【源码】
2. **发现范围缺口（新风险，仅记录不修）。** `search`（`/search`）与 `ai-metrics`（`/ai-metrics`）同样无页面守卫、挂载即发请求，但不在历史 11 页清单内；`dashboard`、`reports`、根页 `/` 也无通用守卫（仅因六角色都有对应菜单 key 而风险较低）。建议 Phase 3B 用统一方案一次性覆盖，而非只补 11 页。【源码】
3. **当前前端没有任何 React Context / AuthProvider。** 全局检索 `createContext|useContext|AuthProvider|Provider` 零匹配。Auth 状态由各组件在 `useEffect` 内各自调用 `getCurrentPayload()` 读取 localStorage，没有统一的初始化/loading 状态机。这是守卫设计必须解决的核心前提。【源码】
4. **数据请求先于权限判断（问题的技术本质）。** 11 个页面均在挂载 `useEffect(…, [])` 中立即 `apiFetch` 拉取 `/api/v1/brands` 等数据；`growth`/`knowledge`/`content`/`ai-tests`/`audits` 还带有 3–5 秒 `setInterval` 轮询。无权限用户直输 URL 时，页面先渲染并发出请求，再由后端 403 拒绝。【源码】
5. **后端强制授权仍然有效，本风险是前端 UX/暴露面问题，不是已确认的数据泄露。** 前端 JWT 不验签、角色来自可被本地篡改的 localStorage；真正授权由后端每请求查库 + RBAC strict 兜底。本报告不夸大为后端数据越权。【源码 + 历史】
6. **推荐方案：统一 `ProtectedRoute` 客户端守卫组件 + 复用 `canAccess()` 单一事实源 + 显式四态状态机**，通过"守卫在授权前不渲染 children"保证业务请求不被触发。详见第 10–12 节。【设计】
7. **RISK-7 修复完整在位。** `auth.ts` L140-157 保留 fail-closed（空角色/未知角色拒绝）+ L151 `hasOwnProperty` 原型链防御；`auth.canAccess.test.ts` 原型链测试在位；Vitest 实测 **300/300 PASS**。【实测 + 源码】
8. **结论：PASS（调查与设计完成），建议进入 Phase 3B**，但应先就"覆盖范围是否从 11 页扩到全部受保护路由"取得人工授权。

---

## 2. Git 基线和工作树状态

### 2.1 本阶段实测（只读命令：rev-parse / status / ls-files / diff）

| 项 | 实测值 | 与任务书基线核对 |
|---|---|---|
| 分支 | `master` | 一致【实测】 |
| HEAD 完整 hash | `45b773ba0f0733ca12df2576ddf35191796b83b6` | **与任务书指定 HEAD 完全一致**【实测】 |
| 暂存区 | 空（`git diff --cached --name-only` 无输出） | 一致【实测】 |
| 已跟踪修改 | 7 文件：`backend/app/auth/middleware.py`、`backend/app/auth/resolver.py`、`frontend/package.json`、`frontend/package-lock.json`、`frontend/src/app/login/page.tsx`、`frontend/src/lib/api.ts`、`frontend/src/lib/auth.ts` | 均为历史阶段（P0+P1/BUG-1/RISK-1/RISK-7）工作，本阶段未触碰【实测】 |
| 未跟踪条目 | 82 项（历史报告、测试、e2e 工件等） | 本阶段仅新增本报告 1 个文件，其余原样【实测】 |

### 2.2 RISK-7 修复在位确认

- `frontend/src/lib/auth.ts` L145 空角色 `return false`、L151 `Object.prototype.hasOwnProperty.call(ROLE_MENUS, role_code)`、L156 白名单 includes——fail-closed 与原型链防御均在。【源码】
- `frontend/src/lib/__tests__/auth.canAccess.test.ts` 存在且含 C2 原型链 describe 块（toString/constructor/__proto__ 等 7 名）。【源码】
- 本阶段实跑 `npm run test:unit`：**9 文件 / 300 测试全部 PASS，退出码 0**。【实测】

未发现 HEAD 漂移或无法解释的工作树差异，不触发 BLOCKED 条件。本阶段零 Git 写操作、零源码/测试/配置/依赖修改。

---

## 3. 11 个页面的完整清单（三方交叉确认）

确认方式：① 当前 `src/app/**/page.tsx` 实际目录（Glob 实测 19 个页面）；② Phase 0 历史清单；③ 逐页源码核对权限用法。

### 3.1 历史点名的 11 个无守卫页面（本阶段逐一复核，全部属实）

| # | URL | 页面文件 | 页面标题 | 权限相关调用 | 挂载即发请求 | 轮询 |
|---|---|---|---|---|---|---|
| 1 | `/brands` | `src/app/brands/page.tsx` | 品牌档案 | 仅 `payloadCanAction("create_brand")` 按钮（L108） | 是 `GET /brands`（L66-71） | 无 |
| 2 | `/products` | `src/app/products/page.tsx` | 产品管理 | 仅 `payloadCanAction("create_product")`（L101） | 是 `GET /brands`（L33-45） | 无 |
| 3 | `/facts` | `src/app/facts/page.tsx` | 品牌事实库 | `create_fact`/`verify_fact` 按钮（L137/162） | 是 `GET /brands`（L40-54） | 无 |
| 4 | `/knowledge` | `src/app/knowledge/page.tsx` | 知识文档 | `upload_knowledge` 按钮（L98） | 是 `GET /brands`（L36-56） | **有，4s**（L52-55） |
| 5 | `/questions` | `src/app/questions/page.tsx` | 测试问题库 | `create_question`/`archive_question`（L96/116） | 是 `GET /brands`（L33-47） | 无 |
| 6 | `/authority` | `src/app/authority/page.tsx` | 权威信源管理 | `create_authority`/`check_authority`（L106/126） | 是 `GET /brands`（L49-54） | 无 |
| 7 | `/competitors` | `src/app/competitors/page.tsx` | 竞品情报 | `create_competitor`（L103） | 是 `GET /brands`+`/competitors/compare`（L51-59） | 无 |
| 8 | `/audits` | `src/app/audits/page.tsx` | 官网技术诊断 | `start_audit`（L109） | 是 `GET /brands`（L45-71） | **有，3s**（L81，仅诊断运行期） |
| 9 | `/content` | `src/app/content/page.tsx` | GEO 内容工厂 | 多个 `payloadCanAction`（L168-231） | 是 `GET /brands`（L70-87） | **有，5s**（L91） |
| 10 | `/ai-tests` | `src/app/ai-tests/page.tsx` | AI 可见性测试 | `start_ai_test`/`review_ai_level`（L124/181） | 是 `GET /brands`+`/platforms`（L52-61） | **有，5s**（L67） |
| 11 | `/growth` | `src/app/growth/page.tsx` | 增长主控台 | `start_growth`/`execute_growth_task`（L114/175/180/183） | 是 `GET /brands`（L51-56） | **有，4s**（L68） |

### 3.2 同属无守卫但历史清单遗漏的页面（范围缺口，建议纳入 Phase 3B 决策）

| URL | 文件 | 现状 | 风险说明 |
|---|---|---|---|
| `/search` | `src/app/search/page.tsx` | 无任何 auth 调用，挂载即 `GET /brands`（L29-36） | ROLE_MENUS 中 `search` 仅 4 角色可见，但页面无守卫，viewer/analyst 直输 URL 可进入并触发请求【源码】 |
| `/ai-metrics` | `src/app/ai-metrics/page.tsx` | 无 auth 调用，挂载即 `GET /brands`+`/trends`+`/summary`（L42-58） | `ai-metrics` 仅 super_admin/analyst 可见，其余 4 角色直输可进入【源码】 |
| `/dashboard` | `src/app/dashboard/page.tsx` | 无守卫，经 `useBrands` 挂载即请求（use-brands.ts L14-25） | 六角色 ROLE_MENUS 均含 dashboard，风险低但无统一守卫【源码】 |
| `/reports` | `src/app/reports/page.tsx` | 无守卫，经 `useBrands` + 自身 effect 请求（L51-58） | 4 角色可见，viewer/content_editor 直输可进入【源码】 |
| `/`（根页） | `src/app/page.tsx` | 无守卫，挂载即 `GET /ready`（L18-29） | 六角色均含根 key，且 `/ready` 是公开探针，风险最低【源码】 |
| `/audit-logs` | `src/app/audit-logs/page.tsx` | **有独立特判**（见 5.1），但非通用 canAccess | 已是唯一受保护页面，需评估是否迁移到统一方案 |

---

## 4. 每个页面的源码路径、行号与当前访问控制情况

### 4.1 逐页访问控制现状（B1/B2/B4 汇总）

所有 11 个页面共同特征【源码】：

- 首行均为 `"use client"`，**全部是 Client Component**，无任何 Server Component 数据获取。
- 均**无** `getCurrentPayload` / `canAccess` / `getCurrentRole` / `getCurrentUser` 调用（全局 grep 仅 audit-logs 命中 getCurrentPayload）。
- 权限相关仅 `payloadCanAction(action)`，且**只用于写按钮的 `disabled` 属性**，不控制页面进入、不控制 GET 请求。
- 无 `loading.tsx` / `error.tsx` / `template.tsx` / 嵌套 `layout.tsx`（Glob 实测全项目仅根 `src/app/layout.tsx` 一个布局）。
- 无权限时的实际行为：**页面主体正常渲染**，GET 请求经 `apiFetch` 发出，后端返回 403 后由页面 `catch` 把错误写入本地 `message/error` state 显示（如 brands L70、products L44），或静默 `.catch(()=>undefined)`（如 content L91、ai-metrics L56）。**不存在重定向、不存在"无权限"占位、不存在页面级拦截。**

### 4.2 身份/角色信息来源（B2）

| 来源 | 是否用于页面授权 | 证据 |
|---|---|---|
| localStorage（`bage.access_token`） | 间接：`payloadCanAction`→`getCurrentPayload`→`getAccessToken` 读 localStorage 解码 | auth.ts L6-9、L68-76、L229-232【源码】 |
| Cookie（`bage_access`） | 仅 middleware（路由 token 校验）与根 layout（决定是否渲染 SideNav） | middleware.ts L31；layout.tsx L29-30【源码】 |
| React Context | **不存在**（无 createContext） | grep 零匹配【源码】 |
| URL 参数 | 不用于授权（仅业务查询参数 brand_id 等） | 各页【源码】 |
| API 返回（/auth/me） | `fetchMe` 已实现（auth.ts L102-116）但**无任何页面调用** | grep 无 fetchMe 调用点【源码】 |

前端角色信息**不可信**：JWT 在前端仅 base64 解码不验签（auth.ts L53-66），用户可在 DevTools 改 localStorage 伪造 role/is_super_admin。故页面守卫只能定位为 UX 层，不能替代后端。【源码】

---

## 5. 现有页面守卫与权限机制调查（阶段 C）

### 5.1 唯一既有页面守卫：audit-logs（特判，非通用）

`src/app/audit-logs/page.tsx`：

- L51 `payload` state 初始 `null`；L65-67 `useEffect` 挂载后 `setPayload(getCurrentPayload())`。
- L92-94：仅当 `payload?.is_super_admin` 为真才调用 `load()` 发请求——**这是全项目唯一"权限先于请求"的页面**。
- L97-106：`payload && !payload.is_super_admin` 时渲染"仅超级管理员可查看审计日志"占位，不渲染主体。
- **缺陷与局限**：
  1. 首帧 `payload===null` 时（effect 尚未运行），L97 条件不成立，会先渲染完整页面骨架（标题 + 空表格容器），存在一帧闪烁，虽因 L92-94 守卫不会发请求。【源码】
  2. 仅特判 super_admin，未复用 `canAccess()`，无法推广到六角色矩阵。
  3. 依赖不验签的本地 payload，本地改 `is_super_admin=true` 即可绕过前端提示（后端 `require_role("super_admin")` 仍 403）。【源码 + 历史】

### 5.2 canAccess 当前语义核对（C1，与 RISK-7 修复后一致）

`src/lib/auth.ts` L140-157【源码】：

- L142 `is_super_admin` 旁路：保持全放行（既有语义）。
- L145 空角色（null/undefined/空串/纯空白）→ **false**。
- L151 非 ROLE_MENUS 自身属性（未知角色 + 原型链成员）→ **false**，且不抛异常。
- L154-156 合法角色按白名单 includes 判定，未知路径 key 天然 false。
- 六角色矩阵未变（L128-138）。**守卫设计应直接复用此函数，不得复制矩阵。**

### 5.3 Auth 状态初始化机制（C2）——当前最大空白

- **没有统一初始化状态。** 每个需要身份的组件各自 `useEffect(()=>setPayload(getCurrentPayload()),[])`（side-nav.tsx L33-43、audit-logs L65-67 是仅有的两处）。
- **首帧身份必然未知。** 客户端组件 SSR/首帧时 localStorage 未读，`getCurrentPayload()` 要在 effect 后才有值；side-nav.tsx 用 `mounted` 标志（L30、L47）区分，audit-logs 用 `payload===null` 区分，但二者逻辑各自为政。
- Token 缺失 vs 角色缺失：`getCurrentPayload()` 在无 token、解码失败、过期（提前 30s，auth.ts L74）时统一返回 `null`，**当前无法区分"未登录"与"登录但 payload 异常"**。【源码】
- 过期处理：`getCurrentPayload` 返回 null；真正的 401 由 `api.ts` authedFetch 处理（见 5.4）。
- 多标签页：side-nav 监听 `storage`/`focus` 事件刷新（side-nav.tsx L36-38），但**无全局状态总线**，其他页面不响应标签页间登录态变化。【源码】
- hydration：根 layout 用服务端 `cookies()` 判断 hasCookie（layout.tsx L29），客户端组件各自 mounted 后读 localStorage，存在服务端/客户端首帧不一致的潜在 hydration 风险，目前靠 `"use client"` + mounted 门控规避。【源码】

**对守卫的硬性要求**：必须显式区分 `initializing`（未读完 localStorage）与 `unauthenticated`（确认无有效 token），否则会把"尚未初始化"误判成"无权限"而错误跳转，或把"未确认身份"当成放行。

### 5.4 Middleware 实际安全边界（C3）

`src/middleware.ts`【源码】：

- L5 公开路径 `/login /register /ready /_next /favicon.ico` 直接放行。
- L31-38 无 `bage_access` cookie → 重定向 `/login?next=...`。
- L8-20、L41-47 用 Edge 端 `atob` **只解码不验签**，仅读取 `exp` 判断过期；过期则清 cookie 重定向登录。
- **完全不读取/判断 role_code、is_super_admin，不做任何角色授权。**
- Edge Runtime 无法访问数据库、无法用服务端 JWT secret 验签（密钥不在 Edge 侧），因此**不能**把基于角色的完整授权可靠搬到 middleware：客户端可伪造 cookie 内 JWT 的角色 claim，middleware 无法证伪。【源码 + 设计约束】
- 结论：middleware 维持"只认证（token 有无 + 有效期）、不授权（角色）"的定位是正确的；角色授权的前端落点应在客户端守卫组件，后端才是强制边界。

### 5.5 登录/刷新/401 时序（与守卫跳转的交互）

- 登录：login/page.tsx L42-58，`storeAuth` 写 localStorage+cookie 后 `router.push(safeNextPath(next))`；`safeNextPath`（L11-31）已做站内路径白名单，防开放重定向。
- 主动刷新：api.ts L31-36 `shouldProactiveRefresh` 提前 5 分钟；L126-133 单飞 refresh。
- 被动 401：api.ts L142-167，refresh 失败 → `clearAuth()` + `window.location.href = /login?next=...` 整页跳转。
- **守卫设计必须避免与这套 401 整页跳转冲突**：未认证态优先交给既有 401/middleware 流程，守卫自身只在"已认证但角色不足"时渲染 forbidden 占位，不重复造登录跳转，防止重定向循环。【源码】

---

## 6. 页面数据加载时序（B3，逐页追踪）

### 6.1 通用时序（11 页一致）【源码】

```
进入 URL（middleware 仅校验 cookie token 有无/exp）
  → 客户端组件首次渲染（身份未知，页面骨架已可渲染）
  → useEffect 挂载 → 立即 apiFetch("/api/v1/brands...")  ← 权限判断之前请求已发出
  → （无页面守卫，不存在"授权后才请求"的门控）
  → 后端 RBAC 校验：有权限返回数据 / 无权限 403
  → 页面 catch 把 403 写入 error/message 或静默
```

### 6.2 关键问题逐条回答

1. **首次渲染前是否完成权限判断？** 否。11 页均无任何权限前置，首帧即渲染主体。【源码】
2. **权限判断前是否发 API 请求？** 是。全部 11 页挂载 effect 立即发 GET（见第 3 节清单）。【源码】
3. **子组件是否先于页面守卫加载？** 当前无页面守卫；但存在共享子 hook `useBrands`（use-brands.ts L14-25），被 dashboard/reports 使用，其内部 `useEffect(load,[])` 同样挂载即请求。若未来守卫只包页面、不拦截 hook 调用方，需确保守卫在 children 渲染前短路，使被保护子组件/hook 根本不挂载。【源码】
4. **是否有 SSR/Server Component 数据请求？** 否。19 个页面全是 client component；唯一服务端数据访问是根 layout 的 `cookies()`（非业务数据）。【源码】
5. **权限失败是否重复请求？** 是，轮询页面尤甚：knowledge 4s、growth 4s、ai-tests 5s、content 5s、audits 3s（运行期）。无权限用户进入后会持续周期性发出被 403 拒绝的请求，直到离开页面。【源码】
6. **拒绝后是否有定时/后台任务？** 轮询 interval 在组件 unmount 时 cleanup（如 growth L76、ai-tests L60、knowledge L55），但只要用户停留在无权限页面，interval 持续触发请求。【源码】

### 6.3 拒绝访问行为（B4）

| 行为项 | 11 个无守卫页面实测 |
|---|---|
| 空白页 | 否，主体正常渲染 |
| 错误提示 | 部分页面在 catch 显示 message（brands/products/facts/questions 等），部分静默（content/ai-metrics/audits 轮询 catch 吞掉） |
| 重定向 `/`、`/login` | **无**（页面层无任何 router 跳转；仅 api.ts 401 会整页跳登录） |
| 重定向循环风险 | 当前无页面跳转故无循环；新守卫需专门规避（见 11.3） |
| 页面闪烁 | audit-logs 有一帧 payload=null 骨架闪烁；11 页无守卫不存在"拒绝闪烁"，但存在"先见页面后见错误"的体验倒置 |
| 内容暴露 | 页面外壳、标题、表单、表头、空列表等 UI 结构对无权限用户可见；业务数据因后端 403 不会填入（无已确认数据泄露） |

> 以上均为**静态代码分析结论**，本阶段未启动浏览器做 E2E 复现，不冒充浏览器实测。【源码】

---

## 7. 现有 Auth 初始化机制（同 5.3，补充状态缺口）

当前可复用的原语（无需新建 Context 即可实现守卫，见第 10 节方案）：

- `hasToken()`（auth.ts L16-18）：判断 localStorage 是否有 access token（不解析）。
- `getCurrentPayload()`（auth.ts L68-76）：返回解码后且未过期的 payload，否则 null。
- `canAccess(path, role, isSuper)`（auth.ts L140-157）：已 fail-closed 的授权判定。
- 客户端 mounted 门控模式：参照 side-nav.tsx L30-47 的 `mounted` state + useEffect。

缺口：无统一 `initializing/unauthenticated/authorized/forbidden` 状态机、无 Context 广播。Phase 3B 可在守卫组件内部用局部 `useState/useEffect` 封装该状态机，**不强制引入全局 Context**（符合最小改动），或按需引入轻量 AuthProvider（见第 10 节权衡）。

---

## 8. Middleware 安全边界（同 5.4，结论固化）

- middleware 只做认证（cookie token 存在性 + exp 有效期），不做角色授权，且技术上无法在 Edge 端可靠验签/查库。
- **设计约束**：本阶段不建议、Phase 3B 也不应把完整角色授权迁入 Edge middleware；角色判断放客户端守卫组件，强制授权保留在后端。

---

## 9. ROLE_MENUS 权限矩阵核对结果（D3 依据）

直接取自当前 `auth.ts` L128-138【源码】，未手工改写。✔＝canAccess 放行。

| 路径 key | super_admin | org_admin | brand_manager | content_editor | analyst | viewer |
|---|:-:|:-:|:-:|:-:|:-:|:-:|
| dashboard | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| ""（根） | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| brands | ✔ | ✔ | ✔ | – | – | – |
| products | ✔ | ✔ | ✔ | – | – | – |
| facts | ✔ | ✔ | ✔ | ✔ | – | – |
| knowledge | ✔ | ✔ | ✔ | ✔ | – | – |
| search | ✔ | ✔ | ✔ | ✔ | – | – |
| audits | ✔ | ✔ | ✔ | – | – | – |
| questions | ✔ | ✔ | – | – | – | – |
| ai-tests | ✔ | – | – | – | – | – |
| ai-metrics | ✔ | – | – | – | ✔ | – |
| content | ✔ | ✔ | ✔ | ✔ | – | – |
| authority | ✔ | ✔ | ✔ | – | – | – |
| competitors | ✔ | ✔ | – | – | – | – |
| growth | ✔ | – | – | – | – | – |
| reports | ✔ | ✔ | ✔ | – | ✔ | – |
| audit-logs | ✔ | – | – | – | – | – |

守卫传入 `canAccess` 的 path 即路由首段（如 `/brands`、`/growth`），与 SideNav 同源，矩阵零复制。

---

## 10. 统一页面守卫方案比较（阶段 D）

| 方案 | 优点 | 风险 | 是否推荐 |
|---|---|---|---|
| **A. 每个页面单独写守卫逻辑** | 页面控制直观 | 11+ 处重复代码、极易遗漏（正是当前 audit-logs 特判无法推广的原因）、状态机口径分叉、测试重复 | 否 |
| **B. 共享受保护路由 Layout（route group `(protected)` + layout.tsx）** | 一处拦截所有子路由、天然在 children 之前；可统一 loading/forbidden  UI | 需要移动路由目录（引入 route group 重构），改动面大；根页/dashboard 等公开程度不同的路由归属需谨慎；layout 是服务端组件，读 localStorage 仍需内嵌客户端守卫，复杂度上移 | 备选（长期最优，短期改动大） |
| **C. 统一 `ProtectedRoute` 客户端组件，包裹各页内容** | 可单测、可复用、改动局部化（每页加一层包裹）、内部封装四态状态机、授权前不渲染 children 从而阻断请求、直接复用 canAccess 不复制矩阵 | 依赖正确处理初始化态（mounted 门控）；需逐页接入（但每页仅 1-3 行） | **是（主推荐）** |
| D. 把角色授权迁入 Edge middleware | 边缘最早拦截 | Edge 无法验签/查库，客户端可伪造角色 claim，技术上不可靠；违反 5.4 约束 | 否 |
| E. 引入全局 AuthProvider/Context 统一身份 | 解决无 Context 总线、多标签同步、初始化口径统一 | 超出 RISK-FE-1 最小范围，需改造根 layout 与所有消费点，回归面大 | 作为 C 的可选增强，不建议本期强上 |

### 最终推荐：**方案 C（统一 ProtectedRoute 客户端守卫组件）**

理由【设计】：

1. 当前架构无 Context、全客户端组件、共享逻辑本就放 `src/components`（如 side-nav、use-brands），新增一个 `ProtectedRoute` 组件与现有模式一致，改动最小、可独立单测。
2. 通过"状态非 authorized 时不渲染 `children`"从根本上保证：被保护页面的 `useEffect`/`useBrands`/轮询在授权完成前不挂载、不发请求（直接满足目标 3、4）。
3. 授权判定 100% 委托 `canAccess(path, role, is_super)`，不维护第二套矩阵（满足目标 9）。
4. 不需要移动路由目录、不碰 middleware、不碰后端、不强制引入 Context，严格落在前端最小改动边界内。
5. 未来若采纳方案 B/E，ProtectedRoute 可被 layout 或 Provider 直接复用，演进路径平滑。

---

## 11. 推荐方案详细设计（阶段 D，仅设计不实现）

### 11.1 组件契约（设计稿，非现有代码）【设计】

拟新增 `src/components/protected-route.tsx`（"use client"）：

```tsx
// 设计示意，Phase 3B 才实现
type GuardStatus = "initializing" | "unauthenticated" | "forbidden" | "authorized";
export function ProtectedRoute({ path, children }: { path: string; children: React.ReactNode }) {
  const [status, setStatus] = useState<GuardStatus>("initializing");
  useEffect(() => {
    // mounted 后读 localStorage，区分"未初始化"与真实状态
    if (!hasToken()) { setStatus("unauthenticated"); return; }
    const p = getCurrentPayload();
    if (!p) { setStatus("unauthenticated"); return; } // 无/过期/解码失败
    setStatus(canAccess(path, p.role_code, p.is_super_admin) ? "authorized" : "forbidden");
  }, [path]);
  if (status === "initializing") return <LoadingState label="正在校验访问权限…" />; // 复用 states.tsx
  if (status === "unauthenticated") { /* 不自行跳转，交给 middleware/api 401 既有流程；可渲染登录提示 */ }
  if (status === "forbidden") return <ForbiddenState role={...} />;
  return <>{children}</>; // 仅 authorized 才挂载业务页 → 其 effect/请求/轮询均不提前触发
}
```

页面接入（每页仅包裹，业务逻辑零改动）：

```tsx
export default function BrandsPage() {
  return (
    <ProtectedRoute path="/brands">
      {/* 原页面全部 JSX 移到这里 */}
    </ProtectedRoute>
  );
}
```

### 11.2 状态机设计（D2）

| 状态 | 进入条件 | 渲染内容 | 是否允许业务 API | 是否重定向 | 保留 next |
|---|---|---|---|---|---|
| `initializing` | 首次 mounted 前，localStorage 未读 | 复用 `LoadingState`（states.tsx L3-10），不渲染 children | **否**（children 未挂载） | 否 | – |
| `unauthenticated` | `hasToken()` false 或 `getCurrentPayload()` null（无/过期/损坏） | 登录提示卡片（含去登录链接）；**不主动整页跳转**，避免与 api.ts 401/middleware 双重跳转 | 否 | 否（交给既有 middleware/401 流程，防循环） | 由 middleware 的 `?next=` 负责 |
| `authorized` | 有效 payload 且 `canAccess(path,…)` true | 渲染 children（业务页） | 是（此时才挂载发请求） | 否 | – |
| `forbidden` | 有效登录但角色无权 | 统一"无访问权限"占位（建议复用 audit-logs L98-105 的卡片样式 + 返回仪表盘链接） | **否** | 否（不跳登录，因为用户已认证） | – |

**refresh 期间处理**：主动 refresh（api.ts L126-133）发生在数据请求层且单飞，不改变 localStorage 中现有 token（新 token 回来前旧 token 仍在、未过期）；守卫只在挂载时读一次身份，refresh 不会使 `hasToken()` 变 false，故不会误触发 unauthenticated 跳转。被动 401 由 api.ts 统一整页跳登录，守卫不重复处理。【设计 + 源码依据】

### 11.3 防重定向循环

- 守卫本身**不使用 `router.push`/`window.location` 做任何跳转**，只渲染占位，从结构上消除"守卫↔登录页"循环。
- 登录态跳转完全复用既有两条已验证路径：middleware 无 token→`/login?next=`（middleware.ts L35-38）、api 401→`/login?next=`（api.ts L162-165）；登录成功 `safeNextPath` 白名单兜底（login L11-31）。
- forbidden（已认证无权限）不跳登录页，避免"登录→回原页→又 forbidden"的乒乓。

### 11.4 权限来源与单一事实源

- 仅调用 `canAccess(path, payload.role_code, payload.is_super_admin)`；**不复制 ROLE_MENUS、不新增角色配置、不按页面名推导**。
- `path` 传路由首段字符串，与 SideNav ALL_NAV 的 href 同源（side-nav.tsx L8-26）。

---

## 12. 11 页面接入映射表（D3，含建议扩展范围）

| 页面文件 | URL | 守卫 path 入参 | ROLE_MENUS key | 六角色可访问（✔/– 顺序：super/org/brand/editor/analyst/viewer） | 子路由 |
|---|---|---|---|---|---|
| brands/page.tsx | /brands | `/brands` | brands | ✔✔✔––– | 无 |
| products/page.tsx | /products | `/products` | products | ✔✔✔––– | 无 |
| facts/page.tsx | /facts | `/facts` | facts | ✔✔✔✔–– | 无 |
| knowledge/page.tsx | /knowledge | `/knowledge` | knowledge | ✔✔✔✔–– | 无 |
| questions/page.tsx | /questions | `/questions` | questions | ✔✔–––– | 无 |
| authority/page.tsx | /authority | `/authority` | authority | ✔✔✔––– | 无 |
| competitors/page.tsx | /competitors | `/competitors` | competitors | ✔✔–––– | 无 |
| audits/page.tsx | /audits | `/audits` | audits | ✔✔✔––– | 无 |
| content/page.tsx | `/content` | `/content` | content | ✔✔✔✔–– | 无 |
| ai-tests/page.tsx | /ai-tests | `/ai-tests` | ai-tests | ✔––––– | 无 |
| growth/page.tsx | /growth | `/growth` | growth | ✔––––– | 无 |
| （建议补）search/page.tsx | /search | `/search` | search | ✔✔✔✔–– | 无 |
| （建议补）ai-metrics/page.tsx | /ai-metrics | `/ai-metrics` | ai-metrics | ✔–––✔– | 无 |
| （可选）reports、dashboard、根页 | 各自 | 同名 | reports/dashboard/"" | 见第 9 节矩阵 | 无 |

- 当前 App Router **无嵌套子路由**（Glob 实测无 `[id]/page.tsx` 等动态段，全部是平级一级路由），故不存在父子路由权限一致性问题；守卫 path 取首段即可，与 canAccess 规范化规则（auth.ts L155 `split("/")[0]`）一致。【源码】
- audit-logs 建议二期迁移到 ProtectedRoute（path=`/audit-logs`，矩阵天然仅 super_admin），替换其手写特判，统一口径；本期可先保留不动以缩小爆炸半径。

---

## 13. 测试设计（阶段 E，仅设计不新增文件）

### 13.1 守卫组件单元测试（Vitest + RTL + happy-dom，拟放 `src/components/__tests__/protected-route.test.tsx`）【设计】

| 用例 | 断言要点 |
|---|---|
| initializing 不渲染业务页 | 初始挂载 children 不存在、出现 loading 文案；fetch 未被调用 |
| unauthenticated（无 token） | 不渲染 children、不发业务请求、出现登录提示、不发生 router 跳转 |
| unauthenticated（过期/损坏 token） | 同上（用 makeFakeJwt 负 expiresInSeconds，复用 helpers.ts L21-40） |
| authorized 有权限 | 渲染 children、业务 effect 正常发请求 |
| forbidden 已认证无权限 | 渲染无权限占位、children 不挂载、**断言 fetch 零业务调用** |
| 未知角色拒绝 | role=`ghost`/原型链名 → forbidden，不渲染 children（承接 RISK-7） |
| 空角色拒绝 | null/undefined/空串/空白 → forbidden/unauthenticated |
| super_admin 旁路 | is_super_admin=true 任意 path → authorized |
| refresh 期间不误跳转 | 模拟临期 token + refresh 单飞，断言始终不出现登录跳转、状态不错乱 |
| 权限状态变化更新 | 切换 localStorage 后触发 storage 事件（如引入监听）→ 状态正确刷新 |
| 无无限重定向 | 断言整个生命周期 router.push/window.location.href 调用次数为 0（守卫不跳转） |
| 无重复业务请求 | forbidden 态下即使等待也不发请求；轮询类页面（mock growth）interval 不启动 |

测试基建可直接复用现有 `helpers.ts`（makeFakeJwt/installFetchMock/clearAuthStorage）与 side-nav.test.tsx 的 next/navigation、next/link mock 模式。【源码】

### 13.2 11 页面覆盖测试（每页 ≥5 断言）【设计】

对每个页面：① 直接渲染（模拟直输 URL）；② 有权限角色（取矩阵中 ✔ 的角色）→ 业务主体渲染；③ 无权限角色（矩阵 – 的角色，如 viewer 访问 /growth）→ 主体不渲染；④ 无权限时断言受保护业务 API（如 `/api/v1/growth/*`）**零调用**（用 installFetchMock 记录 calls 过滤）；⑤ 子组件/hook 不绕过父守卫（children 未挂载则 useBrands 不发请求）。

### 13.3 回归测试（必须保持全绿，不降低强度）

`auth.canAccess.test.ts`（202 含原型链）、`side-nav.test.tsx`（8）、`auth.jwt`（8）、`auth.storage`（10）、`auth.logout`（6）、`login.page.test.tsx`（18）、`api.blob/refresh/fetch`（9/14/25）、node:test content-disposition（10）。当前基线 **Vitest 300/300**，Phase 3B 后应只增不减。【实测】

### 13.4 真实浏览器 E2E（Python Playwright，沿用 e2e/ 脚手架）【设计 + 现有能力】

现有 `e2e/helpers.py` 已具备：注册/登录测试账号（L106-136）、**角色降级 `downgrade_to_viewer`**（L183-208）、铸造短寿/过期 token（L223-250）、`inject_auth` 写 localStorage+cookie（L255-276）、网络监听与脱敏。可覆盖任务书 7 场景：

1. 登录后直输无权限 URL → 出现 forbidden 占位、网络面板无受保护业务 API（用 Playwright `page.on("request")` 断言）。
2. 有权限页正常工作。
3. 刷新页面权限状态正确（cookie+localStorage 持久）。
4. 短寿 token + refresh 期间无错误跳转（用 mint_access_token expire_in_seconds）。
5. 未认证访问 → 进入登录流程（middleware 重定向）。
6. 角色降级后旧页面：重新导航即按新角色 forbidden（结合 downgrade_to_viewer）。

**红线**：使用隔离测试账号与测试库（helpers 已用 E2E 标识 + 随机后缀）；禁止连生产库；**禁止 `route.fulfill()` 伪造后端响应**，业务请求必须打真实后端（任务书明确）。本阶段仅设计，未运行 E2E。【设计】

---

## 14. Phase 3B 实施拆分（阶段 F，最小可验收任务）

| 任务 | 目标 | 预计修改/新增文件 | 预计新增测试 | 主要风险 | 验收标准 | 需人工授权 |
|---|---|---|---|---|---|---|
| **F1 守卫组件** | 新增 ProtectedRoute + ForbiddenState，封装四态状态机 | 新增 `components/protected-route.tsx`（可能复用 states.tsx，不改其行为） | protected-route.test.tsx（13.1 全部用例） | 初始化态误判；children 短路不彻底 | 12 类单测全绿；forbidden 态零业务请求 | 是（新增生产组件） |
| **F2 Auth 初始化/状态转换** | 在守卫内正确区分 initializing/unauthenticated，衔接 hasToken/getCurrentPayload，验证 refresh 不误跳 | 同 F1（不引入 Context） | refresh/过期/无 token 用例 | 与 api 401 双重跳转 | 无跳转循环；refresh 用例通过 | 含于 F1 |
| **F3 11 页接入** | 每页用 ProtectedRoute 包裹，path 传路由首段；业务 JSX 零逻辑改动 | 11 个 page.tsx（各加包裹层） | 13.2 每页 5 断言 | 漏接/接错 path；轮询页 cleanup | 11 页无权限零业务请求、有权限正常 | **是（范围确认：是否同时纳入 search/ai-metrics 等缺口页）** |
| **F4 单元/组件回归** | 全量 Vitest 不回退 | 测试文件 | 随 F1/F3 | 既有 300 测试回归 | Vitest 全绿、两套 tsc 0 错、next build 22 routes | 否 |
| **F5 真实浏览器 E2E** | 13.4 七场景真实后端验证 | e2e/ 新增测试脚本（不动应用） | Playwright 用例 | 测试库数据污染；429 限流（helpers 已有退避） | 七场景通过且无 route.fulfill 伪造 | 是（需测试库/运行环境） |
| （可选）F6 audit-logs 统一 | 手写特判迁移到 ProtectedRoute | audit-logs/page.tsx | 迁移测试 | 改变既有 super_admin 提示行为 | 行为等价 + 测试通过 | 是（建议独立授权） |

**顺序建议**：F1→F2（合并实现）→F4（守卫单测先绿）→F3（页面接入）→F4 全量回归→F5 E2E。理由：先证明守卫自身四态正确，再接入页面，避免把守卫缺陷与页面问题混在一起调试。F6 独立于主线，避免扩大本期爆炸半径。【设计】

---

## 15. 风险和回归影响评估

| 风险 | 等级 | 说明 | 缓解 |
|---|---|---|---|
| 初始化态误判导致合法用户被挡 | 中 | 无 Context，首帧身份未知 | 显式 initializing 状态 + mounted 门控，未确认前只显示 loading 不跳转 |
| 守卫包裹后页面请求时序变化 | 中 | 业务 effect 推迟到 authorized 后才挂载 | 正是目标行为；需回归有权限路径功能正常、brandId 选择器等依赖 effect 的逻辑不受影响 |
| 轮询页面在 forbidden 态仍发请求 | 中 | knowledge/growth/content/ai-tests/audits 有 interval | children 不挂载 → interval 不创建；单测专门断言 |
| 范围蔓延（11 页 vs 全部受保护路由） | 中 | search/ai-metrics 等同样无守卫 | 人工授权明确范围；建议统一覆盖以免留下同类缺口 |
| 与 401/middleware 跳转冲突成循环 | 低 | 守卫若自行 router.push 易循环 | 守卫不跳转，仅渲染占位，复用既有认证跳转 |
| 本地伪造角色绕过前端守卫 | 信息项（非新增） | JWT 不验签，改 localStorage 可骗前端 | 后端每请求查库强制授权，前端仅 UX；本方案不改变该边界 |
| 合法用户流程受影响 | 低 | 矩阵判断错误可能误伤 | 守卫 path 与 SideNav 同源同矩阵；六角色全矩阵单测 + 每页正反角色用例 |
| audit-logs 行为变化 | 低 | 若纳入统一方案 | 本期默认不动，F6 单独授权 |

---

## 16. 未解决问题（阶段 G + 新发现）

1. **范围缺口（新，需人工决策）**：`/search`、`/ai-metrics` 确认无页面守卫且不在历史 11 页清单；`/dashboard`、`/reports`、根页同样无通用守卫。建议 Phase 3B 明确是否一次性覆盖全部受保护路由。【源码】
2. **无统一 Auth 状态总线**：多标签页登录态同步仅 SideNav 局部监听；本期方案用组件内状态机规避，是否引入 AuthProvider（方案 E）留待后续架构决策。【源码】
3. **`getCurrentPayload` 无法区分未登录与 token 损坏/过期**：守卫统一归为 unauthenticated，若未来需差异化提示需扩展 auth.ts（本期不改）。【源码】
4. **audit-logs 手写特判首帧闪烁**：payload=null 时渲染一帧骨架；迁移统一方案可顺带解决，列入 F6。【源码】
5. **本阶段未做浏览器实测**：所有页面时序/拒绝行为为静态源码分析结论；真实"无权限零请求"需 Phase 3B F5 的 Playwright 在测试库验证。【未验证】
6. **后端授权边界未发现失效证据**：本阶段仅静态确认前端不验签、后端为强制边界；未运行后端攻击测试，不声称新的后端结论。【源码 + 未验证】

---

## 17. 安全边界复核（阶段 G 八问）

1. **页面守卫是否只是前端 UX 控制？** 是。守卫基于不验签的本地 JWT，定位为减少误操作/隐藏入口/避免无效请求，不是强制访问控制。【源码】
2. **后端是否仍对所有业务数据/操作授权？** 是（基于 Phase 0/1B 证据与本阶段前端调用链核对）：业务请求经 apiFetch 带 Bearer，后端 require_permission/require_role/品牌隔离强制校验。本阶段未发现后端失效证据。【历史 + 源码】
3. **篡改 localStorage 角色能否绕过后端？** 不能。前端 canAccess 会被欺骗（菜单/页面放行），但后端每请求查库解析权限（不采信 JWT 角色 claim 做权限码判定，RISK-BE-1 已修），伪造者收 403。【历史 + 源码】
4. **直接调用 API 是否受后端限制？** 是。脱离页面直接 `apiFetch`/curl 打业务端点，仍需有效 JWT 且通过后端 RBAC；前端 disabled/守卫不是唯一防线。【源码 + 历史】
5. **是否有方案把客户端 JWT 声明当可信授权？** 推荐方案明确**不**信任客户端角色做安全决策，仅用于 UX 过滤；强制授权保留后端；middleware 不迁入角色判断（Edge 无法验签）。【设计】
6. **是否存在未完成初始化就短暂渲染页面？** 当前 11 页确实首帧即渲染（无守卫）；推荐方案用 initializing 状态 + children 短路，授权前不渲染业务主体，解决该问题。【源码 + 设计】
7. **是否存在权限拒绝前已发数据请求？** 当前普遍存在（11 页挂载即请求，5 页含轮询）；推荐方案授权前不挂载 children，从机制上阻断。【源码 + 设计】
8. **页面守卫是否影响合法用户流程？** 正确实现下不影响：六角色矩阵与 SideNav 同源，有权限即 authorized 正常渲染；风险仅在 path 配置错误，靠全矩阵单测和正反角色用例兜底。【设计】

未发现需要新建风险编号的后端严重问题；新增项仅为前端覆盖范围缺口（第 16.1），归入 RISK-FE-1 范围讨论，未顺手修复。

---

## 18. 最终结论与是否建议进入 Phase 3B

### 结论：**PASS**

- 11 个页面的真实清单、源码路径行号、访问控制现状、数据加载时序、拒绝行为已全部基于当前代码逐页核实，未凭历史报告下结论。
- 现有 Auth 机制（无 Context、客户端各自读 localStorage）、middleware 边界（只认证不授权）、canAccess fail-closed 语义、RISK-7 修复在位均已确认；Vitest 300/300 实测通过。
- 已给出可落地的统一守卫方案（ProtectedRoute + 四态状态机 + canAccess 单一事实源）、11 页接入映射、单元/E2E 测试设计与分任务拆分。
- 未修改任何源码/测试/配置/依赖/数据库/Git 状态，未启动 Phase 3B，未清理任何历史未提交文件。

### 是否建议进入 Phase 3B：**建议进入**，但需人工先确认两点授权：

1. **覆盖范围**：仅历史 11 页，还是纳入同属无守卫的 `/search`、`/ai-metrics`（建议纳入），以及是否顺带统一 dashboard/reports/根页、迁移 audit-logs。
2. **E2E 环境**：F5 需可用的隔离测试数据库与测试账号，且明确禁止 route.fulfill 伪造后端响应。

### 真实测试结果汇总（本阶段实际运行）

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `git rev-parse --abbrev-ref HEAD` / `git rev-parse HEAD` | 0 | master / 45b773ba…b83b6 |
| `git status --porcelain` / `git diff --cached --name-only` | 0 | 7 已跟踪修改、暂存区空 |
| `npm run test:unit`（frontend） | 0 | **9 文件 / 300 测试全部 PASS**，9.78s |

本阶段未运行 next build / tsc / node:test / Playwright（只读调查无需，且不产生代码变更）；这些验证属 Phase 3B 实施后的回归项。

### 文件变更清单

- **生产代码 / 测试 / 配置 / 依赖：零变更。**
- 仅新增本报告：`STAGE_17_T4_P3_PHASE_3A_RISK_FE_1_PAGE_GUARD_READONLY_DESIGN_REPORT.md`（未跟踪文件，未加入 Git）。

### Git 前后状态对比

| 项 | 阶段前 | 阶段后 |
|---|---|---|
| 分支 / HEAD | master / 45b773ba…b83b6 | **完全不变** |
| 暂存区 | 空 | 空 |
| 已跟踪修改 | 7 文件 | 7 文件（无增减、无内容改动） |
| 未跟踪 | 82 | 83（仅本报告） |
| Git 写操作 | – | **零**（无 add/commit/push/reset/checkout/clean/stash/restore） |

---

**Phase 3A 到此停止。未修改任何项目代码，未启动 Phase 3B，未实施页面守卫，未执行 Git 写操作，等待人工验收与下一阶段授权。**
