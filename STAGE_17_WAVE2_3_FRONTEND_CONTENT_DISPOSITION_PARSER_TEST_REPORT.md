# Stage 17 Wave 2.3 — 前端 Content-Disposition 解析函数直接单测补强验收报告

- 报告日期：2026-12-03
- 项目目录：`D:\Brand AI Growth Engine`
- 任务性质：仅补强前端单元测试证据，**不开发新功能、不改业务解析逻辑、不改后端**
- 最终结论：**PASS**

---

## 1. 任务背景和目标

Stage 17 Wave 2.3 F-2 已完成后端 CORS `expose_headers=["Content-Disposition"]`、真实浏览器跨域下载（Markdown/CSV/JSON）、浏览器 `response.headers.get('Content-Disposition')` 可读、后端 227/227 回归、Wave 2.2 浏览器回归、tsc 与 Next 生产构建。

遗留证据缺口：此前对 UTF-8 `filename*`（RFC 5987）边界的验证使用的是 **Python 解析逻辑副本**，并未直接调用前端真实 TypeScript 函数 `parseContentDisposition`。

本轮目标：在**零新增 npm 依赖、不改业务实现**的前提下，使用 Node.js 22 内置测试运行器 + 项目本地 TypeScript 编译器，直接 `import` 并调用真实 `parseContentDisposition`，覆盖 T1–T10，闭合该证据缺口。

---

## 2. 执行前 Git 基线

| 项 | 值 |
|---|---|
| 分支 | `master` |
| HEAD（执行前/后均未变化） | `3dbafb18bb58a20ff73bac873d4d3beb15328039` |
| 暂存区 | 空（`git diff --cached --stat` 无输出） |
| 已跟踪改动（执行前） | 仅 `M backend/app/main.py`（Wave 2.3 的 4 行 CORS 改动） |
| 未跟踪（历史既有，未触碰） | 历史 Wave 报告、`backend/tests/test_stage17_wave2_3_cors_exposed_headers.py`、`e2e/`、`backend/scripts/` 等 |

`backend/app/main.py` 的 Wave 2.3 CORS 修改经 `git diff` 确认仍完整存在（仅新增注释 3 行 + `expose_headers=["Content-Disposition"]` 1 行，无其他变化）。

### 关于 `.gitignore` 的一处授权改动

任务指定编译输出目录 `frontend/.test-build/`。执行前 `git check-ignore frontend/.test-build/` 退出码 `1`，即**该目录原本未被忽略**。按任务规定"未被忽略时不自行修改 `.gitignore`，先报告并等待处理"，已向用户报告并获得明确授权后，仅在 `.gitignore` 第 8 行后追加一行：

```text
frontend/.test-build/
```

再次验证：`git check-ignore frontend/.test-build/` 退出码 `0`，规则生效。除这一行外未改动 `.gitignore` 其他内容。

---

## 3. Node.js 与 TypeScript 版本

| 工具 | 版本 | 来源 |
|---|---|---|
| Node.js | `v22.22.2`（内置 `node:test` / `node:assert`） | `node --version` |
| npm | `10.9.7` | `npm --version` |
| TypeScript（项目本地） | `5.7.2` | `node_modules/.bin/tsc --version` |
| Next.js | `15.5.29` | 生产构建横幅 |
| `@types/node` | `22.10.2`（已在 devDependencies，提供 `node:test` 类型） | `package.json` |

---

## 4. `parseContentDisposition` 真实实现审查结果

位置：`frontend/src/lib/api.ts` L53–L79（已 `export`，可直接导入，无需修改生产代码即可测试）。其依赖的内部函数 `sanitizeFilename` 位于 L46–L51。

真实实现要点（逐条对照任务关注点）：

1. **参数类型**：`(disposition: string | null, fallback: string): string`。第一参允许 `null`，不允许 `undefined`（类型层面）。
2. **null/空值守卫**：`if (!disposition) return fallback;` —— `null` 与空字符串都直接返回 `fallback`，不抛异常。
3. **`filename*` 解析（优先）**：正则 `/filename\*\s*=\s*([^;]+)/i` 捕获到分号前的值；`trim` 并去首尾引号；用 `indexOf("'")` 定位 `charset'lang'value`：
   - 找到引号时，取第二个引号之后的部分作为 value（跳过 charset 与 language）；
   - 找不到引号时，把整串当作 value。
