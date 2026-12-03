# Stage 17 Wave 2.3 — Git 提交准备只读审查报告

- 审查日期：2026-12-03
- 审查性质：**全程只读**，未执行任何 Git 写操作，未修改/删除/移动/格式化任何文件，未重新生成构建产物、未清理缓存。
- 审查人角色：提交前审查负责人。

---

## 1. 审查日期与项目目录

| 项 | 值 |
|---|---|
| 审查日期 | 2026-12-03（Asia/Shanghai） |
| 项目目录 | `D:\Brand AI Growth Engine` |
| Shell | PowerShell 5 |

---

## 2. 分支、HEAD、远端状态（现场实测）

| 项 | 实测值 | 与已知基线是否一致 |
|---|---|---|
| 当前分支 | `master` | 一致 |
| 当前 HEAD 完整 SHA | `3dbafb18bb58a20ff73bac873d4d3beb15328039` | 一致 |
| 远端 | `origin` → `https://github.com/huoxingdotcom/brand-ai-growth-engine.git`（fetch/push 同址） | — |
| 本地与 `origin/master` 关系 | `origin/master` 同为 `3dbafb18...`；`git status --branch` 显示 `## master...origin/master`，**无 ahead/behind** | 一致 |
| 最近提交 | `3dbafb18 docs(stage17): Stage 17 最终综合验收` 等，Wave 2.2 三提交 `a6c95ac / c81af98 / 57f3b05` 完整在历史中 | 一致 |

**结论**：无意外提交、无分支变化、无远端分叉。可继续提交分组判断。

---

## 3. Git 工作区完整状态

### 3.1 已暂存（staged）
**无**。`git diff --cached --stat` 无任何输出，暂存区为空。

### 3.2 已跟踪文件修改（tracked，modified）——仅 2 个
| 文件 | 改动性质 |
|---|---|
| `.gitignore` | 本轮（前端单测任务）经授权新增 1 行 `frontend/.test-build/` |
| `backend/app/main.py` | Wave 2.3 F-2 的 CORS `expose_headers` 改动（4 行新增，含注释） |

### 3.3 未跟踪（untracked）——顶层条目
```text
?? STAGE_17_CURRENT_STATE_DISCOVERY_REPORT.md
?? STAGE_17_GIT_BASELINE_PROTECTION_REVIEW.md
?? STAGE_17_ROADMAP.md
?? STAGE_17_T1_SECRET_GOVERNANCE_DESIGN_REVIEW.md
?? STAGE_17_T2_CI_DESIGN_REVIEW.md
?? STAGE_17_T3_REPORT_EXPORT_AUTH_DESIGN_REVIEW.md
?? STAGE_17_WAVE1_IMPLEMENTATION_PLAN.md
?? STAGE_17_WAVE2_1_BROWSER_E2E_VERIFICATION_REPORT.md
?? STAGE_17_WAVE2_3_F2_CONTENT_DISPOSITION_CORS_EXPOSURE_AND_BROWSER_E2E_REPORT.md
?? STAGE_17_WAVE2_3_FRONTEND_CONTENT_DISPOSITION_PARSER_TEST_REPORT.md
?? STAGE_17_WAVE2_T1_T3_FINAL_ACCEPTANCE_REPORT.md
?? backend/scripts/
?? backend/tests/test_stage17_wave2_3_cors_exposed_headers.py
?? e2e/
?? frontend/src/lib/__tests__/
?? frontend/tsconfig.test.json
```

### 3.4 被忽略（ignored，不进提交，已 `git check-ignore` 实测）
| 路径 | check-ignore 结果 |
|---|---|
| `frontend/.test-build` | exit 0（已忽略） |
| `frontend/.next` | exit 0（已忽略） |
| `.env` | exit 0（已忽略，文件存在） |
| `frontend/.env.local` | exit 0（已忽略，文件存在） |
| `e2e/artifacts/*.log`（17 个日志） | exit 0（被 `*.log` 规则忽略） |

### 3.5 关键风险：e2e 产物目录大部分 **未被忽略**
`e2e/artifacts/` 下的 `.json`（12）、`.png`（7）、`.xml`（1）、`.csv`（4）、`.md`（5）、`.py`（3 个临时统计驱动）、`.pyc`（1）以及 `downloads/` 实测 `git check-ignore` 均为 **NOT-IGNORED（exit 1）**。
因此**严禁 `git add e2e` 或 `git add e2e/` 整目录**，否则会把运行结果、截图、下载文件、含本机绝对路径的临时驱动一并纳入。只能按文件精确 `git add` 源文件。

