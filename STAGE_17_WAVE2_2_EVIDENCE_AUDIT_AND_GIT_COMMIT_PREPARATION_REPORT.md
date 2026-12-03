# Stage 17 Wave 2.2 — Evidence Audit & Git Commit Preparation Report

> 角色：独立代码审计 / 应用安全 / 测试验收 / Git 发布审查。
> 性质：**纯只读审查**。本阶段未开发新功能、未重新实施 CORS 修复、未修改任何业务代码/测试/原始证据/既有报告，未执行任何 Git 写操作。
> 所有结论均由本轮实际命令重新核实，不照抄 Wave 2.2 验收报告。报告全程脱敏，不含 token / 密码 / cookie / API Key 明文。

---

## 1. 执行摘要

| 维度 | 结论 |
|---|---|
| Git 基线 | 与 Wave 2.2 记录一致：分支 `master`，HEAD `86ed99c8cecb817f46d4ed7eb6251e5f211a8f9b`，无新提交，暂存区为空 |
| 修复代码安全 | BUG-1 严格预检透传、BUG-2 最外层补 CORS 头，**未发现安全绕过、扩权或敏感泄漏** |
| 证据矛盾 | 发现 **2 类问题**：① 验收报告 `hasAuth` 字段名/取值文字错误（原始 JSON 与脚本逻辑正确）；② `Content-Disposition` 未通过 CORS `expose_headers` 暴露，真实跨域下页面 JS 读不到该头（属**历史基线缺口**，非本阶段引入） |
| 入库范围 | 业务中间件修复 + 注册 + 后端测试 + 两份阶段文档建议入库；浏览器 E2E 源码与 artifacts 因目录从未被 Git 跟踪，建议单独决策 |
| 最终结论 | **READY WITH FOLLOW-UP**（无安全阻塞，存在文档勘误与 1 个独立 follow-up 暴露头缺口） |

两个需要在提交前/后处理的非阻塞事项：
- **F-1（文档勘误，提交前可修）**：验收报告第 9 节 `hasAuth` 用词错误且自相矛盾，应改为脚本真实字段 `has_bearer`。
- **F-2（独立 follow-up）**：CORS 未配置 `expose_headers`，真实跨域 JS 无法读取 `Content-Disposition`，前端文件名恒走默认回退。功能不受损（回退名与后端文件名一致），但 Wave 2.2 验收报告对“文件名由 Content-Disposition 解析”的真实跨域证据不充分。

---

## 2. Git 基线核实

实际只读命令输出：

| 检查项 | 实测值 |
|---|---|
| 当前分支（`git branch --show-current`） | `master` |
| HEAD 完整 SHA（`git rev-parse HEAD`） | `86ed99c8cecb817f46d4ed7eb6251e5f211a8f9b` |
| HEAD 主题（`git log -1 --pretty=%s`） | `Merge pull request #3 from bartluo/stage17-wave2-t1-secret-governance` |
| `git diff --cached --name-only` | **空（暂存区无任何文件）** |
| `git diff --check` | 退出码 0，无空白错误（仅工作区 LF→CRLF 提示） |

HEAD 与 Wave 2.2 报告记录完全一致，**HEAD 未发生变化**，无未提及的提交。

---

## 3. 工作区状态（四类严格区分）

### 3.1 已跟踪但未提交的修改（2 个，均为允许的中间件相关文件）

| 文件 | 性质 |
|---|---|
| `backend/app/auth/middleware.py` | BUG-1：新增 `_is_cors_preflight` + BrandAccess 预检透传（+26/-1） |
| `backend/app/main.py` | BUG-2：注册 `CorsErrorHeadersMiddleware` + 顺序注释（+15/-4） |

### 3.2 未跟踪的新文件（与本阶段相关者）

- `backend/app/core/cors_error_headers.py`（BUG-2 新中间件）
- `backend/tests/test_stage17_wave2_2_cors_preflight.py`（24 个后端测试）
- `e2e/browser_cors_real.py`（真实浏览器 E2E）
- `e2e/artifacts/`（证据与下载产物，详见第 14 节）
- 两份 Wave 2.2 文档（诊断 + 验收）

### 3.3 已暂存文件

无。`git diff --cached` 为空。

### 3.4 已提交文件

