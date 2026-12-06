# Stage 17 Wave 2.1 — 浏览器 E2E 认证与报表导出验证报告

> 报告生成时间：2026-12-03（Asia/Shanghai）
> 验证范围：Stage 17 Wave 2 已合并的 **T1 Secret Governance** 与 **T3 Report Export Authentication**
> 验证性质：真实浏览器运行时 E2E，**只测试、不修改任何业务实现，不执行任何 Git 写操作**
> 结论口径：PASS / PASS WITH FOLLOW-UP / BLOCKED / FAIL，禁止把 BLOCKED/NOT VERIFIED 伪装为 PASS

---

## 1. 测试目标

对 Wave 2 已合并代码做真实浏览器端运行时验证，覆盖：

- **T1**：前端无静态 `NEXT_PUBLIC_API_KEY`、浏览器业务请求统一 JWT Bearer、无 `X-API-Key` 兜底、登录页无默认管理员凭据。
- **T3**：统一认证请求 `authedFetch` / `apiFetch` / `apiFetchBlob`、JWT 主动刷新与 401 被动刷新、并发 singleflight、Markdown/CSV/JSON 三格式真实下载、非 2xx 不下载、ObjectURL 生命周期、文件名解析与危险字符清理、无权限拒绝。
- 共 **E2E-01 至 E2E-12** 12 类场景，外加 1 组文件名解析单元级用例与 1 个真实后端跨域对照轨。

---

## 2. 当前 Git 基线

| 项 | 值 |
|---|---|
| 分支 | `master` |
| HEAD | `86ed99c8cecb817f46d4ed7eb6251e5f211a8f9b`（与 Wave 2 联合验收报告一致） |
| 已跟踪文件改动 | **无**（`git diff --name-only` 为空，`git diff --check` 无输出） |
| 暂存区 | **空**（无任何 `git add`） |
| Git 写操作 | 本阶段**零**写操作（未 add/commit/push/merge/rebase/reset/clean/stash/restore/checkout） |
| 工作区未跟踪项 | 原有 9 项 Stage17 资产（8 份 Markdown + `backend/scripts/`）保持不动；新增仅 `e2e/` |

业务实现（`frontend/src/**`、后端 `app/**`、RBAC、Alembic、CI、Docker Compose、Secrets、生产配置）**零改动**。

---

## 3. 测试环境信息

| 组件 | 配置 |
|---|---|
| 操作系统 | Windows 11（10.0.26300） |
| 运行时 | Node v22.22.2 / npm 10.9.23 / Python 3.12.7（项目 venv） |
| 前端 | Next.js 15.5.29 + React 19，生产构建后本地服务 `http://127.0.0.1:3000` |
| 后端 | FastAPI 0.132.2 + uvicorn 0.40.1，本地服务 `http://127.0.0.1:8000`（`RBAC_STRICT=true`） |
| 数据库 | PostgreSQL 容器 `bage-postgres`，宿主端口 `127.0.0.1:5434`，库/用户 `bage`（**本地测试容器，非生产**） |
| 缓存 | Redis 容器，宿主端口 `127.0.0.1:6380` |
| Alembic | head `0013`（与基线一致） |
| 健康检查 | `GET /ready` → `{"status":"ok","checks":{"postgres":"ok","redis":"ok"}}` |

**拓扑说明**：前端 `:3000` 与后端 `:8000` 为不同源（端口不同），浏览器业务请求属跨域，需经 CORS 预检——这正是 BUG-1 暴露的前提（见第 13 节）。

---

## 4. Playwright 与浏览器版本

| 项 | 值 |
|---|---|
| 测试框架 | **Python Playwright 1.60.0**（装于项目既有 venv，**零新增 npm 依赖、未改 package-lock.json**） |
| 选型理由 | Node 侧无 Playwright 依赖；为遵守"新增依赖须先报批"门禁，改用 venv 内已可用的 Python Playwright，测试置于根 `e2e/`（非 `frontend/e2e/`），不触碰前端工程 |
| 浏览器 | Chromium **148.0.7778.96**（headless） |
| 可执行文件 | `D:\playwright-browsers\chromium-1223\chrome-win64\chrome.exe`（`PLAYWRIGHT_BROWSERS_PATH` 独立目录） |

---

## 5. 浏览器版本与下载验证方式

