# Stage 17 — T4 前端测试体系建设 · P0 + P1 实施报告

- 任务编号：Stage 17 / T4 / P0 + P1
- 实施模式：允许范围内代码修改、devDependencies 安装、测试执行；**全程无 Git 写操作**
- 实施日期：2026-12-03
- 依据文档：`STAGE_17_T4_FRONTEND_TEST_ARCHITECTURE_DESIGN_REPORT.md`
- 最终结论：**P0、P1 全部验收项通过，可进入 P2（Auth 测试）评审**

---

## 1. 执行摘要

| 维度 | 结果 |
|---|---|
| Wave2.3 node:test 原有 10 例 | **10/10 PASS**，源文件与配置零改动 |
| 新增 Vitest 测试 | **41/41 PASS**（3 个测试文件 + 1 个公共辅助） |
| 生产 TypeScript 检查（`tsc --noEmit`） | **0 错误** |
| Next.js 生产构建（`next build`） | **成功，22/22 页面，exit 0** |
| `git diff --check` | **无空白错误，exit 0** |
| 生产业务代码改动 | **零**（api.ts / auth.ts / middleware / components / app / backend / e2e / CI 全部零 diff） |
| Git 写操作 | **零**（无 add / commit / push / 分支操作） |
| 安全机制削弱 | **无**（JWT / RBAC / 品牌隔离 / CORS 均未触碰） |

实施中发现 1 个真实生产缺陷（`init.headers` 覆盖 `Authorization`），按任务书第七节**只记录、不改生产代码**，并以 FOLLOW-UP 用例固化现状。

---

## 2. 执行前基线（Phase A，实测）

### 2.1 Git 基线

```text
branch : master
HEAD   : 45b773ba0f0733ca12df2576ddf35191796b83b6（与 origin/master 同步）
```

实施前 `git status --short`：已跟踪文件全部 clean，仅存在历史未跟踪文档 / 脚本 / e2e artifacts（与本任务无关，未触碰）。无用户未提交的已跟踪修改，因此不存在覆盖风险。

### 2.2 工具链实测版本

| 工具 | 版本 |
|---|---|
| Node.js | v22.22.2 |
| npm | 10.9.7 |
| Next.js | 15.5.29 |
| React / react-dom | 19.0.0 |
| TypeScript | 5.7.2 |
| lockfileVersion | 3（保持不变） |

### 2.3 基线测试与检查（实施前）

| 命令 | 结果 | 退出码 |
|---|---|---|
| `tsc -p tsconfig.test.json` | 编译成功，产物写入 `.test-build/` | 0 |
| `node --test .test-build/.../api.content-disposition.test.js` | TAP `# tests 10 / # pass 10 / # fail 0` | 0 |
| `tsc --noEmit`（生产） | 0 错误 | 0 |
| `git check-ignore .test-build/` | 命中忽略规则 | 0 |

基线即全绿，未出现"实施前失败"情形。

---

## 3. P0：Wave2.3 测试资产保护

### 3.1 受保护文件（全程零 diff）

```text
frontend/tsconfig.test.json
frontend/src/lib/__tests__/api.content-disposition.test.ts
.gitignore（含 frontend/.test-build/ 规则）
```

经 `git diff --name-only` 对上述路径逐一核验，输出为空：

- 未修改、未迁移、未删除原有 10 个 node:test 用例；
- 未把 node:test 测试改写为 Vitest；
- 未改动任何原断言与测试目标；
- 未因 Vitest 配置冲突而排除或跳过原测试。

### 3.2 Vitest 与 node:test 的隔离

`frontend/vitest.config.ts` 中：

- `include` 仅收集 `src/**/*.test.{ts,tsx}`；
- `exclude` 显式排除 `**/node_modules/**`、`**/.next/**`、`**/.test-build/**`、`**/coverage/**`；
- 额外显式排除 `**/api.content-disposition.test.ts`，保证 Vitest **绝不收集** Wave2.3 的 node:test 源文件。

两套测试独立入口、独立运行，互不干扰（实测见 §7）：

- node:test：`tsc -p tsconfig.test.json` + `node --test .test-build/...`
- Vitest：`npm run test:unit`

---

## 4. P1：依赖安装与兼容性处理

### 4.1 依赖冲突的真实处理（未使用 --force / --legacy-peer-deps）

首次按任务书版本范围安装时，npm 解析到最新 **vite@7**，触发 ERESOLVE：

```text
npm error Could not resolve dependency:
npm error peer @types/node@"^20.19.0 || >=22.12.0" from vite@7.1.7
npm error node_modules/vite
npm error   dev vite@"*" from the root project
npm error   Conflicting peer dependency: @types/node@22.10.2（项目现有版本）
```

