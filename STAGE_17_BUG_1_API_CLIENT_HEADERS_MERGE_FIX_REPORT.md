# Stage 17 — BUG-1：API Client 请求头覆盖缺陷修复报告

- 任务编号：Stage 17 / BUG-1
- 实施日期：2026-12-03
- 任务性质：已确认生产缺陷的最小范围修复
- 实施模式：仅修改授权文件，**全程无 Git 写操作**
- 最终结论：**PASS**

---

## 1. 缺陷原因

`frontend/src/lib/api.ts` 的共享传输层 `authedFetch`（`apiFetch` 与 `apiFetchBlob` 共同入口）在两处构造 fetch 调用时，把调用方 `init` 放在对象展开的最后：

```ts
// 修复前（主请求）
const headers: Record<string, string> = {
  ...(FormData ? {} : { "Content-Type": "application/json" }),
  ...(token ? { Authorization: `Bearer ${token}` } : {}),
  ...((init?.headers || {}) as Record<string, string>),   // ① 整体覆盖
};
const resp = await fetch(`${BASE}${path}`, { headers, cache: "no-store", ...init }); // ② init 再次展开
```

两个叠加问题：

1. **请求头整体覆盖**：`init.headers` 在展开顺序最后，一旦调用方传入任何 headers（哪怕只有一个 `X-Trace`），内部构造的整个 headers 对象（含 `Authorization`）被整体替换，导致已认证请求丢失 JWT。401 重试请求存在同构问题。
2. **不安全类型假设 + 形态丢失**：旧代码用 `as Record<string, string>` 强转，对 `Headers` 实例和 `[string, string][]` 数组形态无法正确处理。
3. **附带安全面**：`{ ...init }` 在最后展开，调用方可通过 `init.cache` 覆盖固定的 `cache: "no-store"` 安全策略。

触发面：任何带自定义请求头的已认证请求（含 FormData 上传带 `X-Trace` 等头的场景）。

---

## 2. 修复前后的 headers 合并策略

### 2.1 修复前

```text
默认 Content-Type → 内部 Authorization → 调用方 headers（整体覆盖，优先级最高）
fetch 选项：内部字段 → ...init（init.cache 可覆盖 no-store）
```

### 2.2 修复后

新增两个模块内私有函数（不导出、不改变公共 API）：

- `normalizeHeaders(input?: HeadersInit)`：显式处理三种合法形态——`Headers` 实例（`forEach` 遍历）、`[string, string][]` 数组（逐对取值）、普通对象（`Object.entries`），归一化为普通对象。不使用不安全的 `as Record<string, string>` 假设。
- `buildHeaders(init, token)`：统一合并，主请求与 401 重试共用。

合并优先级（明确收口）：

```text
1. 非 FormData：默认 Content-Type: application/json；FormData：不设置（boundary 交浏览器）
2. 调用方自定义 headers 叠加（可覆盖默认 Content-Type、保留 X-* 等自定义头）
3. 内部 JWT Authorization 最后收口：本地有 token 时调用方无法覆盖/冲掉内部 Bearer；
   无 token 时不伪造 Authorization，调用方自带 Authorization 原样透传
```

fetch 选项改为 `{ ...init, headers, cache: "no-store" }`：`headers` 与 `cache` 放在展开之后，保证合并后的头生效且 no-store 不被调用方覆盖；`method`、`body`、`signal` 等其余 init 字段照常透传。

未改动：主动刷新（5 分钟窗口）、被动 401 刷新、singleflight、单次重试次数、刷新失败清理凭据与跳登录、AUTH_PATHS 白名单、`apiBase`、`parseContentDisposition` 等任何业务规则。

---

## 3. 修改文件清单