4. **UTF-8 解码与非法编码**：对 value 执行 `decodeURIComponent`，整体包在 `try/catch` 内。非法百分号编码（如 `%ZZ`）会抛 `URIError`，被捕获后**不崩溃**，继续向下尝试普通 `filename`。
5. **解码后清洗**：解码结果经 `sanitizeFilename`，非空才返回；为空则继续回退。
6. **普通 `filename` 回退**：正则 `/filename\s*=\s*([^;]+)/i`。注意该正则不会误匹配 `filename*`（`filename` 后紧跟 `*`，不满足 `\s*=`）。捕获值经 `sanitizeFilename`，非空返回。
7. **最终回退**：以上都不可用时返回入参 `fallback`。
8. **路径分隔符清理（`sanitizeFilename`）**：去首尾引号 → `split(/[\\/]/).pop()` 只保留最后一段 → 删除所有 `\x00-\x1f` 控制字符 → `trim`。因此 `../`、`..\`、`folder/`、`folder\` 等目录结构都被剥离，返回值不含 `/` 或 `\`。
9. **控制字符清理**：`replace(/[\x00-\x1f]/g, "")` 删除 C0 控制符（含 CR `\r`、LF `\n`、TAB `\t`、NUL 等）。
10. **模块在 Node 下可加载性**：`api.ts` 仅静态导入 `./auth`；`auth.ts` 中所有 `window/localStorage/document` 访问都在函数内部并带 `typeof window === "undefined"` 守卫，模块顶层无 DOM 访问，故在 Node 中 `require` 安全，无需 jsdom 等额外依赖。

**行为边界（实测确认，非假设）**：函数只做控制字符清理，不做关键词过滤。对 `attachment; filename="a.csv\r\nSet-Cookie: evil=1"`，真实返回 `"a.csvSet-Cookie: evil=1"` —— 注入所需的 CRLF 已删除（无法形成新响应头），但 `Set-Cookie` 作为普通文本保留。这满足"无头注入风险"的安全目标。

---

## 5. 测试框架及零依赖方案说明

- 前端原本**不存在任何测试框架**：无 vitest/jest/playwright 配置、无任何 `*.test.ts`/`*.spec.ts`，`package.json` scripts 仅 dev/build/start/lint。
- 经用户确认采用**零新增 npm 依赖**方案：
  - 用项目**已安装的本地 TypeScript 编译器**把真实 `api.ts`、其依赖 `auth.ts` 与测试文件编译为 CommonJS，输出到独立的 `frontend/.test-build/`（已 gitignore，不进生产构建、不污染工作区）。
  - 用 **Node.js 22 内置 `node:test` + `node:assert/strict`** 执行编译产物。
- 测试 `import { parseContentDisposition } from "../api"`，调用的是**真实函数的编译产物**，未复制任何解析算法、未使用 mock、未用 Python 替代。
- 未修改 `package.json`（dependencies/devDependencies/scripts 均未变），未 `npm install` 任何新包。

---

## 6. 新增文件精确路径

| 文件 | 性质 | 是否纳入 Git |
|---|---|---|
| `frontend/tsconfig.test.json` | 测试专用 TS 配置（继承生产 `tsconfig.json`，仅覆盖测试编译项） | 新增，未跟踪 |
| `frontend/src/lib/__tests__/api.content-disposition.test.ts` | T1–T10 真实函数单测 | 新增，未跟踪 |
| `frontend/.test-build/`（含 `src/lib/api.js`、`src/lib/auth.js`、`src/lib/__tests__/api.content-disposition.test.js`） | tsc 编译产物 | **被 gitignore，不纳入** |
| `frontend/artifacts_build_w23parser.log` | 生产构建日志（`*.log` 已被根 `.gitignore` 忽略） | 不纳入 |
| `.gitignore` | 经授权追加 1 行 `frontend/.test-build/` | 已跟踪修改（1 行新增） |
| 本报告 | 验收文档 | 新增，未跟踪 |

`tsconfig.test.json` 关键覆盖项：`noEmit:false`、`module:"commonjs"`、`moduleResolution:"node"`、`target:"ES2020"`、`outDir:"./.test-build"`、`rootDir:"."`、`incremental:false`、`types:["node"]`；`include` 仅含真实 `api.ts`、`auth.ts` 与测试文件；生产 `tsconfig.json` 与 Next 构建配置未改。

---

## 7–10. T1–T10 用例：输入 / 预期 / 实际 / 判定

fallback 统一为 `fallback-report.csv`。全部用例直接调用真实 `parseContentDisposition`。

### T1 — `filename*` 优先于普通 `filename`
- 输入：`attachment; filename="report.md"; filename*=UTF-8''report-%E4%B8%AD%E6%96%87.md`
- 预期：`report-中文.md`，不得返回 `report.md`
- 实际：`report-中文.md`
- 判定：**PASS**

### T2 — 纯 UTF-8 `filename*`
- 输入：`attachment; filename*=UTF-8''%E6%B5%8B%E8%AF%95%E6%8A%A5%E5%91%8A.csv`
- 预期：`测试报告.csv`
- 实际：`测试报告.csv`
- 判定：**PASS**

### T3 — 普通 `filename` 兼容
- 输入：`attachment; filename="report.csv"`
- 预期：`report.csv`
- 实际：`report.csv`
- 判定：**PASS**

### T4 — 缺 `filename*` 与 null 入参回退
- 输入 A：`attachment` + fallback `fallback-report.csv`；输入 B：`null` + 同 fallback
- 预期：两者均返回 `fallback-report.csv`，不抛异常
- 实际：A=`fallback-report.csv`；B=`fallback-report.csv`
- 判定：**PASS**

### T5 — 两个文件名同时存在，合法 `filename*` 优先
- 输入：`attachment; filename="old-report.csv"; filename*=UTF-8''new-report-%E4%B8%AD%E6%96%87.csv`
- 预期：`new-report-中文.csv`，不得返回 `old-report.csv`
- 实际：`new-report-中文.csv`
- 判定：**PASS**

### T6 — 非法百分号编码安全回退
- 输入：`attachment; filename="safe-report.csv"; filename*=UTF-8''report-%ZZ.csv`
- 预期：无未捕获异常；按真实回退逻辑返回普通 `filename` 或 fallback，并记录实际值
- 实际：`decodeURIComponent("%ZZ")` 抛 `URIError` 被函数内 `catch`，回退普通 filename → **实际返回 `safe-report.csv`**，无异常
- 判定：**PASS**

### T7 — 路径穿越与路径分隔符清理（4 个输入）
| 输入 | 预期 | 实际 |
|---|---|---|
| `attachment; filename="../report.csv"` | `report.csv`，不含 `/` `\` | `report.csv` |
| `attachment; filename="..\report.csv"` | `report.csv`，不含 `/` `\` | `report.csv` |
| `attachment; filename="folder/report.csv"` | `report.csv` | `report.csv` |
| `attachment; filename="folder\report.csv"` | `report.csv` | `report.csv` |

- 共同安全断言：返回值不含 `/`、不含 `\`、不抛异常 —— 全部满足
- 判定：**PASS**

### T8 — 危险控制字符清理（CR/LF/CRLF/TAB/NUL/头注入形态）
输入 6 个：含 `\r`、`\n`、`\r\n`、`\t`、`\u0000` 的文件名，以及 `attachment; filename="a.csv\r\nSet-Cookie: evil=1"`。
- 预期：返回值不含 `\x00-\x1f` 控制符、无头注入风险、不抛异常
- 实际：所有返回值均无任何 `\x00-\x1f` 字符（`hasCtrl001f=false`）、无 CR/LF；不抛异常。头注入形态实测返回 `a.csvSet-Cookie: evil=1`（换行已删除，`Set-Cookie` 仅为保留的普通文本，无法构成新响应头）
- 判定：**PASS**
- 过程说明（如实记录）：本用例**首轮 FAIL**，原因是测试自身额外断言了"返回值不得包含 `Set-Cookie` 文本"，这超出函数"只清理控制符、不做关键词过滤"的真实契约。经独立探针确认函数已正确删除全部控制符后，**仅修正测试断言**（改为断言控制符/换行被清除、不抛异常），未改任何业务代码，复跑通过。

### T9 — RFC 5987 charset 与 language 前缀
| 输入 | 预期 | 实际 |
|---|---|---|
| `attachment; filename*=UTF-8''%E6%B5%8B%E8%AF%95.csv` | `测试.csv` | `测试.csv` |
| `attachment; filename*=UTF-8'zh-CN'%E6%B5%8B%E8%AF%95.csv` | `测试.csv`（`zh-CN` 不得拼入） | `测试.csv` |

- 判定：**PASS**

### T10 — 异常输入与空值边界（9 个子项 + 统一安全回归）
| # | 输入 | 预期 | 实际 |
|---|---|---|---|
| 1 | `null` | fallback | `fallback-report.csv` |
| 2 | `""`（空字符串） | fallback | `fallback-report.csv` |
| 3 | `inline`（不含 filename） | fallback | `fallback-report.csv` |
| 4 | `attachment; filename="broken.csv`（缺闭合引号） | 取到行尾并去引号 | `broken.csv` |
| 5 | `attachment; filename*=%E6%B5%8B.csv`（无 charset'lang' 前缀的畸形 `filename*`，但编码合法） | 整串 percent-decode | `测.csv` |
| 6 | `attachment; filename="plain.csv"; filename*=""`（空 `filename*`） | 解码/清洗为空后回退普通 filename | `plain.csv` |
| 7 | `attachment; filename*=UTF-8''bad-%GG.csv`（畸形 `filename*` 且非法编码、无普通 filename） | catch 后 fallback | `fallback-report.csv` |
| 8 | `attachment;`（两类 filename 均缺） | fallback | `fallback-report.csv` |
| 9 | `attachment; filename=`（普通 filename 空值） | 清洗为空后 fallback | `fallback-report.csv` |

