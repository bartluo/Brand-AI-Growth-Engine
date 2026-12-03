# Stage 17 Wave 2.2 — CORS Preflight Middleware Fix & Real Export E2E Acceptance Report

> 强制阶段 A→F 的最终验收产物。所有结论均基于本轮在测试环境对**真实后端 + 真实浏览器 + 真实导出接口**的实测，未使用任何 mock，未使用 `route.fulfill()` 代替真实后端。报告全程脱敏，不含任何 token / 密码 / cookie / API Key 明文。

---

## 1. 验收范围与任务来源

本报告覆盖 Wave 2.2 的完整闭环：

- **BUG-1**：带合法 UUID `brand_id` 的跨域 CORS 预检 `OPTIONS` 因无 `Authorization` 头，被 `BrandAccessMiddleware` 在到达 `CORSMiddleware` 之前以 401 短路，浏览器预检失败。
- **BUG-2（本阶段新发现并修复）**：`BrandAccessMiddleware` 的 401/403 与 `RateLimitMiddleware` 的 429 在 `CORSMiddleware` 之外直接短路，错误响应无任何 CORS 头；带凭证跨源前端读不到 `Access-Control-Allow-Origin`，浏览器把本可读的 401/403/429 退化为 `TypeError: Failed to fetch`。

强制阶段：A 诊断（只读）→ B 修复 → C 后端测试 → D 真实浏览器 E2E → E 全量回归与安全扫描 → F 本报告。任务书红线：不削弱 JWT/RBAC/品牌隔离，不扩大 CORS，不关闭认证，Git 全程只读。

---

## 2. Git 基线与当前状态（实际命令核实）

| 项 | 实测值 |
|---|---|
| 分支 | `master` |
| HEAD | `86ed99c8cecb817f46d4ed7eb6251e5f211a8f9b` |
| HEAD 提交主题 | `Merge pull request #3 from bartluo/stage17/wave2-t1-secret-governance` |
| 是否产生新 commit | 否 |
| 是否 push / tag / branch | 否 |
| `git diff --check` | 退出码 0（仅 LF→CRLF 工作区提示，无空白错误） |

已跟踪文件改动（仅 2 个，均为允许的中间件相关业务文件）：

- `backend/app/auth/middleware.py`（BUG-1 修复，+26/-1）
- `backend/app/main.py`（注册新中间件 + 顺序注释勘误，+15/-4）

新增未跟踪的本阶段产物：

- `backend/app/core/cors_error_headers.py`（BUG-2 修复，新中间件）
- `backend/tests/test_stage17_wave2_2_cors_preflight.py`（24 个后端测试）
- `e2e/browser_cors_real.py`、对 `e2e/browser_export.py` 的测试设施加固，及 `e2e/artifacts/` 证据

Git 全程只读，未执行任何 add/commit/push/tag/reset 等写操作。

---

## 3. 测试环境信息（实测，非沿用旧报告）

| 组件 | 实测值 |
|---|---|
| 操作系统 | Windows（PowerShell 5） |
| Python | 3.12（venv：`d:\Brand AI Growth Engine\.venv`） |
| FastAPI | 0.115.0 |
| Starlette | 0.38.6 |
| Uvicorn | 0.30.6 |
| pytest | 8.3.3 |
| Node / npm | v22.22.2 / 10.9.7 |
| Next.js / React | 15.5.29 / 19 |
| Playwright | 1.60.0（chromium，headless，`PLAYWRIGHT_BROWSERS_PATH=D:\playwright-browsers`） |
| 前端地址 | `http://127.0.0.1:3000` |
| 后端地址 | `http://127.0.0.1:8000`（启动 `RBAC_STRICT=true`） |
| PostgreSQL | `127.0.0.1:5434`（测试库） |
| Redis | `redis://127.0.0.1:6380` |

前后端端口不同源（3000 → 8000），浏览器对带自定义头/凭证的请求**必然发起 CORS 预检**，拓扑真实有效。无 Next rewrite/代理，前端直连绝对后端地址。

---

## 4. 实际中间件注册与运行时顺序（运行时证据，非推断）

