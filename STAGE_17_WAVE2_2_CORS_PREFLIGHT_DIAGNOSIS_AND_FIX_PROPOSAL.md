# Stage 17 Wave 2.2 — CORS Preflight 诊断与修复方案（阶段 A 只读产物）

> 阶段属性：**阶段 A 只读诊断**。本报告生成前未修改任何业务/测试代码、未安装依赖、未执行任何 Git 写操作。
> 证据来源：实际安装包源码、运行时中间件栈 introspection、对在线测试后端（`127.0.0.1:8000`，测试库）的真实 HTTP 请求、审计表只读反查。
> 结论闸门：本报告完成后**立即停止**，等待明确批准后才进入阶段 B。

---

## 0. 环境与版本（实测，非沿用旧报告）

| 项 | 实测值 | 取证方式 |
| --- | --- | --- |
| Python | 3.12（venv `.venv`） | venv 解释器 |
| starlette | **0.38.6** | `pip show starlette` |
| fastapi | **0.115.0** | `pip show fastapi` |
| uvicorn | **0.30.6** | `pip show uvicorn` |
| 后端 | `http://127.0.0.1:8000`，`/ready` 200（postgres ok / redis ok），启动日志 `rbac_strict=True` | 真实探活 |
| 前端 | `http://127.0.0.1:3000/login` 200 | 真实探活 |
| 数据 | 全部为本次自建 E2E 测试账号/品牌（注册接口自助创建，带 `e2e_` 前缀），未触碰任何生产/预置业务数据 | 测试工厂 |

> 注意：本会话实测的框架版本（starlette 0.38.6 / fastapi 0.115.0 / uvicorn 0.30.6）与历史摘要中的记录不同，**以本次实测为准**。

---

## 1. 问题复现结果（A3，真实后端真实请求）

