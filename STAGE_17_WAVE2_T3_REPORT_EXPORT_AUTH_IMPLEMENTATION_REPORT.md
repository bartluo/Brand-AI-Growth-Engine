# Stage 17 · Wave 2 · T3 — Report Export Authentication 实施报告

- 项目：Brand AI Growth Engine（BA-GE，FastAPI + Next.js）
- 任务：修复前端报告导出请求未携带 JWT 的问题，统一走项目现有 API 鉴权机制
- 实施分支：`stage17/wave2-t1-secret-governance`（在 T1 分支上继续，未新建/切换分支）
- 基线标签：`STAGE_16_1_1_ACCEPTED_BASELINE`（指向 `fcf4da4`，未改动）
- 报告日期：2026-12-03
- Git 写操作：本轮 **零提交、零推送、零标签/远程/分支变更**；T1 + T3 全部改动保持 **未提交（working tree）**

---

## 1. 执行摘要

- T3 已完成，结论：**PASS**。
- 主要修复成果：
  1. 报告页删除硬编码 `http://127.0.0.1:8000` 与原生 `<a target="_blank">` 下载，改为按钮触发、经统一鉴权客户端的安全 Blob 下载。
  2. 在 `api.ts` 抽出共享认证传输层 `authedFetch`，JSON 请求（`apiFetch`）与文件下载（新增 `apiFetchBlob`）**复用同一套** JWT 注入、主动刷新、401 被动刷新重试、单飞与跳登录逻辑——未复制第二套刷新实现。
  3. 支持 Markdown / CSV / JSON 三种格式；含文件名解析（`filename*` 优先）、路径/控制字符净化、按格式安全默认名、ObjectURL 及时释放、逐按钮 loading/禁用防并发、非 2xx 明确报错且不下载错误体。
- T1 成果完整保留：前端仍无 `NEXT_PUBLIC_API_KEY` 读取、无 `X-API-Key` fallback、登录页默认值为空；后端 API Key 鉴权零改动。
- 后端本轮 **零修改**；未发现需要变更后端的阻塞问题。导出端点的品牌归属由全局 `BrandAccessMiddleware` 覆盖（见第 5、7 节）。

---

## 2. Git 状态

| 项 | 值 |
|---|---|
| 实施分支 | `stage17/wave2-t1-secret-governance`（沿用 T1 分支） |
| 开始时 HEAD | `d3a11a70a59fa5710bb508dbb61de8ea411b42f7` |
| 结束时 HEAD | `d3a11a70a59fa5710bb508dbb61de8ea411b42f7`（未提交任何 commit，HEAD 不变） |
| 暂存区 | 空（无 `git add`） |
| 提交 / 推送 / tag / 合并 / 删分支 / 远程配置 | **均未执行** |

### 2.1 T1 修改是否完整保留：是

- T1 的 6 个跟踪文件改动仍全部存在（`git diff --stat` 仍含 DEPLOYMENT.md、README.md、SECURITY.md、frontend/Dockerfile、login/page.tsx、api.ts 的 T1 差异）。
- T1 报告 `STAGE_17_WAVE2_T1_SECRET_GOVERNANCE_IMPLEMENTATION_REPORT.md` 仍为未跟踪文件，未删除。
- 7 份原有 STAGE17 文档与 `backend/scripts/` 未跟踪项全部保留，未 `clean/reset/restore/stash/checkout`。
- T1 在 `api.ts` 中的 JWT-only 逻辑（无静态 Key、无 X-API-Key fallback、主动/被动刷新、单飞、跳登录）在重构后逐行保留（见第 4 节与 diff）。

### 2.2 当前 `git status --short`（结束态）

已跟踪修改（7 个 = T1 六文件 + T3 新增 reports 页；其中 api.ts 为 T1/T3 共同文件）：

```text
 M DEPLOYMENT.md
 M README.md
 M SECURITY.md
 M frontend/Dockerfile
 M frontend/src/app/login/page.tsx
 M frontend/src/app/reports/page.tsx   ← T3 新增改动
 M frontend/src/lib/api.ts             ← T1 + T3
```

未跟踪：8 份 STAGE17 文档（含 T1 报告、本 T3 报告）与 `backend/scripts/`，均保留。

`git diff --check` 退出码 **0**（仅 Windows autocrlf 的 LF→CRLF 提示，无空白错误）。`git diff --stat`：7 files changed, 148 insertions(+), 28 deletions(-)。

---

## 3. 文件变更清单

本轮 T3 实际只改动 **2 个前端文件**；无后端、无迁移、无 CI、无 Docker 编排、无 RBAC、无密钥文件改动。

### 3.1 `frontend/src/lib/api.ts`（T3，同时承载既有 T1 改动）