`app.add_middleware` 内部使用 `insert(0, ...)`，后 add 的中间件位于栈更外层、请求最先执行。修复后运行时真实请求方向（外→内）经启动与实测确认：

```
CorsErrorHeaders → Auth → BrandAccess → Audit → RateLimit → CORS → SecurityHeaders → APIRouter
```

响应返回方向相反（内→外）。修复前为 `Auth → BrandAccess → Audit → RateLimit → CORS → SecurityHeaders → route`。本阶段同时更正了 `main.py` 中与实际包装语义相反的旧顺序注释（阶段 A 已记录的注释勘误）。

---

## 5. BUG-1 根因与修复（严格预检透传）

### 5.1 根因

预检 `OPTIONS` 按浏览器规范不携带 `Authorization`。`BrandAccessMiddleware` 从 query 提取到合法 UUID `brand_id` 后，在 strict 模式下以匿名身份直接返回 401 短路，请求到不了内层 `CORSMiddleware`，预检失败，真实请求被浏览器拦截。

### 5.2 修复（[middleware.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/middleware.py#L59-L73)）

新增模块级 `_is_cors_preflight(request)`，采用与 Starlette `CORSMiddleware` 一致的**三条件合取**判定：

1. `method == "OPTIONS"`
2. 存在 `Origin` 头
3. 存在 `Access-Control-Request-Method` 头

在 `BrandAccessMiddleware.dispatch` 的 public 检查之后、`brand_id` 提取之前，对满足三条件的预检 `return await call_next(request)` 透传，由内层 CORS 短路，不触达业务路由。普通 `OPTIONS`（缺 Origin 或 ACRM）不享受豁免，仍走强制认证，杜绝认证绕过。

---

## 6. BUG-2 根因与修复（最外层统一补 CORS 头）

### 6.1 根因（经多轮证据分离）