目标端点：`GET /api/v1/reports/export?brand_id=<UUID>&report_type=growth&period=weekly&format=markdown`（[dashboard.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/dashboard.py#L65-L81)，`Depends(require_permission("report.export"))`）。

| 编号 | 请求 | 实测状态 | 关键响应头 | 判定 |
| --- | --- | --- | --- | --- |
| **R1** | 合法预检 `OPTIONS`（`Origin: http://127.0.0.1:3000` + `ACRM: GET` + `ACRH: authorization,content-type`），带合法 UUID `brand_id` | **401** | 仅 `x-request-id`、`content-type: application/json`；**无任何 `access-control-*`、无安全头、无限流头** | **BUG 复现** |
| R1-对照 1 | 同形态预检，但路径**无** `brand_id`（`/api/v1/auth/me`） | **200** | 完整 `access-control-allow-origin/-methods/-headers/-credentials/-max-age`、`vary: Origin`、限流头 | CORS 本身工作正常 |
| R1-对照 2 | 同形态预检，但 `brand_id=not-a-uuid`（非 UUID） | **200** | 同上完整 CORS 头 | query 提取器对非 UUID 返回 None，放行到 CORS |
| 非法 Origin | 预检来自 `http://evil.example.test`（无 brand_id，能到达 CORS） | **400** | 无 `access-control-allow-origin`，body `Disallowed CORS origin` | 白名单正确拒绝 |
| 普通 OPTIONS | `OPTIONS` 带合法 UUID brand_id，但**无 Origin、无 ACRM** | **401** `RBAC_AUTH_REQUIRED` | 无 CORS 头 | 未被误判为预检，仍被安全拦截（符合预期） |
| R2 | 真实 `GET` 无 JWT | **401** `RBAC_AUTH_REQUIRED` | — | 认证未被绕过 |
| R3 | 真实 `GET` 携带畸形 JWT | **401**，body `JWT 无效: Invalid header padding` / `RBAC_AUTH_REQUIRED` | — | 坏凭证仍拒绝 |
| 健全性 | 真实 `GET` 有效管理员 JWT + 自有品牌 | **200** | `content-disposition: attachment; filename="report.md"`、安全头、限流头 | 正常导出链路可用 |
| R4 | 有效 JWT 但三层级降为 viewer（无 `report.export`），访问自有品牌 | **403**，body `缺少权限: 需要 ('report.export',)` | 含安全头 | RBAC 权限拒绝有效 |
| R5 | 账号 B 的有效 JWT 访问账号 A 的品牌 | **403** `RBAC_BRAND_ACCESS_DENIED` | 无安全头（中间件层短路） | 品牌隔离有效 |
| BRAND-03 | 真实 GET 有效 JWT，`brand_id=not-a-uuid` | **422** `VALIDATION_ERROR`（query UUID 校验） | 含安全头 | 无效 brand_id 由 Pydantic 拒绝，不可绕过 |
| 简单跨域 GET | 有效 JWT + 合法 Origin 的真实 GET（自有品牌） | **200** | `access-control-allow-origin: http://127.0.0.1:3000`、`-credentials: true`、`vary: Origin` | 简单（非预检）跨域响应 CORS 头正常 |

**R1 响应体原文**：`{"detail":"需要 JWT 或 API Key 才能访问此品牌资源","error":"RBAC_AUTH_REQUIRED"}`。

浏览器侧后果：预检 401 且响应不带任何 `Access-Control-Allow-*`，浏览器判定预检失败，实际 `GET` 根本不会发出，前端 `fetch` 抛 `TypeError: Failed to fetch`。与 Wave 2.1 现象一致，本次在后端侧独立、确定性复现。

### 1.1 附带发现：短路同时绕过 Audit 与 RateLimit（只读反查审计表）

用 R1 与 R1-对照 1 的 `x-request-id` 反查 `audit_logs`：

- R1 的 request_id（BrandAccess 401 短路）：**audit_written = False**；响应也**无** `x-ratelimit-*` 头。
- R1-对照 1 的 request_id（到达 CORS 的 200 预检）：**audit_written = True**，记录 `method=OPTIONS status=200 auth_type=anonymous`；响应有限流头。

即：当前所有在 BrandAccess/Auth 层短路的请求（含 BUG-1 预检、普通无凭证 OPTIONS、越权 403）都不会进入内层 Audit/RateLimit/SecurityHeaders。这是既有架构行为，不是本阶段新引入；修复方案对其的影响见第 9、14 节。

---

## 2. 实际 Middleware 注册位置与注册顺序

唯一注册点：[main.py `create_app()`](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/main.py#L73-L84)。全仓 Grep 确认**仅一处** `CORSMiddleware`、无第二个 CORS、无自定义 `options()` 路由（`app.include_router` 列表中无任何手工 OPTIONS 处理）。

`add_middleware` 的**书写（add）顺序**（[main.py L73-L84](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/main.py#L73-L84)）：

1. `SecurityHeadersMiddleware`
2. `CORSMiddleware`
3. `RateLimitMiddleware`
4. `AuditMiddleware`
5. `BrandAccessMiddleware`
6. `AuthMiddleware`

各中间件实现位置：

| 中间件 | 文件 | 是否会短路返回 |
| --- | --- | --- |
| AuthMiddleware | [auth/middleware.py L74-L127](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/middleware.py#L74-L127) | 否，始终 `call_next`，只注入身份 |
| BrandAccessMiddleware | [auth/middleware.py L130-L179](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/middleware.py#L130-L179) | **是**：strict 匿名 401（L152-L157）、越权 403（L171-L174） |
| AuditMiddleware | [core/audit.py L46-L89](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/core/audit.py#L46-L89) | 否，异常仅告警 |
| RateLimitMiddleware | [core/rate_limit.py L43-L82](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/core/rate_limit.py#L43-L82) | 是：超限 429；不专门跳过 OPTIONS |
| CORSMiddleware | starlette 0.38.6 自带 | 是：预检直接短路 200/400 |
| SecurityHeadersMiddleware | [core/security_headers.py L9-L46](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/core/security_headers.py#L9-L46) | 否，仅对响应加头 |

---

## 3. 实际 Middleware 执行顺序（运行时证据，区分三个方向）

### 3.1 Starlette 包装语义（包源码佐证）

[`Starlette.add_middleware`](file:///d:/Brand%20AI%20Growth%20Engine/.venv/Lib/site-packages/starlette/applications.py#L124-L132) 内部执行 `self.user_middleware.insert(0, Middleware(...))`；[`build_middleware_stack`](file:///d:/Brand%20AI%20Growth%20Engine/.venv/Lib/site-packages/starlette/applications.py#L80-L100) 对列表 `reversed(...)` 后逐层 `cls(app=app)` 包装。**因此最后 add 的中间件位于栈最外层，请求进入时最先执行。**

### 3.2 运行时 introspection（`app.build_middleware_stack()` 实测，非推断）

```
BUILT STACK outer->inner (request execution order):
  0: ServerErrorMiddleware
  1: AuthMiddleware
  2: BrandAccessMiddleware
  3: AuditMiddleware
  4: RateLimitMiddleware
  5: CORSMiddleware
  6: SecurityHeadersMiddleware
  7: ExceptionMiddleware
  8: APIRouter
```

- **请求进入方向（外 → 内）**：`Auth → BrandAccess → Audit → RateLimit → CORS → SecurityHeaders → 路由`
- **响应返回方向（内 → 外）**：`路由 → SecurityHeaders → CORS → RateLimit → Audit → BrandAccess → Auth`（外层 Auth 最后补 `X-Request-ID`）
- **注册（add）顺序**：`SecurityHeaders → CORS → RateLimit → Audit → BrandAccess → Auth`（与请求方向相反）

### 3.3 main.py 注释勘误

[main.py L67-L72](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/main.py#L67-L72) 中 L67 的原理描述（“后 add 的在最外层、请求最先到它”）正确；但 L69 箭头 `SecurityHeaders → CORS → ... → Auth → route` 标注为“请求方向（外→内）”是**错误的**——该箭头实际是 add 顺序/响应方向。L70-L72 关于“Auth 最后 add 成为最外层、BrandAccess 倒数第二”的推理与运行时栈、BUG 现象一致，是正确的。建议阶段 B 顺带**只修正这条注释**（纯注释，不改逻辑），避免后续维护者再次误判。是否纳入请在批准时明示。

---

## 4. 具体拦截 OPTIONS 的确切代码位置

拦截点：[`BrandAccessMiddleware.dispatch` L152-L157](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/middleware.py#L152-L157)。

触发链路（严格按运行时栈）：

1. 浏览器预检 `OPTIONS /api/v1/reports/export?brand_id=<UUID>`，按 CORS 规范**不带** `Authorization`。
2. `AuthMiddleware`（最外层）：路径非 public，无 Bearer、无 API Key → 构造**匿名** `AuthContext`，写 `request.state.auth`，不短路，`call_next`。
3. `BrandAccessMiddleware`：
   - `_extract_from_path` 返回 None（路径不以 `/api/v1/brands/` 开头，[L41](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/middleware.py#L41)）；
   - `_extract_from_query`（[L199-L207](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/middleware.py#L199-L207)）从 query 取到**合法 UUID** `brand_id`；
   - `settings.rbac_strict=True` 且 `ctx.is_authenticated=False` → 直接 `JSONResponse(401, RBAC_AUTH_REQUIRED)`。
4. 请求在第 5 层 `CORSMiddleware` **之前**被短路，因此 CORS 永远看不到这个预检，401 响应也不会被 CORS 加 `Access-Control-*` 头（且因未到 SecurityHeaders，也无安全头）。

对照解释：无 `brand_id` 或 `brand_id` 非 UUID 时，`_extract_from_query` 返回 None → [L143-L144](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/middleware.py#L143-L144) `brand_id is None → call_next`，请求得以向内到达 CORS 并被正确处理为 200（R1-对照 1/2 实测证实）。这解释了为何只有“带合法 UUID brand_id 的品牌作用域预检”失败。

---

## 5. 问题根因

**根因不是 CORS 配置错误，而是中间件分层职责与 CORS 预检语义冲突**：

- 浏览器 CORS 预检（`OPTIONS` + `Origin` + `Access-Control-Request-Method`）按规范不携带凭证，它只是浏览器在问“我等下能不能发那个带自定义头的跨域请求”。
- 本应用把“品牌级强制认证/隔离”放在了比 CORS 更靠外的 `BrandAccessMiddleware`，且该中间件对**所有**方法一视同仁地要求品牌作用域请求必须已认证，没有区分“这是一个不会触达业务、本应由 CORS 层短路的预检”。
- 于是合法预检被当作“匿名访问品牌资源”拦截在 CORS 之前。

这是**可用性/功能性缺陷**，不是越权或数据泄露：服务端 RBAC 始终有效（R2/R3/R4/R5 全部正确拒绝；Wave 2.1 E2E-11 也已证 viewer 直连拿到权威 403）。预检失败只会让浏览器拒绝发出后续真实请求，不会让任何未授权请求通过。

---

## 6. 影响范围

受影响（同一根因，凡“带合法 UUID `brand_id` 的品牌作用域端点”的**跨域预检**均可能 401）：

- `GET /api/v1/reports/export`（本阶段主目标，markdown/csv/json 三格式共用同一预检）。
- 同构的带 query `brand_id` 端点：`/api/v1/reports`、`/api/v1/dashboard/summary`、`/api/v1/growth/runs|tasks|report` 等（Wave 2.1 已观测到同类现象）。
- 路径型品牌资源 `/api/v1/brands/{uuid}/...` 的跨域写操作预检（`_extract_from_path` 同样能取到 UUID）。

不受影响：

- 同源请求（前端与后端同端口时不发预检）——当前拓扑前后端端口不同，故浏览器路径必受影响。
- 不带 `brand_id` 或 `brand_id` 非 UUID 的跨域预检（实测 200）。
- 简单跨域请求的响应 CORS 头（实测正常）。
- 所有真实业务请求的认证/权限/品牌隔离（R2-R5 证实完好）。
- 非浏览器客户端（curl/服务端到服务端）不受 CORS 约束，本就可用（健全性 200 证实）。

---

## 7. 最小修复方案（推荐：方案 A — 严格预检透传，单点改动）

### 7.1 核心思路

在 `BrandAccessMiddleware.dispatch` 内、品牌作用域拦截**之前**，增加一个**严格的** CORS 预检识别：仅当三个条件同时成立时，跳过品牌强制认证、直接 `call_next` 把请求向内透传，交由内层 `CORSMiddleware` 短路处理：

1. `request.method == "OPTIONS"`；
2. 存在 `origin` 请求头；
3. 存在 `access-control-request-method` 请求头。

这与 starlette `CORSMiddleware` 自身判定预检的条件完全一致（[cors.py L88](file:///d:/Brand%20AI%20Growth%20Engine/.venv/Lib/site-packages/starlette/middleware/cors.py#L88)：`method == "OPTIONS" and "access-control-request-method" in headers`，且 L84 已要求 `origin is not None`）。

### 7.2 为什么透传是安全的（关键安全论证）

- 预检请求**不带凭证、不带业务 body**，其唯一合法归宿是被 CORS 层短路。starlette 在 [cors.py L88-L91](file:///d:/Brand%20AI%20Growth%20Engine/.venv/Lib/site-packages/starlette/middleware/cors.py#L88-L91) 对预检直接 `preflight_response()` 返回，**不会调用下游 `self.app`**，即不会触达任何业务路由/依赖（`require_permission` 等根本不执行）。
- 因此“透传预检”不等于“放行业务访问”：它只是让请求走到 CORS 这一层去完成浏览器协商。预检成功后浏览器发出的**真实 GET/POST/...** 仍是普通请求，会完整、原样地经过 `Auth → BrandAccess → ...`，JWT/RBAC/品牌隔离一道不少（R2-R5 在修复后必须继续成立，阶段 C/D 会回归证明）。
- 识别条件是**合取（AND）**且与框架自身判定对齐，不会把普通 OPTIONS 当成预检：缺 `Origin` 或缺 `ACRM` 的普通 OPTIONS（实测“plain-OPTIONS”）不满足条件，继续走原 strict 401，不构成认证绕过入口。
- 不修改任何 JWT、RBAC、API Key、品牌隔离逻辑；不修改 CORS 白名单；不改任何配置。

### 7.3 落点与形态（仅 1 个业务文件）

文件：[backend/app/auth/middleware.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/middleware.py)

- 新增模块级私有判定函数（形态示意，最终以阶段 B 实际代码为准）：

```python
def _is_cors_preflight(request: Request) -> bool:
    """严格识别 CORS 预检：OPTIONS + Origin + Access-Control-Request-Method 三者齐备。

    与 starlette CORSMiddleware 的预检判定保持一致；普通 OPTIONS（缺任一预检头）
    不在此列，仍按原认证/品牌隔离流程处理，不得据此绕过认证。
    """
    if request.method != "OPTIONS":
        return False
    h = request.headers
    return h.get("origin") is not None and h.get("access-control-request-method") is not None
```

- 在 `BrandAccessMiddleware.dispatch` 内、`_is_public(path)` 判断之后、`brand_id` 提取/拦截之前加入：

```python
if _is_cors_preflight(request):
    return await call_next(request)
```

- `AuthMiddleware` **无需改动**：它本就不短路，预检经它只会被标注为匿名并继续向内。
- 可选（请批准时明示）：仅修正 [main.py L69](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/main.py#L69) 那条方向标反的注释，纯注释零逻辑变更。

### 7.4 修复后预检的完整走向（预期，阶段 D 实测验证）

`Auth（标注匿名，不拦）→ BrandAccess（命中严格预检，透传）→ Audit（记一条匿名 OPTIONS）→ RateLimit（计入 anonymous 桶）→ CORS（短路 200 + 完整 ACA* 头）→ 返回（经 SecurityHeaders 补安全头）→ 浏览器预检通过 → 真实 GET 带 JWT 重新走完整安全链`。

---

## 8. 备选修复方案

### 方案 B：把 `CORSMiddleware` 调整到最外层（在 Auth 之前）

- 做法：改变 `add_middleware` 顺序，让 CORS 成为最外层，预检在进入任何安全中间件前就被短路。
- 优点：预检天然不经过 Auth/BrandAccess，无需在安全中间件内加特判。
- 缺点/代价（不推荐）：
  1. **改变全局安全架构**，影响面远大于单点特判，回归半径大。
  2. CORS 短路的预检将**完全不经过 RateLimit 与 Audit**——预检既不被限流计数也不被审计，削弱对预检滥用（探测/轰炸）的可观测性与防护；而方案 A 透传后预检仍经过 Audit/RateLimit。
  3. 所有中间件的相对顺序都要重新评估，SecurityHeaders 作用位置、ExceptionMiddleware 与 CORS 的 400 关系等都需重新验证。
- 安全影响：预检本身不触达业务，故不直接造成越权；但限流/审计覆盖面收窄是真实的防护退化。

### 方案 C：在 BrandAccess/Auth 的 401/403 错误响应上补 CORS 头（治标）

- 做法：拦截并改写错误响应，按 Origin 白名单手动补 `Access-Control-Allow-*`。
- 缺点：
  1. 需要在多处短路点（401、403、429…）重复补头，易遗漏、易与 starlette CORS 逻辑漂移，维护成本高。
  2. 让“本应在 CORS 层处理的协商”泄漏到业务安全中间件，职责混乱。
  3. 预检依然消耗 BrandAccess/Auth 的处理且语义上仍是“先拒绝再补头”，不是干净的修复。
- 安全影响：若补头逻辑对白名单处理不当，存在错误回显 Origin 的风险；不推荐。

**综合建议：采用方案 A。** 它是改动面最小、与框架预检语义对齐、且不削弱 Audit/RateLimit/安全头覆盖的修复。

---

## 9. 各方案对安全中间件的影响与“是否产生绕过”逐项评估

| 中间件 | 方案 A（推荐）影响 | 是否产生绕过 |
| --- | --- | --- |
| Auth（JWT/API Key 认证） | 预检经它仍执行，仅被标匿名；逻辑零改动。真实请求认证不变 | 否 |
| BrandAccess（品牌隔离） | 仅“严格预检”这一类不带凭证、不触达业务的请求跳过品牌拦截；普通 OPTIONS/真实请求不变 | 否（见 7.2，业务路由不被触达） |
| RBAC `require_permission` | 预检在 CORS 层短路，依赖不执行；真实 GET 仍执行，403 保持 | 否 |
| Audit | 修复后预检能到达 Audit，将**新增**匿名 OPTIONS 审计记录（当前 BUG 态反而漏记，见 1.1）；属可观测性增强 | 否 |
| RateLimit | 修复后预检经过限流，计入 `brand:anonymous:api` 桶（与注册/登录共享 60/min）；真实请求限流不变 | 否，反而纳入限流 |
| SecurityHeaders | 修复后预检响应会经过 SecurityHeaders 并带安全头（当前 BUG 态 401 无安全头） | 否 |
| CORS | 白名单/credentials/methods/headers 全部不变，不扩大允许范围 | 否 |
| API Key 机制 | 不触碰 | 否 |

方案 B 的差异：Audit/RateLimit 对预检**不生效**（覆盖退化）；方案 C：补头逻辑自身引入配置漂移风险。

---

## 10. 预计修改文件清单（阶段 B，待批准）

| 文件 | 性质 | 预计改动 |
| --- | --- | --- |
| [backend/app/auth/middleware.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/middleware.py) | 业务代码（唯一） | 新增 `_is_cors_preflight` 判定 + `BrandAccessMiddleware.dispatch` 内一处严格预检透传；不改任何认证/权限/隔离分支 |
| [backend/app/main.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/main.py) | 可选、纯注释 | 仅修正 L69 方向注释（**需你明示是否包含**）；不改中间件注册顺序与参数 |
| `backend/tests/test_stage17_wave2_2_cors_preflight.py`（新增） | 测试 | 阶段 C 的 CORS/AUTH/BRAND/中间件回归用例（TestClient + monkeypatch，不依赖真实端口） |
| [e2e/browser_export.py](file:///d:/Brand%20AI%20Growth%20Engine/e2e/browser_export.py) | 测试设施 | 把 `E2E-06-REAL` 由“预期 FAIL”转为修复后真实断言；新增**不使用 route.fulfill** 的真实后端三格式下载用例 |
| 可能新增 `e2e/browser_cors_real.py` | 测试设施（可选） | 承载 D1-D6 真实浏览器预检/下载/拒绝/ObjectURL 生命周期用例 |

**明确不改**：JWT、RBAC 矩阵、`require_permission`、API Key 服务、品牌隔离判定、CORS 配置项、`.env`、`frontend/.env.local`、`verify_security_e.py`、数据库 migration、Docker/CI、前端业务下载逻辑（除非阶段 D 证明存在独立前端缺陷，届时先报告再议）。

---

## 11. 新增测试方案（阶段 C）

### 11.1 后端 pytest（新增文件，TestClient 级，确定性、不占真实端口）

- **CORS-01 合法 Origin 的 GET 预检**：对 `/reports/export?brand_id=<UUID>` 发 `OPTIONS`（Origin + ACRM=GET + ACRH=authorization,content-type）→ 200；断言 `ACAO == http://127.0.0.1:3000`、`ACAM` 含 GET、`ACAH` 含 authorization 与 content-type、`ACAC=true`；且**不是 401**。
- **CORS-02 非法 Origin**：用 `monkeypatch` 固定白名单后，发恶 Origin 预检 → starlette 返回 400 且**无** `ACAO`（对齐实测“Disallowed CORS origin”）。
- **CORS-03 不允许的方法**：生产配置当前 `allow_methods=["*"]`，无法在不改配置的前提下构造。用 `monkeypatch` 临时把 CORS 构造成受限 methods（或独立实例化 `CORSMiddleware` 单测）验证 `ACRM=DELETE` 等不在白名单时返回 400；**不修改应用真实配置**。
- **CORS-04 不允许的请求头**：同上，用受限 `allow_headers` 的中间件实例验证未授权头 → 400；真实应用 `allow_headers=["*"]` 会镜像回显（starlette [cors.py L125-L126](file:///d:/Brand%20AI%20Growth%20Engine/.venv/Lib/site-packages/starlette/middleware/cors.py#L125-L126)），测试需区分“应用真实配置”与“收紧配置下的框架行为”，分别断言并记录依据。
- **CORS-05 普通 OPTIONS**：发 `OPTIONS` 带 UUID brand_id 但**不带** Origin/ACRM → 仍 401 `RBAC_AUTH_REQUIRED`（证明未被误判为预检、无认证绕过）。
- **AUTH-01** GET 无 JWT → 401；**AUTH-02** GET 畸形 JWT → 401；**AUTH-03** GET 有效 JWT → 进入权限检查（200 或 403，而非 401）；**AUTH-04** viewer 无 `report.export` → 403。
- **BRAND-01** 自有品牌 + 有权限 → 200；**BRAND-02** 他人品牌 → 403 `RBAC_BRAND_ACCESS_DENIED`；**BRAND-03** 非 UUID brand_id → 422（记录现有业务约定，不绕过）。
- **中间件回归**：安全头存在（X-Frame-Options/X-Content-Type-Options/CSP）、预检 200 响应带 `x-request-id` 与限流头（证明经过 Auth/RateLimit）、审计表新增匿名 OPTIONS 记录（证明经过 Audit）、越权 403 与无凭证 401 行为不变。

### 11.2 真实浏览器（阶段 D，禁止 mock）

- D1 用 Playwright `request`/`response` 事件捕获真实 `OPTIONS /reports/export`，断言预检 200、无 CORS 控制台错误、随后真实 GET 发出且带 `Authorization: Bearer`、URL 中无 token/api_key。
- D2/D3/D4 真实点击前端三个导出按钮，用 `page.expect_download()` 落盘并校验：扩展名、非空、Markdown 结构、CSV 的 UTF-8 BOM（`\xef\xbb\xbf`）与中文、JSON 可解析且结构符合后端约定；并断言错误响应不会被伪装成附件下载。
- D5 未登录 / viewer 无权限 / 跨品牌三种拒绝：断言前端识别 401/403、**零下载**、有合理错误提示、不泄漏他牌数据。
- D6 校验 `URL.createObjectURL`/`revokeObjectURL` 配对、临时锚点移除、无重复下载、导出状态复位（结合 [api.ts triggerDownload](file:///d:/Brand%20AI%20Growth%20Engine/frontend/src/lib/api.ts) 既有实现做运行时验证，不改前端代码）。

---

## 12. 回归测试方案（阶段 E）

- 后端：`pytest` 全量，基线 **184 passed**；新增用例后总数应 **≥184 且全绿**，报告总数/PASS/FAIL/ERROR/SKIP，绝不为凑数字删测试。
- 前端：`npx tsc --noEmit` 要求 0 error；`npm run build` 要求成功并记录静态生成路由数（Wave 2.1 基线 22/22）。
- `git diff --check` 干净；逐文件核对未触碰禁改清单。
- 安全扫描（Grep + 人工）：确认无 `allow_origins=["*"]`、无新增 `allow_methods/headers=["*"]`（既有配置如实记录而非新增）、无认证/品牌隔离跳过、无“无条件放行所有 OPTIONS”、无 URL query 传凭证。
- 重点回归：Stage16.1 认证统一、API Key、审计身份、端点权限 100% 守卫、品牌作用域等既有测试必须维持原结果。

---

## 13. 真实浏览器 E2E 验收方案（阶段 D 摘要）

- 启动真实前后端（3000/8000，测试库），Playwright chromium headless（`PLAYWRIGHT_BROWSERS_PATH=D:\playwright-browsers`）。
- 全部数据由 `e2e/helpers.py` 自助注册/建品牌/降级产生，不复用任何生产账号；报告脱敏，不输出 token/密码/cookie。
- 真实链路用例**不得**调用 `page.route(...).fulfill()`；现有 MOCK 轨（[browser_export.py](file:///d:/Brand%20AI%20Growth%20Engine/e2e/browser_export.py)）仅保留为前端下载管线的辅助验证，与真实后端结论分列，不得互相冒充。
- 修复后将 `E2E-06-REAL` 的预期由 FAIL 改为真实 PASS，并新增三格式真实下载与 D5/D6 用例。

---

## 14. 风险与回滚

**风险**

1. 预检识别条件若写错（如放宽为“所有 OPTIONS 放行”）会变成认证绕过入口 → 用合取三条件 + 与 starlette 判定对齐 + CORS-05 普通 OPTIONS 仍 401 的测试锁死。
2. 预检纳入限流后，浏览器高频预检可能更多命中 anonymous 桶 429 → 预检有 `Access-Control-Max-Age=600` 缓存，实际频率低；阶段 D 观察是否出现误杀，必要时仅在报告中提出后续优化（如对预检单独桶），**不在本阶段擅自改限流策略**。
3. 预检新增匿名审计记录会增加 audit_logs 写入量 → 仅 OPTIONS 一条/预检，量级可控，且修复的是当前“预检漏审计”的不一致。
4. 单点改动位于安全中间件，需依赖完整 Stage16.1 回归确保无回归。

**回滚**

- 业务代码改动集中在 `middleware.py` 的一个新增私有函数 + 一处 `if ...: return await call_next(request)`，回滚即删除该判定与该行，恢复到当前 BUG 态行为；无数据库/配置/依赖变更，回滚无副作用。
- 全程不做 Git 写操作；如需回滚直接还原本文件即可（工作区当前无任何已跟踪修改，回滚边界清晰）。

---

## 附：阶段 A 合规声明

- 当前分支 `master`，HEAD `86ed99c8cecb817f46d4ed7eb6251e5f211a8f9b`；`git diff --stat` 对已跟踪文件**无输出**（零业务代码改动）。
- 未跟踪项仅为既有 Stage17 报告 `.md`、`backend/scripts/`、`e2e/`，与 Wave 2.1 收尾状态一致，本阶段未新增/删除/清理其中任何文件。
- 诊断脚本仅写在系统临时目录（`%TEMP%`），未写入工作区；未安装依赖；未执行任何 Git 写操作；未读取/打印任何密钥或 token。
- 未修改 CORS 允许范围，未关闭认证或品牌隔离。

---

## 阶段 A 停止点（等待批准）

诊断与方案已完成。**在此停止，不修改任何业务/测试代码。**

请审批以下决策点后，我才进入阶段 B：

1. 是否采用**方案 A（严格预检透传，仅改 `backend/app/auth/middleware.py`）**作为修复实现？
2. 是否允许顺带修正 [main.py L69](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/main.py#L69) 那条方向标反的**注释**（纯注释、零逻辑变更）？
3. 阶段 C 新增后端测试文件名 `test_stage17_wave2_2_cors_preflight.py`、阶段 D 在 `e2e/` 新增真实下载用例并把 `E2E-06-REAL` 转 PASS，是否认可？

未获明确批准前，不进入阶段 B。