处理原则：不使用 `--force`、不使用 `--legacy-peer-deps`、不升级现有 `@types/node@22.10.2`、不升级 Next/React/TS。

解决方案：将 **vite 显式钉在 6.x 主线（`vite@^6.4.6`）** 作为直接 devDependency。vite 6 的 peer 要求为 `@types/node ^18 || >=20`，与现有 22.10.2 兼容；vitest 3.2 官方支持 vite 6。重新安装后无 ERESOLVE、无 peer 警告。

> 网络说明：默认官方 registry 在本环境安装停滞（进程存活但 CPU 近零、长时间无产出）。终止后改用命令行参数 `--registry=https://registry.npmmirror.com` 重试，**未修改项目或全局 `.npmrc`**，18 秒完成。

### 4.2 实际安装版本（npm 最终解析，均在批准范围内）

| 包名 | package.json 声明 | 实测安装 | 类型 |
|---|---|---|---|
| vitest | ^3.2.7 | 3.2.7 | devDependency |
| vite | ^6.4.6 | 6.4.6 | devDependency（钉主版本解冲突） |
| @vitest/coverage-v8 | ^3.2.7 | 3.2.7 | devDependency（coverage provider） |
| happy-dom | ^15.11.7 | 15.11.7 | devDependency |
| @testing-library/react | ^16.3.3 | 16.3.3 | devDependency（React 19 兼容） |
| @testing-library/user-event | ^14.6.14 | 14.6.14 | devDependency |
| @testing-library/jest-dom | ^6.10.0 | 6.10.0 | devDependency |
| @vitejs/plugin-react | ^4.7.0 | 4.7.0 | devDependency |

- 全部为 **devDependencies**，不进入生产依赖、不进入客户端 bundle；
- 现有 `dependencies`（next / react / echarts 等）零改动；
- `@types/node` 保持 22.10.2 未升级；
- `package-lock.json` 已同步更新（lockfileVersion 仍为 3）。

### 4.3 package.json 脚本变更

保留原 `dev / build / start / lint` 四个脚本不动，新增三个：

```json
"test:unit": "vitest run",
"test:watch": "vitest",
"test:coverage": "vitest run --coverage"
```

本轮**不设置覆盖率硬性门槛**（符合任务书要求）。

### 4.4 新增配置文件

**`frontend/vitest.config.ts`**：React 插件、happy-dom 默认环境、`@/*` 别名（与 tsconfig paths 一致，指向 `./src`）、全局 setup、明确 include/exclude、v8 coverage 范围限定 `src/lib`。不加载真实 `.env`，不修改 `next.config.mjs`，不覆盖生产 tsconfig。

**`frontend/src/test/setup.ts`**：仅注册 jest-dom 匹配器并在每个用例后 `cleanup()`，不植入任何生产逻辑、不读取真实凭据。

---

## 5. P1：API Client 测试设计与覆盖

### 5.1 测试文件清单

| 文件 | 用例数 | 职责 |
|---|---|---|
| `src/lib/__tests__/api.fetch.test.ts` | 20 | HTTP 方法、JWT 注入、FormData、错误处理、Base URL、FOLLOW-UP 固化 |
| `src/lib/__tests__/api.refresh.test.ts` | 13 | 主动刷新、401 被动重试、singleflight、刷新失败退出 |
| `src/lib/__tests__/api.blob.test.ts` | 8 | Blob 下载、文件名回退、错误、401 重试 |
| `src/lib/__tests__/helpers.ts` | （辅助，非测试） | 虚拟 JWT 构造、Response 替身、fetch mock、storage 清理 |
| **合计** | **41** | |

### 5.2 黑盒原则与测试隔离

- 全部通过 `api.ts` 公共导出（`apiFetch` / `apiFetchBlob` / `apiBase`）驱动，**未给 api.ts / auth.ts 增加任何 export、未改任何业务代码**；
- 内部 `doRefresh / shouldProactiveRefresh / authedFetch / singleflight` 均通过公共入口的可观察行为间接覆盖；
- fetch 经 `vi.spyOn(globalThis, "fetch")` 拦截，记录真实入参，断言**实际 url/options**而非仅断言 mock 被调用；
- 所有 token 为本地构造的虚拟 JWT（header.payload.`fake-signature`，仅含测试字段），报告与日志不含任何真实凭据；
- 每个 `describe` 内 `beforeEach` 清 localStorage/cookie、`afterEach` `vi.restoreAllMocks()`，用例间无顺序依赖；
- 不访问真实网络、数据库、第三方服务或真实账号。

