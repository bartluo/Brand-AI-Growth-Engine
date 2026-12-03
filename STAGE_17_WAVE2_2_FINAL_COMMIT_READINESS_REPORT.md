# Stage 17 Wave 2.2 — F-1 文档勘误与最终提交就绪审查报告

> 本报告为 Wave 2.2 提交前收尾产物，覆盖任务 A→E：只读环境复核、F-1 文档勘误、F-2 独立事项确认、提交前安全复核、精确 Git 入库范围。
> 全程仅使用 Git **只读**命令，未执行任何 add / commit / push / merge / rebase / reset / clean / stash / checkout / restore / switch / tag / branch 写操作。
> 报告全程脱敏，不含任何 token / 密码 / cookie / API Key 明文（测试常量仅以约定名指代，不复述其值）。

---

## 1. HEAD 与分支核实结果（任务 A，命令实测）

| 项 | 预期 | 实测 | 结论 |
|---|---|---|---|
| 当前分支 | `master` | `master` | 一致 |
| HEAD 完整 SHA | `86ed99c8cecb817f46d4ed7eb6251e5f211a8f9b` | `86ed99c8cecb817f46d4ed7eb6251e5f211a8f9b` | 一致 |
| 最新提交主题 | — | `Merge pull request #3 from bartluo/stage17/wave2-t1-secret-governance` | 与基线一致 |
| 最新提交作者 / 时间 | — | `bartluo` / `Thu Dec 3 10:34:55 2026 +0800` | 仅记录 |
| `git diff --check` | 退出 0、无空白错误 | 退出 **0**（仅 `LF will be replaced by CRLF` 工作区提示，非空白错误） | 通过 |
| 是否产生新 commit | 否 | 否 | 一致 |

**不可解释变化排查**：HEAD 未移动；已跟踪修改仍为同一对中间件文件；未跟踪项与基线分类一致（详见第 6/7 节）。未发现任何无法解释的工作区变化，**无需触发停止条件**。

---

## 2. F-1 修正前后对比（任务 B）

### 2.1 勘误根因（基于真实代码与原始证据）