`BrandAccessMiddleware` 的 401/403（[middleware.py L178/L195](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/middleware.py#L177-L198)）与 `RateLimitMiddleware` 的 429 在 `CORSMiddleware` 之外直接 `JSONResponse` 短路。后端安全判定本身**完全正确**（后端日志确证 401/403 正常返回），但响应未经过 CORS 加头，浏览器因缺 ACAO 拦截响应体，前端只能得到网络错误。这是错误响应**可读性/可观测性缺陷**，不是安全漏洞，无任何数据泄漏。VIEWER 的 403 来自内层端点 `require_permission` 依赖（经 CORS），故修复前即可读——这一反差帮助定位了分层差异。

### 6.2 修复（已批准的方案 1，[cors_error_headers.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/core/cors_error_headers.py)）

新增 `CorsErrorHeadersMiddleware` 并注册为栈**最外层**。它只做一件事：当请求 `Origin` 命中既有 `settings.cors_origins` 白名单时，给最终响应补 `Access-Control-Allow-Origin` / `Access-Control-Allow-Credentials: true` / `Vary: Origin`。

安全边界（严格保持）：

- 不做任何认证/授权/品牌隔离判定，不改状态码与响应体，只增补响应头；
- 白名单复用 `settings.cors_origins`，绝不新增 `*`，绝不扩大允许范围；
- 非白名单 Origin 一律不加头（fail-closed，等同修复前行为）；
- setdefault 语义：内层 CORS 已设置 ACAO 时不重复写头；`Vary` 已含 Origin 时不重复追加；
- 预检 OPTIONS 仍由内层 CORS 短路，本中间件不为预检做任何放行。

---

## 7. 修复后预检的完整走向（阶段 D 实测验证）

真实浏览器链路（CDP 权威捕获，见第 9 节）：

1. 浏览器发预检 `OPTIONS`，CDP 中 `type="Other"`、`has_bearer=false`（即不包含 Authorization 头）、带 `Origin` 与 `Access-Control-Request-Method: GET`；
2. `CorsErrorHeaders → Auth`（注入匿名上下文，不短路）→ `BrandAccess` 命中 `_is_cors_preflight` 透传 → `Audit`（落匿名 OPTIONS 审计）→ `RateLimit` → `CORS` 短路返回 200 + 完整 CORS 头，不触达业务；
3. 浏览器校验通过后发真实 `GET`，`type="Fetch"`、带 `Authorization: Bearer ...`，经完整鉴权链到达导出端点，成功时返回 200 附件。

**预检成功不代表 GET 获授权**：两条请求独立，真实 GET 仍凭 JWT/RBAC/品牌隔离裁决，已由第 11 节拒绝用例证明。

---

## 8. 测试账号与数据策略（不含凭据）

- 全部使用测试库，通过 `e2e/helpers.py` 自助注册一次性账号与品牌，不依赖预置业务数据，不修改任何生产数据 / Migration / RBAC 规则。
- 账号类型：组织管理员（拥有 `report.export`）、被降级的 VIEWER（无 `report.export`）、第二组织入侵者（跨品牌）。
- 报告全程不输出任何账号密码、token、cookie、API Key 值；证据中的鉴权信息仅以布尔位（如 `has_bearer=true`）呈现。

---

## 9. D1 真实 CORS 预检监听 — PASS

**观测手段的关键事实**：CORS 预检在 CDP `Network.requestWillBeSent` 中 `type="Other"`，**不被 Playwright `page.on("request")` 上报，也不经过页面 JS 的 fetch 包装**；只有 CDP Network 域能捕获。因此 D1 以 CDP 作为权威观测手段，Playwright 响应事件作为补充。脚本仅观察、不拦截、不 fulfill。

实测证据（`w22_cors_real_results.json`，W22-REAL-EXPORT）：

- CDP 捕获预检 `OPTIONS type=Other 200`，其 `has_bearer=false`，即不包含 `Authorization` 头（字段 `has_bearer` 语义：true=含 `Authorization: Bearer`，false=不含）；随后真实 GET 为 `has_bearer=true`；
- `ACRM='GET'`，回显 `ACAO='http://127.0.0.1:3000'`、`ACAM='DELETE, GET, HEAD, OPTIONS, PATCH, POST, PUT'`、`ACAH='authorization,content-type'`、`ACAC='true'`；
- CDP 导出请求计数 `OPTIONS=3 GET=3`；全部真实 GET `has_bearer=true`，且 `has_x_api_key=false`、URL 无 `token=`/`api_key=`（无 URL 传凭证）。

---

## 10. D2/D3/D4 真实三格式下载与落盘校验 — PASS

无任何 mock，真实点击前端导出按钮、真实后端生成、浏览器真实下载落盘：

| 格式 | 文件 | 字节 | 内容校验 |
|---|---|---|---|
| Markdown | `W22-REAL-report.md` | 387 | 非空、扩展名正确、Markdown 标题结构、含确定性中文 |
| CSV | `W22-REAL-report.csv` | 340 | UTF-8 BOM（`\xef\xbb\xbf`）、含 CJK 中文、表头完整 |
| JSON | `W22-REAL-report.json` | 378 | 可解析为 dict、8 个键 |

三个真实 GET 均为 200 且 `Content-Disposition: attachment; filename="report.<ext>"`。CSV 选用 `ai_visibility` 报告类型，因其恒含中文 `sample_note`，提供确定性中文校验。JSON 导出**合法地**以 `application/json` + attachment 返回，断言只校验 200 与 attachment，不错误排除 JSON 内容类型。

---

## 11. D5 三类拒绝：真实 401/403、零下载、错误不伪装附件 — PASS

修复 BUG-2 后，按已批准决策在真实浏览器断言**读到真实状态码**（而非网络错误）：

| 用例 ID | 场景 | 实测状态 | 关键断言 | 结果 |
|---|---|---|---|---|
| W22-DENY-ANON | 未登录（清 localStorage，无 token） | 401 | JSON 错误体 `RBAC_AUTH_REQUIRED`、无 `Content-Disposition`、下载事件=0、CORS 错误=0 | PASS |
| W22-DENY-VIEWER | VIEWER 无 `report.export` | 403 | JSON 错误体含 `report.export`、无附件头、零下载、无 CORS 拦截 | PASS |
| W22-DENY-CROSS | 第二组织账号跨品牌访问 | 403 | JSON 错误体 `RBAC_BRAND_ACCESS_DENIED`、无附件头、零下载、不泄漏他牌数据 | PASS |

控制台仅出现浏览器对 401/403 资源的常规 `Failed to load resource: ... status` 提示（这是可读状态码的正常表现），**无任何 CORS 策略拦截或 `Failed to fetch`**。修复前 ANON/CROSS 两项为 networkError FAIL，修复后转为可读的真实 401/403，证明 BUG-2 修复在真实浏览器端生效且授权判定未被削弱。

### 11.1 HTTP 层独立佐证（httpx 直连，无代理）

- 白名单 Origin `http://127.0.0.1:3000` 的无认证请求：401，且 `ACAO=http://127.0.0.1:3000`、`ACAC=true`、`Vary=Origin`，body 为 `RBAC_AUTH_REQUIRED`；
- 非法 Origin `http://evil.example` 的同款请求：401，且 `ACAO/ACAC/Vary` 全部缺失（fail-closed 实测成立）。

---

## 12. D6 ObjectURL 生命周期与无重复下载 — PASS

通过 `add_init_script` 在页面最早阶段包裹 `URL.createObjectURL/revokeObjectURL`，document 捕获阶段统一监听 `a[download]` 点击，MutationObserver 统计临时锚点增删。实测：

```
create=3  revoke=3  anchorAppended=3  anchorRemoved=3  anchorsLeft=0  clicks=3
（期望 3/3/3/3/0/3，完全一致）
```

每个导出创建的 ObjectURL 都被对应 revoke，临时锚点全部移除、DOM 残留为 0，点击数与下载数一一对应，无重复下载。探针在 document 捕获阶段监听，规避了 MutationObserver 晚于同步 `link.click()` 导致漏记的问题。

---

## 13. 真实 E2E 结果总表

| 用例 | 标题 | 结果 |
|---|---|---|
| W22-REAL-EXPORT | 真实预检 + MD/CSV/JSON 下载 + ObjectURL 生命周期（无 mock） | PASS |
| W22-DENY-ANON | 未登录导出被拒（真实 401，零下载） | PASS |
| W22-DENY-VIEWER | 无 `report.export` 权限被拒（真实 403，零下载） | PASS |
| W22-DENY-CROSS | 跨品牌访问被拒（真实 403 品牌隔离，零下载） | PASS |

**4/4 PASS。** 原始结果落盘 `e2e/artifacts/w22_cors_real_results.json`，下载产物与截图位于 `e2e/artifacts/`。

---

## 14. 后端单元/集成测试（阶段 C 及其延伸）

测试文件 `backend/tests/test_stage17_wave2_2_cors_preflight.py` 共 **24 个**测试，覆盖：

- CORS-01..05：合法预检、非法 Origin、收紧配置下越权方法/头拒绝、普通 OPTIONS 不被误判为预检；
- AUTH-01..04：无 JWT / 坏 JWT / 有效 JWT 200 / VIEWER 缺权限 403；
- BRAND-01..03：自有品牌放行、跨品牌 403、非法 brand_id 422 不绕过；
- 中间件回归：安全头、CORS 简单 GET 回显、审计落匿名 OPTIONS、限流头；
- BUG-2 新增 5 项：白名单补头、非法 Origin fail-closed、无 Origin 不处理、不重复头/不重复 Vary、`CorsErrorHeadersMiddleware` 注册于最外层的结构性锁；
- 单元锁：`_is_cors_preflight` 三条件合取（防止被放宽成无条件放行 OPTIONS）。

其中一个既有断言（`test_cors05_options_with_origin_but_no_acrm_still_401`）随 BUG-2 的**预期行为变化**更新：该请求仍确定返回 401 `RBAC_AUTH_REQUIRED` 且无预检放行头（`Access-Control-Allow-Methods` 缺失），仅因白名单 Origin 现在可读而带上 ACAO/ACAC。这是对修复语义的正确同步，**未删除/弱化任何安全校验**，状态码与授权结果断言保持不变。

---

## 15. 后端全量回归（阶段 E）

命令（不手动设置 `RBAC_STRICT`，新增 strict 行为靠 monkeypatch fixture 隔离）：

```
pytest -p no:warnings --junitxml=e2e/artifacts/w22_backend_junit.xml
```

JUnit 汇总：

| 指标 | 数值 |
|---|---|
| 总测试数 | **208** |
| failures | 0 |
| errors | 0 |
| skipped | 0 |

基线为 184，当前 208，**纯增 24、无删除、无跳过、零失败**。满足“只增不减、不得为维持基线删测试”的要求。

---

## 16. TypeScript 检查

`npx tsc --noEmit` 退出码 **0**，0 error。前端 `page.tsx` / `api.ts` 本阶段只读未改，类型检查保持干净。

---

## 17. Next.js 生产构建

`npm run build` 退出码 **0**：编译成功、类型与 lint 通过、静态页生成 **22/22**，与基线 22/22 完全一致，无路由增减。Middleware 产物 34.5 kB，所有路由仍为 `ƒ (Dynamic)` 按需服务端渲染。

---

## 18. 安全扫描结果（逐项红线核对）

| 红线项 | 核对方式 | 结论 |
|---|---|---|
| `allow_origins=["*"]` | 全 `backend/app` 正则扫描 | 无匹配；CORS 仍用 `settings.cors_origins` 白名单 |
| 通配 methods/headers 扩大 | 核对 `main.py` CORS 注册 | `allow_methods/headers=["*"]` 为基线既有配置，本阶段未改动、未扩大 |
| 关闭/跳过认证 | 审查 `middleware.py` diff | 认证链未改；仅三条件预检透传，普通 OPTIONS 仍强制认证 |
| OPTIONS 无条件放行 | 审查 `_is_cors_preflight` | 合取判定，单测锁防放宽；普通 OPTIONS 实测 401 |
| URL 传凭证 | 扫描 `token=`/`api_key=` 等 + CDP 实测 | 业务代码无 URL 凭证；真实 GET 仅 Bearer 头，`token_in_query=false` |
| 品牌隔离 | W22-DENY-CROSS 真实 403 | 隔离有效，不泄漏他牌数据 |
| 新中间件越权 | 代码审查 + 单测 + httpx 实测 | 只补头不授权；非法 Origin 不补头（fail-closed） |
| 生产 fail-closed 配置 | `config.validate_production` | 通配 origin/localhost 仍被启动校验拒绝，未改动 |

未修改 DB 业务数据、Migration、API 权限规则、RBAC、API Key 机制、JWT 逻辑、Docker Compose、GitHub Actions、生产配置与 Secrets、`.env`、`frontend/.env.local`、`verify_security_e.py`。

---

## 19. 业务代码改动边界确认

| 文件 | 性质 | 是否在允许边界内 |
|---|---|---|
| `backend/app/auth/middleware.py` | BUG-1 预检透传（中间件） | 是 |
| `backend/app/core/cors_error_headers.py` | BUG-2 新增补头中间件 | 是 |
| `backend/app/main.py` | 中间件注册 + 注释勘误 | 是 |
| `backend/tests/...cors_preflight.py` | 测试新增/同步 | 是（测试目录） |
| `e2e/browser_cors_real.py`、`e2e/browser_export.py` | 真实 E2E 与测试设施加固 | 是（测试目录） |
| `frontend/src/.../page.tsx`、`api.ts` | 未改动（只读） | 符合约束 |

业务逻辑改动严格限定在中间件相关文件；前端产品代码零改动。

---

## 20. 已知非阻塞现象（测试环境，非产品缺陷）

- **Next 15.5 dev 的 HMR WebSocket 告警**：headless 下出现 `Blocked cross-origin request ... /_next/*`（allowedDevOrigins）与 `ws://.../_next/webpack-hmr handshake ERR_INVALID_HTTP_RESPONSE`。这是 dev server HMR 在无头环境的已知噪声，`next.config.mjs` 已含 allowedDevOrigins；生产 `next build` 22/22 成功，不受影响。
- 登录在页面完全水合（networkidle）后 POST 200、落 token、跳转均正常；产品登录代码正确。早期“点击不发请求”是测试在水合未完成时过早交互所致，已通过测试设施（networkidle + Enter 提交 + 兜底 click）解决，非产品缺陷。
- 控制台对 401/403 的 `Failed to load resource` 是浏览器可读状态码的常规日志，非 CORS 失败。

---

## 21. 测试限制与未覆盖场景

- E2E 在单进程 uvicorn + 本地 PG/Redis 测试环境进行，未覆盖多 worker / 真实多域名生产部署；但中间件逻辑与 Origin 白名单判定与部署形态无关。
- 429 限流错误响应的补头路径由代码审查与同构短路结构保证（RateLimit 与 BrandAccess 均在 CORS 外层短路、统一由最外层中间件补头），未在真实浏览器压到 429（避免污染限流窗口影响其他用例）；后端限流回归测试已覆盖 429 行为本身。
- `verify_security_e.py` 硬编码 8002 端口且属禁改文件，本轮未运行；其安全意图由第 18 节静态扫描与真实 E2E 等效覆盖。
- 未做移动端浏览器/非 chromium 内核兼容性验证（任务书未要求）。

---

## 22. 风险分级

- **P0（安全绕过/数据泄漏）**：无。认证、RBAC、品牌隔离、API Key、JWT 全部保持，拒绝用例真实 401/403 全绿。
- **P1（功能正确性）**：无。预检与三格式真实导出端到端通过。
- **P2（可维护性/环境噪声）**：仅第 20 节 dev HMR 噪声，不影响生产构建与功能。

---

## 23. 回滚方案（仅说明，未执行）

- BUG-1：删除 `BrandAccessMiddleware.dispatch` 中 `_is_cors_preflight` 透传分支及该函数即恢复原状。
- BUG-2：移除 `main.py` 中 `app.add_middleware(CorsErrorHeadersMiddleware)` 与 import，并删除 `cors_error_headers.py` 即恢复原状。
- 两处改动相互独立、无 DB/Migration/配置依赖，回滚不产生数据影响。Git 工作区当前未提交，可直接通过版本控制丢弃改动还原到 HEAD `86ed99c`。

---

## 24. 证据与产物清单（脱敏）

- 真实 E2E 结果：`e2e/artifacts/w22_cors_real_results.json`（4 用例，含 CDP 预检/响应、生命周期计数）
- 真实下载产物：`e2e/artifacts/downloads/W22-REAL-report.{md,csv,json}`
- 截图：`e2e/artifacts/W22-REAL-EXPORT.png`
- 后端全量 JUnit：`e2e/artifacts/w22_backend_junit.xml`（208 tests，0 failure/error/skip）
- 后端测试：`backend/tests/test_stage17_wave2_2_cors_preflight.py`（24）
- 真实 E2E 脚本：`e2e/browser_cors_real.py`（无 route mock / 无 fulfill）
- 阶段 A 诊断：`STAGE_17_WAVE2_2_CORS_PREFLIGHT_DIAGNOSIS_AND_FIX_PROPOSAL.md`

---

## 25. 最终验收结论

# PASS

**判定依据（四选一之 PASS）：**

1. BUG-1 与 BUG-2 均在不削弱 JWT/RBAC/品牌隔离、不扩大 CORS、不关闭认证的前提下修复，并经真实浏览器 + 真实后端 + 真实导出接口实测验证，无 mock、无 `route.fulfill` 替代。
2. 阶段 D 全部 4 个真实 E2E 用例 PASS，覆盖 D1 真实预检、D2-D4 三格式真实下载与落盘内容、D5 三类拒绝真实 401/403 且零下载、D6 ObjectURL 全量回收。
3. 阶段 E 后端 208 测试零失败（基线 184 纯增 24）、`tsc --noEmit` 0 error、`next build` 22/22 成功、`git diff --check` 通过、安全红线逐项满足。
4. 无 P0/P1 风险；第 20 节现象为测试环境 dev 噪声、第 21 节为任务书未要求的覆盖边界，均不构成 follow-up 阻塞项。

**合规声明**：本阶段未执行任何 Git 写操作（无 commit/push/tag/branch/reset），未修改禁改文件与任何 Secrets，报告不含凭证明文，所有测试仅在测试环境与测试库进行。
