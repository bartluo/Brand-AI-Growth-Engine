# Stage 17 · Wave 2 · T1 — Secret Governance 前端密钥治理实施报告

- 项目：Brand AI Growth Engine（BA-GE，FastAPI + Next.js）
- 任务编号：Stage 17 · Wave 2 · T1（T1-A 移除前端静态 API Key；T1-B 清除登录页默认账号密码）
- 实施分支：`stage17/wave2-t1-secret-governance`
- 基线标签：`STAGE_16_1_1_ACCEPTED_BASELINE`（指向 `fcf4da4`，未改动）
- 报告日期：2026-12-01
- Git 写操作：本轮 **零提交、零推送、零标签变更、零分支合并/删除**；所有改动保持 **未提交（working tree）** 状态

---

## 1. 执行摘要

- 本轮两个子目标 **均已完成**：
  - **T1-A**：删除前端对 `NEXT_PUBLIC_API_KEY` 的读取，删除无 JWT 时自动注入 `X-API-Key` 的 fallback；浏览器端业务请求统一走现有 JWT `Authorization: Bearer`（含主动刷新与 401 被动刷新重试）。
  - **T1-B**：登录页用户名、密码初始值均改为空字符串，移除硬编码管理员账号与默认密码；并排查确认无其他登录/注册组件预填凭据。
- 最终结论：**PASS**。
- 后端 API Key 鉴权能力（`X-API-Key` 中间件、校验、权限策略）**零改动、保持原状**；本地敏感文件（根 `.env`、`frontend/.env.local`、`backend/scripts/verify_security_e.py`）**未读取密钥值、未修改、未进入变更**。
- 发现的额外安全风险（仅登记，不在本轮实施）：
  1. 本地 `frontend/.env.local` 可能仍残留历史 `NEXT_PUBLIC_API_KEY` 条目——它已不再被任何前端代码读取，也不会进入构建产物，但需在独立的 **密钥轮换任务** 中清理并轮换对应后端 Key。
  2. 公开注册策略、Super Admin bootstrap 等任务书明确排除项，见第 6 节。

---

## 2. Git 状态

| 项 | 值 |
|---|---|
| 开始时所在分支 | `master` |
| 实施分支 | `stage17/wave2-t1-secret-governance`（新建，基于 master，未覆盖任何已存在分支） |
| 开始时 HEAD | `d3a11a70a59fa5710bb508dbb61de8ea411b42f7` |
| 结束时 HEAD | `d3a11a70a59fa5710bb508dbb61de8ea411b42f7`（未提交任何 commit，HEAD 不变） |
| 基线 tag | `STAGE_16_1_1_ACCEPTED_BASELINE` 仍指向 `fcf4da4`，未移动 |
| 远程 | origin = `git@github.com:bartluo/Brand-AI-Growth-Engine.git`，本轮无任何远程交互 |
| 提交/推送/标签/合并/删分支 | **均未执行** |

### 2.1 工作区原有未跟踪文件（已全部保留，未清理、未覆盖）

实施前工作区即存在以下未跟踪项，本轮全程未删除、未 `git add`、未 `git clean/reset/restore/checkout`：

- `STAGE_17_CURRENT_STATE_DISCOVERY_REPORT.md`
- `STAGE_17_GIT_BASELINE_PROTECTION_REVIEW.md`
- `STAGE_17_ROADMAP.md`
- `STAGE_17_T1_SECRET_GOVERNANCE_DESIGN_REVIEW.md`
- `STAGE_17_T2_CI_DESIGN_REVIEW.md`
- `STAGE_17_T3_REPORT_EXPORT_AUTH_DESIGN_REVIEW.md`
- `STAGE_17_WAVE1_IMPLEMENTATION_PLAN.md`
- `backend/scripts/`（含未跟踪工具脚本，受保护，未改动）

### 2.2 受保护敏感文件（确认未触碰）

- 根目录 `.env`：未读取密钥值、未修改、未出现在 `git diff`。
- `frontend/.env.local`：未读取密钥值、未修改；`git status` 中仍为未跟踪状态，未进入变更。
- `backend/scripts/verify_security_e.py`：未读取密钥值、未修改、未提交。

### 2.3 当前 `git status --short`（结束态）

已跟踪修改（6 个，均为本轮授权范围）：

```text
 M DEPLOYMENT.md
 M README.md
 M SECURITY.md
 M frontend/Dockerfile
 M frontend/src/app/login/page.tsx
 M frontend/src/lib/api.ts
```

