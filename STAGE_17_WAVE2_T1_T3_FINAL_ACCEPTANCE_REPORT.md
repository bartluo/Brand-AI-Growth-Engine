# Stage 17 · Wave 2 — T1 + T3 联合最终验收报告

- 报告生成时间：2026-12-03（Asia/Shanghai）
- 验收性质：**只读**联合验收与 Git 收尾准备；本轮未执行任何 Git 写操作、未修改任何业务/测试/CI/配置文件
- 验收依据：当前实际 Git 状态、当前实际源码、本轮重新执行的测试/构建/扫描结果、既有实施报告（不直接采信历史结论）
- 关联提交：T1 `11dc8eb`、T3 `4493b38`、合并提交 `86ed99c`（PR #3，已合并到 master）

---

## 1. 验收范围

对 Stage 17 Wave 2 两项前端安全改造做联合最终验收：

- **T1 Secret Governance**：移除前端静态 API Key（`NEXT_PUBLIC_API_KEY` 读取与无 JWT 时的 `X-API-Key` 兜底），浏览器端统一 JWT Bearer；清除登录页默认管理员账号密码；清理前端构建/文档中的静态 Key 注入。
- **T3 Report Export Authentication**：报告导出（Markdown / CSV / JSON）改为经统一认证 Blob 客户端携带 JWT 下载，删除硬编码后端地址与原生无凭证 `<a>` 下载。

明确不在范围（本轮只登记不处理）：公开注册策略、Super Admin bootstrap、API Key 轮换、`.env.local` 旧条目清理、后端导出端点级品牌归属二次校验、前端单测基础设施。

---

## 2. Git 基线与当前状态（实际命令核实）

### 2.1 基线

| 项 | 值 | 核实方式 |
|---|---|---|
| Stage 16.1.1 基线 Tag | `STAGE_16_1_1_ACCEPTED_BASELINE`（annotated，tag 对象 `d801aaa`） | `git tag --points-at fcf4da4` |
| 基线提交 | `fcf4da4895fbfca6965e3109a84f26ff37b6908c` | tag 解引用一致 |
| Wave 2 起点 HEAD | `d3a11a70a59fa5710bb508dbb61de8ea411b42f7` | `git rev-parse d3a11a7`，是当前 HEAD 的祖先 |

### 2.2 当前实际状态（与任务书历史假设的差异说明）

> **重要差异（预期内、非异常）**：任务书假设当前位于特性分支 `stage17/wave2-t1-secret-governance` 且改动尚未提交。实际在本次验收前，用户已另行授权将 T1/T3 通过 PR #3 以 **merge commit** 合并，并删除了特性分支。因此当前实际状态如下，本报告以实际为准。

| 项 | 实际值 |
|---|---|
| 当前分支 | `master`（本地仅 master；特性分支本地与远程均已删除） |
| 当前 HEAD | `86ed99c8cecb817f46d4ed7eb6251e5f211a8f9b`（PR #3 merge commit） |
| 与 origin 关系 | 本地 `master` 与 `origin/master` 指向同一提交，无 ahead/behind |
| 提交图 | `86ed99c`（merge）合并 `4493b38`（T3）与 `11dc8eb`（T1），父为 `d3a11a7` |
| 暂存区 | 空（`git diff --cached` 无内容） |
| 已跟踪工作区改动 | 无（`git diff` 为空，`git diff --check` 退出码 0） |
| 未跟踪项 | 8 项：7 份 `STAGE17_*.md` 文档 + `backend/scripts/`（均为历史保留，未纳入任何提交） |
| 远程仓库 | origin = `git@github.com:bartluo/Brand-AI-Growth-Engine.git`（SSH），唯一远程分支 master |
| 意外分支/提交/文件 | 未发现 |

### 2.3 Wave 2 变更集（`git diff d3a11a7..HEAD`）

- 已修改跟踪文件 7 个（与任务书预期完全一致）：`DEPLOYMENT.md`、`README.md`、`SECURITY.md`、`frontend/Dockerfile`、`frontend/src/app/login/page.tsx`、`frontend/src/app/reports/page.tsx`、`frontend/src/lib/api.ts`
- 新增文件 2 个：`STAGE_17_WAVE2_T1_SECRET_GOVERNANCE_IMPLEMENTATION_REPORT.md`、`STAGE_17_WAVE2_T3_REPORT_EXPORT_AUTH_IMPLEMENTATION_REPORT.md`
- 合计 9 文件，+551 / −28
- `.github/`、`backend/`、Alembic 迁移、`docker-compose*.yml` 在该范围内 **零命中**（边界未被突破）

