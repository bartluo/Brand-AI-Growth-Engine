# Stage 17 — T4 前端测试体系建设 · Phase 0 现状调查与技术设计报告

- 阶段：T4 Phase 0（**只读调查 + 设计**，未实施任何代码/依赖/Git 变更）
- 日期：2026-12-03（Asia/Shanghai）
- 项目目录：`D:\Brand AI Growth Engine`
- 结论性质：本报告所有结论均来自对真实文件的只读核查，引用到具体文件、函数、行号与 CI 配置。

---

## 1. 项目实际技术基线（现场核实）

| 维度 | 实测值 |
|---|---|
| 包名 / 版本 | `bage-frontend@0.2.0`（`frontend/package.json`） |
| 框架 | Next.js `^15.5.29`（App Router），React / React-DOM `19.0.0` |
| 语言 | TypeScript `5.7.2`，`strict: true`、`noEmit: true`（`tsconfig.json`） |
| 样式 / 图表 | Tailwind CSS `3.4.17`（postcss 8.4.49、autoprefixer 10.4.20）；ECharts `5.5.1` + echarts-for-react `3.0.2` |
| 运行时 / 包管理 | Node `v22.22.2`、npm `10.9.7`；`package-lock.json` lockfileVersion 3 |
| 模块配置 | `module: esnext`、`moduleResolution: bundler`、`target: ES2020`、`jsx: preserve`、路径别名 `@/* → ./src/*` |
| Next 配置 | `next.config.mjs` 仅含 `env.NEXT_PUBLIC_API_BASE`（兜底 `http://127.0.0.1:8000`）、`allowedDevOrigins`、安全响应头；**无 webpack/turbopack/experimental 自定义** |
| 后端 | FastAPI + PostgreSQL(pgvector, compose 端口 5434) + Redis(6380) + JWT + RBAC + 多租户 |
| 现有测试库 | **前端零测试框架依赖**（无 vitest/jest/@testing-library/playwright-test/jsdom/happy-dom，lockfile 亦无传递痕迹）；仅 Node 内置 `node:test` |
| E2E | Python 侧 Playwright `1.60.0`、pytest `8.3.3`（声明于 `backend/requirements.txt`，装在根 `.venv`），**无 JS 版 Playwright** |
| scripts | 仅 `dev / build / start / lint`（`next lint`），**无 test 脚本** |

与任务书给定基线（Next 15 / React 19 / TS strict / Tailwind / ECharts / Node 22 / npm）**完全一致**。

---

## 2. Git 基线与工作区状态

| 项 | 值 |
|---|---|
| 分支 | `master` |
| HEAD | `45b773ba0f0733ca12df2576ddf35191796b83b6`（Wave 2.3 四个提交已推送，与 `origin/master` 同步） |
| 已跟踪改动 | 无（工作区对已跟踪文件 clean） |
| 未跟踪 | 9 份历史 `STAGE_17_*.md`、`backend/scripts/`、`e2e/artifacts/`、`e2e/browser_auth.py`、`e2e/run_e2e.py`、`e2e/test_09_filename_unit.py` |
| 本阶段变更 | **零**。未改业务/测试代码、未改 package.json/lock/tsconfig/CI、未装包、未执行任何 Git 写操作、未删文件 |

> 说明：Wave 2.3 的 4 个提交（`cae9210` 后端、`8364397` 前端单测、`e462f40` E2E 源文件、`45b773b` 文档）已在历史中，本设计在其基础上做增量，不推翻。

---

## 3. 前端目录结构（实测，与任务书假设有出入）

任务书假设的 `hooks/ contexts/ types/` 目录**实际不存在**。真实结构：

```text
frontend/
├── next.config.mjs、tsconfig.json、tsconfig.test.json、tailwind.config.ts、postcss.config.mjs、next-env.d.ts
└── src/
    ├── middleware.ts                 # Edge 路由守卫
    ├── app/                          # 1 个 server layout.tsx + 20 个 "use client" page.tsx
    │   ├── login/ register/          # 公开页
    │   ├── page.tsx                  # 系统总览
    │   └── dashboard/ brands/ products/ facts/ knowledge/ search/ audits/ questions/
    │       ai-tests/ ai-metrics/ content/ authority/ competitors/ growth/ reports/ audit-logs/
    ├── components/                   # 仅 3 个文件
    │   ├── states.tsx                # Loading/Error/Empty/MetricCard
    │   ├── side-nav.tsx              # 角色菜单过滤
    │   └── use-brands.ts             # 唯一 hook（置于 components 而非 hooks/）
    └── lib/
        ├── api.ts                    # 请求层（apiFetch/apiFetchBlob/parseContentDisposition…）
        ├── auth.ts                   # token、JWT、RBAC 纯函数
        └── __tests__/
            └── api.content-disposition.test.ts   # 唯一前端测试（node:test，10 例）
```

无 `vitest.config / jest.config / playwright.config`，无 `app/**/route.ts` 路由段。

---

## 4. 当前测试资产清单

| 资产 | 位置 | 运行器 | 性质 | 状态 |
|---|---|---|---|---|
| Content-Disposition 解析单测 10 例（T1–T10） | `frontend/src/lib/__tests__/api.content-disposition.test.ts` | Node 内置 `node:test` + `node:assert/strict` | 真实 TS 函数单测，零 npm 依赖，相对路径 `import "../api"` 调真实实现 | 已入库（`8364397`） |
| 测试编译配置 | `frontend/tsconfig.test.json` | 本地 `tsc -p` | 继承生产 tsconfig，覆盖 `module=commonjs/moduleResolution=node/outDir=.test-build/rootDir/types=["node"]`，include 仅 api.ts/auth.ts/测试 | 已入库 |
| 编译产物忽略 | 根 `.gitignore` | — | 含 `frontend/.test-build/`、`.next/`、`node_modules/`、`coverage/`、`*.tsbuildinfo` | 已生效 |
| Python 文件名等价单测 | `e2e/test_09_filename_unit.py` | 自定义 runner | **Python 移植算法**，非真实 TS，仅辅助 | 未跟踪 |
| 浏览器 E2E（Python） | `e2e/browser_auth.py / browser_export.py / browser_cors_real.py / browser_wave2_3_exposed_headers.py / helpers.py / run_e2e.py` | Python Playwright sync | 真实全栈 E2E | 4 个已入库，3 个未跟踪 |