未跟踪项：上述 7 份 `STAGE17_*.md` 与 `backend/scripts/`，以及本报告文件（新增、未跟踪、未提交）。

`git diff --check` 退出码 **0**（仅 autocrlf 的 LF→CRLF 提示，属 Windows 环境噪声，无空白错误）。

---

## 3. 文件修改清单

`git diff --stat`：**6 files changed, 5 insertions(+), 10 deletions(-)**。无数据库迁移、无后端业务/权限代码、无 CI 工作流、无 Docker 生产编排架构改动。

### 3.1 `frontend/src/lib/api.ts`（T1-A 核心）

- 修改原因：消除浏览器端静态 API Key 注入面。
- 修改内容：
  1. 删除 `const API_KEY = process.env.NEXT_PUBLIC_API_KEY || "";`。
  2. 删除请求头中的 fallback 展开 `...(!token && API_KEY ? { "X-API-Key": API_KEY } : {})`。
  3. 顶部注释更新为“浏览器端仅使用 JWT Bearer，不内置静态 API Key”。
  4. 保留 `const BASE = process.env.NEXT_PUBLIC_API_BASE || "http://127.0.0.1:8000";`（API 基础地址配置不变）。
- 明确保留（未改动）：
  - `AUTH_PATHS` 认证端点白名单；
  - `refreshPromise` 单飞、`doRefresh()` 刷新、`shouldProactiveRefresh()`（过期前 5 分钟主动刷新）；
  - 401 被动刷新一次后重试、彻底失效则 `clearAuth()` 并跳转 `/login?next=...`；
  - `Content-Type`（FormData 时省略）、外部 `init.headers` 合并、204/非 JSON/错误消息处理、请求与响应数据结构。
- 安全影响：浏览器 bundle 不再可能包含静态 API Key；未登录请求不再携带任何静态凭证，受保护接口按后端既有逻辑返回 401；JWT 注入与刷新链路保持完整。

### 3.2 `frontend/src/app/login/page.tsx`（T1-B）

- 修改原因：移除硬编码默认管理员凭据，避免凭据随源码与 bundle 泄露。
- 修改内容：
  - `const [username, setUsername] = useState("")`（原为预填管理员用户名）。
  - `const [password, setPassword] = useState("")`（原为预填默认密码，已彻底移除，密码值不再出现在源码任何位置）。
- 明确保留：表单提交、登录验证调用、`error` 错误提示、`loading` 态、登录成功后 `next` 跳转逻辑；未改动输入框 `name`/`autoComplete`，浏览器密码管理器行为不受影响。
- 安全影响：源码与构建产物中不再存在默认管理员用户名或密码；用户仍可手动输入并正常登录。

### 3.3 `frontend/Dockerfile`

- 修改原因：移除前端构建期的静态 Key 注入通道。
- 修改内容：删除 builder 阶段 `ARG NEXT_PUBLIC_API_KEY=""` 与 `ENV NEXT_PUBLIC_API_KEY=$NEXT_PUBLIC_API_KEY` 两行。
- 明确保留：`ARG/ENV NEXT_PUBLIC_API_BASE` 与 `RUN npm run build`；runner 阶段与启动命令不变。
- 安全影响：生产构建不再具备把静态 API Key 编译进前端产物的入口；后端地址注入能力保持不变。

### 3.4 `DEPLOYMENT.md`（跟踪文档）

- 修改原因：部署文档不得再指导配置前端静态 Key。
- 修改内容：生产环境变量示例块删除 `NEXT_PUBLIC_API_KEY=...` 一行；保留 `NEXT_PUBLIC_API_BASE=...` 以及后端 `API_KEYS` / `REQUIRE_API_KEY` 说明。
- 安全影响：部署指引与代码实际鉴权方式一致，避免运维误把后端密钥下发到浏览器构建。

### 3.5 `README.md`（跟踪文档）

- 修改原因：纠正鉴权架构描述。
- 修改内容：将“前端通过 `frontend/.env.local` 的 `NEXT_PUBLIC_API_KEY` 注入”改为“浏览器端前端不内置静态 API Key，登录后统一使用 JWT `Authorization: Bearer` 鉴权（含自动刷新）；`X-API-Key` 仅保留给受控的服务端客户端”。后端 `REQUIRE_API_KEY` / `API_KEYS` 段落保留。
- 安全影响：文档准确反映前端 JWT、后端服务端 Key 的边界。

### 3.6 `SECURITY.md`（跟踪文档）