### 2.4 敏感文件 Git 检查（仅查存在性/跟踪性，未读取内容）

| 文件 | 磁盘存在 | 是否被 Git 跟踪 | 是否被 ignore | 是否进入 Wave2 diff |
|---|---|---|---|---|
| 根 `.env` | 是 | 否 | 是 | 否 |
| `frontend/.env.local` | 是 | 否 | 是 | 否 |
| `backend/scripts/verify_security_e.py` | 是 | 否（在未跟踪的 `backend/scripts/` 内） | — | 否 |

其他受保护项 `backups/restore_test.sql`、`.trae-html-share-packages/`、`stage14-full-inspection/` 均未被 Git 跟踪。全程未打印任何密钥/口令内容。

---

## 3. T1 实施结果（基于当前源码复核）

| 要求 | 结论 | 证据 |
|---|---|---|
| 删除 `NEXT_PUBLIC_API_KEY` 读取 | 满足 | `frontend/src` 与整个 `frontend`（除 node_modules）grep 零命中 |
| 删除浏览器端 `X-API-Key` 兜底 | 满足 | `X-API-Key`/`x-api-key` 前端源码零命中；`authedFetch` headers 仅注入 `Authorization: Bearer` |
| 统一 JWT Bearer | 满足 | `api.ts` 中 `...(token ? { Authorization: \`Bearer ${token}\` } : {})` |
| 保留主动刷新 | 满足 | `shouldProactiveRefresh()`（到期前 5 分钟）+ 单飞 `refreshPromise` |
| 保留 401 被动刷新与重试 | 满足 | 401 且非 auth 路径且有 token 时，单飞刷新后带新 token 重试一次；仍失败则清 auth 跳登录 |
| 登录页默认账号密码清空 | 满足 | `login/page.tsx` 用户名/密码均 `useState("")`，无硬编码 |
| Dockerfile 移除前端 Key ARG/ENV | 满足 | 仅保留 `NEXT_PUBLIC_API_BASE` 的 ARG/ENV |
| 后端 `X-API-Key` 能力保持 | 满足 | 后端代码零改动；`backend/` 在 Wave2 diff 零命中，后端测试 184 全过 |

---

## 4. T3 实施结果（基于当前源码复核）

| 要求 | 结论 | 证据 |
|---|---|---|
| 共享认证传输层，不复制刷新逻辑 | 满足 | 内部 `authedFetch` 统一 JWT 注入/主动刷新/401 单飞重试；`apiFetch`(JSON) 与 `apiFetchBlob` 均为其薄封装 |
| Blob 下载携带 JWT | 满足 | `apiFetchBlob` 经 `authedFetch` 发请求，凭证只走 Authorization 头，无 URL query token |
| 非 2xx 不被当文件下载 | 满足 | 先 `resp.ok` 判断，非 2xx 读取 JSON/文本 detail 抛 Error，不调用 `blob()`；401 仍走统一刷新/跳登录 |
| Content-Disposition 解析 | 满足 | `parseContentDisposition`：`filename*`（RFC 5987，UTF-8 解码）优先，回退 `filename`；`sanitizeFilename` 去路径分隔符/控制字符/设备名；失败用按格式默认名（`report.md/.csv/.json`） |
| ObjectURL 生命周期 | 满足 | `reports/page.tsx` 在 `finally` 中 `revokeObjectURL`，并移除临时 `<a>` DOM |
| 防重复点击并发 | 满足 | 每格式独立 `exporting` state，按钮 `disabled={!!exporting}`，finally 复位 |
| 删除硬编码后端地址 | 满足 | reports 页改用 `apiFetchBlob(path)`，相对路径走共享 BASE；该页无 `127.0.0.1:8000` |
| 三种格式与错误提示 | 满足 | Markdown/CSV/JSON 三按钮；失败置 `exportError`，`role="alert"` 展示 |
| 不影响报表其他功能 | 满足 | 生成/查询逻辑未改；tsc/build/后端回归通过 |