**关键事实：前端目前只有 1 个测试文件、10 个用例，且只覆盖一个纯函数；没有任何组件测试、请求层测试、Auth/RBAC 测试。**

---

## 5. 已有测试覆盖范围（按 T4-A~F 区分证据等级）

严格区分三类证据，不把静态检查/E2E 记为单测：

| 领域 | 真实单测(TS) | 静态检查(tsc/lint/build) | 真实浏览器 E2E |
|---|---|---|---|
| Content-Disposition 文件名解析 | ✅ 10 例 | ✅ | ✅（W22/W23 下载 + 暴露头） |
| API Client（方法/注入/刷新/singleflight/Blob/FormData/错误） | ❌ | ✅ | 部分（E2E-03/04/05 刷新、01 Bearer 注入、06-08 下载、10 非 2xx） |
| Auth 登录/失败/存储/刷新/失效/退出/恢复/受保护路由 | ❌ | ✅ | E2E-01/02/03/04 + middleware 间接覆盖 |
| RBAC 角色/权限/页面/菜单/按钮/无权限 UI | ❌（仅纯函数未测） | ✅ | E2E-11 viewer 403、side-nav 间接 |
| 组织/品牌上下文/切换/隔离/残留 | ❌ | ✅ | W22 跨品牌 403（服务端） |
| 组件（表单/Loading/Error/Empty/弹窗/分页/重复提交/上传下载） | ❌ | ✅ | E2E-12 ObjectURL、reports 下载交互 |
| 页面 E2E 高价值链路 | — | — | 登录、刷新、403、导出、CORS 已覆盖；其余业务页未覆盖 |

---

## 6. 现有测试缺口（基于真实函数逐项）

### 6.1 API Client（`frontend/src/lib/api.ts`）
- 无 GET/POST/PUT/PATCH/DELETE 经统一 `apiFetch<T>`（L146-154）的单测；无 `apiFetchBlob`（L162-175）单测。
- 未单测：JWT Bearer 注入（L100）、请求头合并与 FormData 不设 Content-Type（L98-102）、`cache:"no-store"`（L104）、204 返回 undefined（L152）、`extractError`（L137-144）、`apiBase`（L177）。
- 刷新逻辑无单测：`doRefresh`（L12-28，未导出）、`shouldProactiveRefresh` 临期 5 分钟（L31-36，未导出）、主动刷新门槛（L87）、401 被动刷新+单次重试（L106-123）、**singleflight 模块级 `refreshPromise`**（L10/L89/L111）、刷新失败 `clearAuth()`+跳 `/login?next=`（L125-130）。
- **能力缺口（非测试缺口）**：全仓无 `AbortController`/超时/signal（grep 零命中），无法测"超时"，因为产品本身未实现。
- 可测性限制：`authedFetch/doRefresh/extractError/shouldProactiveRefresh/sanitizeFilename` 均**未导出**，只能经 `apiFetch`/`parseContentDisposition` 黑盒测；若要白盒需先评估"最小导出"改造（见 §18、§20）。

### 6.2 Auth（`frontend/src/lib/auth.ts`）
- token 存取（`getAccessToken/getRefreshToken/hasToken/storeAuth/clearAuth` L6-37）、`decodeJwt`（L53，不验签）、`getCurrentPayload`（L68，30s 过期窗口 L74）、`logout`（L78）、`fetchMe`（L102）均无单测；强依赖 localStorage/cookie/`Date.now`。
- 登录提交在 `app/login/page.tsx` L23-28，无组件/集成测试。
- 刷新后恢复登录态依赖 middleware 读 cookie + 客户端解码 JWT，**无静默会话恢复接口**，该路径仅 E2E 间接覆盖。

### 6.3 RBAC（`frontend/src/lib/auth.ts`）
- 两个核心纯函数零单测：`canAccess(path, role_code?, is_super_admin?)` L140-147、`hasAction(action, role_code?, is_super_admin?)` L220-226；常量 `ROLE_MENUS` L128-138、`ACTION_ROLES` L181-218、25 个 `ActionCode` L166-179。
- **必须用测试固化的高风险语义**：`canAccess` 在 role_code 缺失/未知时**默认放行**（L142-144），而 `hasAction` 无 role 时**默认拒绝**（L222）——两者默认方向相反，极易回归。
- 无按钮级权限组件（无 `<Can>`），页面直接 `disabled={!payloadCanAction(...)}`；`payloadCanAction` L229 非纯（读 localStorage）。菜单过滤在 `side-nav.tsx` L49-52。
- 红线：前端 RBAC 仅为体验层，**后端强制校验不可被前端测试替代**（现状后端 401/403 已由 W22/W23 E2E 与后端 227 测试守住）。