- 所有下载类用例均通过 Playwright `expect_download()` 捕获**真实浏览器下载事件**，`save_as` 落盘后校验扩展名、非空、内容与编码，而非仅检查 API 返回值。
- 下载分两条轨道，报告中明确区分：
  - **REAL 轨（E2E-06-REAL）**：浏览器直连真实后端导出端点，用于检验端到端跨域链路 → 因 BUG-1 拦截而 FAIL（业务缺陷，如实记录）。
  - **route-mock 轨（E2E-06/07/08/09/12）**：用 Playwright `page.route` 在浏览器网络层注入带正确 `Content-Disposition`/CORS 头的响应，**前端下载管线代码（`apiFetchBlob`/`triggerDownload`）全程真实执行**，用于隔离验证 T3 前端逻辑本身的正确性。

---

## 6. 测试数据库说明（不含密码）

- 仅连接本地测试容器 PostgreSQL（端口 5434），**未连接、未修改任何生产数据库**。
- E2E 测试数据全部带 `E2E` 标识：用户名前缀 `e2e_<时间戳>_<hex>`、组织名 `E2E Org ...`、品牌 slug `e2e-brand-...`、邮箱域 `@e2e.test.local`。
- 测试账号经后端既有 `/auth/register` 自助创建（注册即本组织 `org_admin`），**不使用真实客户数据、不删除既有用户数据、不重置库、不改生产账号权限**。
- 无权限用例（E2E-11）通过既有 RBAC upsert 端点把**同一测试账号**在组织/团队/品牌三层级降级为 `viewer`，仅影响该一次性测试账号。
- 后端 pytest 回归由 `conftest.py` 的 autouse 夹具在每个测试前重置限流器，并使用幂等测试品牌，与 E2E 数据互不污染。

---

## 7. 测试账号与权限类型（不含凭据）

| 账号类型 | 来源 | 权限 | 用途 |
|---|---|---|---|
| E2E org_admin | `/auth/register` 自助创建 | 本组织管理员；建品牌后被授予品牌级 `brand_manager`（含 `report.export`） | E2E-01..10、12 |
| E2E viewer | 同一账号经 RBAC 三端点降级 | 仅可读，无 `report.export` | E2E-11 无权限导出 |

- 测试口令**未硬编码**：优先取独立环境变量 `E2E_TEST_PASSWORD`，缺省由进程内一次性随机生成，**不写入任何文件、报告、截图或日志**。
- 全程未读取根 `.env`、`frontend/.env.local`，未输出任何真实 API Key / JWT Secret / 管理员密码。
- JWT 仅在进程内用后端同一 secret 铸造短寿命/已过期测试令牌（E2E-03/04），secret 不落盘、不打印；报告中的令牌一律经 `redact()` 脱敏为 `***JWT_REDACTED***`。

---

## 8. E2E-01 至 E2E-12 测试结果总表

最终稳定轮次（Run6）汇总：**13 PASS / 1 FAIL / 0 BLOCKED / 0 NOT VERIFIED（共 14 条目）**。

| 编号 | 场景 | 级别 | 结果 | 轨道/方式 |
|---|---|---|---|---|
| E2E-09-UNIT | Content-Disposition 文件名解析（12 子用例） | 单元 | **PASS（12/12）** | 纯 Python 等价算法，不触网 |
| E2E-01 | 正常登录：空默认值 + JWT Bearer + 无静态 Key | 浏览器 | **PASS** | 真实后端 |
| E2E-02 | 错误密码：失败提示 + 不跳转 + 无泄露 | 浏览器 | **PASS** | 真实后端 |
| E2E-03 | JWT 主动刷新（临期单次 refresh） | 浏览器 | **PASS** | 真实后端 + 短寿命令牌 |
| E2E-04 | 401 被动刷新（单次重试 + 失败清登录态） | 浏览器 | **PASS** | 真实后端 + 受控过期/无效 refresh |
| E2E-05 | 并发 401 共享单次 refresh（singleflight） | 浏览器 | **PASS** | route 注入可控 401，refresh 走真实后端 |
| E2E-11 | viewer 无 `report.export`：后端 403、不下载 | 浏览器 | **PASS** | 服务端直连 403 + 浏览器零下载 |
| E2E-12 | ObjectURL 生命周期：create/revoke 配对 | 浏览器 | **PASS** | route-mock |
| **E2E-06-REAL** | **真实后端跨域导出预检** | 浏览器 | **FAIL（BUG-1）** | 真实后端，设计性对照轨 |
| E2E-06 | Markdown 下载管线 | 浏览器 | **PASS** | route-mock（T3 前端真实执行） |
| E2E-07 | CSV 下载管线（BOM/结构/无乱码） | 浏览器 | **PASS** | route-mock |
| E2E-08 | JSON 下载管线（可解析/非空） | 浏览器 | **PASS** | route-mock |
| E2E-09-BROWSER | 下载文件名（Content-Disposition 端到端） | 浏览器 | **PASS** | route-mock |
| E2E-10 | 非 2xx（401/403/404/500）不下载、显错 | 浏览器 | **PASS** | route-mock |