### 5.3 任务书 §5 各项要求落点

| 任务书要求 | 覆盖用例（所在文件） |
|---|---|
| GET/POST/PUT/PATCH/DELETE、body、headers、no-store、204、JSON 解析 | fetch：HTTP 方法组 7 例 |
| JWT Bearer 注入 / 无 token 不伪造 / 白名单 / 自定义头 | fetch：JWT Bearer 组 3 例 |
| FormData 不强制 Content-Type、boundary 交浏览器、其他头保留 | fetch：FormData 1 例 |
| 主动刷新（窗口内/外、有无 refresh token、过期 payload） | refresh：主动刷新组 4 例 |
| 401 被动刷新、单次重试、新 token、非 401 不刷新、重试再 401 不循环 | refresh：被动刷新组 5 例 |
| Singleflight 并发只刷新一次、不挂起、不重复退出 | refresh：singleflight 1 例（3 并发，refresh 仅 1 次） |
| 刷新失败 / 网络错误 / 清理凭据 / 跳登录 / next 参数 / 不无限重试 | refresh：退出处理组 3 例 |
| detail / message / 非 JSON / 空响应 / 网络异常 / 非 2xx | fetch：错误处理组 6 例 |
| Blob 成功 / filename / RFC5987 优先级 / 缺省回退 / 非 2xx / 401 重试 | blob：8 例 |
| Base URL 默认值 / 拼接 / 环境变量切换 / 不触生产地址 | fetch：apiBase 组 2 例 |

### 5.4 关于"刷新失败跳转"的 PARTIAL 说明

任务书允许在无法可靠验证浏览器跳转时标记 PARTIAL。实测 happy-dom 对 `window.location.href = ...` 会**同步规范化 URL**，因此三个退出处理用例均能可靠断言：

- 凭据被清空（localStorage 两个 key 为 null）；
- `window.location.href` 含 `/login` 与 `next=`，且 `decodeURIComponent` 后含原路径；
- 已在 `/login` 页时不重复跳转。

**结论：本项无需标记 PARTIAL，已完整验证。** 测试未使用危险的全局 location 重定义，仅用 `history.pushState` 预置路径。

### 5.5 覆盖率（v8，参考值，未设门槛）

```text
File      | % Stmts | % Branch | % Funcs | % Lines
All files |   84.32 |    80.72 |      70 |   84.32
api.ts    |   96.74 |    88.88 |     100 |   96.74   （未覆盖 69、78-79、93）
auth.ts   |      75 |       55 |      50 |      75   （未覆盖 RBAC 纯函数，属 P2/P3）
```

- `api.ts` 函数覆盖 100%；未覆盖行是 RFC5987 解码异常回退（69）、filename 最终 fallback（78-79）、主动刷新失败不阻塞的 catch（93）——其中文件名解析的边界已由 Wave2.3 node:test 10 例独立守护，未在 Vitest 重复造轮子；
- `auth.ts` 的未覆盖部分是 `canAccess / hasAction / ROLE_MENUS / ACTION_ROLES` 等 RBAC 纯函数，按路线图属后续 P2/P3，本轮不提前扩张范围。

---

## 6. 发现的生产缺陷（只记录，未修复）

### BUG-1（FOLLOW-UP）：`init.headers` 整体覆盖内部鉴权头，丢失 Authorization

- 位置：`frontend/src/lib/api.ts` 第 104 行（重试路径第 115 行同构）

```ts
const resp = await fetch(`${BASE}${path}`, { headers, cache: "no-store", ...init });
```

- 机理：`...init` 在对象字面量最后展开。当调用方传入 `init.headers`（任意自定义头）时，会**整体替换**前面构造好的 `headers` 对象（其中含 `Authorization: Bearer ...` 与默认 `Content-Type`），而不是合并。
- 后果：任何"已登录 + 带自定义请求头"的请求都会静默丢失 Bearer token，可能被后端判为 401，进而进入刷新/重试甚至跳登录流程。
- 测试如何发现：FormData 用例（带 `X-Trace` 自定义头）断言 Authorization 时得到 `undefined`，经独立探针排除测试构造问题后定位。
- 当前处置：**未改生产代码**。新增 1 条 `FOLLOW-UP` 用例如实固化当前行为，并在另一条相关用例注释中说明同源性。
- 建议修复方向（待批准，不在本轮）：先合并 `...init` 再覆盖 headers，例如把 `headers: { ...headers, ...(init.headers as Record<string,string>) }` 与其余 init 字段分离，避免整体覆盖。修复后应同步把 FOLLOW-UP 用例断言反转。

