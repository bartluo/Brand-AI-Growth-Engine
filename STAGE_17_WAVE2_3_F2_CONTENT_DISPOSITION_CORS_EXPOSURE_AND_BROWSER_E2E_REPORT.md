# Stage 17 Wave 2.3 — F-2 Content-Disposition 跨域响应头暴露与真实浏览器验收报告

> 结论（见第 16 节）：**PASS**
>
> 本报告所有证据均已脱敏：不含任何 JWT、密码、API Key、Cookie、Authorization 值或数据库凭据。
> 测试账号均为测试库一次性自助注册账号（带 E2E 标识），品牌与组织均为测试数据。
> 本阶段全程仅执行只读 Git 操作，未进行任何 `git add / commit / push / tag / PR` 等写操作。

---

## 1. 本阶段目标

解决 Stage 17 Wave 2.2 遗留的 F-2 问题：跨域导出接口虽能正常返回文件并由浏览器下载器完成下载，但因 CORS 未配置 `expose_headers`，前端 JavaScript 执行
`response.headers.get("Content-Disposition")` 返回 `null`，无法读取后端返回的真实文件名。

本阶段目标：

1. 在实际生效的 CORS 中间件上最小化增加 `expose_headers=["Content-Disposition"]`，不扩大任何其它 CORS 权限。
2. 新增后端自动化测试，覆盖合法/非法来源、三种文件格式、认证权限租户隔离、安全中间件无退化。
3. 检查（必要时才修改）前端 `apiFetchBlob` / 文件名解析逻辑。
4. 使用真实 Next.js + FastAPI + PostgreSQL + JWT + 真实跨域请求 + 真实浏览器 JS 完成 E2E-1~5 验收，禁止任何 mock/route.fulfill/伪造响应头。
5. 验证 Markdown / CSV / JSON 三种导出、UTF-8 `filename*` 解析、认证权限、租户隔离、CORS 安全边界均无退化。
6. 完成后端全量、前端 TypeScript/生产构建、Wave 2.2 真实浏览器回归。
7. 形成本验收报告，完成后停止，等待用户明确的 Git 提交授权。

---

## 2. 执行前 Git 基线

| 项目 | 实测值 |
| --- | --- |
| 分支 | `master` |
| 当前 HEAD 完整 SHA | `3dbafb18bb58a20ff73bac873d4d3beb15328039` |
| 远端关系 | 与 `origin/master` 一致 |
| 暂存区（staged） | 空（`git diff --cached` 计数 = 0） |
| 已跟踪工作区改动 | 仅 `backend/app/main.py`（1 个文件，4 行新增） |
| 未跟踪（untracked） | 新增后端测试、整个 `e2e/` 测试设施目录、历史 `STAGE_17_*.md` 报告等 |

关于任务书给定的 Wave 2.2 基线 SHA `57f3b05d213e1e25f5b3f006288c666f415160dd`：

- 该提交**仍然存在于历史中**（`git cat-file -t` = `commit`）。
- 当前 HEAD 并非该 SHA，而是其后的 `3dbafb18`。最近 8 条提交中可完整看到 Wave 2.2 的三个提交：
  `a6c95ac`（CORS 预检修复）、`c81af98`（严格预检回归）、`57f3b05`（Wave 2.2 报告），之上为 `4bd13d3`、`3dbafb18`（文档类提交）。
- 即基线在 Wave 2.2 之上仅新增了文档提交，未发现影响 CORS/认证/导出链路的代码变动。已如实记录该差异，未做任何历史改写。

执行原则：发现未跟踪/历史文件一律保持原状，未清理、未移动、未重置；未修改 `.env`、`frontend/.env.local` 或任何 secrets。

---

## 3. F-2 根因

### 3.1 直接根因

实际生效的 CORS 配置位于 [main.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/main.py)，全仓 CORS 定义点唯一（已全仓检索确认无第二处）。原配置为：

```python
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
```