- 修改原因：原 `apiFetch` 只返回 JSON，无法承载带鉴权的文件下载；需要让 Blob 请求复用同一套认证/刷新/重试，而不是复制一份不完整鉴权。
- 修改内容：
  1. 抽出私有 `authedFetch(path, init?)`：承担主动刷新、JWT `Authorization: Bearer` 注入、FormData 时省略 Content-Type、外部 headers 合并、`cache: "no-store"`、401 单飞刷新一次后重试、彻底失效 `clearAuth()` + 跳 `/login?next=`，返回原始 `Response`。
  2. `apiFetch` 改为 `authedFetch` 的 JSON 薄封装：非 2xx 经 `extractError` 抛错，204 返回 `undefined`，其余 `resp.json()`；行为与 T1 完全一致。
  3. 新增 `apiFetchBlob(path, init?)`：同样基于 `authedFetch`；非 2xx 直接抛错（不 `blob()` 下载错误体），成功才 `resp.blob()`，并解析文件名返回 `{ blob, filename }`。
  4. 新增 `parseContentDisposition()`（导出，便于测试）与 `sanitizeFilename()`：`filename*`（RFC 5987，UTF-8 percent-decode）优先，其次 `filename`，剥除引号/路径分隔/控制字符，失败回退默认名。
  5. 新增 `DEFAULT_BLOB_FILENAMES`（markdown→report.md、csv→report.csv、json→report.json）与最终兜底 `report.download`。
- 是否属于 T3：是（T3-A、T3-C 的客户端部分）。
- 是否影响 T1：**不破坏**。T1 删除的 `NEXT_PUBLIC_API_KEY` 读取与 `X-API-Key` fallback 仍然不存在；JWT-only 鉴权被重构为共享层后行为保持等价。

### 3.2 `frontend/src/app/reports/page.tsx`（T3）

- 修改原因：原第 38–40 行硬编码 `http://127.0.0.1:8000`，第 60–64 行用原生 `<a target="_blank">` 直接访问导出 URL，绕过 `apiFetch`，不携带 JWT，后端 `report.export` 权限下会 401。
- 修改内容：
  1. 删除 `exportUrl` 硬编码地址与 `<a>` 链接；新增 `handleExport(format)`，调用 `apiFetchBlob('/api/v1/reports/export?...')`（相对路径，BASE 由统一客户端提供）。
  2. 新增模块级 `triggerDownload(blob, filename)`：`URL.createObjectURL` → 临时 `<a download>` → `click()` → `finally` 中 `link.remove()` 与 `URL.revokeObjectURL(url)`，确保临时 URL 必然释放。
  3. 新增 `exporting: ExportFormat | null` 状态：导出中当前按钮显示“导出中…”，所有导出按钮 `disabled`（无 brandId 或有进行中导出时），从 UI 与处理函数双重防止重复点击并发下载。
  4. 新增 `exportError` 与 `role="alert"` 错误条；`catch` 中统一处理，无未捕获 Promise rejection；成功不弹无意义提示。
  5. 报告查询（`apiFetch('/api/v1/reports')`）、筛选、加载/错误/空态等原有功能与渲染保持不变。
- 是否属于 T3：是（T3-B、T3-C、T3-D）。
- 是否影响 T1：否。未触碰登录、token、静态 Key 相关逻辑。

### 3.3 未新增测试文件的说明

- 任务允许“如确实需要可增加专门前端测试文件”。当前前端仓库无既有单测框架/测试目录（无 vitest/jest 配置），为避免引入一整套测试基建这类超出范围的改动，本轮未新增前端测试文件，改以 tsc + 生产构建 + 后端 184 回归 + 静态/产物扫描 + 代码级审查验证；浏览器运行时项在第 6、7 节如实标注。

---

## 4. 鉴权实现说明