---

## 4. 所有 Wave 2.3 文件清单与 tracked/untracked/ignored 状态

| 文件 | 状态 | 用途 |
|---|---|---|
| `backend/app/main.py` | **tracked / modified** | CORS 暴露头产品改动 |
| `backend/tests/test_stage17_wave2_3_cors_exposed_headers.py` | **untracked** | Wave 2.3 后端测试（17 函数 / 收集 19 项） |
| `frontend/tsconfig.test.json` | **untracked** | 前端单测专用 tsc 配置 |
| `frontend/src/lib/__tests__/api.content-disposition.test.ts` | **untracked** | 前端真实函数单测 T1–T10 |
| `.gitignore` | **tracked / modified** | +1 行忽略 `.test-build` |
| `e2e/browser_wave2_3_exposed_headers.py` | **untracked** | Wave 2.3 真实浏览器 E2E 主文件 |
| `e2e/helpers.py` | **untracked** | E2E 公共依赖（W23 主文件 import） |
| `e2e/browser_export.py` | **untracked** | E2E 公共依赖（W23 主文件 import） |
| `e2e/browser_cors_real.py` | **untracked** | E2E 公共依赖（W23 主文件 import） |
| `e2e/browser_auth.py` | **untracked** | 历史 Wave 2.2 E2E（非 W23 直接依赖） |
| `e2e/run_e2e.py` | **untracked** | E2E 运行入口（历史设施） |
| `e2e/test_09_filename_unit.py` | **untracked** | 历史文件名单测（Python，非本轮 TS 证据） |
| `e2e/artifacts/**` | **untracked，多数 NOT-IGNORED** | 运行产物/日志/截图/下载/临时驱动 |
| `e2e/__pycache__/`、`e2e/artifacts/__pycache__/` | untracked（`__pycache__/` 被根 ignore 规则覆盖） | Python 缓存 |
| `STAGE_17_WAVE2_3_F2_..._REPORT.md` | **untracked** | Wave 2.3 CORS + 浏览器验收报告 |
| `STAGE_17_WAVE2_3_FRONTEND_..._REPORT.md` | **untracked** | Wave 2.3 前端解析函数单测报告 |
| 本报告 `STAGE_17_WAVE2_3_GIT_COMMIT_PREPARATION_REPORT.md` | **untracked** | 本次提交准备报告 |

---

## 5. 每个文件的审查结论

### 5.1 后端 CORS 产品改动 `backend/app/main.py`
`git diff` 实测仅一处 hunk（L83 附近），新增 3 行注释 + 1 行 `expose_headers=["Content-Disposition"],`。逐项核对：
- `allow_origins=settings.cors_origins`：**未变**，仍是白名单，无 `*` 来源。
- `allow_credentials=True`：**未变**。
- `allow_methods=["*"]`、`allow_headers=["*"]`：**未变**（这两项原本即如此，非本轮放宽）。
- 未触碰认证、RBAC、租户隔离、严格预检、`CorsErrorHeadersMiddleware`、JWT。
- 全仓 CORS 定义点唯一（前序已确认），无第二处。

**结论：符合"最小修改、仅暴露一个必要头"，可入库。**

### 5.2 后端测试 `backend/tests/test_stage17_wave2_3_cors_exposed_headers.py`
- 复用真实 `app.main:app` + 真实 TestClient + 真实 PostgreSQL 测试库，**无 mock、未关认证**；严格模式用 `monkeypatch.setattr(settings, "rbac_strict", True)` 隔离。
- 覆盖：真实 OPTIONS 预检 + 真实 GET 暴露头（w23_01/02）、合法/非法来源（03/04/05，非法源断言 ACAO 缺失）、三格式 markdown/csv/json（06 参数化 3 项）、匿名 401（07/13/15）、viewer 403（08）、跨租户 403（09）、授权成功（10）、严格预检与安全头无退化（11/12/14）、RFC5987 隔离辅助应用（16/17，明确标注非真实导出）。共 17 个测试函数，参数化后收集 **19 项**。
- 无硬编码 JWT/Cookie/API Key/DB 凭据。
- **注意（需在提交说明中知情）**：L32 `PASSWORD = "Passw0rd@2026!"` 为**测试库一次性账号密码常量**，是项目既有测试约定（与 Wave 2.2 同范式），非生产密钥、非真实用户凭据；是否接受该硬编码测试口令入库由你决定（建议保留现状，不属泄密）。
- 未对生产代码产生非预期修改。