缺少 `expose_headers`。依据 Fetch / CORS 规范，跨域响应中默认只有一小部分「CORS 安全列表响应头」（如 `Content-Type`、`Cache-Control` 等）可被页面 JS 读取；
`Content-Disposition` 不在安全列表内，必须由服务端通过 `Access-Control-Expose-Headers` 显式点名后，JS 才能读取。浏览器内置下载器不受此限制，因此「能下载但 JS 读不到文件名」。

### 3.2 框架行为复核（Starlette 0.38.6 源码佐证）

- `simple_headers` 会对任何带 `Origin` 的响应无条件写入 `Access-Control-Allow-Credentials` 与 `Access-Control-Expose-Headers`；
  仅 `Access-Control-Allow-Origin`（ACAO）由 `is_allowed_origin()` 门控。
- 因此对**非法 Origin**：响应中没有 ACAO，但 ACAC/Expose 头可能仍存在——它们在缺少 ACAO 时是**无效（inert）**的，浏览器会整体屏蔽该跨域响应，不授予任何 JS 读取权限。
- 安全操作性判据是 **ACAO 是否缺失**，而不是要求其余 CORS 头物理消失。后端测试与浏览器 E2E 的非法来源断言均以此为准。

### 3.3 中间件顺序（运行时外→内）

`CorsErrorHeaders → Auth → BrandAccess → Audit → RateLimit → CORS → SecurityHeaders → route`

- 成功的导出 GET 穿透到内层 `CORSMiddleware`，因此带 `Access-Control-Expose-Headers` 与 `Content-Disposition`。
- 401/403/429 等错误响应在更外层短路，仅由 `CorsErrorHeaders` 补 ACAO/ACAC/Vary，**不补 expose、不补 Content-Disposition**（符合设计，错误体是 JSON 而非附件）。

---

## 4. 修改文件清单