> 说明：该缺陷此前已在设计报告的风险清单中有同类提示，本轮通过真实执行测试首次获得可复现证据。除 BUG-1 外，本轮未发现 api.ts 其他行为与实现不符之处。

---

## 7. 完整回归结果（Phase E）

| # | 回归项 | 命令 | 结果 | 退出码 |
|---|---|---|---|---|
| 1 | Wave2.3 node:test | `tsc -p tsconfig.test.json` + `node --test ...` | tests 10 / pass 10 / fail 0 | 0 |
| 2 | Vitest 全量 | `npm run test:unit` | 3 文件 / **41 passed** | 0 |
| 3 | Vitest 隔离性 | 配置 exclude + 实测收集列表 | 仅收集 3 个新文件，未含 content-disposition | 0 |
| 4 | 生产类型检查 | `tsc --noEmit` | 0 错误（含新测试文件） | 0 |
| 5 | 生产构建 | `npm run build` | 22/22 页面成功，Middleware 正常 | 0 |
| 6 | 覆盖率命令 | `npm run test:coverage` | v8 报告正常生成，无门槛 | 0 |
| 7 | 空白检查 | `git diff --check` | 无错误 | 0 |
| 8 | 禁改文件核查 | `git diff --name-only -- <禁改路径>` | 输出为空 | 0 |
| 9 | Wave2.3 资产核查 | `git diff --name-only -- tsconfig.test.json 等` | 输出为空 | 0 |
| 10 | 产物忽略 | `git check-ignore coverage/ .test-build/` | 均命中 | 0 |

测试红线扫描：对三个测试文件 grep `skip|only|catch(`，**无 `test.skip/describe.skip/it.skip/it.only`、无吞异常 try/catch、无空断言用例**。

PowerShell 下 vitest 的红色 `NativeCommandError` 提示是其把 TTY 进度写到 stderr 的显示现象，以退出码 0 与全绿汇总为准，非失败。

---

## 8. 文件变更清单（精确）

### 8.1 已跟踪文件修改（2 个，均在任务书允许范围）

```text
M frontend/package.json        （+3 scripts、+8 devDependencies，dependencies 与原脚本不动）
M frontend/package-lock.json   （npm 同步，lockfileVersion 3 不变）
```

### 8.2 新增未跟踪文件（6 个，均在允许的测试/配置范围）

```text
frontend/vitest.config.ts
frontend/src/test/setup.ts
frontend/src/lib/__tests__/api.fetch.test.ts
frontend/src/lib/__tests__/api.refresh.test.ts
frontend/src/lib/__tests__/api.blob.test.ts
frontend/src/lib/__tests__/helpers.ts
```

### 8.3 零改动核验（任务书第七节禁改范围）

以下路径 `git diff` 全部为空：`frontend/src/lib/api.ts`、`auth.ts`、`middleware.ts`、`components/**`、`app/**`、`backend/**`、`e2e/**`、`.github/**`、`docker-compose.yml`、`DEPLOYMENT.md`、`SECURITY.md`、`README.md`、`tsconfig.json`、`tsconfig.test.json`、`next.config.mjs`、`.gitignore`。

### 8.4 本地产物（已被 gitignore，不入库）

```text
frontend/.test-build/    （node:test 编译产物，Wave2.3 既有规则）
frontend/coverage/       （v8 覆盖率报告，命中既有 coverage/ 规则）
frontend/.next/          （next build 产物，既有规则）
```

---

## 9. 安全与质量红线对照

| 红线 | 遵守情况 |
|---|---|
| 不降低 JWT 安全要求 | 未触碰鉴权/刷新规则；测试用虚拟 JWT，签名验证仍由后端负责 |
| 不绕过 RBAC | 未改 `canAccess/hasAction` 及权限矩阵；本轮未测 RBAC（留 P3） |
| 不取消品牌隔离 | 未改 brand_id 传递；本轮未涉及 |
| 不用生产凭据 | 全部 token 为本地虚拟值，无真实账号/密钥 |
| 不提交真实 .env | 未创建/修改任何 env 文件，配置不加载 .env |
| 不把测试账号密码写入生产配置 | 无 |
| 不用 mock 替代关键安全集成测试 | 前端单测仅证前端行为；401/403/租户的安全结论仍由 L4 E2E + 后端 pytest 承担 |
| 不用静态断言冒充浏览器验收 | 未声称任何 E2E；本轮均为真实执行的 Vitest/node:test |
| 不破坏 Wave2.3 测试 | 10/10 保持，文件零改动 |
| 不改 API 契约 | api.ts 零改动 |
| 不写无价值测试 | 每例断言真实 fetch 入参/返回/副作用，无纯 mock 调用断言 |
| 不改生产代码迎合测试 | BUG-1 仅固化现状并上报，未改 api.ts |