**结论：可入库；硬编码测试口令为知情项，非阻塞。**

### 5.3 前端测试与配置
- `frontend/src/lib/__tests__/api.content-disposition.test.ts`：`import { parseContentDisposition } from "../api"` 直接导入真实函数（编译后调用真实 `api.js`），**未复制解析逻辑、无 mock、无 Python 替代**；使用 Node 内置 `node:test` + `node:assert/strict`；完整覆盖 T1–T10；无任何凭据/敏感信息。
- `frontend/tsconfig.test.json`：继承生产 `tsconfig.json`，仅覆盖 `noEmit/module=commonjs/moduleResolution=node/target=ES2020/outDir=.test-build/rootDir/incremental=false/types=["node"]`，`include` 限定三个文件；不改生产构建。
- `package.json`、`package-lock.json`、生产 `tsconfig.json`：`git status` 对这三者**无输出 = 未改动**，零新增 npm 依赖、未加 script。
- `frontend/.test-build/`：已被 `.gitignore` 忽略（exit 0）。

**结论：可入库。**

### 5.4 `.gitignore`
`git diff` 实测仅在 `.next/` 后新增一行 `frontend/.test-build/`，既有规则全部保留，无删除/覆盖。

**结论：可入库。**

### 5.5 E2E 主文件 `e2e/browser_wave2_3_exposed_headers.py`
- 真实 Playwright 浏览器、真实 Next（127.0.0.1:3000）+ FastAPI（127.0.0.1:8000）、真实跨域、真实 JWT 登录与导出；`grep route.fulfill|mock` 命中的全部是"禁止/无 mock"的注释与用例标题，**没有任何 `route.fulfill()` 或伪造响应**；辅助 UTF-8 服务为隔离真实 HTTP 服务并以 `W23-E2E2-AUX` 明确标注，不冒充真实导出。
- 无硬编码 JWT/API Key/Cookie/DB 凭据；`PASSWORD_REF` 仅为说明性字符串，真实口令走 `helpers.TEST_PASSWORD`（env `E2E_TEST_PASSWORD` 优先，否则进程内随机生成，不落盘）；含 `redact()` 脱敏工具。
- 无个人目录绝对路径：服务地址全部走 `os.environ.get(...)` 带 127.0.0.1 默认值，可移植。
- **依赖约束（关键）**：该文件 `from helpers import ...`、`from browser_export import ...`、`from browser_cors_real import ...`，**单独提交此文件会因缺模块无法运行**。要让 E2E 可维护入库，至少需连同这 3 个同级源文件一起提交。
- 全量敏感扫描（`postgres://`、`eyJ...` JWT、`sk-`、`Passw0rd`、DB 口令等）在 `e2e/**/*.py` 中**无匹配**。

**结论：源文件本身质量合格、可入库；但必须与 3 个依赖源文件作为一个自洽集合提交，不能只提交主文件。**

### 5.6 E2E 公共/历史源文件
- `helpers.py`：env 化地址、随机/环境变量口令、脱敏、不读根 `.env`；可入库（W23 直接依赖）。
- `browser_export.py`、`browser_cors_real.py`：W23 直接依赖，可入库。
- `browser_auth.py`、`run_e2e.py`、`test_09_filename_unit.py`：历史 Wave 2.1/2.2 设施，**非 W23 主文件直接 import 依赖**。其中 `test_09_filename_unit.py` L72 含 `C:\Windows\win.ini`，但那是**路径穿越测试夹具字符串**（预期被清洗为 `win.ini`），不是环境依赖。是否纳入由你决定；为控制提交范围，建议本轮不纳入或单独成组。