本阶段无任何新增提交；所有改动均停留在工作区/未跟踪态。

### 3.5 与报告清单的一致性

工作区存在**大量与 Wave 2.2 无关的未跟踪文件**（共 53 个未跟踪项），包括历史 Stage17 文档（`STAGE_17_ROADMAP.md`、`STAGE_17_WAVE1_*` 等）、`backend/scripts/` 下多个审计脚本、整个 `e2e/` 目录（含 Wave 2.1 的 `browser_auth.py`、`run_e2e.py`、`helpers.py` 等）。这些**不得推断为 Wave 2.2 改动**，已在第 13、16 节单独隔离，建议入库时按路径精确选择，禁止 `git add .`。

---

## 4. CDP `hasAuth` 字段核实

### 4.1 字段真实定义（以脚本实现为准）

审查 [browser_cors_real.py](file:///d:/Brand%20AI%20Growth%20Engine/e2e/browser_cors_real.py) 的 CDP 采集函数 `_attach_cdp_export_trace`：脚本**根本没有生成名为 `hasAuth` 的字段**。真实写入 sink 的字段是：

```python
"has_bearer": req.get("headers", {}).get("Authorization", "").lower().startswith("bearer "),
```

即真实字段名为 **`has_bearer`**，布尔语义为“该请求是否带 `Authorization: Bearer ...` 头”。同函数还采集 `has_x_api_key`、`token_in_query`、`origin`、`acrm`、`acrh`。

### 4.2 原始 JSON 证据（`w22_cors_real_results.json`）

JSON 中只有两类含鉴权信息的事件，且**均使用 `has_bearer`，无 `hasAuth` 键**：

- CDP 预检事件（3 条，`method=OPTIONS type=Other status=200`）：`has_bearer: false`
- CDP 真实请求事件（3 条，`method=GET type=Fetch`）：`has_bearer: true`

### 4.3 D1 断言逻辑（脚本第 235-247 行）

```python
preflight_requests = [e for e in events if e.get("kind") == "cdp-request" and e["method"] == "OPTIONS"]
assert preflight_requests and all(e["type"] == "Other" and not e["has_bearer"] for e in preflight_requests)
```

断言要求预检 `has_bearer` 为假（无 Authorization），真实 GET `has_bearer` 为真。该断言确定性、与 CDP 原始观测一致，且用例实际 PASS。**底层证据与测试判定均正确。**

### 4.4 核实表

| 请求类型 | 原始字段（JSON 实测） | 实际含义 | 是否符合预期 |
|---|---|---|---|
| OPTIONS 预检 | `has_bearer=false`（type=Other） | 请求**不含** Authorization 头 | 符合（预检按规范不带凭证） |
| GET 真实请求 | `has_bearer=true`（type=Fetch） | 请求**含** `Authorization: Bearer` | 符合（真实请求带 JWT） |

### 4.5 报告文字错误定性

验收报告存在两处自相矛盾的错误措辞：
- 第 7 节（约 L120）：写 `hasAuth=false`；
- 第 9 节（L142）：写 `` `hasAuth=true` 断言为“无 Authorization”成立 ``。

问题定性：**纯文档文字错误，非证据造假、非测试逻辑错误**。
- 不存在 `hasAuth` 这个字段；正确字段是 `has_bearer`。
- “`hasAuth=true` 表示无 Authorization”在语义上自相矛盾（若真有该布尔字段，true 应表示“含” Authorization）。
- 原始 JSON 未被篡改，脚本断言正确，无需重跑测试、无需重新生成证据。

**精确文字修正建议（不得覆盖原始 JSON）**：将第 9 节该句改为——
> “CDP 捕获预检 `OPTIONS type=Other 200`，其 `has_bearer=false`（即无 Authorization 头）成立；随后真实 GET `has_bearer=true`。”
并将第 7 节 `hasAuth=false` 同步改为 `has_bearer=false`。

---

## 5. `Content-Disposition` 跨域暴露审查（C1）

### 5.1 CORS 注册实况（[main.py L80-85](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/main.py#L80-L85)）

```python
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
```

**未设置 `expose_headers`**。实测运行中后端（只读探测，带白名单 Origin）响应头中：
- 存在 `access-control-allow-origin`、`access-control-allow-credentials`；
- **不存在 `access-control-expose-headers`**（脚本输出 `expose-present: False`）。

### 5.2 浏览器规范后果

跨域响应中，JavaScript 默认可读的只有 CORS 安全列表响应头（`Cache-Control`、`Content-Language`、`Content-Type`、`Expires`、`Last-Modified`、`Pragma`）。`Content-Disposition` **不在安全列表内**，未列入 `Access-Control-Expose-Headers` 时，页面 JS 调用 `response.headers.get("Content-Disposition")` 得到 **`null`**。

注意区分：浏览器**下载器本身**仍能依据 `Content-Disposition` 处理附件（这是网络层/下载行为，不受 JS 可读头限制）；受影响的仅是**页面 JavaScript 读取该头的能力**。

### 5.3 结论

- 后端响应头本身正确（真实 GET 经 Playwright 响应事件确认含 `content-disposition: attachment; filename=...`）。
- 但真实跨域（3000→8000）下，**页面 JS 读不到该头**。
- 这是**历史基线配置缺口**（CORS 注册从本阶段之前即无 `expose_headers`），**不是 Wave 2.2 修复引入的回归**。本阶段也未被授权扩大 CORS 配置，故不应在本阶段擅自修改。

---

## 6. 前端文件名解析审查（C2）

审查 [api.ts](file:///d:/Brand%20AI%20Growth%20Engine/frontend/src/lib/api.ts) 的 `parseFilenameFromDisposition` 与 `apiFetchBlob`：

| 审查点 | 实测实现 | 评价 |
|---|---|---|
| 是否读取 Content-Disposition | 是，`response.headers.get("Content-Disposition")` | 实现正确，但跨域下该值为 null（见第 5 节） |
| 支持 `filename*`（RFC 5987 编码） | 是，优先匹配 `filename*=UTF-8''...`，`decodeURIComponent` | 正确 |
| 支持普通 `filename` | 是，次优匹配并去除引号 | 正确 |
| UTF-8 文件名 | `filename*` 分支 decode；普通分支按原样 | 基本可用 |
| 特殊/路径/控制字符处理 | `split("/").pop().split("\\").pop()` 去路径；`replace(/[^\w\u4e00-\u9fff.\- ]/g, "")` 去危险字符；首尾 `trim` | 有明确净化，防路径穿越 |
| 合理默认文件名 | `DEFAULT_BLOB_FILENAMES = {report:"report.md", csv:"report.csv", json:"report.json"}`，按 `fallbackExt` 回退 | 健全 |

解析器本身健壮。但因第 5 节暴露头缺口，**真实跨域下 `disposition` 入参为空串，解析器必然返回 `null`，前端恒走默认文件名**。巧合的是默认名（`report.md/csv/json`）与后端 `Content-Disposition` 中的 `filename="report.<ext>"` 完全相同，因此**用户可观察的下载文件名仍然正确**，只是“由 Content-Disposition 动态解析”这条路径在真实跨域下从未生效。

---

## 7. 真实浏览器文件名证据（C3）——四层严格区分

| 层次 | 是否被真实证据覆盖 | 证据来源与判定 |
|---|---|---|
| ① 后端响应头正确 | **已验证** | `w22_cors_real_results.json`：3 个真实 GET 的 Playwright 响应事件均含 `content-disposition: attachment; filename="report.<ext>"` |
| ② 浏览器 JS 能读到该头（真实跨域） | **未验证 / 实测读不到** | 无 `expose_headers`；拒绝用例中 JS `resp.headers.get('content-disposition')` 对错误响应读到空串，反证跨域头读取受限 |
| ③ 前端成功解析 filename | **真实跨域未验证** | E2E-09 验证了解析逻辑，但用的是 `route.fulfill` mock，mock 响应不经真实 CORS 引擎，不构成跨域可读证据 |
| ④ 浏览器最终保存文件名正确 | **部分验证** | 见下 |

关于第 ④ 层的关键审计判断：
- 真实 E2E 用 `download.save_as(DOWNLOAD_DIR / ("W22-REAL-" + download.suggested_filename))` 落盘。**`save_as` 的目标名是测试脚本拼接指定的**，只能证明下载触发与内容正确，**不能单独证明浏览器建议文件名正确**。
- 脚本确实读取了 `download.suggested_filename()`（断言 `suggested == f"report.{ext}"` 通过），但在当前前端实现下，该建议文件名来自前端 `anchor.download = filename`（即默认回退名 `report.<ext>`），**而非来自对 `Content-Disposition` 的 JS 解析**。
- 因此真实 E2E 证明的是“默认回退文件名正确且落盘成功”，**未证明“真实跨域下从 Content-Disposition 解析文件名”**。
- E2E-09（`browser_export.py` L343-381）虽断言 `filename=` 与 suggested 一致，但明确标注 `route-mock`，且其 `content_disposition` 是测试脚本经 Playwright 事件读取（绕过页面 JS 的 CORS 限制），不能替代真实跨域 JS 证据。

**审计判定：第 ②③ 层标记为“真实跨域未验证”，不得声称已通过。** 现有证据不构成造假，但验收报告若暗示“真实跨域文件名由 Content-Disposition 解析”则属过度声明。

### 7.1 C4 修复决策（仅建议，不实施，待批准）

- **范围归属**：暴露头缺口属独立的 CORS 配置硬化项，**超出 Wave 2.2 授权范围**（本阶段禁止扩大 CORS）。建议另开 follow-up，不阻塞当前修复入库。
- **最小修改位置**：`backend/app/main.py` 的 `CORSMiddleware(...)` 增加 `expose_headers=["Content-Disposition"]`（仅此一头上架，不引入通配）。
- **安全影响**：极低。`Content-Disposition` 仅承载文件名，不含凭证/业务敏感数据；限定白名单 Origin + 单列头，不放宽 origin/method/header/credentials。
- **是否需新测试**：是。后端补 1 个断言 `Access-Control-Expose-Headers` 含 `Content-Disposition` 的测试；真实浏览器 E2E 增加“页面 JS `headers.get('Content-Disposition')` 非空且解析出 filename”的断言。
- **是否需重跑真实 E2E**：是，修改后须重跑 `browser_cors_real.py` 验证第 ②③ 层转 PASS。
- 在用户批准前，**不修改任何代码**。

---

## 8. `middleware.py` 安全审查（D1）

| 审查点 | 结论 | 证据 |
|---|---|---|
| `_is_cors_preflight` 严格三条件合取 | 通过 | 模块函数要求 `method=="OPTIONS"` 且 `origin` 存在且 `access-control-request-method` 存在，三者 AND |
| 普通 OPTIONS 不被无条件放行 | 通过 | 缺 Origin 或 ACRM 的 OPTIONS 不命中，继续走品牌强制认证（后端测试 cors05 锁定普通 OPTIONS 仍 401） |
| 透传位置 | 通过 | L159 在 public 检查之后、`brand_id` 提取之前 `return await call_next(request)`，向内由 CORS 短路，不触达业务 |
| JWT 认证未被绕过 | 通过 | `AuthMiddleware` 未改；预检本就不带凭证，透传后由 CORS 短路，不访问受保护资源 |
| BrandAccess 未被绕过 | 通过 | 仅预检透传；真实 GET 仍经完整品牌隔离（跨品牌真实 403 已验证） |
| RBAC / API Key 机制 | 通过 | 本文件 diff 未触碰权限规则与 API Key 逻辑 |

`_is_cors_preflight` 为纯函数、无副作用、不触碰响应、不执行授权，仅做分类，安全。

---

## 9. `cors_error_headers.py` 安全审查（D2）

| 审查点 | 结论 | 说明 |
|---|---|---|
| 只补响应头 | 通过 | 仅写 `Access-Control-Allow-Origin/Credentials`、`Vary` |
| 不改状态码 | 通过 | 无任何 status 赋值，透传 `call_next` 的 response |
| 不改响应体 | 通过 | 不读写 body |
| 不执行认证/授权 | 通过 | 无任何身份或权限判定 |
| 只用已有白名单 | 通过 | 判断条件 `origin in settings.cors_origins`，复用既有配置，无新增来源 |
| 非白名单不补头 | 通过 | 实测非法 Origin `http://evil.example` 的 401 响应无 ACAO/ACAC/Vary（fail-closed） |
| 不重复加 ACAO | 通过 | `if "access-control-allow-origin" not in response.headers` 守卫 |
| 不重复加 Vary: Origin | 通过 | 先判 `vary` 是否存在且含 origin，否则才追加；单测锁定不出现 `Origin, Origin` |
| 响应头注入 | 通过 | Origin 值仅在“已属于白名单”时回写，白名单是服务端受控常量，不接受任意 Origin 反射，无 CRLF 注入面 |
| 多个 Origin 头处理 | 通过 | `request.headers.get("origin")` 取单个 Origin；Starlette 已对多值头做规整，且白名单匹配是精确相等 |
| 不破坏已有 CORS 头 | 通过 | setdefault 语义；内层 CORS 已设置的头被保留，单测 `test_bug2_does_not_duplicate_existing_cors_headers` 锁定 |

未发现安全缺陷。该中间件位于最外层，仅在响应回程增补头，不影响任何内层安全裁决。

---

## 10. `main.py` 中间件注册审查（D3）

- 8 次 `add_middleware`，**每个中间件仅注册一次，无重复注册**。
- `CorsErrorHeadersMiddleware` 为最后 `add`（L91），依 Starlette `insert(0)` 语义位于运行时栈**最外层**，与设计一致；后端测试 `test_bug2_app_wire_registers_middleware_outermost` 结构性锁定 `names[0]`。
- 运行时请求顺序（外→内）：`CorsErrorHeaders → Auth → BrandAccess → Audit → RateLimit → CORS → SecurityHeaders → route`，注释与实际包装语义一致（本阶段同时修正了历史反向注释）。
- CORS 注册参数除新增中间件外**未改动**；未影响 SecurityHeaders/RateLimit/Audit 等既有行为（全量回归 208 全绿佐证）。

---

## 11. CORS 配置审查（D4）

| 配置项 | 实测 | 基线/本阶段归属 |
|---|---|---|
| `allow_origins` | `settings.cors_origins`（白名单，无 `*`） | 基线既有，未改 |
| `allow_credentials` | `True` | 基线既有，未改 |
| `allow_methods` | `["*"]` | **历史基线**，非本阶段新增；本阶段未扩大 |
| `allow_headers` | `["*"]` | **历史基线**，非本阶段新增；本阶段未扩大 |
| `expose_headers` | 未配置 | 历史基线缺口（见第 5 节 F-2） |
| 生产 fail-closed | `validate_production` 拒绝通配 origin、拒绝 localhost CORS、强制 RBAC/JWT/API Key | 未改，仍生效 |

明确区分：`allow_methods/headers=["*"]` 是**进入本阶段前就存在的基线配置**，Wave 2.2 既未新增也未扩大。新中间件严格复用白名单，未引入任何通配。生产校验对 `*` origin 与 localhost 的拦截保持不变。

---

## 12. JWT / RBAC / BrandAccess 安全审查（D5）

- **明文 Secret**：业务改动文件无任何硬编码密钥。后端测试文件中的 `PASSWORD = "Passw0rd@2026!"` 是**测试库自助注册账号的测试密码**，且与 4 个既有 Stage16 测试文件完全同款，属项目既有测试约定，非生产密钥、非泄漏。
- **JWT/Cookie/API Key 泄漏**：对 `e2e/`、`e2e/artifacts/`、新测试文件做正则扫描（JWT 形态 `eyJ...`、`Bearer <token>`、连接串、长 API Key），**无真实凭证命中**。JUnit 中 `secret` 命中仅为测试名 `test_production_default_jwt_secret_rejected`。
- **URL 查询参数传凭证**：业务代码无 `token=`/`api_key=` 传凭证；真实 CDP 证据 `token_in_query=false`、`has_x_api_key=false`，鉴权仅走 `Authorization` 头。
- **跨品牌数据泄漏**：W22-DENY-CROSS 真实 403 `RBAC_BRAND_ACCESS_DENIED`，零下载、无他牌数据返回。
- **日志敏感信息**：新增中间件不打日志；启动日志仅输出模式标志不输出密钥值；artifacts 日志仅含健康检查 `postgres/redis: ok` 与测试名，无凭证。
- **生产配置/`.env`/Secrets**：未修改。`.gitignore` 仍忽略 `.env`、`.venv`、`__pycache__` 等。

未发现 D5 类安全问题。

---

## 13. 新增文件清单（Wave 2.2 相关，逐项）

| 路径 | 类型 | 大小(字节) | 用途 | 敏感内容 |
|---|---|---|---|---|
| `backend/app/core/cors_error_headers.py` | 业务源码 | 2095 | BUG-2 补头中间件 | 无 |
| `backend/app/auth/middleware.py`（改） | 业务源码 | — | BUG-1 预检透传 | 无 |
| `backend/app/main.py`（改） | 业务源码 | — | 注册+注释 | 无 |
| `backend/tests/test_stage17_wave2_2_cors_preflight.py` | 后端测试 | 17984 | 24 个测试 | 仅测试密码常量（既有约定） |
| `e2e/browser_cors_real.py` | E2E 源码 | 17517 | 真实浏览器验收 | 无凭证 |
| `e2e/browser_export.py`（改） | E2E 源码 | 29344 | 测试设施加固（含 Wave2.1 历史） | 无 |
| `STAGE_17_WAVE2_2_*_DIAGNOSIS_*.md` | 文档 | 28290 | 阶段 A 诊断与方案 | 无 |
| `STAGE_17_WAVE2_2_*_REAL_EXPORT_E2E_REPORT.md` | 文档 | 20895 | 阶段 F 验收（含 hasAuth 勘误项 F-1） | 无 |

---

## 14. `e2e/artifacts/` 归档建议（分类，不删除、不自动加 gitignore）

事实前提：整个 `e2e/` 目录**历史上从未被 Git 跟踪**（`git ls-files e2e` 计数为 0），且 `.gitignore` **未忽略**该目录（`git check-ignore` 退出码 1）。因此“是否纳入”是项目策略决策，下表逐项给建议。

### 14.1 可审计证据（建议随报告保留，纳入与否取决于 e2e 跟踪策略）

| 文件 | 大小 | 建议 |
|---|---|---|
| `w22_cors_real_results.json` | 3877 | Wave 2.2 核心真实 E2E 结果，**可审计性高、无凭证**，建议保留 |
| `w22_backend_junit.xml` | 24236 | 208 测试 JUnit，可由 pytest 重新生成，属可再生产物 |
| `W22-REAL-EXPORT.png` | 53071 | 真实 E2E 截图，二进制、可重拍 |

### 14.2 不适合进入 Git 的测试下载产物

`downloads/` 下 10 个文件（`W22-REAL-report.{md,csv,json}`、`DBG-report.*`、`E2E-06/07/08_*`、`e2e12_*`，48–387 字节）：均为运行期生成的导出二进制/文本，**可重复生成、非源码**，建议不纳入 Git，仅本地留存作审计。未发现凭证，但属测试数据导出，默认不入库。

### 14.3 可重复生成的临时/历史文件（建议不入库）

- 日志：`diag_login.log`、`full_run*.log`（6 个）、`run_console.log`、`pytest_regression.log`、`next_build*.log`
- 历史结果与截图：`e2e_results.json`、`export_results.json`、`E2E-06/07/08.png`、`e2e01.png`、`e2e12.png`（多为 Wave 2.1 遗留，非本阶段）

### 14.4 敏感信息检查结论

对整个 artifacts 目录扫描 JWT/Bearer/密码/连接串/长 API Key：**未发现真实敏感内容**。日志中的 `postgres/redis: ok` 仅为健康状态字符串，不含连接凭证。因此**无需因敏感原因阻断归档**，排除建议仅基于“可再生产物不应入库”的工程惯例。

### 14.5 自动化测试源码归属

`e2e/*.py`（`browser_cors_real.py`、`helpers.py`、`run_e2e.py` 等）是**可重复运行的源码**，理论上应纳入版本控制；但因整个 `e2e/` 从未被跟踪，建议作为**独立的工程化决策**（一次性建立 e2e 跟踪规则 + 对应 `.gitignore` 排除 downloads/日志），**不要在 Wave 2.2 修复提交中夹带整个目录**，以免混入大量无关历史文件。

---

## 15. 文档一致性检查（E1）

两份文档均存在：
- `STAGE_17_WAVE2_2_CORS_PREFLIGHT_DIAGNOSIS_AND_FIX_PROPOSAL.md`（28290 字节）
- `STAGE_17_WAVE2_2_CORS_PREFLIGHT_FIX_AND_REAL_EXPORT_E2E_REPORT.md`（20895 字节）

与代码/证据的差异：

| 文档位置 | 文档说法 | 代码/证据实况 | 差异性质 |
|---|---|---|---|
| 验收报告 L120 | `hasAuth=false` | 无该字段，应为 `has_bearer=false` | 文字错误（F-1） |
| 验收报告 L142 | `hasAuth=true 断言为无 Authorization 成立` | 字段名错且语义自相矛盾，应为 `has_bearer=false` | 文字错误（F-1） |
| 验收报告第 10 节 | 三格式 200 + attachment，落盘成功 | 与 JSON 证据一致 | 准确 |
| 验收报告隐含“文件名经 Content-Disposition 解析” | E2E-09 为 route-mock；真实跨域 JS 读不到该头 | 真实跨域第②③层未验证（F-2） | 过度声明风险 |
| 两文档对中间件顺序、BUG 根因、208 测试、22/22 构建的描述 | 与本轮实测一致 | 一致 | 准确 |

**不得覆盖既有文档**。F-1 建议以“勘误”方式经正常评审流程修订；F-2 在 follow-up 实施并补证后再更新结论。

---

## 16. 建议 Git 入库文件清单（F1/F2）

### 16.1 建议纳入 Git（Wave 2.2 核心，路径精确）

1. `backend/app/auth/middleware.py`（已跟踪，修改）
2. `backend/app/main.py`（已跟踪，修改）
3. `backend/app/core/cors_error_headers.py`（新增）
4. `backend/tests/test_stage17_wave2_2_cors_preflight.py`（新增，符合 backend/tests 已被跟踪的惯例：29 个同类文件）
5. `STAGE_17_WAVE2_2_CORS_PREFLIGHT_DIAGNOSIS_AND_FIX_PROPOSAL.md`（新增，符合根目录 79 个 .md 已跟踪惯例）
6. `STAGE_17_WAVE2_2_CORS_PREFLIGHT_FIX_AND_REAL_EXPORT_E2E_REPORT.md`（新增；**建议先修 F-1 勘误再入库**）
7. 本审查报告（新增）

### 16.2 建议暂不纳入 Git（独立决策）

- 整个 `e2e/` 目录（含 `browser_cors_real.py`、`browser_export.py`、`helpers.py`、`run_e2e.py`）：因历史从未跟踪且含大量 Wave2.1 无关文件，建议单独立项建立 e2e 版本管理与 `.gitignore` 规则，不在本修复提交中混入。
- `e2e/artifacts/` 全部内容：可重新生成的证据/日志/截图/下载产物，默认不入库；若团队要求留存可审计证据，可仅选择性纳入 `w22_cors_real_results.json`（无凭证、体积小），其余排除。
- 与 Wave 2.2 无关的历史未跟踪文件（其它 Stage17 文档、`backend/scripts/` 审计脚本等）：一律不纳入本次提交。

### 16.3 红线复核

以上仅为**建议清单**，本阶段未执行 `git add`。任何入库都应使用精确路径，严禁 `git add .` / `git add -A`，以防带入 53 个未跟踪项中的无关或临时文件。

---

## 17. 建议 Commit 拆分（F3，仅设计不执行）

按文件真实耦合度拆分，避免过度拆分。建议 3 个提交（文档可并入或独立）：

**Commit 1 — 修复本体**
```
fix(cors): pass strict preflight and add CORS headers to outer error responses
```
- `backend/app/auth/middleware.py`
- `backend/app/core/cors_error_headers.py`
- `backend/app/main.py`

目的：BUG-1 严格预检透传 + BUG-2 最外层补头，二者同属 CORS 预检/错误响应可读性修复，内聚为一个 fix。

**Commit 2 — 后端测试**
```
test(cors): cover strict preflight, auth/brand denial and error-response CORS headers
```
- `backend/tests/test_stage17_wave2_2_cors_preflight.py`

目的：24 个测试独立成 test 提交，便于回滚与评审。

**Commit 3 — 阶段文档**
```
docs(stage17): record wave 2.2 CORS preflight diagnosis, acceptance and audit
```
- `STAGE_17_WAVE2_2_CORS_PREFLIGHT_DIAGNOSIS_AND_FIX_PROPOSAL.md`
- `STAGE_17_WAVE2_2_CORS_PREFLIGHT_FIX_AND_REAL_EXPORT_E2E_REPORT.md`（先修 F-1）
- `STAGE_17_WAVE2_2_EVIDENCE_AUDIT_AND_GIT_COMMIT_PREPARATION_REPORT.md`

浏览器 E2E 源码（`e2e/`）若将来决定纳入，应作为独立的 `test(e2e): ...` 提交并先建立目录跟踪策略，**不并入上述提交**。

---

## 18. 风险和待解决事项

| 编号 | 事项 | 严重度 | 阻塞提交? | 处理建议 |
|---|---|---|---|---|
| F-1 | 验收报告 `hasAuth` 字段名/取值文字错误且自相矛盾（原始 JSON/脚本正确） | 低（文档） | 否，建议入库前勘误 | 改为 `has_bearer=false/true`，不改原始证据 |
| F-2 | CORS 未配 `expose_headers`，真实跨域 JS 读不到 `Content-Disposition`，前端恒走默认文件名 | 中（功能证据缺口，非安全漏洞） | 否（历史基线、非本阶段回归、用户可观察文件名仍正确） | 另开 follow-up：加 `expose_headers=["Content-Disposition"]` + 后端测试 + 真实浏览器第②③层补证，待批准 |
| I-1 | `e2e/` 目录从未被 Git 跟踪，artifacts 与源码混在未跟踪区 | 低（工程化） | 否 | 单独立项确定 e2e 跟踪与 gitignore 策略 |
| I-2 | 工作区 53 个未跟踪项含大量无关历史文件 | 低（流程） | 否 | 入库用精确路径，禁止 `git add .` |
| — | 安全绕过 / 凭证泄漏 / 扩权 / 品牌隔离失效 | — | **未发现** | — |

无 P0/P1 安全问题。BUG-1/BUG-2 修复本身经代码审查与真实 E2E 验证，安全可信。

---

## 19. 最终审查结论

# READY WITH FOLLOW-UP

**判定理由：**

1. **核心安全审查全部通过**：严格三条件预检透传无认证绕过；补头中间件只增头、不授权、fail-closed、无注入、不重复；中间件注册顺序正确无重复；JWT/RBAC/品牌隔离/API Key 均未被削弱；无凭证泄漏、无 URL 传凭证、无跨品牌数据泄漏。
2. **Git 基线与范围清晰**：HEAD 未变、暂存区为空、`git diff --check` 通过；已跟踪改动仅 2 个中间件相关文件，入库清单与 Commit 拆分明确，可做到精确路径入库、不夹带无关文件。
3. **不构成 NOT READY 的原因**：两项待办均非安全缺陷——F-1 是文档措辞错误（底层证据真实有效），F-2 是历史基线的 CORS 暴露头缺口（非本阶段引入、功能可观察结果正确、修复需另行授权且本阶段被禁止扩大 CORS）。
4. **不判 READY FOR COMMIT 的原因**：存在 F-1 文档勘误（应在入库前修正以免错误结论进入版本库）与 F-2 真实跨域文件名证据未闭环，按“不得为给 READY 而降低标准”的要求，保留 follow-up。

**放行条件（建议）**：
- 提交前：完成 F-1 文档勘误（仅文字，不动证据/代码）。
- 提交后独立 follow-up：评估并实施 F-2（`expose_headers` + 测试 + 真实浏览器补证），补齐第 5–7 节标注的真实跨域证据缺口。
- 全程维持 Git 只读，直至用户明确授权执行提交。

---

### 附：本阶段 Git 状态保持声明

本审查全程仅使用 `git status / branch --show-current / rev-parse / log / diff / diff --check / ls-files / check-ignore` 等只读命令，**未执行任何 add/commit/push/merge/rebase/reset/clean/stash/checkout/restore/switch/tag/branch 写操作**。审查结束时 HEAD 仍为 `86ed99c8cecb817f46d4ed7eb6251e5f211a8f9b`，暂存区仍为空，工作区文件与审查开始时完全一致，未修改/覆盖/删除任何既有文件或原始证据。