> 任务书的 12 类场景全部有对应结论，无遗漏；E2E-09 同时含单元级与浏览器级两条证据。

---

## 9. 各项详细结论与证据（脱敏）

### E2E-01 正常登录 — PASS
- 打开登录页，用户名/密码输入框初始均为空（对应 [login/page.tsx L13-14](file:///d:/Brand%20AI%20Growth%20Engine/frontend/src/app/login/page.tsx#L13-L14) `useState("")`，无默认管理员凭据）。
- 真实表单登录成功并建立登录态；监听到业务请求 `Authorization: Bearer` 存在、`X-API-Key` 不存在、URL query 无 token。
- 报告/截图/日志中无令牌明文。

### E2E-02 错误密码 — PASS
- 服务端返回 401，页面停留 `/login` 未跳转，显示错误提示，未写入任何登录态，无未处理异常、无敏感信息泄露。

### E2E-03 JWT 主动刷新 — PASS
- 铸造 300s 短寿命 access token（可过 middleware 路由守卫，但落入前端 5 分钟提前刷新阈值）。
- 进入报表页后应用主动发起 **1 次** refresh，令牌轮换，随后业务请求以新令牌 200 成功；无重复/无限刷新。

### E2E-04 401 被动刷新 — PASS（含刷新失败分支）
- 4a：注入已过期 access token（cookie 仍有效以过 middleware），触发无 `brand_id` 的 `/brands` 请求 → 观测到 `401 → refresh(1 次) → 200`，原请求仅重试一次并成功，令牌轮换。
- 4b：注入无效 refresh token → refresh 返回 401 后 `clearAuth()` 清空 localStorage 并跳转 `/login?next=...`，无 pageerror。

### E2E-05 并发 singleflight — PASS
- 在 growth 页对 3 个端点（runs/tasks/report）用 route 注入"首调 401、次调 200"，由页面真实 `Promise.all` 并发触发。
- 证据：应用层 refresh 调用次数 **=1**；三端点首调计数各为 2、响应序列 `[401,401,401,200,200,200]`，全部经历一次 401 后重试成功，无竞争、无循环。
- 方法学说明：真实环境难以稳定让多请求同时进入 401，故按任务书许可采用 route 注入可控 401；refresh 本身仍打真实后端，singleflight 合并行为是应用真实逻辑。

### E2E-06 Markdown 下载 — PASS（route-mock）
- `expect_download` 捕获真实下载；请求 `Bearer=True / X-API-Key=False / URL token=False`；`Content-Disposition: attachment; filename="report.md"`；文件非空、扩展名 `.md`、Markdown 内容可读；单次下载、无 pageerror。

### E2E-07 CSV 下载 — PASS（route-mock）
- 证据：`Bearer=True / X-API-Key=False / URL token=False`；文件名 `report.csv`；**UTF-8 BOM 存在（`\xef\xbb\xbf`）**、以 utf-8-sig 解码无乱码、3 行结构完整、非空；单次下载、无 pageerror。

### E2E-08 JSON 下载 — PASS（route-mock）
- 文件名 `report.json`，落盘文件可被 `json.loads` 正常解析、结构合法、非空；认证头与 E2E-06 一致；无 pageerror。

### E2E-09 文件名解析 — PASS（单元 12/12 + 浏览器）
- 单元级覆盖：plain `filename`、RFC5987 `filename*`、`filename*` 优先于 `filename`、中文 UTF-8 百分号解码、缺/空 header 回退默认名、`../` 与 `C:\` 路径穿越剥离、控制字符 `\x00\x01` 清除、引号修剪。
- 浏览器级：三格式 mock 下载的建议文件名均正确来自 `Content-Disposition`，扩展名正确。
- 与前端 [api.ts `parseContentDisposition`/`sanitizeFilename`](file:///d:/Brand%20AI%20Growth%20Engine/frontend/src/lib/api.ts#L171-L207) 行为一致。

### E2E-10 非 2xx 响应 — PASS
- 401：按既有认证逻辑处理（refresh 后仍失败则清登录态、跳登录页）。
- 403/404/500：均弹出 `报告导出失败：...` 提示，**总下载事件 = 0**（错误响应未被当成文件），无未处理 Promise/页面异常；每类状态用独立 page 避免 401 的清登录态污染后续。

### E2E-11 无权限导出 — PASS
- viewer 账号**服务端直连**导出端点权威返回 **HTTP 403**（`require_permission("report.export")` 生效，为最有力安全证据）。
- 浏览器侧：viewer 仍可读品牌故导出按钮可点（强制点在服务端），点击后**下载事件 = 0**、出现错误提示、无未处理异常。
- 浏览器提示文案为通用 `Failed to fetch` 而非 403 文案——根因是 BUG-1 预检在响应到达前即被拦截（见第 13 节），并非权限逻辑错误。
- 未泄露其他品牌数据。

### E2E-12 ObjectURL 生命周期 — PASS
- 通过 IIFE 插桩 `URL.createObjectURL`/`URL.revokeObjectURL` 与 MutationObserver 监控临时 `<a download>`。
- 连续两次下载：`createObjectURL=2 / revokeObjectURL=2` 一一配对，临时锚点 `append=2 / remove=2`，无累积泄漏；与 [api.ts `triggerDownload` finally 块 L224-L227](file:///d:/Brand%20AI%20Growth%20Engine/frontend/src/lib/api.ts#L211-L227) 一致。

---

## 10. 后端回归测试结果

| 项 | 命令（cwd=backend） | 结果 |
|---|---|---|
| 后端 pytest | `python -m pytest -q`（带 `POSTGRES_PORT=5434`、`REDIS_URL`） | **184 passed**，exit 0 |

- 与 Wave 2 基线 **184 一致**，无失败、无跳过回归。
- 仅有既存 SQLAlchemy `SADeprecationWarning`（`rbac.py` 旧 Query 用法）与 anyio 弃用告警，均为历史既有、与本阶段无关。
- 日志：`e2e/artifacts/pytest_regression.log`。

---

## 11. TypeScript 检查结果

| 项 | 命令（cwd=frontend） | 结果 |
|---|---|---|
| 类型检查 | `npx tsc --noEmit` | **0 errors**，exit 0 |

---

## 12. Next.js 构建结果

| 项 | 命令（cwd=frontend） | 结果 |
|---|---|---|
| 生产构建 | `npm run build` | **成功**，exit 0；`✓ Compiled successfully`；**静态生成 22/22**；Middleware 34.5 kB 正常产出 |

- Next.js 15.5.29；本轮新鲜构建日志：`e2e/artifacts/next_build_regression.log`。

---

## 13. 失败问题与复现步骤（B 类：业务代码缺陷 BUG-1）

### BUG-1：跨域带合法 UUID `brand_id` 的预检 OPTIONS 被 BrandAccess 中间件 401 拦截且无 CORS 头

**测试编号**：E2E-06-REAL（真实后端对照轨，稳定复现，FAIL）

**复现步骤**：
1. 以 org_admin 登录，建立有效 JWT 登录态。
2. 在 `http://127.0.0.1:3000` 页面内对真实导出端点发起 fetch：
   `http://127.0.0.1:8000/api/v1/reports/export?brand_id=<合法UUID>&report_type=brand_overview&period=2026-01&format=markdown`。
3. 浏览器自动先发 CORS 预检 `OPTIONS`（不带自定义 `Authorization` 头）。

**预期结果**：预检返回 204 且带 `Access-Control-Allow-*` 头，随后带 Bearer 的真实请求成功并触发下载。

**实际结果**：
- 预检 `OPTIONS` 返回 **401**，且响应**无任何 `access-control-*` 头**。
- 浏览器判定 CORS 失败，fetch reject 为 `TypeError: Failed to fetch`（`net::ERR_FAILED`），页面拿不到真实 HTTP 状态码；捕获导出响应为空数组，下载无法触发。

**对照实验（精确定位触发条件）**：
- 同样 OPTIONS，但 `brand_id` 传**非 UUID**（如 `b1`）→ 中间件 `_extract_from_query` 提取为 None → 放行 200。
- 不带 `brand_id` 的 `/brands`、`/auth/me` 预检 → 正常带 CORS 头。
- 带**合法 UUID** `brand_id` 的 `/reports/export`、`/reports`、`/growth/runs`、`/growth/tasks`、`/growth/report` 预检 → **全部 401 无 ACAO**。

**根因（源码位置）**：
- 中间件注册顺序见 [main.py L73-84](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/main.py#L73-L84)，Starlette 后 add 先执行，实际请求序为：`Auth → BrandAccess → Audit → RateLimit → CORS → SecurityHeaders → 路由`。
- [BrandAccessMiddleware](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/middleware.py) 位于 CORSMiddleware **外层（先执行）**；当 query 中 `brand_id` 为合法 UUID 而请求无凭证（预检不带 Authorization）时，直接返回 401，请求**根本到不了内层 CORS 中间件**，故错误响应不带 CORS 头。
- `_extract_from_query` 仅接受合法 UUID，非 UUID 值被忽略，解释了对照实验差异。

**影响面（不止报表导出）**：前端所有以 `?brand_id=<UUID>` 发起的跨域业务请求预检都会被同样拦截，涵盖 growth、dashboard、competitors、content、ai-tests、audits、knowledge、products、facts、questions、authority、ai-metrics、reports 等品牌作用域页面。当前本地开发拓扑（3000→8000 跨域）下这些链路的浏览器端真实调用均会在预检阶段失败。

**安全影响**：
- 不构成凭据泄露或越权（拦截发生在认证层，拒绝而非放行）。
- 属**可用性/功能性缺陷**：合法跨域前端无法访问品牌作用域 API。E2E-11 同时证明服务端 RBAC 强制仍有效（viewer 直连拿到权威 403），未因该缺陷削弱授权。

**建议修复方向（仅建议，本阶段未改码）**：
1. 在 `BrandAccessMiddleware`（及 `AuthMiddleware`）中对无凭证的 `OPTIONS` 预检请求直接短路放行，交由内层 CORSMiddleware 统一处理；或
2. 调整中间件注册顺序，使 CORSMiddleware 位于最外层（最先执行），保证预检与 CORS 头优先于品牌访问控制；或
3. 在认证/品牌中间件的 401 拒绝响应上补齐 CORS 头（治标，不如前两者彻底）。
- 修复后应补一条覆盖"带 UUID brand_id 的预检 204 + ACAO"的回归测试。

---

## 14. 未覆盖场景与测试限制

| 项 | 说明 | 处置 |
|---|---|---|
| 真实后端三格式下载端到端 | 因 BUG-1，真实跨域下载链路在当前拓扑无法完成；T3 前端下载管线改用 route-mock 双轨验证（前端代码真实执行） | T3 前端逻辑已充分验证；**端到端真实下载待 BUG-1 修复后补验**，不伪装为 PASS |
| 并发 401 的真实后端造数 | 真实环境难以稳定让多个请求同时进入 401 | 按任务书许可用 route 注入可控 401，refresh 走真实后端；singleflight 为应用真实行为 |
| 令牌自然到期 | E2E-03/04 用受控短寿命/已过期令牌驱动，未等待真实 5 分钟自然过期 | 机制等价，已验证阈值判断与刷新分支 |
| 中文 `filename*` 真实浏览器落盘 | 后端当前导出端点只发 `filename="report.<ext>"`，不发 `filename*`；中文/RFC5987 由单元级 + 浏览器 mock 覆盖 | 已覆盖解析规则；后端真实多语言文件名属未启用能力 |
| 生产环境/生产库 | 本阶段全程本地测试容器，未触生产 | 符合隔离要求 |
| 浏览器原生下载内部机制 | E2E-12 仅监控应用自身 create/revoke，避免把浏览器内部下载误判为泄漏 | 已在断言中隔离 |

---

## 15. 风险分级

| 级别 | 问题 | 说明 |
|---|---|---|
| **高（功能/可用性）** | BUG-1：跨域品牌作用域预检 401 无 CORS 头 | 影响面广（所有带 UUID brand_id 的跨域页面），当前开发拓扑下真实浏览器链路不可用；但不削弱授权、不泄露数据 |
| 低 | 测试设施 flaky（已在 `e2e/` 内修复） | 全量累积负载下登录导航/品牌加载偶发超时；已通过水合等待、登录态判定 + 一次重试、品牌就绪等待、429 退避消除，Run6 稳定 13 PASS |
| 信息 | 既存 SQLAlchemy 弃用告警 | 历史既有，与本阶段无关，建议后续技术债清理 |

未发现凭据泄露、令牌明文落盘、越权、静态 API Key 残留、错误响应被当文件下载、ObjectURL 泄漏等安全缺陷。

---

## 16. 下一步修复建议（按优先级）

1. **修复 BUG-1**（见第 13 节三方案，推荐方案 1 或 2），并补跨域预检回归测试；修复后重跑 E2E-06-REAL 及三格式**真实后端**下载，将 route-mock 轨升级为端到端 REAL 轨。
2. 修复后重新执行本 E2E 套件与后端/前端回归，确认 184 pytest / 0 tsc / build 22-22 不回退。
3. （可选技术债）清理 `rbac.py` 旧 Query 用法的 SQLAlchemy 弃用告警。
4. 本阶段所有 `e2e/` 测试文件目前为未跟踪状态，是否纳入版本库由用户决定（本阶段不做任何 Git 写操作）。

---

## 17. Git 变更清单

### 17.1 业务代码与配置
- **无任何修改**：`frontend/src/**`（含 `lib/api.ts`、`lib/auth.ts`、`login/page.tsx`、`reports/page.tsx`、`middleware.ts`）、后端 `app/**`、RBAC、Alembic、数据库模型、CI 工作流、Docker Compose、Secrets、生产配置、既有测试——全部零改动。
- 未改 `package.json` / `package-lock.json`，**零新增 npm 依赖**。

### 17.2 新增文件（全部位于独立 `e2e/`，未跟踪、未 add）
| 文件 | 作用 |
|---|---|
| `e2e/helpers.py` | 测试账号/品牌工厂、JWT 测试令牌铸造、浏览器存储注入、429 退避 HTTP、脱敏 |
| `e2e/browser_auth.py` | E2E-01..05、11、12 浏览器认证套件 |
| `e2e/browser_export.py` | E2E-06..10 浏览器下载/非 2xx/文件名套件（含 REAL 与 route-mock 双轨） |
| `e2e/test_09_filename_unit.py` | E2E-09 文件名解析单元级 12 子用例 |
| `e2e/run_e2e.py` | 总编排器（preflight → 单元 → 认证 → 导出 → 汇总 JSON） |
| `e2e/artifacts/` | 运行证据：`e2e_results.json`、各轮日志、pytest/build 回归日志、下载样本、失败截图 |

### 17.3 已清理的临时文件
- 调试期产生的 9 个 `_debug_*.py` 与 1 个 `_diag_login.py` 已移入系统回收站（可恢复），非正式交付物，不留在工作区。

### 17.4 原有未跟踪资产
- 8 份 Stage17 Markdown 与 `backend/scripts/` **保持不动、未删除**。

---

## 最终验收结论

# PASS WITH FOLLOW-UP

**判定依据**：

- **T1 浏览器认证：验证通过。** 登录页无默认凭据、业务请求统一 JWT Bearer、无 `X-API-Key`/URL token/静态 Key，E2E-01/02 稳定 PASS。
- **T3 认证与刷新机制：验证通过。** 主动刷新、401 被动单次重试、刷新失败清登录态、并发 singleflight（E2E-03/04/05）全部 PASS。
- **三种格式下载：前端管线验证通过。** Markdown/CSV/JSON 的真实浏览器下载事件、认证头、文件名、内容、CSV BOM、非 2xx 不下载、ObjectURL 配对（E2E-06..10、12）全部 PASS；但**真实后端端到端下载被 BUG-1 阻断**，故该部分以 route-mock 双轨佐证而非端到端 REAL 通过。
- **权限拒绝：验证通过。** viewer 服务端权威 403、浏览器零下载（E2E-11）。
- **存在 1 个明确业务缺陷 BUG-1（高功能/可用性风险，非安全泄露）**，已如实记录复现、根因、源码位置与修复方向，未自行修复。
- 回归全绿：pytest 184 passed、tsc 0 errors、Next.js build 22/22、业务代码 Git 零改动。

**为何不是 FAIL**：BUG-1 是跨域中间件顺序导致的可用性缺陷，T1/T3 本次交付的认证与前端下载代码本身经隔离验证全部正确，且服务端授权强制未被削弱。
**为何不是 PASS**：真实后端跨域下载端到端链路客观失败（E2E-06-REAL FAIL），必须在 BUG-1 修复并补验后才能转为无条件 PASS。

**关闭条件（follow-up）**：修复 BUG-1 → 补跨域预检回归测试 → 重跑 E2E-06-REAL 与三格式真实后端下载全部 PASS。在此之前，Stage 17 Wave 2.1 标记为 **PASS WITH FOLLOW-UP**，不可宣称端到端跨域下载已验收。