### 5.7 E2E 产物 `e2e/artifacts/**`
- 12 JSON 结果、17 日志、7 PNG 截图、4 CSV、5 MD、1 XML、1 PYC、3 个临时 `.py` 统计驱动（内含 `d:\Brand AI Growth Engine\...` 本机绝对路径）、`downloads/` 真实下载文件。
- 属于运行证据/临时数据，且大部分未被 gitignore。**原则上不纳入代码提交**；如需留存证据，应保留在工作区或制品库，而非 Git。

---

## 6. 敏感信息扫描结论

| 扫描项 | 范围 | 结果 |
|---|---|---|
| 硬编码 JWT（`eyJ...`）/ Cookie / `Authorization` 字面量 | `e2e/**/*.py`、后端测试、前端测试 | 无（token 均为运行时变量） |
| API Key（`sk-` 等） | 同上 | 无 |
| 数据库连接串/DB 口令 | 同上 | 无 |
| 个人目录绝对路径（`C:\Users`、`/Users`、`/home`） | E2E **源文件** | 无；仅 `e2e/artifacts/*.py` 临时驱动含项目盘绝对路径（这些不入库） |
| 测试口令 | 后端测试 L32、helpers | 后端测试有 `Passw0rd@2026!` 测试常量（测试库约定，非生产密钥）；helpers 走 env/随机，不落盘 |
| `.env` / `.env.local` | 待提交清单 | 文件存在但**均被 gitignore**，不会进入提交 |
| 报告脱敏 | 两份 Wave 2.3 报告 | 均声明脱敏，未发现 JWT/密码/API Key/Cookie/DB 凭据明文 |

**总结：未发现生产机密泄露。唯一需知情的是后端测试中的固定测试口令常量，属测试夹具，非阻塞。**

---

## 7. E2E 文件是否建议入库及理由

- **建议有条件入库**：`browser_wave2_3_exposed_headers.py` 与其 3 个直接依赖 `helpers.py`、`browser_export.py`、`browser_cors_real.py` 作为**一个自洽的 E2E 源文件集合**入库。理由：真实无 mock、可移植（env+127.0.0.1）、无密钥、含脱敏，是 Wave 2.3 的关键回归资产；只提交主文件会因 import 缺失而不可运行。
- **不建议入库**：`e2e/artifacts/**` 全部产物（结果 JSON、截图、下载、日志、临时驱动、`__pycache__`）。理由：是运行输出而非源代码，体积/噪声大，临时驱动含本机绝对路径，且当前未被 gitignore，必须靠"按文件精确 add"排除。
- **可选/延后**：`browser_auth.py`、`run_e2e.py`、`test_09_filename_unit.py` 等历史设施，非 W23 直接依赖，建议另行分组或本轮不动。
- 若你希望本轮**完全不引入 E2E 目录**（因其整体未跟踪、产物未忽略、易误 add），可把 E2E 提交整体延后，先提交后端与前端自洽部分；这不影响产品修复与单元/后端测试入库。

---

## 8. 文档审查（任务书给定文件名与现场差异）

- 任务书提到的 `STAGE_17_WAVE2_3_CORS_EXPOSED_HEADERS_IMPLEMENTATION_REPORT.md` **现场不存在**。现场真实文件为：
  - `STAGE_17_WAVE2_3_F2_CONTENT_DISPOSITION_CORS_EXPOSURE_AND_BROWSER_E2E_REPORT.md`（CORS 实现 + 真实浏览器验收）
  - `STAGE_17_WAVE2_3_FRONTEND_CONTENT_DISPOSITION_PARSER_TEST_REPORT.md`（前端解析函数单测）
- 一致性核对（grep 实测）：
  - 两报告结论均为 **PASS**，与代码/测试证据一致。
  - F2 报告准确记载：新增后端 **19/19**、全量 **227/227**、浏览器 **8/8**；明确区分真实导出（ASCII 文件名）与 `W23-E2E2-AUX` 隔离辅助 UTF-8 验证，不互相冒充。
  - 前端报告准确记载：**10/10** 真实 TS 单测，并以"三类证据"表格明确区分真实 TS 单测 / 浏览器 E2E / 历史 Python 辅助，声明 Python 辅助不得视为 TS 测试。
  - 两报告均记录 **RBAC_STRICT 必须显式启用**（默认 `False`，遗漏会落宽松模式）的运维风险。
  - 两报告均记录**真实导出接口当前仅下发 ASCII 文件名、不产生 `filename*`** 的边界，以及后续待真实接口生成 RFC5987 后再做中文文件名端到端验收。
  - 未发现相互矛盾或未经证实的结论；未发现敏感明文。