| 文件 | 性质 | 说明 |
|---|---|---|
| `frontend/src/lib/api.ts` | 生产代码（授权范围内） | 新增 `normalizeHeaders` / `buildHeaders`，主请求与重试改用统一合并；净增约 36 行，无删除业务逻辑 |
| `frontend/src/lib/__tests__/api.fetch.test.ts` | 测试（授权范围内） | 反转 2 个 BUG-1 固化断言；新增 HeadersInit 三形态 + cache 保护共 6 例 |
| `frontend/src/lib/__tests__/api.refresh.test.ts` | 测试（授权范围内） | 新增 401 重试自定义头保留 + Token 切换 1 例 |
| `frontend/src/lib/__tests__/api.blob.test.ts` | 测试（授权范围内） | 新增 Blob 自定义头 JWT 不丢失 1 例 |
| `STAGE_17_BUG_1_API_CLIENT_HEADERS_MERGE_FIX_REPORT.md` | 本报告 | 新增交付文档 |

未修改：`auth.ts`、`middleware.ts`、`app/**`、`components/**`、`backend/**`、`e2e/**`、`.github/**`、`package.json`、`package-lock.json`、`next.config.mjs`、生产 `tsconfig.json`、`tsconfig.test.json`、`.gitignore`。无新增依赖。

测试用例数变化：Vitest 41 → **48**（fetch 20→25、refresh 13→14、blob 8→9），无删除用例、无 `skip`/`only`/吞异常（grep 红线扫描 No matches found）。

---

## 4. 主请求与重试请求的验证证据

### 4.1 主请求 JWT 注入（api.fetch.test.ts）

| 用例 | 断言 |
|---|---|
| 普通对象 headers + 已登录 | `X-Trace` 与 `Bearer <token>` 同时存在 |
| `Headers` 实例 headers + 已登录 | 自定义头与内部 Bearer 正确合并 |
| `[string,string][]` 数组 headers + 已登录 | 自定义头与内部 Bearer 正确合并 |
| 调用方自带 `Authorization` + 已登录 | 内部 JWT 收口，实际发送 `Bearer <内部 token>`，调用方值不生效 |
| 无 token + 调用方自带 Authorization | 不伪造头，调用方值原样透传 |
| `init.cache = "force-cache"` | 实际 fetch `cache` 仍为 `"no-store"` |
| 已认证 + 仅传 `X-Trace`（原 FOLLOW-UP 反转） | `Authorization` 与 `X-Trace`、默认 JSON Content-Type 三者齐全 |

### 4.2 401 重试 JWT 更新（api.refresh.test.ts 新增用例）

带 `X-Trace: retry-trace` 的请求首次 401 → refresh 成功 → 单次重试：

- 业务请求恰好 2 次、refresh 恰好 1 次（无额外刷新、无无限重试）。
- 两次业务请求的 `X-Trace` 均为 `retry-trace`（自定义头在重试中保留）。
- 首次 `Authorization === Bearer <oldAccess>`，重试 `Authorization` 为新 Token 且不等于旧值。
- 两次请求 `cache` 均为 `no-store`。

原有 singleflight（并发只刷一次）、重试再 401 不循环并清理凭据、403/白名单/无 token 不刷新等 13 个用例全部继续通过，证明刷新机制零行为变化。

---

## 5. FormData 与 Blob 验证

### 5.1 FormData（api.fetch.test.ts）

- 请求头不含手动设置的 `Content-Type`（multipart boundary 仍由浏览器生成）。
- `body` 为原始 FormData 实例，自定义 `X-Trace` 保留。
- **修复点**：已登录 FormData 请求的 `Authorization: Bearer <token>` 不再丢失（修复前该用例无法断言 Authorization）。

### 5.2 Blob（api.blob.test.ts 新增用例）

- `apiFetchBlob` 带自定义头时 `Authorization` 与 `X-Trace` 同时存在，`cache` 为 no-store。
- 文件名解析（Content-Disposition）行为不变，返回 `trace.csv`。
- 原有 8 个 Blob 用例（RFC5987 优先级、format 回退、401 复用刷新重试、非 2xx 抛错）全部继续通过。
- Wave2.3 node:test 的 10 个 `parseContentDisposition` 解析用例未触碰、未复制。

---

## 6. 全量回归结果（实测，工作目录 frontend）