- 修改原因：更新风险登记项 R06 的处置状态。
- 修改内容：R06“前端 API Key 泄露”由 MEDIUM 标记为 `~~MEDIUM~~ → RESOLVED（Stage17 Wave2 T1）`，缓解措施更新为“前端已删除读取与 fallback、统一 JWT、Dockerfile 移除构建 ARG/ENV、后端 X-API-Key 仅服务端使用”；剩余风险如实记录“本地 `.env.local` 旧条目留待独立轮换任务清理”。
- 安全影响：风险台账与实际整改一致，且未夸大（遗留本地条目仍登记为待办）。

### 3.7 排查后确认无需改动的位置

- `frontend/src/app/register/page.tsx`：表单初始值本就全部为空字符串，无预填。
- `frontend/next.config.mjs`：仅引用 `NEXT_PUBLIC_API_BASE`，无 API Key。
- `docker-compose.prod.yml`：frontend build args 仅透传 `NEXT_PUBLIC_API_BASE: ""`，无 Key。
- `docker-compose.yml`（dev）：无 frontend 相关密钥变量。
- 根 `.env.example`：仅含后端 `API_KEYS` / `REQUIRE_API_KEY`（合法服务端配置，保留），无 `NEXT_PUBLIC_API_KEY`。
- 未跟踪的 7 份 `STAGE17_*.md` 中出现的 `NEXT_PUBLIC_API_KEY` 字样：属历史/设计记录，按工作区保护原则保持原状，未修改。

---

## 4. 安全验证

| 验证项 | 结论 | 证据 |
|---|---|---|
| 前端静态 API Key 是否清除 | **是** | 前端源码树（排除 node_modules）grep `NEXT_PUBLIC_API_KEY` = 0 命中；`api.ts` 已无 `process.env.NEXT_PUBLIC_API_KEY` 读取；Dockerfile 构建 ARG/ENV 已删 |
| 前端是否还自动添加 `X-API-Key` | **否** | 前端源码树 grep `X-API-Key` / `x-api-key` = 0 命中；headers 仅含 Content-Type、`Authorization: Bearer`、外部传入 headers |
| JWT Bearer 鉴权是否正常 | **代码级保留、后端回归通过；浏览器端到端未运行（见 5.4）** | `apiFetch` 的 token 注入、主动刷新、401 被动刷新重试、单飞、跳登录逻辑完整；后端 184 测试全过 |
| 登录默认账号密码是否清除 | **是** | `login/page.tsx` 第 13–14 行均为 `useState("")`；前端树 grep `Admin@2026` = 0；无硬编码管理员用户名 |
| 其他登录/注册组件是否预填 | **无** | `register/page.tsx` 初始值本就为空；全前端未发现其他预填凭据点 |
| 后端 API Key 是否保持原状 | **是，零改动** | `backend/app/auth/middleware.py` 及 3 个后端测试仍含合法 `X-API-Key` 逻辑；这些文件均不在 `git diff` 中；后端测试全过 |
| 本地敏感文件是否保持原状 | **是** | 根 `.env`、`frontend/.env.local`、`backend/scripts/verify_security_e.py` 均未出现在 diff，未读取/输出任何真实密钥值 |
| 是否通过 URL query 传递 Key/JWT | **否** | `apiFetch` 凭证仅经 Authorization 头注入，URL 仅拼接 `BASE + path`，无 query 密钥 |
| 其他风险 | 见第 6 节 | 本地 `.env.local` 历史条目、公开注册、Super Admin bootstrap 等仅登记 |

---

## 5. 测试结果

### 5.1 前端 TypeScript 静态检查

- 命令（cwd=`frontend`，Node v22.22.2 / npm 10.9.7）：`npx tsc --noEmit`
- 结果：**退出码 0，0 TypeScript errors**。

### 5.2 前端生产构建

- 命令：`npm run build`
- 结果：**退出码 0，构建成功**；产出含 Middleware 与 `/login`、`/register`、`/reports` 等路由，无因本次修改产生的错误。

### 5.3 后端回归测试

- 基线：184 passed。
- 命令（cwd=`backend`，解释器 `.venv\Scripts\python.exe`，真连 PG 5434 + Redis 6380）：`pytest`，以 `--junitxml` 汇总后解析。
- 结果：**tests=184，failures=0，errors=0，skipped=0**；与基线一致，无回归。未删除、跳过或弱化任何测试；本轮未新增后端测试，故数量维持 184。临时 junit xml 已删除。

### 5.4 JWT 鉴权验证（如实标注运行边界）