统一安全回归：以上全部返回值均不含 `/`、`\` 与 `\x00-\x1f` 控制符，且无未捕获异常。
- 关于 `undefined`：真实签名第一参为 `string | null`，`undefined` 不在允许类型内。按 TypeScript 类型约定**不构造 undefined 用例**，亦不使用 `as` 绕过类型，已在测试文件末尾注释说明。
- 判定：**PASS**

### 用例汇总

| 用例 | T1 | T2 | T3 | T4 | T5 | T6 | T7 | T8 | T9 | T10 |
|---|---|---|---|---|---|---|---|---|---|---|
| 结果 | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS |

10 个顶层 `test` 全部 PASS（T7/T8/T10 内部还含多条断言与子输入）。

---

## 11. 测试执行命令与退出码

编译（cwd=`frontend`）：

```powershell
node_modules/.bin/tsc -p tsconfig.test.json
```

- 退出码：`0`
- 真实产物路径（已实地核对，非假设）：
  - `frontend/.test-build/src/lib/api.js`
  - `frontend/.test-build/src/lib/auth.js`
  - `frontend/.test-build/src/lib/__tests__/api.content-disposition.test.js`

执行（cwd=`frontend`）：

```powershell
node --test .test-build/src/lib/__tests__/api.content-disposition.test.js
```

- 最终退出码：`0`
- TAP 汇总：`# tests 10 / # pass 10 / # fail 0 / # skipped 0 / # todo 0`
- 首轮（修正过严断言前）：`# tests 10 / # pass 9 / # fail 1`（T8），退出码 `1`；修正测试断言后复跑为 10/10。