**结论：两份文档内容可信、可入库；以现场真实文件名为准。**

---

## 9. 明确的提交分组与每组精确文件列表（建议，未执行）

> 原则：只精确 `git add <file>`，**禁止 `git add .` / `git add e2e` / `git add -A`**（否则混入未忽略的 artifacts 与历史文件）。

### Commit 1 — 后端 CORS 功能与测试（自洽，强烈建议）
精确文件：
- `backend/app/main.py`（已跟踪修改）
- `backend/tests/test_stage17_wave2_3_cors_exposed_headers.py`（新增）

建议 message：
```text
fix(cors): expose Content-Disposition header for cross-origin downloads

Wave 2.3 F-2: add expose_headers=["Content-Disposition"] to the effective
CORSMiddleware so cross-origin frontend JS can read the attachment filename.
No change to allow_origins/credentials/methods/headers; auth, RBAC and tenant
isolation untouched. Add real-app/real-DB tests covering preflight, legal and
illegal origins, three export formats, 401/403/cross-tenant denial and header
exposure (19 cases).
```

### Commit 2 — 前端 Content-Disposition 解析函数真实单测（自洽，强烈建议）
精确文件：
- `.gitignore`（已跟踪修改，+`frontend/.test-build/`）
- `frontend/tsconfig.test.json`（新增）
- `frontend/src/lib/__tests__/api.content-disposition.test.ts`（新增）

建议 message：
```text
test(frontend): add direct node:test unit tests for parseContentDisposition

Close the Wave 2.3 evidence gap where UTF-8 filename* was previously validated
only via a Python parser copy. Compile the real api.ts with the local tsc and
exercise the actual parseContentDisposition via Node's built-in test runner
(no new npm dependency, no mock, no logic copy). Covers T1-T10: filename*
priority, RFC5987 charset/language, UTF-8 decode, fallback, illegal percent
encoding, path traversal and control-char sanitization. Ignore .test-build output.
```

### Commit 3 — 真实浏览器 E2E（有条件，需自洽集合）
仅当你确认要在本轮引入 E2E 源文件时执行，精确文件（4 个，缺一不可运行）：
- `e2e/browser_wave2_3_exposed_headers.py`
- `e2e/helpers.py`
- `e2e/browser_export.py`
- `e2e/browser_cors_real.py`

建议 message：
```text
test(e2e): add real-browser Wave 2.3 exposed-headers cross-origin suite

Playwright against real Next.js + FastAPI + Postgres with real JWT and
cross-origin requests (no route.fulfill/mock). Verifies Content-Disposition is
readable by page JS for legal origins, blocked for illegal origins, real
three-format downloads, ObjectURL lifecycle and 401/403/tenant denial. Includes
the helper/browser modules the suite imports; RFC5987 filename* uses an
explicitly labelled isolated auxiliary HTTP service, not the real export API.
```
> 注意：不得把 `e2e/artifacts/`、`__pycache__/`、历史 `browser_auth.py/run_e2e.py/test_09_filename_unit.py` 加入本提交（除非你显式决定纳入历史设施并另行分组）。

### Commit 4 — Wave 2.3 文档
精确文件：
- `STAGE_17_WAVE2_3_F2_CONTENT_DISPOSITION_CORS_EXPOSURE_AND_BROWSER_E2E_REPORT.md`
- `STAGE_17_WAVE2_3_FRONTEND_CONTENT_DISPOSITION_PARSER_TEST_REPORT.md`
- `STAGE_17_WAVE2_3_GIT_COMMIT_PREPARATION_REPORT.md`（本报告）

建议 message：
```text
docs(stage17): add Wave 2.3 F-2 CORS exposure, parser unit-test and commit prep reports
```
> 其余 `STAGE_17_*.md`（ROADMAP、T1/T2/T3、WAVE1、WAVE2.1、最终验收等）属历史/其他阶段文档，**不纳入**本提交，除非你显式要求统一归档。