- 已验证（静态 + 后端回归）：
  - 登录后请求头注入 `Authorization: Bearer <token>` 的代码路径保留；
  - 未登录（无 token）时不再带任何凭证，受保护接口由后端既有逻辑拒绝（后端鉴权测试在 184 内通过）；
  - token 过期主动刷新、401 被动刷新重试与单飞逻辑代码完整、未被改动；
  - 权限与租户隔离相关后端测试随 184 全过，无回归。
- **未运行项（诚实声明，不虚构 PASS）**：当前环境未启动真实前后端服务与浏览器，**未执行真实浏览器端到端登录、Bearer 注入抓包、刷新令牌轮换的运行时验证**。该项建议在具备运行环境时由 T3 或专项联调补充；静态分析与后端测试已覆盖逻辑正确性，但不等同于运行时 E2E 结论。

### 5.5 密钥 / 凭据泄露扫描

- 前端源码（排除 node_modules）：`NEXT_PUBLIC_API_KEY`=0、`X-API-Key`/`x-api-key`=0、`Admin@2026`=0。
- 构建产物 `frontend/.next`（扫描 `.js/.html/.json`）：`NEXT_PUBLIC_API_KEY` 文件命中=0、`X-API-Key`=0、`Admin@2026`=0。
- 说明：早前以宽松正则 `bage_[A-Za-z0-9]+` 扫描 `.next` 出现的命中，经源码定位确认全部是 JWT **Cookie 名 `bage_access`**（`middleware.ts` / `auth.ts` / `layout.tsx`），属正则误匹配，**非静态 API Key**。
- 跟踪文件中唯一保留的 `NEXT_PUBLIC_API_KEY` 字样位于 `SECURITY.md` R06 整改历史记录，属正当文档留痕，不是代码读取。
- 后端 `X-API-Key` 命中位于 `app/auth/middleware.py` 与后端测试，属合法服务端用途，不计为前端泄露。
- 全程未输出任何真实密钥值。

### 5.6 Git diff 检查

- `git diff --check`：退出码 **0**，无空白错误（仅 LF/CRLF 提示）。
- `git diff --stat`：6 文件，5 增 10 删，改动文件与授权范围完全一致。
- 确认：无敏感文件进入变更；7 份 STAGE17 文档与 `backend/scripts/` 未丢失；无业务 API、后端鉴权、数据库迁移、CI 工作流、Docker 生产架构被修改；无测试被删除。

---

## 6. 未解决事项（仅登记，不在本轮实施）

1. **API Key 轮换（独立任务，需另行审批）**：本轮未生成、撤销、修改任何 Key/Secret/GitHub Secrets/数据库 Key。历史上曾下发到前端的后端 Key 应在专项任务中轮换。
2. **本地 `frontend/.env.local` 历史条目清理**：该文件可能仍保留 `NEXT_PUBLIC_API_KEY` 旧条目；当前已无代码读取、不进构建产物，风险已隔离，但需在轮换任务中删除条目并轮换对应后端 Key。本轮按禁令未读取/修改该文件。
3. **公开注册策略**：未关闭公开注册、未改 org_admin 注册流程、未新增 `ALLOW_PUBLIC_REGISTER`、未改用户注册权限或组织创建流程。如评估存在风险，另立设计。
4. **Super Admin bootstrap**：未新增初始化脚本、未改超管创建机制/权限/RBAC 矩阵。bootstrap 问题记录为独立设计事项。
5. **浏览器端到端鉴权运行时验证**：见 5.4，待具备运行环境补充。

---

## 7. 最终验收结论

- **验收结论：PASS。**
- T1-A 与 T1-B 的全部硬性要求均满足：前端零静态 API Key、零 `X-API-Key` fallback、零硬编码管理员凭据；JWT 注入与刷新机制完整保留；后端 API Key 能力与本地敏感文件保持原状；改动严格限定在授权的 6 个跟踪文件；前端 tsc/build 通过、后端 184 全过、泄露扫描干净。
- **是否可进入 Stage 17 Wave 2 T3：可以。** 无阻塞问题。
- 阻塞问题：**无**。
- 建议：进入 T3 前，先在方便时安排独立的 API Key 轮换与 `.env.local` 旧条目清理（不阻塞 T3）；并在具备运行环境时补做一次浏览器端到端登录/刷新验证。
- Git 状态提醒：本轮全部改动仍为 **未提交** 状态，已停在实施分支 `stage17/wave2-t1-secret-governance`。**在获得明确批准前，不执行 `git add` / `commit` / `push` / tag / 合并 / 删分支等任何写操作。**