---

## 12. TypeScript 检查结果

```powershell
npx tsc --noEmit
```

- 退出码：`0`，**0 个 TypeScript 错误**（覆盖全部源码与新增测试文件）。

---

## 13. Next.js 生产构建结果

```powershell
npm run build
```

- 退出码：`0`，`✓ Compiled successfully`，`✓ Generating static pages (22/22)`，共 22 条路由，Middleware 正常产出。
- 生产构建未受测试文件影响（测试目录不在 Next 构建入口；`tsconfig.test.json` 为独立配置）。

---

## 14. 是否修改业务代码

**否。**

- `frontend/src/lib/api.ts`（含 `parseContentDisposition`、`sanitizeFilename`、`apiFetchBlob` 等）**零改动**。
- 未修改任何前端业务逻辑；T8 首轮失败仅通过**修正测试自身过严断言**解决，未触碰生产实现。
- 唯一对既有文件的改动是经授权的 `.gitignore` 一行忽略规则。

---

## 15. 是否新增 npm 依赖

**否。** 未执行 `npm install`，`package.json` 与 `package-lock.json` 均未变化；仅利用 Node 22 内置能力与项目已有的本地 TypeScript / `@types/node`。

---

## 16. 是否修改后端 / 数据库 / CI / Docker

**均未修改。**

- 后端：`backend/app/main.py` 仅保留 Wave 2.3 既有 4 行 CORS 改动，本轮零新增改动；未改认证、RBAC、租户隔离、导出接口。
- 数据库 / Alembic 迁移：未触碰。
- Docker / Nginx / CI 配置：未触碰。
- `.env`、`frontend/.env.local` 及任何 secrets：未触碰。
- 受保护文件均在位且内容未被本轮改动：
  - `backend/tests/test_stage17_wave2_3_cors_exposed_headers.py`（存在）
  - `e2e/browser_wave2_3_exposed_headers.py`（存在）
  - 原始 `STAGE_17_WAVE2_3_F2_CONTENT_DISPOSITION_CORS_EXPOSURE_AND_BROWSER_E2E_REPORT.md`（存在，未覆盖）