### 建议提交数量
- **最小稳妥方案：3 个 Commit**（Commit 1 + 2 + 4），不含 E2E 目录，零误纳风险，产品修复与全部自动化测试/文档即已入库。
- **完整方案：4 个 Commit**（再加 Commit 3 的 4 个 E2E 源文件），适合希望把真实浏览器回归资产纳入版本库的情况，但必须严格按文件精确 add。

---

## 10. 禁止混入文件清单及排除理由

| 文件/目录 | 处理 | 理由 |
|---|---|---|
| `.env`、`frontend/.env.local` | 排除（已 gitignore） | 含环境密钥，禁止入库 |
| `frontend/.test-build/` | 排除（已 gitignore） | tsc 编译产物 |
| `frontend/.next/`、`node_modules/` | 排除（已 gitignore） | 构建/依赖产物 |
| `e2e/artifacts/**`（JSON/PNG/XML/CSV/MD/PYC/临时 py/downloads） | 排除 | 运行结果、截图、下载、含本机绝对路径的临时驱动，非源代码；且多数未被 ignore，只能靠精确 add 排除 |
| `e2e/**/__pycache__/` | 排除 | Python 缓存 |
| `*.log`（17 个 E2E 日志、`frontend/artifacts_build_w23parser.log`） | 排除（已 gitignore） | 日志 |
| `backend/scripts/` | 排除 | 历史未跟踪内容，与 Wave 2.3 无关，任务明确点名不纳入 |
| 其他 `STAGE_17_*.md`（非 Wave 2.3 三份） | 排除 | 历史/其他阶段文档，不属本次范围 |
| `e2e/browser_auth.py`、`run_e2e.py`、`test_09_filename_unit.py` | 默认排除（可选另行分组） | 非 W23 主文件直接依赖的历史设施 |
| `.env.example` | 排除（本轮无关） | 未跟踪模板，非 Wave 2.3 改动；如要入库应单独评审，确认无真实值 |

---

## 11. 尚存风险及后续事项

1. **E2E 产物未被 gitignore（最高优先级流程风险）**：`e2e/artifacts/` 下非日志产物当前 NOT-IGNORED，任何宽泛 `git add` 都会误纳入。后续可在获授权后考虑为 `e2e/artifacts/` 增加 ignore 规则（本轮只读，不修改 `.gitignore`）。
2. **E2E 自洽性**：W23 主文件依赖 3 个同级模块，入库必须成组；否则仓库内出现无法运行的测试。
3. **RBAC_STRICT 运维风险**：`rbac_strict` 默认 `False`，生产/部署须显式 `RBAC_STRICT=true`，否则匿名授权可能被宽松放行（报告已记录，属部署加固，不在本代码改动范围）。
4. **真实导出仍为 ASCII 文件名**：后端不产生 `filename*`，中文文件名端到端仅经隔离辅助服务验证；待真实接口生成 RFC5987 后需补一次真实接口验收。
5. **后端测试固定测试口令** `Passw0rd@2026!`：测试夹具、非生产密钥；如策略要求零硬编码口令，可后续改为 env 注入（本轮不改）。
6. **生产 build 覆盖 `.next`**：若需继续 `next dev`，应重启 dev server（`.next` 已忽略，不影响 Git）。
7. 本地与 `origin/master` 同点，提交后将产生 ahead；推送需你另行授权，本轮不 push。

---

## 12. 最终建议

**READY WITH FOLLOW-UP**

- 产品修复（Commit 1）、前端真实单测（Commit 2）、文档（Commit 4）所需文件全部审查通过、自洽、无密钥、无业务逻辑被篡改，**可立即按精确文件清单提交**。
- 之所以不是无条件 READY：E2E（Commit 3）存在"必须成组提交 4 个源文件"与"artifacts 未被忽略、严禁整目录 add"两个需在执行时严格遵守的约束；是否纳入 E2E 需你拍板。
- 未发现任何必须先修复才能提交的代码缺陷或机密泄露；所列均为流程/范围控制项。

---

## 附：本次审查实际使用的只读命令（均未改变状态）

`git status --short/--branch`、`git branch --show-current`、`git rev-parse HEAD/origin/master`、`git remote -v`、`git log --oneline`、`git diff`、`git diff --cached --stat`、`git ls-files`、`git check-ignore`，以及对文件内容的只读 `Read/Grep/Glob`。未运行测试、未重新构建、未修改任何文件。