### 6.4 组织/品牌上下文（`frontend/src/components/use-brands.ts`）
- 唯一 hook `useBrands` L8-27：挂载拉 `/api/v1/brands?page_size=100`，默认 `items[0].id`，本地 useState，**无 Provider/context/持久化**；刷新或跳页回到首个品牌。
- 品牌 id 经 **query `brand_id=` 与 body 字段 `brand_id`** 传递，**无 header（无 X-Brand）、无路由参数、无 localStorage**。
- 多页面各自 `useState("")` 重复同模式，无统一缓存层。
- **残留/竞态风险（测试应暴露而非掩盖）**：`audits/page.tsx` L81、`content/page.tsx` L91 的 `setInterval` 闭包捕获旧 brandId；在途 Promise 无取消（无 AbortController），乱序返回可能覆盖新品牌数据。
- org 仅存于 JWT payload（`org_id/org_role/brand_ids`，auth.ts L45-47），无 org 切换代码。

### 6.5 组件 / 页面
- 仅 3 个组件文件：`states.tsx`（4 个纯展示组件，最易测）、`side-nav.tsx`（依赖 navigation + auth，需 mock）、`use-brands.ts`（hook）。
- 表单验证只有 HTML 原生 `required/minLength/maxLength/type=email`，无 JS 校验库；全项目无 `window.confirm`、无通用弹窗/表格组件。
- 重复提交守卫集中在 `reports/page.tsx`（`exporting` L61、`disabled/aria-busy` L102-103）；文件上传 `knowledge/page.tsx` L58-78 **无上传中 disabled 守卫**（潜在缺口）；下载 `triggerDownload`/ObjectURL L24-38；分页筛选仅 `audit-logs/page.tsx`。

---

## 7. 测试框架选型对比（结合本项目真实约束）

### 方案 A：延续 Node 原生 `node:test` + 本地 tsc
- 优点：零新依赖，与 Wave 2.3 完全一致，纯函数/请求层黑盒可跑，CI 成本极低。
- 不足：**无 DOM**，无法渲染 React 组件/hook；localStorage/fetch 需手写全局 mock；无 watch/coverage 生态、快照/交互能力弱；测试规模上来后组织与可维护性差。
- 结论：**保留**（守护既有 10 例与零依赖纯函数），但不适合作为组件/集成层主 runner。

### 方案 B：Vitest
- 兼容性：Vitest 3.x（基于 Vite 6/7）官方支持 Node 22、React 19、TS 5.7；与 Next 15 无运行时耦合（测试不经过 Next 构建），支持 ESM、`@/*` 别名（在 vitest config 复刻 tsconfig paths）、`vi.mock`、fake timers、隔离 worker、内置 v8 coverage（`--coverage`）。
- 风险点：本项目 `moduleResolution: bundler` + React 19，需配 `environment: happy-dom/jsdom` 与别名；CSS/Tailwind 在测试中需 stub（Next 样式不进逻辑）。均为成熟配置，不影响 `next build`。
- 成本：devDependencies 增量，单测秒级、无需 DB/Redis，CI 便宜。
- 结论：**推荐作为 Level 1-3 主 runner**。

### 方案 C：React Testing Library（RTL）
- 与 Vitest 配合：`@testing-library/react` 渲染 hook/组件、`@testing-library/user-event` 模拟真实交互、`@testing-library/jest-dom` 断言；覆盖表单、Loading/Error/Empty、权限 UI、登录交互。React 19 需 RTL ≥ 16（兼容 React 19 的 act/渲染）。
- 结论：**推荐引入**，仅用于 Level 2 组件/hook 测试；不做实现细节快照堆砌。

### 方案 D：Playwright
- 现状已是 **Python Playwright 1.60** 真实全栈 E2E，资产成熟（helpers/runner/脱敏/截图/下载），W22/W23 刚验证有效。
- 再引入 JS `@playwright/test` 会造成**双 E2E 技术栈重叠**、依赖与 CI 翻倍。
- 结论：**Level 4 继续用现有 Python Playwright**，本轮不引 JS Playwright；仅做配置规范化与 CI 化（见 §15、§16）。

### 不选的方案与理由
- **Jest**：与 React 19/ESM/Next 15 的 ESM 改造配置成本高、生态正转向 Vitest，引入会与 node:test/Vitest 三足鼎立，违背"不重复引入功能重叠框架"。
- **jsdom 作为首选 DOM**：可用但 happy-dom 更轻更快、与 Vitest 集成好；保留 jsdom 作为个别 API 兼容兜底（按需）。
- **Enzyme / 实现细节快照**：不支持 React 19、价值低，排除。

---

## 8. 最终推荐技术方案（5 个明确决策）

1. **保留 Node `node:test`**：Wave 2.3 的 `api.content-disposition.test.ts` 与 `tsconfig.test.json` 原样保留，继续作为"零依赖纯函数"回归，不迁移、不删除。
2. **引入 Vitest（devDependency）**：作为 Level 1 单元 / Level 3 集成的主测试 runner，统一承载 api.ts、auth.ts、use-brands 等新测试。
3. **引入 React Testing Library 全家桶（devDependency）**：仅用于 Level 2 组件/hook 测试，DOM 环境首选 happy-dom。
4. **保留 Python Playwright 作为唯一 E2E 工具（Level 4）**：不引入 JS Playwright，复用 `e2e/` 现有设施并规范化。
5. **职责边界（避免重复）**：
   - node:test = 已存在的零依赖纯函数回归（窄、稳）。
   - Vitest = 纯逻辑 + 请求层 + Auth/RBAC + 集成（mock fetch/storage，快、无后端）。
   - RTL = 仅组件渲染/交互（mock 模块，不触网络）。
   - Playwright(Python) = 真实全栈安全/链路验收（真实 JWT/RBAC/租户/导出，禁止 mock 安全结论）。
   - 同一条安全规则：**前端 Vitest/RTL 验证前端行为，真实后端 401/403/租户隔离结论只认 Playwright + 后端 pytest**。