---

## 10. 回滚方案

本轮无 Git 写操作，回滚不涉及提交历史，分两层：

1. **仅回退测试、保留依赖**：删除 §8.2 的 6 个新增文件，并把 `package.json` 的 3 个 test 脚本移除即可；node_modules 与 lockfile 保留不影响生产构建。
2. **完全回退（含依赖）**：
   - 删除 6 个新增文件；
   - `git checkout -- frontend/package.json frontend/package-lock.json`（恢复到 HEAD 45b773b 版本）；
   - 删除 `frontend/coverage`、重建 `.next`（可选）；
   - `.test-build` 为 Wave2.3 既有产物，按其原有规则处理，不属于本轮回滚对象。
3. 回退后验证：`tsc --noEmit` 与 `npm run build` 应恢复到本任务前状态；Wave2.3 node:test 不受影响。

> 注：任务书禁止本轮使用 `git checkout/restore`，上述命令仅作为**后续经批准的回滚手册**，本轮未执行。

---

## 11. 验收标准逐条核对

### P0

- [x] Wave2.3 node:test 10/10 PASS
- [x] 原有测试文件无改动（git diff 为空）
- [x] 原有测试配置无改动（tsconfig.test.json git diff 为空）
- [x] `.test-build` 仍被忽略（check-ignore exit 0）

### P1

- [x] Vitest 稳定启动（vitest 3.2.7，happy-dom 环境）
- [x] API Client 测试真实执行（41 例，断言真实 fetch 入参）
- [x] 主动刷新覆盖（4 例）
- [x] 401 被动刷新与重试覆盖（5 例）
- [x] Singleflight 并发刷新覆盖（1 例，3 并发 refresh 仅 1 次）
- [x] 刷新失败退出覆盖（3 例，无 PARTIAL，happy-dom 可可靠验证跳转）
- [x] FormData 覆盖（1 例 + 1 个 BUG 固化例）
- [x] Blob 下载覆盖（8 例）
- [x] 错误处理覆盖（6 例）
- [x] API Base URL 覆盖（2 例）

### 项目回归

- [x] TypeScript 0 错误
- [x] Next.js build 成功（22/22）
- [x] node:test 10/10
- [x] Vitest 41/41
- [x] `git diff --check` 无错误
- [x] 无意外生产代码修改（禁改路径零 diff）
- [x] 无 Git 写操作、无分支/HEAD/暂存区变更

---

## 12. 未决事项与下一步建议

1. **BUG-1 处置决策**：是否单独立项修复 `init.headers` 覆盖问题。建议在 P2 之前或同期修复，因为它直接影响鉴权可靠性；修复后需反转 FOLLOW-UP 用例断言。
2. **镜像源仅是临时手段**：本轮用 `--registry` 命令行参数安装，未持久化。后续 CI 仍走官方源；若 CI 出现同类停滞，再评估是否在 CI 配置层（非项目 .npmrc）处理。
3. **vite 主版本锁定**：为规避 vite 7 的 peer 冲突而钉在 6.x。未来升级 `@types/node` 到 ≥22.12 后，可重新评估 vite 7。
4. **覆盖率门槛**：本轮按要求不设硬阈值。建议 P2/P3 完成后再讨论分层阈值（如 lib 纯函数行覆盖率门槛），避免早期门槛阻碍建设。
5. **进入 P2 的前置确认**：P2（Auth 测试）将更多触达 auth.ts 与登录 UI，需先确认 BUG-1 的处理优先级，避免在已知鉴权缺陷上叠加测试。
6. 本任务新增文件与 package.json/lock 变更**尚未提交**（按要求无 Git 写操作），是否提交、如何分组提交等待用户授权。

---

## 13. 最终结论

**P0 + P1 实施完成且全部验收通过。**

- 两套测试体系（node:test 与 Vitest）已并存且严格隔离，Wave2.3 资产零损伤；
- Vitest 3.2 + happy-dom + React Testing Library 与 Next.js 15 / React 19 / TS 5.7 实测兼容，生产构建与类型检查零影响；
- API Client 的鉴权、主动/被动刷新、singleflight、退出、错误、Blob、Base URL 已有 41 个真实执行的自动化用例守护；
- 全程零生产代码改动、零安全削弱、零 Git 写操作；
- 发现并如实固化 1 个生产缺陷 BUG-1，等待处置决策。

**建议：READY FOR P2 REVIEW**（进入 P2 前先决策 BUG-1）。