**关于无限刷新循环/竞争**：401 重试仅一次且依赖当前 token 存在；刷新通过模块级 `refreshPromise` 单飞，并发请求共享同一次刷新，不存在多请求各自刷新的竞争；`cache: "no-store"` 保持；FormData 时不覆盖 Content-Type，headers 合并顺序正确（外部 init.headers 最后合并）。

---

## 5. 七个文件逐项审查结果

| 文件 | 审查结论 |
|---|---|
| `frontend/src/lib/api.ts` | 通过。无静态 Key、无 X-API-Key；JWT/刷新/单飞/401 处理完整；JSON 与 Blob 共享认证；Blob 非 2xx 抛错；文件名解析与净化健全 |
| `frontend/src/app/reports/page.tsx` | 通过。按钮式安全下载、三格式、loading/禁用、错误提示、ObjectURL 释放；无硬编码地址 |
| `frontend/src/app/login/page.tsx` | 通过。用户名/密码初始空字符串；提交/校验/错误/跳转逻辑保留；不影响密码管理器（仍为受控 input + name 属性） |
| `frontend/Dockerfile` | 通过。移除 `NEXT_PUBLIC_API_KEY` ARG/ENV，未引入新公开变量；其余构建参数正常 |
| `README.md` | 通过。明确"浏览器端不内置静态 API Key、登录后 JWT Bearer、X-API-Key 仅服务端"；保留后端 `API_KEYS/REQUIRE_API_KEY` 说明，无矛盾 |
| `DEPLOYMENT.md` | 通过。生产变量示例已删前端 Key，保留 `NEXT_PUBLIC_API_BASE`；后端密钥占位说明保留 |
| `SECURITY.md` | 通过。R06 标记 RESOLVED 并注明遗留 `.env.local` 旧条目待独立轮换；与实际代码一致 |

文档中残留的 `X-API-Key` 字样均位于后端服务端鉴权说明或 Stage17 历史/设计文档（未跟踪），属合法留痕，非前端静态 Key 指引。

---

## 6. 安全扫描结果

### 6.1 前端源码（`frontend/src`，已排除 node_modules）

| 模式 | 命中 |
|---|---|
| `NEXT_PUBLIC_API_KEY` | 0 |
| `X-API-Key` / `x-api-key` | 0 |
| `Admin@2026` / `Admin@2026!Secure` | 0 |
| `api_key` | 0 |
| `127.0.0.1:8000` / `localhost:8000` | 仅 2 处，均为 `NEXT_PUBLIC_API_BASE` 的本地兜底（`api.ts:4`、`auth.ts:106`），集中式 BASE 配置、可被环境变量覆盖，**非导出硬编码，属预期** |

### 6.2 生产构建产物（本轮重新 `npm run build` 后的 `.next`）

| 模式 | 命中 |
|---|---|
| `NEXT_PUBLIC_API_KEY` / `X-API-Key` / `x-api-key` / `Admin@2026` | 0 |
| `apiFetchBlob` / `createObjectURL` / `revokeObjectURL`（正向对照，证明新逻辑已打包） | 8（polyfill + reports server/client chunk） |

> 早前会话中 `bage_[A-Za-z0-9]+` 的命中已核实为 JWT Cookie 名 `bage_access` 的正则误匹配，非静态 API Key；本轮按任务指定的四个禁用模式扫描为 0。

### 6.3 后端认证兼容性

- 后端目录在 Wave2 diff 中零改动；`app/auth/middleware.py`（API Key/JWT）、RBAC、`BrandAccessMiddleware` 未变。
- 导出端点 `GET /api/v1/reports/export` 仍由 `require_permission("report.export")` 守卫；查询参数全部 pattern 白名单校验；响应 media_type 与 `Content-Disposition: attachment` 保持；CSV 仍 `utf-8-sig`（带 BOM）。
- 后端 184 项测试全过，证明服务端 `X-API-Key`、JWT、权限与租户隔离未被前端改造破坏。

---

## 7. 后端测试结果（本轮实际重跑）

- 命令：`pytest -q --junitxml`（venv python，cwd=backend，连接测试 PG 5434 / Redis 6380）
- JUnit 解析：**tests=184，failures=0，errors=0，skipped=0**，耗时约 19.9s，退出码 0
- 与 Stage 16.1.1 基线 184 一致，无回归；未删除/跳过/弱化任何测试；临时 junit 文件已删除，未产生新未跟踪文件