### 新增依赖清单（仅设计，本阶段不安装）
| 包名 | 建议版本范围 | 解决问题 | 影响生产构建 | 影响 Next 构建 | 更新 lock | CI 成本 |
|---|---|---|---|---|---|---|
| `vitest` | `^3.2.0` | 单测/集成 runner、mock、timer、coverage | 否（devDep） | 否 | 是 | 秒级，无服务 |
| `happy-dom` | `^15.x`（或与 vitest 3 兼容的最新 15/16） | 轻量 DOM 环境 | 否 | 否 | 是 | 极低 |
| `@testing-library/react` | `^16.1.0`（React 19 兼容） | 组件/hook 渲染 | 否 | 否 | 是 | 低 |
| `@testing-library/user-event` | `^14.5.x` | 真实交互模拟 | 否 | 否 | 是 | 低 |
| `@testing-library/jest-dom` | `^6.6.x` | DOM 断言匹配器 | 否 | 否 | 是 | 低 |
| `@vitejs/plugin-react` | `^4.3.x` | Vitest 下 JSX/fast-refresh 转换 | 否 | 否 | 是 | 低 |
| （可选）`jsdom` | `^25.x` | 个别 happy-dom 不兼容 API 兜底 | 否 | 否 | 是 | 低，暂不默认引入 |

均为 devDependencies，不进生产 bundle；需更新 `package-lock.json`（在实施阶段、经批准后 `npm install -D`）。**不在本阶段执行。**

---

## 9. 四层测试架构

| 层 | 工具 | 环境/依赖 | 测什么 | 不测什么（边界） | 速度/CI 频率 |
|---|---|---|---|---|---|
| L1 单元 | node:test（保留）+ Vitest | 无 DOM/无网络；纯函数 | parseContentDisposition、canAccess、hasAction、decodeJwt、数据格式化 | 不渲染 UI、不发真实请求 | 极快，每次 PR |
| L2 组件 | Vitest + RTL + happy-dom | mock api/auth/navigation | states、side-nav 权限矩阵、login 表单、useBrands hook、按钮禁用/重复提交 | 不连后端、不验真实权限 | 快，每次 PR |
| L3 集成 | Vitest | mock fetch + 内存 localStorage | apiFetch↔Auth 配合、401 刷新/singleflight、刷新失败退出、品牌上下文数据流 | 不连真实 DB/Redis | 快，每次 PR |
| L4 E2E | Python Playwright（现有） | 真实 Next+FastAPI+PG+Redis | 登录、真实 JWT/RBAC、租户隔离、导出、CORS、核心链路 | 不追求页面全覆盖、不 mock 安全 | 慢，主分支 + 手动/按需 |

防重复原则：纯逻辑只在 L1 测一次；组件行为在 L2 测，不在 L1 重复；安全强制结论只在 L4/后端认定，L2/L3 出现的 401/403 仅验证前端处理。

---

## 10. API Client 测试方案（对应 T4-A，落点 `lib/api.ts`）

Vitest 黑盒经公共导出测，`global.fetch` 用 `vi.stubGlobal`/`vi.fn`  mock，localStorage 用 happy-dom 或内存 mock：
- 方法面：`apiFetch` GET/POST/PUT/PATCH/DELETE 的 method/body/headers 透传；204→undefined；JSON 解析。
- 鉴权：有 token 时 `Authorization: Bearer` 注入；白名单 `AUTH_PATHS`（L7）不带；调用方 headers 覆盖优先级（L98-102）；FormData 时不强制 Content-Type。
- 主动刷新：临期 5 分钟（`shouldProactiveRefresh`）+ 有 refresh token 才先刷新；用 fake timers 驱动窗口。
- 被动刷新：首请求 401 → 触发一次 refresh → 原请求带新 token 重试一次成功；非 401 不重试。
- **singleflight**：并发 N 个 401，断言 `/auth/refresh` 只被调用 1 次（复刻 E2E-05 的前端级版本，快速可重复）。
- 刷新失败：refresh 也 401 → `clearAuth()` 被调用且跳转 `/login?next=...`（mock `window.location`/next navigation）。
- 错误：`extractError` 对 `detail`/`message`/非 JSON/网络 reject 的处理；`apiFetchBlob` 非 2xx 抛错不返回 Blob。
- Blob：成功返回 `{blob, filename}`，filename 来自 parseContentDisposition + DEFAULT_BLOB_FILENAMES 兜底。
- Base URL：`NEXT_PUBLIC_API_BASE` 注入与默认值 `http://127.0.0.1:8000`。
- **不测超时/Abort**：产品未实现，明确标注为"待产品增强后补测"，不写假能力测试。
- 限制：内部函数未导出，先黑盒；仅当黑盒无法覆盖关键分支（如 singleflight 内部态）时，提交"最小化导出"改造申请（§18），不在测试阶段擅自改业务代码。

---

## 11. Auth 测试方案（T4-B，落点 `lib/auth.ts` + `app/login`）

- L1/Vitest 纯逻辑：`decodeJwt` 正常/非法 token、`getCurrentPayload` 的 30s 过期边界（fake timers）。
- L3 存储行为（happy-dom 内存 localStorage + cookie）：`storeAuth/clearAuth/getAccessToken/getRefreshToken/hasToken` 的 key（`bage.access_token/refresh_token/user`）、cookie `bage_access` 属性（SameSite=Strict、https Secure、max-age 7 天）、`logout` 清态并跳转、`fetchMe` 成功/失败返 null。
- L2 登录页（RTL）：成功登录调 `/auth/login` → storeAuth → `router.push(next)`；错误密码显示提示且不跳转（与 E2E-02 前后端分层，不替代）。
- 恢复/守卫：`middleware.ts` 的 `decodeJwtPayload` 用构造的 NextRequest 测（无 cookie/过期/非法 payload/公开路径白名单 `PUBLIC_PATHS`）；页面刷新恢复由 Playwright 保留。
- 多标签一致性：side-nav 监听 storage 事件（L33-43）可在 L2 用 `dispatchEvent(new StorageEvent(...))` 验证。
- 不降低 JWT 安全：测试不验签（产品 decodeJwt 本就不验签），但**真实鉴权有效性仍以后端 + E2E 为准**，前端测试不断言安全强度。