| 文件 | 类型 | 说明 |
| --- | --- | --- |
| [backend/app/main.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/main.py) | 已跟踪，修改 | 唯一产品代码变更：`CORSMiddleware` 增加 `expose_headers=["Content-Disposition"]`（+4 行，含注释） |
| [backend/tests/test_stage17_wave2_3_cors_exposed_headers.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/tests/test_stage17_wave2_3_cors_exposed_headers.py) | 新增，未跟踪 | F-2 后端自动化测试，19 个收集项 |
| [e2e/browser_wave2_3_exposed_headers.py](file:///d:/Brand%20AI%20Growth%20Engine/e2e/browser_wave2_3_exposed_headers.py) | 新增，未跟踪 | 真实浏览器 E2E-1~5 套件，8 个用例，全程无 mock |
| `e2e/artifacts/*` | 新增，未跟踪 | 测试结果 JSON、运行日志、下载文件、截图、统计插件等证据 |

前端产品代码：**零改动**（详见第 13 节检查结论）。未修改 JWT、RBAC、`BrandAccessMiddleware`、严格预检逻辑、`CorsErrorHeadersMiddleware`、`.env`/secrets、CI 或分支保护。

---

## 5. CORS 配置修改前后对比

`git diff backend/app/main.py` 实际输出（仅该一处产品改动）：

```diff
@@ -80,6 +80,10 @@ def create_app() -> FastAPI:
         allow_credentials=True,
         allow_methods=["*"],
         allow_headers=["*"],
+        # Wave 2.3 F-2：向跨域前端 JS 暴露附件文件名响应头，否则浏览器仅允许读取
+        # CORS 安全列表头，response.headers.get("Content-Disposition") 会得到 null。
+        # 仅暴露这一个必要头，不扩大 allow_origins / credentials / methods / headers。
+        expose_headers=["Content-Disposition"],
     )
```

约束逐项核对：

- 保留 `allow_origins=settings.cors_origins`（精确白名单）——是，未改。
- 保留 `allow_credentials=True`——是，未改。
- 保留 `allow_methods=["*"]` / `allow_headers=["*"]`——是，未改。
- 未将允许来源改成 `*`——已实测 ACAO 恒为精确前端源 `http://127.0.0.1:3000`，从无通配（见第 7、12 节）。
- 未关闭凭证——ACAC 恒为 `true`。
- 未增加不必要的暴露头——`Access-Control-Expose-Headers` 仅含 `Content-Disposition` 一个值。
- 未触碰 JWT/RBAC/BrandAccess/严格预检/CorsErrorHeaders——diff 仅 4 行，全部位于 CORS 配置块。

---

## 6. 后端测试结果

测试文件：[test_stage17_wave2_3_cors_exposed_headers.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/tests/test_stage17_wave2_3_cors_exposed_headers.py)

本轮（当前会话）使用真实测试配置、真实中间件链、真实 PostgreSQL（TestClient 进程内构建 `app`，未删除/绕过任何认证中间件，未伪造成功响应）执行，结果（证据 `e2e/artifacts/w23_module_totals.json`）：

| 指标 | 值 |
| --- | --- |
| 收集项 total | 19 |
| 通过 passed | 19 |
| 失败 failed | 0 |
| 跳过 skipped | 0 |
| 错误 error | 0 |
| 退出码 | 0 |

覆盖矩阵：

1. **合法来源真实跨域导出**：真实 OPTIONS 预检（200 + 正确 ACAO）+ 真实导出 GET，断言 `Access-Control-Expose-Headers: Content-Disposition` 存在、`Content-Disposition` 原始头存在。
2. **非法来源**：Origin 不在白名单时，断言**无 ACAO**（按第 3.2 节框架事实，不再错误要求 ACAC/Expose 物理消失），即不授予跨域读取权限。
3. **三种格式**（参数化 markdown/csv/json，3 例）：分别断言 Content-Type 前缀与 Content-Disposition 文件名。
4. **认证与权限**：匿名 401、无 `report.export` 权限用户 403、跨租户 403、授权用户 200。
5. **安全中间件无退化**：严格预检规则仍生效、普通 OPTIONS 不能绕过认证、真实 GET 仍执行认证与权限、原有安全响应头不变。

> 说明：测试通过 `monkeypatch` 将 `settings.rbac_strict=True` 固定为严格模式（与 Wave 2.2 测试同一范式），不依赖进程环境默认值，确保权限断言确定性。

---

## 7. 浏览器 E2E 结果（总览）

套件：[browser_wave2_3_exposed_headers.py](file:///d:/Brand%20AI%20Growth%20Engine/e2e/browser_wave2_3_exposed_headers.py)
证据：`e2e/artifacts/w23_browser_e2e_results.json`、`w23_browser_e2e_run.log`、截图 `W23-E2E3.png`、下载目录 `artifacts/downloads/W23-*`。

环境真实性：真实 Next.js（:3000）+ 真实 FastAPI（:8000）+ 真实 PostgreSQL（:5434）+ 真实 Redis（:6380）+ 真实 JWT 登录态 + 真实跨域 HTTP + 真实导出接口 + 真实 Chromium（Playwright 1.60，headless）JS。
全程**未使用** `route.fulfill()`、未 mock 后端、未手动伪造 `Content-Disposition`、未本地构造 Response 替代真实响应、未改浏览器响应头、未关闭浏览器安全策略、未绕过 JWT/权限。

**最终一轮 8/8 全部 PASS：**

| 用例 ID | 标题 | 结果 |
| --- | --- | --- |
| W23-E2E1 | 真实导出响应头 JS 读取 + 网络层一致性 | PASS |
| W23-E2E2-AUX | RFC5987 filename* UTF-8 文件名解析（隔离真实 HTTP 辅助服务，明确标注非真实导出） | PASS |
| W23-E2E3 | 真实页面 Markdown/CSV/JSON 下载 + ObjectURL 生命周期 + 防重复 | PASS |
| W23-E2E4-ANON | 匿名导出被拒 | PASS（401） |
| W23-E2E4-VIEWER | 无 report.export 权限被拒 | PASS（403） |
| W23-E2E4-CROSS | 跨租户访问被拒 | PASS（403） |
| W23-E2E4-ALLOW | 授权用户可导出且 JS 可读文件名 | PASS（200） |
| W23-E2E5 | CORS 安全边界（合法可读/非法被浏览器屏蔽/绝无通配 ACAO） | PASS |

### 7.1 关键 CORS 规范事实（影响断言设计，非产品问题）

实测确认：`Access-Control-Allow-Origin`、`Access-Control-Allow-Credentials`、`Access-Control-Expose-Headers` 属于浏览器内部消费的 **CORS 控制响应头**，Fetch 规范不把它们暴露给页面 JS 的 `resp.headers`（JS 读取恒为 `null`）；
只有被 `Expose-Headers` **点名**的头（此处即 `Content-Disposition`）才可被 JS 读取。因此：

- 「JS 能否读到文件名头」用 `resp.headers.get('Content-Disposition')` 判定——这是 F-2 的核心，修复前为 `null`，修复后真实读到 `attachment; filename="report.md"`。
- ACAO/ACAC/Expose 三个控制头改由 **Playwright 网络层原始响应头**校验（浏览器与 JS 之间的真实线缆数据）。
- 套件额外保留 `spec-control-headers-hidden-from-js=true` 断言，证明控制头对 JS 为 `null` 是规范预期，而非用其它机制绕过浏览器安全模型。

首轮曾因「错误要求 JS 读到控制头」导致 3 个用例失败，定位为测试断言缺陷（违背 Fetch 规范），已据上述事实修正，**未改动任何后端/认证/CORS 产品逻辑**。

---

## 8. 三种格式真实下载结果（E2E-3）

通过真实报表页面点击「导出 markdown / csv / json」按钮完成，每个格式断言 8 项：HTTP 200、JS 可读 Content-Disposition、文件名解析正确、下载真实落盘、内容非空、格式与预期一致、ObjectURL 释放、无重复请求。

| 格式 | 网络 Content-Type | Content-Disposition | JS 解析文件名 | 落盘文件（实测字节） | 内容校验 |
| --- | --- | --- | --- | --- | --- |
| Markdown | `text/markdown; charset=utf-8` | `attachment; filename="report.md"` | `report.md` | `W23-REAL-report.md`（257 B） | 以 `# ` 标题开头 |
| CSV | `text/csv; charset=utf-8` | `attachment; filename="report.csv"` | `report.csv` | `W23-REAL-report.csv`（220 B） | UTF-8 BOM `﻿` + 含中文表头/单元格无乱码 |
| JSON | `application/json` | `attachment; filename="report.json"` | `report.json` | `W23-REAL-report.json`（5071 B） | `json.loads` 可解析 |

- ObjectURL 生命周期（页面注入观测，仅观察不改产品逻辑）：`created=3 / revoked=3 / anchorsLeft=0 / clicks=3`，即每次下载创建并最终释放，无临时锚点残留。
- 防重复：导出完成后再次点击同一按钮，新增导出 GET = 1、新增下载 = 1（`exporting` 守卫生效，无并发重复下载）。
- 三个落盘文件字节数与用例内 `bytes` 断言完全一致，文件真实存在于 `e2e/artifacts/downloads/`。

---

## 9. 中文文件名读取与解析结果（E2E-2，辅助验证）

后端真实导出接口当前只下发 ASCII 普通文件名（`report.md/csv/json`），**不产生 `filename*`**。为在不冒充真实导出的前提下验证 RFC 5987 UTF-8 解析能力，搭建了一个**隔离的本地真实 HTTP 辅助服务**（随机端口、daemon 线程、仅测试期存活），并在报告与用例 ID（`W23-E2E2-AUX`）中明确标注为辅助机制验证。

- 辅助服务真实返回：`Content-Disposition: attachment; filename="report-fallback.md"; filename*=UTF-8''report-%E4%B8%AD%E6%96%87.md`，并带 `Access-Control-Expose-Headers: Content-Disposition` 与精确前端源 ACAO，支持真实 OPTIONS 预检。
- 真实浏览器 JS 读到原始 Content-Disposition（`raw-cd-readable=true`），用与前端 `api.ts` 同算法的 Python 端口解析：
  - **优先 `filename*`** → 百分号解码 → 得到 `report-中文.md`（`filename-star-decoded-cn=true`、`no-mojibake=true`），普通 `filename` 仅作回退。
- 网络层确认 `access-control-expose-headers` 含 `content-disposition`、ACAO 为精确前端源；控制头对 JS 为 `null`（规范一致性 `spec-expose-hidden-from-js=true`）。

结论：UTF-8 `filename*` 中文文件名在真实浏览器中可读取、可正确解码、无乱码。该结论严格区分为「文件名解析机制的辅助验证」，不等同于真实导出接口已下发中文文件名（真实接口目前为 ASCII 文件名，见第 16 节后续事项）。

---

## 10. 认证与权限回归结果（E2E-4）

全部基于真实后端 HTTP 响应码与错误码断言，不仅看前端按钮状态：

| 场景 | 真实 HTTP | 错误码 / 证据 | 结果 |
| --- | --- | --- | --- |
| 匿名（全新浏览器上下文，无 Cookie/localStorage/Authorization） | 401 | `RBAC_AUTH_REQUIRED`，错误体为 JSON 非附件 | PASS |
| 无 `report.export` 权限（viewer 降级后重新登录取新 token） | 403 | `RBAC_PERMISSION_DENIED`，提示缺少 `report.export` | PASS |
| 跨租户（A 组织用户 token 访问 B 组织品牌） | 403 | `RBAC_BRAND_ACCESS_DENIED` | PASS |
| 授权用户 | 200 | JS 可读 `Content-Disposition`，文件名解析正确 | PASS |

### 10.1 过程中发现并纠正的环境配置问题（重要，非产品缺陷）

执行中曾出现「匿名导出返回 200」。经独立于浏览器的原始 HTTP 探针与源码排查，定位根因为：

- `rbac_strict` 默认为 `False`（dev 宽松模式）；严格模式需以环境变量 `RBAC_STRICT=true` 显式开启（`OPERATIONS.md` 与 Stage 16 各报告均记载 `RBAC_STRICT=true uvicorn ...`）。
- 本阶段重启后端时首次使用了不带该环境变量的裸 uvicorn 命令，进程落入宽松模式；宽松模式下 `require_permission` 对匿名主体返回放行（`dependencies.py` 中明确的 lenient 分支），故匿名 200。
- Wave 2.2 的后端进程启动横幅为 `rbac_strict=True`，说明其当时带了该环境变量；后端单测则通过 monkeypatch 固定严格模式，因此单测一直通过。
- 该现象与本阶段 CORS 改动**无因果关系**（CORS kwarg 不影响认证），也非产品回归。

处理：停止宽松模式进程，以文档记载的 `RBAC_STRICT=true` 重新启动后端，恢复与 Wave 2.2 完全一致的严格基线。重启后原始探针与浏览器 E2E 均确认匿名恢复为 **401 `RBAC_AUTH_REQUIRED`**，而 `/auth/me` 匿名同样 401。此操作仅为测试进程启动参数，未改任何代码、`.env` 或 secrets。

---

## 11. 租户隔离回归结果

- 浏览器 E2E-4-CROSS：A 组织用户持自身 JWT 访问 B 组织品牌的导出 URL，真实后端返回 **403 `RBAC_BRAND_ACCESS_DENIED`**，零下载、错误体为 JSON。
- 后端测试 `test_w23_*` 租户隔离用例同样通过（第 6 节 19 项内）。
- Wave 2.2 回归 `W22-DENY-CROSS` 本轮实跑再次 403（第 14 节）。
- 未发现任何因增加 `expose_headers` 而改变品牌访问校验路径的迹象（CORS 位于 BrandAccess 内层，仅在通过认证/授权后才对成功响应补充暴露头）。

---

## 12. CORS 安全边界验证（E2E-5 + 实时探针）

真实后端实时探针（合法 Origin 预检 + 真实 GET；非法 Origin 真实 GET）与浏览器 E2E-5 联合证据：

| 验证点 | 实测 | 结论 |
| --- | --- | --- |
| 合法源预检 OPTIONS | 200；ACAO 精确 = `http://127.0.0.1:3000`；`Access-Control-Allow-Methods` 含全方法；`Allow-Headers=authorization,content-type`；`max-age=600` | 严格预检未退化 |
| 合法源真实 GET | 200；`Access-Control-Expose-Headers: Content-Disposition`；JS 可读 CD | F-2 生效 |
| 全链路 ACAO 是否出现 `*` | 收集所有响应 ACAO，`observed_acao_wildcard=False` | 绝无通配来源 |
| 非法源（`http://evil.example`） | 响应**无 ACAO**；浏览器将跨域响应标记为 CORS 失败（`blocked=True, status=0`），JS 无法读取任何头/体 | 未授予跨域读取权限 |
| 暴露头是否扩大允许来源 | 仅新增 `Content-Disposition` 一个暴露值，allow_origins 白名单未变 | 最小授权 |
| 凭证 | 合法响应 ACAC 恒为 `true`，未关闭凭证 | 保持 |
| OPTIONS 与 GET 认证区别 | 预检 OPTIONS 本身不带 Authorization 且被正确放行（规范要求）；真实 GET 仍强制认证（匿名 401） | 无误判 |

> 浏览器对非法源的判定依据是 ACAO 缺失；这与第 3.2 节 Starlette 行为一致。非法源下即使线缆上存在 inert 的 ACAC/Expose，也因无 ACAO 被浏览器整体屏蔽，不构成授权。

---

## 13. TypeScript 与 Next.js 构建结果

前端 `apiFetchBlob` / `parseContentDisposition` 检查结论：**现有逻辑已完备，零改动**。

- `parseContentDisposition`：优先 `filename*` → 跳过 `charset'lang'` 前缀 → `decodeURIComponent` 解码 → `sanitizeFilename` 剥离路径分隔符与控制字符 → 普通 `filename` 兜底 → 缺失时使用安全默认文件名（`DEFAULT_BLOB_FILENAMES`）。
- `apiFetchBlob`：非 2xx 先 `extractError` 抛错（不触发下载），成功才 `blob()` 并读取 `Content-Disposition`。
- 报表页 `triggerDownload` 在 `finally` 中 `revokeObjectURL`，`exporting` 守卫防止重复点击。
- 主动刷新 / 401 被动刷新 / 单飞（single-flight）逻辑未受影响。

| 检查 | 命令 | 结果 | 证据 |
| --- | --- | --- | --- |
| TypeScript | `npx tsc --noEmit` | 退出码 0，零类型错误 | `e2e/artifacts/w23_frontend_tsc.log` |
| 生产构建 | `npm run build` | 退出码 0，编译成功 22 条路由，含 `/login`、`/reports` 静态/动态页 | `e2e/artifacts/w23_frontend_nextbuild.log` |

> 构建后 `.next` 被生产产物覆盖导致长期运行的 dev server 出现 React Client Manifest 失配 500（Next dev 缓存的已知现象，非应用 bug）。`.next` 经 `git check-ignore` 确认被忽略且 `git ls-files` 计数为 0，遂仅清理该缓存目录并重启 dev server，未触碰源码与任何历史未跟踪文件，重启后 `/login` 恢复 200。

---

## 14. 完整后端测试与 Wave 2.2 回归

### 14.1 后端全量

证据 `e2e/artifacts/w23_backend_totals.json`（TotalsPlugin 精确计数，规避 PowerShell 对 pytest 末行汇总的渲染吞没问题）：

| 指标 | 值 |
| --- | --- |
| total | 227 |
| passed | 227 |
| failed | 0 |
| skipped | 0 |
| error | 0 |

含本阶段新增 19 项、Wave 2.2 CORS 测试、认证/RBAC、租户隔离及其余全部后端测试，无跳过、无错误。

### 14.2 Wave 2.2 真实浏览器回归（本轮全新实跑，未沿用历史结果）

**(a) `browser_cors_real.py`** —— 证据 `e2e/artifacts/w22_cors_real_results.json`、`w22_cors_real_regression_run.log`，4/4 PASS：

| 用例 | 结果 | 关键证据 |
| --- | --- | --- |
| W22-REAL-EXPORT | PASS | 真实 CDP 捕获 OPTIONS 预检（type=Other）200 + 带 Bearer 的 GET 200；三格式下载；ObjectURL `created=3/revoked=3/anchorsLeft=0`；无 token 入 query/无 x-api-key |
| W22-DENY-ANON | PASS | 匿名 401 `RBAC_AUTH_REQUIRED`，零下载 |
| W22-DENY-VIEWER | PASS | viewer 403 `RBAC_PERMISSION_DENIED`（缺 report.export），零下载 |
| W22-DENY-CROSS | PASS | 跨品牌 403 `RBAC_BRAND_ACCESS_DENIED`，零下载 |

**(b) `browser_auth.py`** —— 证据 `e2e/artifacts/auth_results.json`、`w22_auth_regression_run.log`，7 用例中 6 PASS、1 个首轮导航超时后单独复跑通过：

| 用例 | 覆盖 | 结果 |
| --- | --- | --- |
| E2E-01 | 正常登录 | PASS |
| E2E-02 | 错误密码被拒（401，不建立会话） | PASS |
| E2E-03 | 主动 Token 刷新（旧/新 token 不同，API Key 认证 200） | PASS |
| E2E-04 | 401 被动刷新 + 单飞后重放成功 | PASS |
| E2E-05 | 并发刷新单飞（仅 1 次 /auth/refresh，三路成功） | PASS |
| E2E-10 | ObjectURL 生命周期（created=revoked，锚点移除） | PASS |
| E2E-11 | viewer 无导出权限 403、零下载 | 首轮 FAIL（**导航超时**），隔离复跑 **PASS** |

E2E-11 失败性质说明：失败点为登录后 `wait_for_url("**/")` 软导航 30s 超时（Next dev HMR/高负载下的已知时序抖动，`_submit_login_once` 注释亦记载同类现象），**不是安全断言失败**。其权威的服务端 viewer 403 校验在浏览器步骤之前执行；且同一 viewer 403 已在本阶段 W23-E2E4-VIEWER 与 W22-DENY-VIEWER 中分别通过。将该用例单独隔离复跑，结果 PASS（服务端 403、零下载、错误信息正确、无 pageerror），证据 `e2e/artifacts/w22_e2e11_rerun.log`。故判定为偶发测试环境时序，非回归。

---

## 15. Git 状态及未执行写操作声明

本阶段结束时（仅只读 Git 命令）：

- 分支 `master`，HEAD 仍为 `3dbafb18bb58a20ff73bac873d4d3beb15328039`，未产生任何新提交。
- 暂存区为空；已跟踪改动仅 `backend/app/main.py`（`git diff --stat` = 1 file, 4 insertions）。
- 新增后端测试、`e2e/` 设施与证据、本报告均为未跟踪文件，保持原状未 `git add`。
- Wave 2.2 三个提交（`a6c95ac` / `c81af98` / `57f3b05`）完整保留。

**声明：未经用户再次明确授权，本阶段未执行 `git add`、`git commit`、`git push`，未创建 Tag、未创建/合并 PR、未改分支保护、未改 CI 工作流、未清理任何历史未跟踪文件、未修改 `.env` / `frontend/.env.local` 或任何 secrets。**

进程类操作（仅限本地测试环境，非 Git/源码/密钥变更）：为加载新 CORS 代码并恢复 Wave 2.2 严格基线，重启过本地 uvicorn（最终带 `RBAC_STRICT=true`）；为清理 Next dev 损坏缓存重启过 `npm run dev`，删除的 `.next` 为 git 忽略的纯缓存目录。

---

## 16. 未解决问题、后续风险与最终判定

### 16.1 非阻断后续事项（PASS WITH FOLLOW-UP 候选，但不影响本阶段核心验收）

1. **真实导出接口尚未下发 UTF-8 `filename*`**：后端导出当前仅产生 ASCII `report.<ext>`。中文文件名能力已通过明确标注的隔离真实 HTTP 辅助服务（E2E2-AUX）验证解析机制可行，但真实导出端到端中文文件名仍需后端在导出响应中实际生成 RFC5987 `filename*` 后再做一次真实接口验收。属增强项，非 F-2 缺陷。
2. **严格模式依赖启动环境变量**：`rbac_strict` 默认 `False`，若本地/部署启动遗漏 `RBAC_STRICT=true`，宽松模式会对匿名授权放行（本阶段已亲历并纠正）。建议在部署/启动脚本中固化该变量或在生产配置默认严格，避免人为遗漏（运维加固项，不在本阶段代码范围内，未擅自修改）。
3. **E2E-11 软导航偶发超时**：Next dev 高负载下的前端测试时序抖动，隔离复跑稳定通过；可考虑后续给登录后导航增加更稳健的等待条件（测试健壮性项，非产品 bug）。
4. **控制台 HMR 噪声**：浏览器用例捕获到 `ECONNREFUSED 127.0.0.1:6383` 等 Next dev HMR WebSocket 握手警告，Wave 2.1/2.2 即存在，与本改动无关，不影响业务请求与断言。

### 16.2 最终判定：**PASS**

逐项对照任务书第九节验收标准：

| 验收条件 | 实测 | 满足 |
| --- | --- | --- |
| CORS 正确暴露 Content-Disposition | 真实 GET 200 带 `Access-Control-Expose-Headers: Content-Disposition` | 是 |
| 合法来源能读取响应头 | 浏览器 JS `headers.get('Content-Disposition')` 非 null 且与网络层一致 | 是 |
| 非法来源不能读取响应头 | 无 ACAO，浏览器屏蔽跨域响应，JS 读取失败 | 是 |
| UTF-8 文件名解析正确 | 隔离真实服务 filename* 解码为 `report-中文.md` 无乱码（辅助验证，已标注） | 是 |
| Markdown/CSV/JSON 真实下载全部通过 | E2E3 三格式落盘、非空、格式正确、ObjectURL 释放、防重复 | 是 |
| 匿名/无权限/跨租户均被拒绝 | 401 / 403 / 403 真实响应码 | 是 |
| Wave 2.2 严格预检修复无回归 | W22-REAL-EXPORT 预检 200 + 认证强制，后端 227 全过 | 是 |
| 后端测试通过 | 新增 19/19，全量 227/227，0 失败/跳过/错误 | 是 |
| 前端 TypeScript 检查通过 | `tsc --noEmit` 退出码 0 | 是 |
| Next.js 生产构建通过 | `npm run build` 退出码 0，22 路由 | 是 |
| 真实浏览器 E2E 全部通过 | W23 套件 8/8 PASS，全程真实服务无 mock | 是 |
| 无 Mock 冒充真实网络验收 | 仅 E2E2 中文解析用隔离服务并显式标注 AUX，其余全部真实链路 | 是 |
| 无未经授权的 Git 操作 | 暂存区空、无新提交、Wave2.2 提交保留 | 是 |

所有硬性验收条件全部满足，故最终状态为 **PASS**。第 16.1 节为明确记录的非阻断增强/加固项，不降低本阶段结论。

---

### 附：证据与产物索引（均位于 `e2e/artifacts/`，已脱敏）

- `w23_browser_e2e_results.json` / `w23_browser_e2e_run.log`：Wave 2.3 浏览器 8 用例结果与日志。
- `W23-E2E3.png`：三格式真实下载成功页截图（无密钥信息）。
- `downloads/W23-REAL-report.md|csv|json`：三种格式真实落盘文件。
- `w23_module_totals.json`：本阶段后端新增模块 19/19；`w23_backend_totals.json`：全量 227/227。
- `w22_cors_real_results.json` / `w22_auth_regression_run.log` / `auth_results.json` / `w22_e2e11_rerun.log`：Wave 2.2 本轮回归证据。
- `w23_frontend_tsc.log` / `w23_frontend_nextbuild.log`：前端类型检查与生产构建日志。

> 本报告到此完成。按任务书要求，现停止并等待用户审查与明确的 Git 提交授权；在获得授权前不执行任何 Git 写操作。