---

## 8. TypeScript 检查结果

- 命令：`npx tsc --noEmit`（cwd=frontend，node v22）
- 结果：**退出码 0，0 errors**

---

## 9. Next.js 生产构建结果

- 命令：`npm run build`
- 结果：**退出码 0，构建成功**；静态生成 **22/22**；路由表含 `/reports`、`/login`、`/register` 等；Middleware 34.5 kB；无本轮相关报错/告警

---

## 10. CI 状态（只读核实）

- 配置文件 `.github/workflows/ci.yml` 在 Wave2 diff 中**零改动**。
- 三个 Job：Backend Tests / Database Migrations / Frontend Checks；服务容器 pgvector:pg16 + redis:7。
- 全部第三方 action 固定 commit SHA（checkout v5、setup-python v6、setup-node v5、upload-artifact v6，均 node24）。
- 顶层 `permissions: contents: read` 保持；全文件无 `secrets.*` 引用（仅运行期临时 CI 数据库口令，非生产密钥）。
- 远程最近运行（`gh run list` 实测）：
  - master push `86ed99c`（PR #3 合并）：**success**
  - PR #3 pull_request（`4493b38`）：success
  - 特性分支 push（`4493b38`）：success
- 远程 CI 状态**已核实**，非"未核实"。

---

## 11. 遗留风险清单（只登记，不在本轮处理）

| # | 事项 | 事实 | 建议处理方式 |
|---|---|---|---|
| L1 | `frontend/.env.local` 可能残留旧 `NEXT_PUBLIC_API_KEY` | 未读取内容；该文件已 ignore、不进 bundle 的前提是代码不再引用（已满足），但本地旧条目仍属敏感面 | 独立的密钥轮换/清理任务，经审批后处理 |
| L2 | 后端 API Key 轮换 | 本轮明确禁止轮换 | 独立任务，另行审批 |
| L3 | 浏览器真实登录 + Token 刷新 E2E | 当前环境无运行服务，未做运行时验证 | 后续补 E2E（见第 12 节 P2） |
| L4 | 真实三格式文件下载 E2E | 同上，仅完成代码级与构建级验证 | 后续补 E2E |
| L5 | 导出端点级品牌归属二次校验 | `/reports/export` 端点内无独立归属断言，现由全局 `BrandAccessMiddleware`（含 query `brand_id` 提取）覆盖且有测试 | 后端纵深防御增强项，独立立项 |
| L6 | 前端单元测试基础设施 | 前端无测试框架，Blob/文件名解析等纯函数缺单测 | 后续工程改进（引入 Vitest 等） |
| L7 | 公开注册策略 | 本轮不改 | 独立安全决策 |
| L8 | Super Admin 初始化机制 | 本轮不改 | 独立设计 |
| L9 | `NEXT_PUBLIC_API_BASE` 生产配置 | 代码保留本地兜底；生产须经环境变量/反向代理设为同源或正式 API 域名 | 部署核查项，文档已说明，不改全局配置 |

---

## 12. P0 / P1 / P2 风险分级

**P0（阻止验收/发布）：无。**
依据：所有必要验收项（后端 184、tsc 0、build 成功、源码与产物静态扫描 0 命中、边界零改动、CI 全绿、敏感文件未跟踪未泄露）均通过；未发现可利用的静态密钥泄露或鉴权绕过。

**P1（重要、需后续处理）：无强制项。** 以下为应计划处理但不阻断本次验收者：
- L1 本地 `.env.local` 旧条目 + L2 后端 Key 轮换：静态 Key 已不被代码引用、不进 bundle，实际暴露面已消除；但密钥生命周期管理仍应通过独立轮换闭环。判 P1 偏保守，依据是"密钥可能仍以明文留存于本地文件"，但其已不在运行链路。

**P2（一般改进项）：**
- L3/L4 浏览器运行时 E2E 缺失：当前证据链为代码审查 + 自动化回归 + 静态扫描 + 构建产物核验，覆盖逻辑正确性但未覆盖真实浏览器行为；不阻断，但发布前建议补。
- L5 端点级品牌归属二次校验：已有全局中间件 + 测试覆盖，属纵深防御而非现存漏洞。
- L6 前端单测基础设施、L9 生产 BASE 配置核查：工程/部署改进。
- L7/L8：范围外独立决策。