---

## 12. RBAC 测试方案（T4-C，落点 `lib/auth.ts` 纯函数 + side-nav）

- L1 表驱动单测（最高优先级、零 mock）：
  - `hasAction`：25 个 ActionCode × 6 角色的允许/拒绝矩阵；**固化"无 role 默认拒绝"（L222）**；super_admin 全放行；viewer 无任何写动作。
  - `canAccess`：`ROLE_MENUS` 路径首段匹配；**固化"role 缺失/未知默认放行"（L142-144）与 super_admin 放行**；viewer 仅 dashboard/根。
  - 两个函数默认方向相反这一点必须有显式断言与注释，防止未来"统一默认值"引入越权或全站锁死。
- L2 组件：`side-nav` 按角色渲染菜单项数量/可见性；按钮 `disabled={!payloadCanAction(...)}`（如 content 页）在有权/无权下的状态；权限数据为空时菜单与按钮的实际表现（按真实代码断言，不臆造）。
- 红线落地：前端测试**不得**断言"后端会拒绝"；viewer 的真实 403 由 Playwright E2E-11 + 后端测试负责，前端只测"UI 是否禁用/隐藏"。不绕过、不 mock 出安全通过。

---

## 13. 品牌上下文测试方案（T4-D，落点 `components/use-brands.ts` + 各页面）

- L2 hook 测试（RTL `renderHook` + mock apiFetch）：
  - 挂载拉取 brands、loading/error/空列表状态、默认选 `items[0].id`、`setBrandId` 切换、`reload` 重取。
- L3 数据流：品牌 id 以 query `brand_id` / body `brand_id` 正确传递（断言 fetch 入参，不假设 header）；切换品牌触发依赖 useEffect 重新请求。
- **竞态/残留专项（暴露现状缺陷，不改产品）**：
  - 模拟旧品牌请求晚于新品牌返回，验证当前实现是否会用旧数据覆盖新选择（无 AbortController 下的真实风险）；若复现，标 `PARTIAL/已知风险` 并提 issue，**不为让测试变绿而改业务代码**。
  - `setInterval` 闭包旧 brandId（audits L81/content L91）同理记录。
  - 刷新/跳页品牌选择重置（无持久化）作为"当前行为"固化。
- 跨品牌无权访问的真实结论：仅认 Playwright W22 跨品牌 403 + 后端租户隔离测试；前端不断言安全。
- 无 org 切换代码，T4 不虚构 org 切换测试，仅断言 JWT payload 中 org 字段解析。

---

## 14. React 组件测试方案（T4-E）

性价比排序，只测高价值、交互清晰的组件：
1. `components/states.tsx`：Loading/Error/Empty/MetricCard 渲染与 `onRetry` 回调（最纯，先做）。
2. `components/side-nav.tsx`：角色菜单矩阵、storage/focus 事件重读、logout 入口（mock auth/navigation）。
3. `app/login/page.tsx`、`register/page.tsx`：原生 required/email 约束、loading 禁用、成功/失败分支。
4. `app/reports/page.tsx`：`exporting` 重复提交守卫（连续点击只发一次）、`aria-busy`、triggerDownload 的 create/revoke 配对（mock createObjectURL）。
5. `app/audit-logs/page.tsx`：分页上一页/下一页 disabled、筛选参数。
6. `knowledge/page.tsx`：FormData 上传构造；**记录"无上传中禁用守卫"现状**。
- 明确**不必测**：纯静态排版页、ECharts 图表内部渲染（第三方库）、仅拼接 JSX 的展示壳；不为覆盖率写无断言价值的测试。
- 统一 mock 边界：mock `@/lib/api`、`next/navigation`，不触真实网络；用户交互用 user-event 而非 fireEvent 硬触发。

---

## 15. Playwright E2E 方案（T4-F，规范化现有 Python 设施）

- 保留技术栈：Python Playwright 1.60 + 现有 `helpers.py/run_e2e.py`，不引 JS Playwright。
- 规范化建议（实施阶段做，本阶段只设计）：
  1. 补 `e2e/conftest.py` 或等价 fixture/统一入口，集中浏览器 context、登录注入、产物路径；保留 `__main__` 独立可跑。
  2. 测试数据治理：现状**无 teardown**，`e2e_*` 账号/品牌在测试库累积。设计"按唯一前缀定期清理"或专用隔离测试库方案（清理脚本属后续，需评审，不在前端测试内删生产数据）。
  3. 配置全 env 化（已有 `E2E_FRONTEND_BASE/E2E_BACKEND_BASE/E2E_TEST_PASSWORD`），消除对本机端口的隐式依赖，CI 用 service 容器注入。
  4. 结果归档：复用 `artifacts/*.png`、下载、JSON 聚合，CI 上传为 artifact；`artifacts/` 不入库（现状已未跟踪）。
- 高价值优先（不做全页面 E2E）：登录/刷新/singleflight、受保护路由、viewer 403、跨品牌 403、报告导出三格式、CORS 暴露头——大多已存在，重心是"可重复 + CI 化 + 数据隔离"，而非堆数量。
- 安全红线：E2E 禁止 `route.fulfill`/伪造响应来产出安全结论；辅助隔离服务（如 W23 的 RFC5987 AUX）必须显式标注、不冒充真实导出。