| 顺序 | 命令 | 结果 | 退出码 |
|---|---|---|---|
| 1 | `npm run test:unit`（vitest run） | **3 文件 48/48 PASS**（blob 9 + refresh 14 + fetch 25） | 0 |
| 2 | `npx tsc -p tsconfig.test.json` + `node --test .test-build/.../api.content-disposition.test.js` | TAP **tests 10 / pass 10 / fail 0**，tsc 0 错 | 0 |
| 3 | `npx tsc --noEmit` | **0 错误** | 0 |
| 4 | `npm run build` | **成功，22/22 页面，Middleware 34.5 kB** | 0 |
| 5 | `git diff --check` | 无空白错误（仅 LF→CRLF 提示） | 0 |
| 附 | `npm run test:coverage`（v8，无门槛） | 48/48 PASS；api.ts 语句 **97.31%** / 分支 **90.41%** / 函数 **100%** | 0 |

覆盖率对比 P0+P1 基线：api.ts 语句 96.74%→97.31%、分支 88.88%→90.41%。剩余未覆盖行 L69、L78-79、L132 为既有的主动刷新失败兜底等防御路径，非本次修复引入。

专项验证小结：

- 主请求 JWT 注入：通过（三种 HeadersInit 形态 + 内部收口）。
- 401 重试 JWT 更新：通过（旧 Token → 新 Token，自定义头保留，仅刷一次）。
- FormData：通过（无手动 Content-Type、boundary 归浏览器、Authorization 保留）。
- Blob：通过（JWT 不丢、文件名解析与错误路径不变）。

---

## 7. Git 状态

```text
branch          : master
HEAD            : 45b773ba0f0733ca12df2576ddf35191796b83b6（任务前后未变）
暂存区          : 空（git diff --cached --name-only 无输出）
Git 写操作      : 零（无 add/commit/push/checkout/restore/reset/rebase/merge/tag）
```

已跟踪文件 diff（`git diff --name-only`）：

```text
frontend/package-lock.json      # P0+P1 遗留，本轮未改
frontend/package.json           # P0+P1 遗留，本轮未改
frontend/src/lib/api.ts         # 本轮唯一生产代码改动
```

禁改路径核查（`git diff --name-only -- auth.ts middleware.ts package.json package-lock.json next.config.mjs tsconfig.json backend e2e .github`）：仅输出 P0+P1 遗留的 package 两个文件（本轮零修改），其余全部为空。新增测试文件与本报告为未跟踪文件，未自动加入暂存区。无生产凭据或真实 Token（测试 JWT 为本地构造的 `fake-signature` 虚拟值）。

---

## 8. 未解决风险

1. **行为变更的兼容性**：修复后调用方无法再用自定义 `Authorization` 覆盖内部 JWT（有 token 时）。这是任务书明确要求的安全收口；当前仓库内生产调用方未发现依赖旧覆盖行为的代码，但 P2/P5 组件测试接入后应继续观察。
2. **L132 主动刷新 catch 兜底**等既有未覆盖防御分支仍无测试，属 P0+P1 已记录范围，留待后续阶段，本任务不扩大范围。
3. 修复仅作用于浏览器端统一 API Client；后端鉴权中间件、CORS、RBAC、品牌隔离均未触碰，服务端行为无变化。
4. package.json / package-lock.json 的 P0+P1 改动仍处于未提交状态，与本任务一样等待人工统一验收决策。

---

## 9. 最终结论

**PASS**

- 缺陷根因（`init.headers` 整体覆盖 + 不安全类型假设 + cache 可被覆盖）已消除，主请求与 401 重试采用同一套类型安全的合并策略。
- 48 个 Vitest 用例与 10 个 Wave2.3 node:test 用例全部通过，TypeScript 0 错，Next.js 生产构建成功。
- 改动严格限制在授权的 4 个文件内，无新增依赖、无 Git 写操作、无安全机制削弱。
- 未顺手修复任何其他问题。任务到此停止，等待人工验收；不含 Git 提交，不进入 P2。