---

## 17. Git 分支、HEAD 与工作区状态（结束时实测）

| 项 | 值 |
|---|---|
| 分支 | `master` |
| HEAD | `3dbafb18bb58a20ff73bac873d4d3beb15328039`（与执行前一致，**无新提交**） |
| 暂存区 | **空**（未 `git add`，无任何暂存内容） |
| 已跟踪改动 | `M .gitignore`（本轮授权的 1 行）、`M backend/app/main.py`（Wave 2.3 既有，本轮未动） |
| 新增未跟踪（本轮） | `frontend/tsconfig.test.json`、`frontend/src/lib/__tests__/`、本报告 |
| 未出现于 status | `frontend/.test-build/`（被忽略）、`*.log`（被忽略） |
| `git diff --check` | 退出码 `0`，无空白错误（仅 LF→CRLF 的常规换行提示，非错误） |

全程未执行 `git add/commit/push/reset/checkout/switch/clean/stash`，未建/删分支或标签，未改远程配置、PR、分支保护。

---

## 18. 未解决问题及风险

1. **T8 的测试断言修正（非产品风险）**：函数不做关键词过滤，`Set-Cookie` 等普通文本会保留，但因 CRLF 等控制符已被删除，头注入在 HTTP 头层面无法成立。当前清理范围（C0 `\x00-\x1f`）未包含 DEL（`\x7f`）；现有实现对本任务范围内的头注入与路径穿越已足够，是否需要把 `\x7f` 纳入清理属于**超出本轮范围的潜在加固项**，未擅自修改，仅作后续建议。
2. **生产构建会覆盖 `.next`**：`npm run build` 以生产产物覆盖 `.next`，若此前有 `next dev` 在跑，其 HMR/客户端清单可能失配而出现 500（Wave 2.3 已记录该现象）。本轮只要求构建成功；如需继续用 dev server，应重启 `npm run dev`。`.next` 本身被 gitignore，不影响 Git 状态。
3. **测试运行依赖编译步骤**：当前未在 `package.json` 增加 `test` script（遵循"暂不增加 npm scripts"）。后续如要常态化，可在获授权后补 script（如先 `tsc -p tsconfig.test.json` 再 `node --test`），但本轮不做。
4. `undefined` 入参未在类型允许范围内，未做运行时测试；与 TypeScript 签名一致，无现实调用风险。

---

## 19. 三类证据的明确区分（防止证据混同）

| 证据类别 | 本轮状态 | 说明 |
|---|---|---|
| **A. 本轮直接调用真实 TypeScript 函数的单元测试** | 新增，10/10 PASS | 通过 tsc 编译真实 `api.ts` 后由 Node `node:test` 直接 `import` 调用 `parseContentDisposition`，无复制、无 mock、无 Python |
| **B. Wave 2.3 真实浏览器跨域下载证据** | 沿用，未改写 | 真实 Next/FastAPI/Postgres/JWT/跨域/浏览器 JS 验证 `response.headers.get('Content-Disposition')` 可读与真实下载，见原始 Wave 2.3 报告与 `e2e/browser_wave2_3_exposed_headers.py` |
| **C. 此前 Python 辅助解析证据** | 历史，仅作参考 | Wave 2.3 中对 RFC 5987 `filename*` 的 Python 解析逻辑副本验证；**不得视为真实 TypeScript 测试**，其证据缺口已由本轮 A 类证据闭合 |

本轮新增的 A 类证据与 B、C 互不替代：A 证明前端真实解析函数对 T1–T10 的行为正确；B 证明端到端跨域链路与浏览器可读头；C 仅为历史辅助。

---

## 最终验收结论

**PASS**

对照第十一章验收条件逐项满足：真实函数调用（是）、T1–T10 全过（10/10）、UTF-8 中文解码正确、`filename*` 优先级正确、普通 filename 兼容、非法编码无未捕获异常、路径安全（无 `/` `\`）、控制字符被清理、fallback 与真实实现一致、零新增 npm 依赖、TypeScript 0 错误、Next 生产构建成功、业务代码零修改、Git 无任何写操作（HEAD 与暂存区不变）。

本轮未提交、未推送，等待用户另行授权 Git 操作。