- E2E 脚本 [browser_cors_real.py](file:///d:/Brand%20AI%20Growth%20Engine/e2e/browser_cors_real.py#L117-L123) 的 CDP 采集 sink 实际写入的字段名是 **`has_bearer`**（布尔，由请求头 `Authorization` 是否以 `bearer ` 开头推导）。
- 全脚本不存在名为 `hasAuth` 的字段；脚本断言亦使用 `has_bearer`：预检 `not o_req.get("has_bearer")`（[L245](file:///d:/Brand%20AI%20Growth%20Engine/e2e/browser_cors_real.py#L245)）、真实 GET `all(e["has_bearer"] ...)`（[L265](file:///d:/Brand%20AI%20Growth%20Engine/e2e/browser_cors_real.py#L264-L266)）。
- 字段语义：`has_bearer=false` = 请求**不包含** `Authorization: Bearer` 头；`has_bearer=true` = 请求**包含** `Authorization: Bearer` 头。
- 因此验收报告中旧写法 `hasAuth` 属**文档笔误**，原始 JSON 与脚本逻辑始终正确，非证据造假。

### 2.2 精确修正点（仅改动验收报告文字，共 2 处）

目标文件：[STAGE_17_WAVE2_2_CORS_PREFLIGHT_FIX_AND_REAL_EXPORT_E2E_REPORT.md](file:///d:/Brand%20AI%20Growth%20Engine/STAGE_17_WAVE2_2_CORS_PREFLIGHT_FIX_AND_REAL_EXPORT_E2E_REPORT.md)

**修正点 ① — 第 7 节（L120）**

- 修正前：
  `1. 浏览器发预检 OPTIONS，CDP 中 type="Other"、hasAuth=false、带 Origin ...`
- 修正后：
  `1. 浏览器发预检 OPTIONS，CDP 中 type="Other"、has_bearer=false（即不包含 Authorization 头）、带 Origin 与 Access-Control-Request-Method: GET；`

**修正点 ② — 第 9 节（L142）**

- 修正前：
  `- CDP 捕获预检 OPTIONS type=Other 200，hasAuth=true 断言为"无 Authorization"成立；`
  （问题：字段名不存在，且 "hasAuth=true 表示无 Authorization" 语义自相矛盾）
- 修正后：
  `- CDP 捕获预检 OPTIONS type=Other 200，其 has_bearer=false，即不包含 Authorization 头（字段 has_bearer 语义：true=含 Authorization: Bearer，false=不含）；随后真实 GET 为 has_bearer=true；`

### 2.3 修正约束遵守与验证

- 仅修改上述验收报告的两处文字；未修改原始 JSON、E2E 脚本、业务代码、测试代码；未覆盖或重生成整份报告，其他内容与结构保持原样。
- 修正后对该报告全文检索 `hasAuth`：**0 匹配**；`has_bearer` 共 4 处（L120、L132、L142、L144），语义自洽。
- 同检索在仓库其他 Markdown 中仍可见 `hasAuth` 字样，**全部位于 Evidence Audit 报告**（该报告的职责就是描述/登记 F-1 勘误本身），属正确的勘误记录，不在本次允许修改范围内，**保持不动**。
- 因该验收报告当前为未跟踪文件，`git diff` 不展示其变化；以上以"修正前/修正后"原文对比作为精确 diff 佐证。

---

## 3. F-2 独立事项说明（任务 C，仅确认不实施）

F-2：真实跨域环境下，前端 JavaScript 无法读取 `Content-Disposition`，因为当前 `CORSMiddleware` 未配置 `expose_headers`。

明确记录如下：

1. **历史 CORS 配置缺口**：`backend/app` 全量检索 `expose_headers` **无任何匹配**；[main.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/main.py#L80-L86) 的 `CORSMiddleware` 注册不含 `expose_headers`。该缺口在 Wave 2.2 之前即存在。
2. **非本次 Wave 2.2 新增回归**：本轮 `main.py` 的 diff 仅新增 `CorsErrorHeadersMiddleware` 的 import、一次外层注册与顺序注释，未改动 CORS 的 origins / methods / headers，也未新增/移除 `expose_headers`。
3. **当前默认下载文件名仍正确**：浏览器下载器自身可处理 `Content-Disposition: attachment`；前端在 JS 读不到该头时回退到内置默认文件名（report.md / report.csv / report.json），与后端文件名一致，真实三格式下载落盘已通过（见第 5 节 D2–D4）。
4. **真实跨域的 Content-Disposition JS 读取与解析尚未验证**：因缺 `Access-Control-Expose-Headers`，跨域 `headers.get("Content-Disposition")` 预期返回 `null`，该路径未做浏览器端验证。
5. **后续独立立项**：F-2 应作为独立任务处理（在 CORS 配置中按需 `expose_headers=["Content-Disposition"]` 并补真实跨域验证），不与本次预检修复耦合。
6. **不阻塞当前 Wave 2.2 修复入库**。

本任务**未修改** `main.py` 的 `expose_headers`、CORS origins、methods、headers，也**未修改**任何前端文件名解析逻辑。

---

## 4. BUG-1 / BUG-2 安全审查结论（任务 D，10 项只读复核）

运行时请求方向（外→内，经 [main.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/main.py#L79-L91) 注册顺序与启动实测确认）：
`CorsErrorHeaders → Auth → BrandAccess → Audit → RateLimit → CORS → SecurityHeaders → route`。

| # | 复核项 | 证据 | 结论 |
|---|---|---|---|
| 1 | BUG-1 严格限制 CORS 预检 | [`_is_cors_preflight`](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/middleware.py#L59-L73) 三条件**合取**：method==OPTIONS 且有 `Origin` 且有 `Access-Control-Request-Method`；仅在 BrandAccess 的 public 检查后、brand_id 提取前 `call_next` 透传 | 通过，未放宽 |
| 2 | 普通 OPTIONS 仍需认证 | 缺 Origin 或 ACRM 的 OPTIONS 不命中预检，继续走 strict 认证；历史用例 `test_cors05_..._no_acrm_still_401` 锁定 401 | 通过 |
| 3 | 真实 GET 仍需 JWT | CDP 证据：全部真实 GET `has_bearer=true`；未登录请求实测 401（W22-DENY-ANON） | 通过 |
| 4 | 跨品牌访问仍 403 | 后端日志 `brand_access_denied ... RBAC` + 真实 E2E W22-DENY-CROSS 403，零下载、不泄漏他牌数据 | 通过 |
| 5 | BUG-2 只对允许来源补 CORS 头 | [cors_error_headers.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/core/cors_error_headers.py#L30-L45) 仅当 `origin in settings.cors_origins` 且响应缺 ACAO/ACAC 时补头；非法 Origin fail-closed（实测 `evil.example` 无 ACAO/ACAC/Vary） | 通过，未扩大范围 |
| 6 | 无重复注册中间件 | `main.py` 中 7 个中间件各 `add_middleware` 一次，无重复；补头用 setdefault 语义，`Vary` 已含 origin 不重复追加 | 通过 |
| 7 | 无硬编码 Secret | 新增 `cors_error_headers.py` 检索 `secret/password/api_key/token/Bearer/sk-/cookie` **零匹配**；CORS 来源走 `settings.cors_origins`，无字面量密钥 | 通过 |
| 8 | 无 token/cookie/API Key 泄漏 | 真实 GET 仅走 `Authorization: Bearer`，`has_x_api_key=false`、URL 无 `token=`/`api_key=`；报告与日志只记录布尔位，不输出凭证值 | 通过 |
| 9 | 敏感文件未改 | `git status --short -- .env frontend/.env.local backend/scripts/verify_security_e.py` **无输出**；`.env` 类文件未纳入任何改动 | 通过 |
| 10 | API Key / RBAC / 权限配置未改 | 已跟踪 diff 仅触及 `middleware.py` 与 `main.py` 的预检透传/补头；`config.py`、RBAC、权限规则零改动；生产校验仍对 `*` origin fail-closed（[config.py L119](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/core/config.py#L119-L121)） | 通过 |

补充：测试文件中的口令常量 `PASSWORD` 与 4 个既有 Stage16 测试使用**同一测试约定值**，仅供测试库自助注册一次性账号，**非生产密钥、非硬编码生产 Secret**。

---

## 5. 测试结果及其证据来源（严格区分历史结果与本轮复核）

> **本轮（F-1 勘误 + 提交就绪审查）为只读复核，未重新运行任何测试。** 以下均为前序阶段的历史结果，证据文件均仍在工作区且未被修改；不得将其表述为本轮"重新通过"。

| 测试项 | 历史结果 | 证据来源（文件） | 性质 |
|---|---|---|---|
| 后端全量 pytest | **208** 通过，0 failure / 0 error / 0 skip（基线 184，纯增 24） | `e2e/artifacts/w22_backend_junit.xml`（24236 B，存在） | 历史阶段 E |
| 本 Wave 后端测试 | 24 个（CORS/AUTH/BRAND/BUG-2/单元锁） | `backend/tests/test_stage17_wave2_2_cors_preflight.py` | 历史阶段 C |
| TypeScript 检查 | `tsc --noEmit` 退出 0，0 error | `e2e/artifacts/next_build.log` 等 | 历史 |
| Next.js 生产构建 | 退出 0，静态页 22/22，无路由增减 | `e2e/artifacts/next_build.log` | 历史 |
| 真实浏览器 E2E | **4/4 PASS**（REAL-EXPORT、DENY-ANON、DENY-VIEWER、DENY-CROSS） | `e2e/artifacts/w22_cors_real_results.json`（3877 B） | 历史阶段 D，无 mock |

本轮独立复核动作（只读，非重跑）：核对 CDP 脚本真实字段为 `has_bearer`、确认 JSON 中 4 用例均 `PASS`、确认预检无凭证而真实 GET 带 Bearer、确认非法 Origin fail-closed 的代码路径成立。

---

## 6. 已跟踪修改文件（实测 `git diff --name-only`）

仅 2 个，均为允许的中间件相关业务文件：

| 文件 | diff 规模 | 内容 |
|---|---|---|
| [backend/app/auth/middleware.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/middleware.py) | +25 / -1（共 26 行变更） | 新增 `_is_cors_preflight` 三条件判定 + BrandAccess 预检透传 + 文档字符串 |
| [backend/app/main.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/main.py) | +11 / -4（共 15 行变更） | import 并在最外层注册 `CorsErrorHeadersMiddleware`、修正中间件顺序注释 |

合计 `36 insertions(+), 5 deletions(-)`。未触碰认证裁决、RBAC、品牌隔离、CORS 白名单或任何配置文件。

---

## 7. 未跟踪文件（实测 `git status --short`，共 18 个顶层条目）

**本次入库候选（Wave 2.2 核心，5 个文件）**

- `backend/app/core/cors_error_headers.py`（BUG-2 新中间件）
- `backend/tests/test_stage17_wave2_2_cors_preflight.py`（24 测试）
- `STAGE_17_WAVE2_2_CORS_PREFLIGHT_DIAGNOSIS_AND_FIX_PROPOSAL.md`
- `STAGE_17_WAVE2_2_CORS_PREFLIGHT_FIX_AND_REAL_EXPORT_E2E_REPORT.md`（已完成 F-1 勘误）
- `STAGE_17_WAVE2_2_EVIDENCE_AUDIT_AND_GIT_COMMIT_PREPARATION_REPORT.md`

**本报告自身（1 个，任务书 commit-3 清单未列名，见第 9 节差异说明）**

- `STAGE_17_WAVE2_2_FINAL_COMMIT_READINESS_REPORT.md`（本文件，新建）

**明确不入库的未跟踪内容（12 个顶层条目）**

- 历史 Stage17 文档 8 份：`STAGE_17_CURRENT_STATE_DISCOVERY_REPORT.md`、`STAGE_17_GIT_BASELINE_PROTECTION_REVIEW.md`、`STAGE_17_ROADMAP.md`、`STAGE_17_T1_SECRET_GOVERNANCE_DESIGN_REVIEW.md`、`STAGE_17_T2_CI_DESIGN_REVIEW.md`、`STAGE_17_T3_REPORT_EXPORT_AUTH_DESIGN_REVIEW.md`、`STAGE_17_WAVE1_IMPLEMENTATION_PLAN.md`、`STAGE_17_WAVE2_1_BROWSER_E2E_VERIFICATION_REPORT.md`、`STAGE_17_WAVE2_T1_T3_FINAL_ACCEPTANCE_REPORT.md`
- 目录 `backend/scripts/`（含 `verify_security_e.py` 等审计/临时脚本与日志，共 28 个文件）
- 目录 `e2e/`（含 `artifacts/` 证据、下载产物、截图、日志；`git ls-files e2e` = **0**，历史从未被跟踪）

---

## 8. 暂存区状态（实测 `git diff --cached --name-only`）

**暂存区为空（无任何已暂存文件）。** 当前所有改动均停留在工作区，符合"先审查、后批准、再暂存"的红线。本任务未执行任何暂存操作。

---

## 9. 精确 Git 入库清单（任务 E，路径均已 Test-Path 核实存在）

### Commit 1 — 修复本体

message：`fix(cors): pass strict preflight and add CORS headers to outer error responses`

- `backend/app/auth/middleware.py`（已跟踪，修改）
- `backend/app/core/cors_error_headers.py`（未跟踪，新增）
- `backend/app/main.py`（已跟踪，修改）

### Commit 2 — 后端测试

message：`test(cors): cover strict preflight, auth/brand denial and error-response CORS headers`

- `backend/tests/test_stage17_wave2_2_cors_preflight.py`（未跟踪，新增）

### Commit 3 — 阶段文档

message：`docs(stage17): record wave 2.2 CORS preflight diagnosis, acceptance and audit`

- `STAGE_17_WAVE2_2_CORS_PREFLIGHT_DIAGNOSIS_AND_FIX_PROPOSAL.md`
- `STAGE_17_WAVE2_2_CORS_PREFLIGHT_FIX_AND_REAL_EXPORT_E2E_REPORT.md`
- `STAGE_17_WAVE2_2_EVIDENCE_AUDIT_AND_GIT_COMMIT_PREPARATION_REPORT.md`

**清单差异如实说明（不擅自猜测或替换）**：任务书第 9/五节给定的 Commit 3 清单**仅列上述三份文档，未包含本 FINAL 报告**。本报告是任务第八节要求新建的独立交付物。是否将 `STAGE_17_WAVE2_2_FINAL_COMMIT_READINESS_REPORT.md` 一并加入 Commit 3（或单独成文/暂不入库），**留待用户明确决定**；在用户批复前不自行扩大入库范围。

---

## 10. 明确排除清单（严禁混入本次提交）

- 整个 `e2e/` 目录（历史未被 Git 跟踪，`git ls-files e2e` = 0）
- `e2e/artifacts/`（含 junit、结果 JSON、构建/测试日志、截图）
- 下载产物（`W22-REAL-report.*`、`DBG-report.*`、`E2E-0*_report.*` 等）
- 测试日志与运行日志（`full_run*.log`、`run_console.log`、`pytest_regression.log`、`*_uvicorn*.log` 等）
- 历史 E2E 文件与历史 Stage17 文档（第 7 节所列 8–9 份）
- `backend/scripts/` 下全部无关脚本，**特别是 `backend/scripts/verify_security_e.py`**
- `.env`、`frontend/.env.local` 及其他敏感/临时文件（经守卫命令确认当前无改动）

**严禁使用** `git add .`、`git add -A`、`git commit -a`；入库时只能按第 9 节路径逐个精确暂存。

---

## 11. 三个 Commit 的建议顺序

1. **Commit 1（fix）**：先落修复本体（中间件 + 新模块 + 注册），这是行为变更的最小完整单元，可独立解释。
2. **Commit 2（test）**：再落针对该修复的 24 个后端测试，与修复对应、便于回溯。
3. **Commit 3（docs）**：最后落三份阶段文档（诊断、验收含 F-1 勘误、证据审计），记录结论与证据；本 FINAL 报告是否并入由用户决定。

该顺序保证每个 commit 语义内聚，且代码与测试分离、文档殿后。任一步均须在用户明确批准后，使用精确文件路径暂存，不得使用通配/全量暂存。

---

## 12. 剩余风险

| 编号 | 风险/事项 | 性质 | 是否阻塞本次入库 |
|---|---|---|---|
| F-2 | CORS 未配 `expose_headers`，真实跨域 JS 读不到 `Content-Disposition`；默认文件名仍正确 | 历史配置缺口，独立后续 | 否 |
| I-1 | `e2e/` 目录长期未被 Git 跟踪（`.gitignore` 也未忽略），E2E 资产缺版本管理策略 | 流程/仓库治理 | 否（本次按要求排除） |
| I-2 | 工作区存在 18 个顶层未跟踪条目，需在提交时精确选择，避免误纳入历史/临时文件 | 操作纪律 | 否（已给出精确清单） |
| 说明 | 本轮未重跑测试，第 5 节均为历史阶段结果；F-1 仅为文档文字勘误，不影响代码行为 | 证据时效 | 否 |

无未解释的工作区变化，无敏感文件混入风险，无认证/授权被削弱的证据。

---

## 13. 最终结论

对照任务书六项判定标准：

1. **F-1 已正确修复** —— 验收报告 2 处 `hasAuth` 全部改为真实字段 `has_bearer`，全文 0 残留，语义自洽，且仅改动该报告文字。✅
2. **F-2 已明确列为独立后续任务** —— 已书面确认其为历史缺口、非本次回归、不阻塞，且未误称已通过、未实施任何代码修改。✅
3. **核心代码安全审查通过** —— 第 4 节 10 项全部通过，认证/JWT/品牌隔离/RBAC/CORS 白名单均未被削弱。✅
4. **Git 入库范围明确** —— 3 个 commit 的 7 个路径全部核实存在，排除清单清晰。✅
5. **不存在未解释的工作区变化** —— HEAD/分支/工作区与基线完全一致。✅
6. **不存在敏感文件混入风险** —— 守卫为空，凭证零泄漏，测试口令为既有测试约定。✅

### 结论：**READY FOR COMMIT**

（F-2、I-1、I-2 作为**非阻塞**后续事项记录在第 12 节；唯一待用户拍板的是本 FINAL 报告是否并入 Commit 3。）

---

## 附：Git 状态保持声明与停止条件

- 截至本报告生成，**未执行任何 Git 写操作**；HEAD 仍为 `86ed99c8cecb817f46d4ed7eb6251e5f211a8f9b`，暂存区仍为空。
- 本任务在完成 F-1 文档勘误与只读复核后**立即停止**，不自行暂存、提交或推送。
- 后台仍在运行的前端/后端开发服务器为本轮之前 E2E 留下的只读进程，不改变 Git 状态，未予改动。
- **等待用户明确批准后**，方可按第 9/11 节进入真正的 Git 提交阶段；提交时须逐个精确暂存，禁止 `git add .` / `git add -A` / `git commit -a`。