- **Blob 请求如何使用 JWT**：`apiFetchBlob` 调用 `authedFetch`，由后者从 `getAccessToken()` 取 token 并注入 `Authorization: Bearer <token>`；与 `apiFetch` 完全同一代码路径。凭证只走请求头，**不通过 URL query 传递 JWT 或 API Key**（query 仅含 brand_id/report_type/period/format 业务参数）。
- **如何复用 Token 刷新**：主动刷新（`shouldProactiveRefresh`，过期前 5 分钟）与 401 被动刷新（`doRefresh` + 单飞 `refreshPromise`）均内聚在 `authedFetch`，JSON 与 Blob 共享；**没有复制独立刷新实现**。
- **如何处理 401**：认证端点白名单外且存在 token 时，401 触发一次 refresh 并重试原请求（含 Blob 请求）；重试仍失败或无 refresh_token，则 `clearAuth()` 并跳转 `/login?next=...`，抛出“登录已过期，请重新登录”。
- **如何处理非 2xx / 防止错误响应被下载**：`apiFetchBlob` 在 `!resp.ok` 时调用 `extractError`（解析 JSON `detail/message`，否则 `HTTP <status>`）并 **抛错，绝不调用 `resp.blob()` 生成文件**；页面 `catch` 显示错误条。因此后端 401/403/500 等不会被当作文件下载。
- **如何解析文件名**：`parseContentDisposition` 优先 `filename*`（按 `charset'lang'percent-encoded` 拆前缀并 `decodeURIComponent`），否则普通 `filename`；`sanitizeFilename` 去除包裹引号、取最后一段路径、删除控制字符。后端当前响应头为 `attachment; filename="report.{md,csv,json}"`（无 `filename*`），故实际取普通 filename；`filename*` 解析为面向未来的兼容能力。解析失败按请求 `format` 回退 `report.md/csv/json`，再不行用 `report.download`。不改变后端命名规则，也不把原始响应头直接拼为路径。
- **如何释放临时 URL**：`triggerDownload` 在 `finally` 中无条件 `revokeObjectURL` 并移除临时节点，即使 `click()` 异常也能回收。

---

## 5. 安全验证（后端边界，本轮零后端改动）

后端导出端点（只读核对，未修改）：`backend/app/routers/dashboard.py:65-81`

- 路由：`GET /api/v1/reports/export`，依赖 `Depends(require_permission("report.export"))`。
- `require_permission`（`backend/app/auth/dependencies.py:112-135`）：strict 模式匿名→**401**；已认证但无权限→**403**；super_admin 放行。
- 品牌/租户隔离：端点函数本身无独立归属校验，但全局 `BrandAccessMiddleware` 对 path/query/body 三层提取 `brand_id`（本接口为 query `brand_id`，在覆盖范围内）做 `can_access_brand` 判定，跨品牌→403 `RBAC_BRAND_ACCESS_DENIED`。**结论：已被中间件覆盖，无需在本轮修改后端**；该项同时登记为第 7 节的纵深防御建议。
- 响应内容（`backend/app/dashboard/reports.py:126-146`）：JSON `application/json`/`report.json`、CSV `text/csv; charset=utf-8`/`report.csv`（`utf-8-sig` 带 BOM）、Markdown `text/markdown; charset=utf-8`/`report.md`；`Content-Disposition: attachment; filename="..."`。本轮未改变任何导出内容、Content-Type、BOM 或权限标识。

| 验证项 | 结论 | 证据 |
|---|---|---|
| JWT 是否正确携带 | 是（代码级） | 导出经 `apiFetchBlob → authedFetch`，注入 `Authorization: Bearer` |
| 是否仍存在静态 API Key | 否 | 前端源码与 `.next` 产物 `NEXT_PUBLIC_API_KEY` 命中均为 0 |
| 是否仍存在 X-API-Key fallback | 否 | 前端源码与产物 `X-API-Key`/`x-api-key` 命中均为 0 |
| 未认证是否返回 401 | 后端逻辑保持（strict 401） | `require_permission` + 后端鉴权测试在 184 内通过；前端运行时未实测 |
| 权限校验是否保持 | 是，后端零改动 | `report.export` 依赖仍在；无权限→403 |
| 租户隔离是否保持 | 是，由 BrandAccessMiddleware 覆盖 | 三层 brand_id 提取含 query；后端隔离测试在 184 内通过 |
| 硬编码后端地址是否清除 | 报告页已清除 | reports/page.tsx 不再含 `127.0.0.1:8000`；仅保留全局 BASE 兜底（api.ts/auth.ts/next.config.mjs） |

---

## 6. 测试结果

### 6.1 前端 TypeScript
- 命令（cwd=`frontend`，Node v22.22.2）：`npx tsc --noEmit`
- 结果：**TSC_EXIT=0，0 errors**。

### 6.2 前端生产构建
- 命令：`npm run build`
- 结果：**BUILD_EXIT=0，构建成功**，22 路由全部生成，含 `/reports`（4.2 kB）与 Middleware 34.5 kB；无本次修改引入的错误。

### 6.3 后端完整回归
- 命令（cwd=`backend`，venv 解释器，PG 5434 / Redis 6380）：`pytest --junitxml`，XML 解析后删除。
- 结果：**tests=184，failures=0，errors=0，skipped=0**，与基线一致；未删除/跳过/弱化任何测试，本轮未改后端故数量维持 184。

### 6.4 三种格式导出 / 权限 / 并发（验证层级区分）