---

## 16. GitHub Actions CI 接入方案（基于真实 `.github/workflows/ci.yml`）

现状（只读核实）：单文件 `ci.yml`；on = push(master、stage17/**) + PR(master)；`permissions: contents: read`；三个 job——`backend-tests`（pgvector16 + redis7 services、Python3.12、alembic+pytest、传 JUnit）、`database-migrations`、`frontend-checks`（Node22、`npm ci`→`npx tsc --noEmit`→`npm run build`）；**无 secrets 引用**（CI 库口令为 yml 明文 env `ci_test_password`）；前端 job 不连 DB/Redis、不跑测试。

设计（实施时改 CI，本阶段不改）：
1. **不新增 workflow 文件、不改 `permissions`（保持 contents: read）、不引入新 secret、不动现有三个 job 的步骤与后端 services。**
2. 在现有 **`frontend-checks` job 内追加**测试步骤（复用已 `npm ci` 的 node_modules）：
   - `npm run test:unit`（Vitest run，含 L1/L2/L3，`--coverage` 可选）→ 失败即 job 失败；
   - 保留 `npx tsc --noEmit` 与 `npm run build`；
   - 新增 node:test 回归步骤（本地 tsc 编 `.test-build` 后 `node --test`），与 Vitest 并存，守护 Wave2.3 零依赖资产。
   - 单测/组件测试**不申请 PostgreSQL/Redis**，秒级、无状态，适合每次 PR。
3. **E2E 与单测分离**：新增独立 job（如 `e2e-browser`），通过 job-level `if:` 限定为 **push 到 master 自动跑 + `workflow_dispatch` 手动触发**，PR 默认不跑（成本/稳定性）；该 job 起 pgvector + redis services、后端 uvicorn、`npm run build && start`、安装 Python Playwright，跑 `python e2e/run_e2e.py`，上传 `e2e/artifacts`。
4. **独立测试数据库**：E2E job 使用 CI 专用 PG service 与测试库（与后端 pytest 库隔离），通过 env 注入，**绝不连生产库**；测试账号由 helpers 自助注册，口令走 env（本地）/CI 明文测试 env（沿用现有 `ci_test_password` 模式，非生产凭据）。
5. 可定位性：Vitest 输出 junit/reporter，E2E 上传 JSON+截图；禁止 skip/吞异常造绿（测试失败必须非零退出，现有 runner 已用退出码 0/1/2）。
6. 不依赖个人电脑路径：全部 base URL/口令走 env 与 service host。

CI 分层频率汇总：

| 测试 | 触发 | 需要 PG/Redis | Job |
|---|---|---|---|
| tsc / build | 每次 PR + push | 否 | frontend-checks（现有） |
| node:test 回归、Vitest L1-L3、RTL L2 | 每次 PR + push | 否 | frontend-checks（新增步骤） |
| 后端 pytest / 迁移 | 每次 PR + push | 是（现有 services） | backend-tests / database-migrations（不动） |
| Playwright E2E L4 | master push + 手动 | 是（独立测试库） | 新增 e2e-browser（按需） |

---

## 17. 分阶段实施计划（P0–P7，独立可验收）

> 测试数量为**预估范围**，需编码后确认，不虚构精确值；所有任务默认**不改业务代码**，除非在任务中单独标注并经批准。

### P0 现有资产保护（前置，必做）
- 目标：Wave2.3 node:test 10 例 + tsconfig.test.json 在引入 Vitest 后继续可跑、不被新配置吞掉。
- 涉及：`.gitignore`（确认 coverage 忽略）、新增 `vitest.config.ts`（exclude `.test-build`、`node_modules`、`.next`）。
- 预估新增测试 0；新增依赖 0（本任务只规划）；改业务代码 否；前置 无；验收 旧 10 例与 tsc/build 全绿；回滚 删除新增 config；风险 低。

### P1 API Client 单测（最高业务价值）
- 目标：覆盖 §10 全部项，重点 singleflight/401 刷新/刷新失败/FormData/Blob。
- 涉及（新增，均测试文件）：`src/lib/__tests__/api.fetch.test.ts`、`api.blob.test.ts`、`api.refresh.test.ts`、测试 setup `src/test/setup.ts`（mock fetch/storage）。
- 预估用例 25–40；依赖 vitest + happy-dom；改业务代码 否（若需导出内部函数另走审批）；前置 P0；验收 用例全过且能故意改坏 api.ts 被捕获（变异自检）；回滚 删测试文件；风险 中（黑盒覆盖内部态有限）。

### P2 Auth 测试
- 目标：§11 存储/JWT/过期/logout/fetchMe + login 页 + middleware。
- 新增：`src/lib/__tests__/auth.test.ts`、`src/middleware.test.ts`、`src/app/__tests__/login.test.tsx`。
- 预估 18–28；依赖 P1 同款 + RTL；改业务 否；前置 P1；验收 存储/cookie/跳转/过期边界断言；回滚 删文件；风险 中（cookie/navigation mock）。

### P3 RBAC 测试
- 目标：§12 权限矩阵 + 两个默认方向固化 + side-nav/按钮 UI。
- 新增：`src/lib/__tests__/rbac.test.ts`、`src/components/__tests__/side-nav.test.tsx`。
- 预估 30–50（矩阵驱动，ActionCode×角色）；依赖 RTL；改业务 否；前置 P2；验收 显式覆盖 canAccess 放行默认与 hasAction 拒绝默认；回滚 删文件；风险 低（纯函数为主）。

### P4 品牌上下文测试
- 目标：§13 useBrands hook、brand_id 传递、切换刷新、竞态现状记录。
- 新增：`src/components/__tests__/use-brands.test.tsx`、品牌数据流集成测试。
- 预估 12–20；依赖 RTL renderHook；改业务 否；前置 P1；验收 竞态用例如实标 PARTIAL 并建 issue；回滚 删文件；风险 中（可能暴露真实缺陷）。

### P5 React 组件测试
- 目标：§14 states/reports 守卫/audit-logs 分页/knowledge 上传。
- 新增：`states.test.tsx`、`reports.export-guard.test.tsx`、`audit-logs.pagination.test.tsx` 等。
- 预估 15–25；依赖 RTL/user-event；改业务 否；前置 P3；验收 关键交互与禁用态；回滚 删文件；风险 低。

### P6 E2E 规范化
- 目标：§15 conftest/fixture、数据隔离/清理、env 化、产物归档；不新引框架。
- 涉及：`e2e/` 内重构（新增 conftest、可选清理脚本），不改产品。
- 预估新增 E2E 用例 0–5（以规范化为主）；依赖 无新 JS 依赖（Python 侧已有）；改业务 否；前置 现有 E2E；验收 全新测试库可一键跑通并归档；回滚 e2e 改动独立可 revert；风险 中（数据治理）。

### P7 CI 接入
- 目标：§16 frontend-checks 加测试步骤 + 新增按需 e2e job。
- 涉及：仅 `.github/workflows/ci.yml`（单独评审、单独提交）。
- 预估测试 0；依赖 无；改业务 否；前置 P1-P3 稳定（单测进 PR）、P6（E2E 进独立 job）；验收 PR 上测试失败能阻断、E2E 手动可跑且产物可下载；回滚 revert CI 提交；风险 中（CI flaky，先允许手动触发再转自动）。

每个任务均独立提交、独立回滚（删除该任务新增的测试/config 即可，产品代码不动）。

---

## 18. 精确文件变更预测

实施阶段**预计新增**（当前全部不存在，本阶段不创建）：
```text
frontend/vitest.config.ts                         # Vitest 配置（别名、environment、include/exclude、coverage）
frontend/src/test/setup.ts                        # 全局 fetch/localStorage/location mock 与 jest-dom 注册
frontend/src/lib/__tests__/api.fetch.test.ts
frontend/src/lib/__tests__/api.refresh.test.ts
frontend/src/lib/__tests__/api.blob.test.ts
frontend/src/lib/__tests__/auth.test.ts
frontend/src/lib/__tests__/rbac.test.ts
frontend/src/middleware.test.ts
frontend/src/components/__tests__/use-brands.test.tsx
frontend/src/components/__tests__/side-nav.test.tsx
frontend/src/components/__tests__/states.test.tsx
frontend/src/app/__tests__/login.test.tsx
frontend/src/app/__tests__/reports.export-guard.test.tsx
frontend/src/app/__tests__/audit-logs.pagination.test.tsx
（可选）frontend/src/test/vitest.d.ts 等类型补充
```
预计**修改**（均需单独评审，不在测试任务里顺手改）：
- `frontend/package.json` / `package-lock.json`：加 6 个 devDependencies 与 `test:unit / test:watch / test:coverage` 脚本。
- `.github/workflows/ci.yml`：frontend-checks 增测试步骤 + 新增 e2e-browser job（P7）。
- 根 `.gitignore`：确认/新增 `coverage/`（已存在）、Vit EST 临时产物。
- **可能的最小业务改动（须先批准）**：若 P1 黑盒无法覆盖 singleflight 等内部分支，评估将 `sanitizeFilename/shouldProactiveRefresh` 等改为**具名导出**（仅 `export` 关键字变化，不改逻辑）；默认方案是不改、走黑盒。

**明确不修改**：`api.ts/auth.ts/use-brands.ts/middleware.ts` 的业务逻辑、任何后端代码、CORS、RBAC、迁移、Docker、`.env`、Wave2.3 三个既有文件。

---

## 19. 依赖新增清单（汇总，本阶段不安装）

见 §8 表格：`vitest ^3.2`、`happy-dom ^15/16`、`@testing-library/react ^16.1`、`@testing-library/user-event ^14.5`、`@testing-library/jest-dom ^6.6`、`@vitejs/plugin-react ^4.3`；可选 `jsdom ^25`。全部 devDependencies、不进生产 bundle、不影响 `next build`；需在实施阶段更新 lockfile。**不引入 Jest、不引入 JS Playwright、不引入 Enzyme。**

---

## 20. 安全风险分析（对照第七节 12 条红线）

| 红线 | 设计如何满足 |
|---|---|
| 不降低 JWT 安全 | 测试只验证前端存储/刷新行为，不验签、不弱化 token；真实鉴权归后端/E2E |
| 不绕过 RBAC | Vitest/RTL 仅测前端禁用/隐藏；真实 403 只认 Playwright + 后端 pytest |
| 不取消品牌隔离 | 跨品牌真实隔离结论只认 W22 E2E 与后端；前端只测 id 传递 |
| 不用生产凭据 | 测试用 env/随机账号（helpers 现状），CI 用测试库与 `ci_test_password` 类测试口令 |
| 不提交真实 .env | `.env*` 已 gitignore；测试不读生产 env，base URL 走 `NEXT_PUBLIC_API_BASE` |
| 测试账号不写生产配置 | 账号在测试/CI env，不入生产配置 |
| 不用 mock 替代关键安全集成 | singleflight 等可用 mock 测前端；登录/401/403/租户/导出的安全结论保留真实 E2E |
| 不用静态断言冒充浏览器验收 | 报告严格区分单测/tsc/E2E 三类证据（§5） |
| 不破坏 Wave2.3 测试 | node:test 与 tsconfig.test.json 原样保留，Vitest exclude `.test-build` |
| 不改 API 契约 | 测试只消费现有 fetch 调用形态，不改请求/响应结构 |
| 不写无价值测试 | 只测高风险纯函数/交互/安全语义，不测静态壳与第三方图表内部 |
| 不为测试改生产代码迎合断言 | 内部函数默认黑盒；任何导出/逻辑改动单独审批；竞态缺陷如实记录而非改绿 |

**当前实现层面的真实风险（测试应固化/暴露，非本阶段修复）**：
1. `canAccess` 缺省**放行**（auth.ts L142-144）——菜单层宽松，依赖后端兜底，需测试显式标注，避免误判为安全控制。
2. 品牌请求无 AbortController，存在乱序覆盖与 interval 闭包旧 brandId 风险（§13）。
3. 无请求超时/取消机制（api.ts 全局无 signal）。
4. E2E 无 teardown，测试数据累积（§15）。
5. `knowledge` 上传无进行中禁用守卫。
以上均作为 follow-up issue，不在 T4 测试建设中擅自改产品。

---

## 21. 回滚方案

- 测试/config 层：每个 P 任务独立提交，回滚 = `git revert` 该提交或删除对应 `__tests__/` 与 config，**产品代码零改动，回滚无业务风险**。
- 依赖层：移除 6 个 devDependencies 与 scripts、恢复 lockfile；node:test 旧方案不依赖新包，仍可独立运行，保证最差情况下 Wave2.3 测试不丢。
- CI 层：revert `ci.yml` 提交即恢复现状三 job；不影响后端流水线。
- E2E 规范化：`e2e/` 改动独立 revert；已入库的 W22/W23 源文件不受影响。
- 数据层：测试不写生产库；CI 测试库可随时重建。

---

## 22. 验收标准（T4 整体）

1. Wave2.3 既有 node:test 10 例持续通过，文件未被修改。
2. `npx tsc --noEmit` 0 错误、`npm run build` 成功，新增测试不影响生产构建。
3. Vitest L1-L3 与 RTL L2 在本地与 CI 可重复通过；故意破坏被测函数能被对应测试捕获（变异自检抽样）。
4. singleflight、401 刷新/重试/失败退出、RBAC 两默认方向、品牌 id 传递均有显式断言。
5. 安全结论（401/403/租户/导出）由真实 Playwright + 后端测试背书，前端测试不越界下安全结论。
6. CI：PR 上前端单测失败可阻断；E2E 独立 job 可手动/主分支触发并归档产物；无新增 secret、权限不放宽。
7. 零生产依赖、零业务逻辑改动（任何例外经书面批准）；无真实凭据入库。
8. 覆盖率仅作参考指标，不以百分比作为唯一目标；无空断言/无 skip 造绿。
9. 所有发现的产品缺陷（§20）以 issue/报告记录，测试如实标 PARTIAL，不修改产品掩盖。

---

## 23. 尚未解决的问题（需在实施 Kickoff 决策）

1. **内部函数可测性**：`authedFetch/doRefresh/extractError/shouldProactiveRefresh/sanitizeFilename` 未导出。是否批准"仅加 export、不改逻辑"的最小改造，还是坚持纯黑盒（覆盖度受限）。建议：先黑盒，证据不足再逐项申请导出。
2. **happy-dom vs jsdom**：默认 happy-dom，是否预留 jsdom 兜底依赖（增一个 devDep）。
3. **Vitest 版本与 React 19/Next15 矩阵**：具体小版本需在实施阶段以 `npm install` 后实际解析版本为准并锁入 lockfile（本报告给范围，不虚构精确版本）。
4. **E2E 数据治理**：采用定期清理脚本还是专用隔离测试库；清理脚本的删除边界与审批（涉及真实测试库写操作）。
5. **E2E CI 形态**：独立 job 自起全栈 services 的具体 compose 编排、是否复用 docker-compose.yml（5434/6380 端口在 CI runner 内的映射）。
6. **覆盖率门槛**：是否设阈值（建议初期不设硬阈值，先建基线，避免为达标写无效测试）。
7. **已知产品缺陷处置时机**：§20 的 5 项（canAccess 缺省放行语义、请求竞态、无超时、E2E 无清理、上传无守卫）是仅记录还是单独立项修复——超出 T4"只建测试"范围，需产品决策。
8. **测试脚本命名与目录规范**：是否统一 `__tests__/*.test.ts(x)` 与 `src/test/setup.ts` 约定（本报告提议，待确认）。

---

## 24. 最终结论

**READY WITH FOLLOW-UP**

- 调查已完整落地到真实文件/函数/行号/CI：当前前端仅有 1 个 node:test 测试文件（10 例），无任何组件/请求/Auth/RBAC 测试；技术栈与任务书基线一致；CI 仅 `ci.yml` 且前端 job 不跑测试；E2E 为成熟的 Python Playwright 全栈设施。
- 技术路线明确且不推翻既有成果：**保留 node:test、引入 Vitest + RTL(happy-dom) 承担 L1-L3、保留 Python Playwright 承担 L4**，职责边界清晰、无功能重叠框架；新增依赖全部为 devDependencies，不影响生产/Next 构建。
- 四层架构、CI 接入、P0-P7 路线、文件预测、回滚与验收标准均已具备可实施性。
- 评为 WITH FOLLOW-UP 而非无条件 READY 的原因：§23 存在若干需 Kickoff 拍板的决策（内部函数是否最小导出、DOM 环境取舍、E2E 数据隔离与 CI 编排、已知产品缺陷处置），这些不阻塞测试体系搭建，但影响 P1/P6/P7 的具体落地方式。
- 本阶段未发生任何业务代码、测试代码、依赖、CI 或 Git 状态变更；**等待审查与批准后，方可进入 T4 实际开发（安装依赖与编写测试）阶段。**