---

## 13. Git 提交方案（仅计划，不执行）

### 13.1 实际状态前置说明

T1/T3 **已经**在用户事先授权下完成提交、推送、PR #3 评审、merge-commit 合并与分支清理（见第 2 节）。当前 master 已含全部改动，工作区无待提交的已跟踪变更。因此**当前不存在需要再执行的提交动作**；以下方案作为对"本应如何组织提交"的归档说明与审计依据。

### 13.2 方案对比（归档）

- **方案 A（联合单提交）**：7 个跟踪文件作为一个安全改造提交。优点是简单；缺点是 T1 与 T3 是两个独立可验收主题，混合不利于回溯与回滚。
- **方案 B（两个逻辑提交，实际采用）**：
  1. T1 `security(frontend): remove static API key and hardcoded login credentials (Stage17 Wave2 T1)` —— 6 文件（api.ts 的 T1 版本、login、Dockerfile、README、DEPLOYMENT、SECURITY）+ T1 报告。
  2. T3 `fix(frontend): send JWT on report export downloads via shared blob client (Stage17 Wave2 T3)` —— 在 T1 之上叠加 api.ts（`authedFetch`/`apiFetchBlob`）、reports 页 + T3 报告。
  - 共用文件 `api.ts` 的拆分通过"暂存 T1 版→提交→还原 T3 版→提交"完成，未使用 stash/reset，未制造语义不完整的中间提交；最终两提交均可独立编译（T1 提交本身 tsc/build 通过）。
  - **实际历史与方案 B 完全一致**，并以 `--merge`（非 squash/rebase）保留两个提交，merge commit `86ed99c`。

### 13.3 明确禁止提交的文件（持续有效）

- 根 `.env`、`frontend/.env.local`、`backend/scripts/verify_security_e.py`（未跟踪 + ignore，禁止 `git add`）。
- 7 份未跟踪 `STAGE17_*.md` 与 `backend/scripts/`：属历史/设计资产，是否纳入版本库需用户单独决策，默认保持未跟踪、不清理。
- `backups/restore_test.sql`、`.trae-html-share-packages/`、`stage14-full-inspection/`：未跟踪，保持原状。

### 13.4 分支/PR 建议（归档）

- 特性分支已合并并删除，无需保留；master 为唯一长期分支，现状健康。
- PR #3 已合并且 CI 全绿，无需新建 PR。
- 合并前验收证据已齐备并实际通过：后端 184、tsc 0、build 22 路由、静态扫描 0、CI 三 Job success。

---

## 14. 最终验收结论

**结论：PASS WITH FOLLOW-UP**

- 核心实施（T1、T3）全部通过联合验收，无 P0 阻断、无强制 P1；后端/数据库/CI/Compose/RBAC/Secrets 边界零改动；证据均为本轮重新实测，未引用历史结果代替。
- 给 WITH FOLLOW-UP 而非纯 PASS 的唯一原因：浏览器运行时 E2E（真实登录、刷新轮换、三格式真实下载、ObjectURL 内存回收）当前环境无法执行，属未验证项而非失败项；另有密钥轮换/本地旧条目清理等独立后续事项。
- 三类证据边界如实区分：
  - 代码审查：**通过**
  - 自动化回归（pytest 184 / tsc / next build）：**通过**
  - 静态安全扫描（源码 + `.next` 产物）：**通过，禁用模式 0 命中**
  - 浏览器运行时 E2E：**未验证（环境不具备），不声称通过**

### 分项判定

| 判定项 | 结论 |
|---|---|
| T1 是否通过 | 通过 |
| T3 是否通过 | 通过 |
| T1+T3 是否可联合验收 | 可以 |
| 是否具备进入 Git 提交阶段的条件 | 代码实际已完成提交并合并到 master；当前无待提交改动，仅余未跟踪历史资产（按禁令保持） |
| 是否存在阻止发布的问题 | 无 P0；建议在正式发布前补浏览器 E2E 并规划密钥轮换（不阻断本次验收） |

> 本报告生成为新增未跟踪文件，未执行任何 `git add/commit/push/merge/reset/clean/stash/restore/checkout`，未删除或创建分支，未修改 Tag/远程/Secrets。完成后停止，等待用户审阅并明确授权下一步 Git 操作。