| 场景 | 预期 | 本轮验证方式与结论 |
|---|---|---|
| 登录后导出 Markdown/CSV/JSON | 成功下载 | **代码级已覆盖**：三按钮均走 `apiFetchBlob`，后端三格式由 `export_report` 单测覆盖于 184 内；**浏览器真实下载未运行** |
| 未登录导出 | 401 | 后端 strict 401 逻辑 + 测试覆盖；前端无 token 时不发凭证，运行时未实测 |
| Token 过期后导出 | 走刷新机制 | **代码级**：Blob 与 JSON 共用 `authedFetch` 的主动/401 被动刷新；运行时刷新未实测 |
| 无 report.export 权限 | 403 | 后端 `require_permission` 逻辑 + 鉴权测试覆盖；前端运行时未实测 |
| 跨品牌访问 | 403 | BrandAccessMiddleware 三层提取，后端隔离测试覆盖 |
| 后端返回 500 | 显示错误、不下载 | **代码级**：`!resp.ok` 抛错且不 `blob()`，页面 `role=alert` 提示；运行时未实测 |
| 连续点击导出 | 不产生重复并发请求 | **代码级**：`exporting` 状态 + 按钮 `disabled` + `handleExport` 早退守卫；运行时未实测 |
| 下载完成释放临时 URL | revoke | **代码级**：`finally` 中 `revokeObjectURL`；运行时未做内存层面验证 |

### 6.5 浏览器运行时测试
- **未执行**：当前环境未启动真实前后端服务与浏览器，未做端到端登录、抓包确认 `Authorization` 头、真实文件落盘与 ObjectURL 内存回收验证。以上在表中均如实标注为“代码级/后端测试覆盖，浏览器运行时未验证”，未将静态检查表述为浏览器验证。

### 6.6 T1 回归
- 前端源码（排除 node_modules）grep：`NEXT_PUBLIC_API_KEY`=0、`X-API-Key`/`x-api-key`=0、`Admin@2026`=0。
- 登录页 `useState("")` 空默认值仍在；T1 刷新流程在共享层中等价保留。
- 后端 API Key 中间件与相关测试零改动（`git diff` 无任何 backend 路径）。

### 6.7 构建产物扫描（`frontend/.next`，扫描 .js/.html/.json）
- `NEXT_PUBLIC_API_KEY`=0、`X-API-Key`=0、`Admin@2026`=0。
- `127.0.0.1:8000` 有命中：经定位为全局 `NEXT_PUBLIC_API_BASE` 的本地兜底默认值被打进多个 chunk（api.ts/auth.ts/next.config.mjs），**不是报告导出硬编码**；报告页自身已无该地址。

### 6.8 Git diff 检查
- `git diff --check` 退出码 0；`git diff --stat` 仅 7 个前端/文档跟踪文件；`git diff --name-only` 过滤 `backend/`、`alembic`、`.github`、`docker-compose`、migration **无任何命中**。无敏感文件进入变更，无未跟踪文件被删除。

---

## 7. 未解决事项（只记录，不在本轮实施）

1. **浏览器端到端运行时验证未做**：真实登录后三格式下载、401/403/500 表现、刷新令牌轮换下导出、ObjectURL 回收的运行时证据缺失，建议在具备运行环境时由专项联调/E2E 补齐。
2. **导出端点缺独立品牌归属校验（纵深防御建议）**：当前依赖全局 `BrandAccessMiddleware` 覆盖 query `brand_id`，隔离有效且有测试；可评估在端点内显式 `require_brand_access` 作为防御纵深。属后端改动，本轮按授权不实施，单独立项。
3. **前端无单测框架**：`parseContentDisposition` 等纯函数适合补单元测试，但需先引入测试基建，超出本轮范围，建议后续统一规划。
4. **T1 遗留项仍开放**：本地 `frontend/.env.local` 历史 `NEXT_PUBLIC_API_KEY` 条目清理与后端 API Key 轮换属独立审批任务，本轮未触碰。
5. 公开注册策略、Super Admin bootstrap 仍按 T1 记录维持原状，本轮不涉及。

---

## 8. 最终结论

- **验收结论：PASS。** 满足 T3 全部硬性要求：报告导出统一经 JWT 鉴权客户端、JSON 与 Blob 共享认证/刷新/重试、无静态 Key 与 X-API-Key 回退、无 URL 凭证、非 2xx 不下载、文件名安全解析、临时 URL 释放、防并发、错误可见；后端与权限/隔离零改动且 184 回归全过。
- 是否满足 T3 验收条件：**满足**。
- 是否可进入下一阶段：**可以**，无阻塞。
- 阻塞问题：**无**。
- 是否建议合并 T1 + T3 变更：**建议在你正式审批后，将 T1 与 T3 作为同一安全主题（前端密钥治理 + 导出鉴权）一起评审/提交**；二者均在同一分支、均未提交，且 T3 建立在 T1 的 JWT-only 基础之上。是否 `git add/commit/push/开 PR` 完全等待你的明确授权；在此之前不执行任何 Git 写操作。
