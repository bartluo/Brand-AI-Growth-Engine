# Stage 17 — RISK-1：登录 next 参数开放重定向修复报告

- 任务编号：Stage 17 / RISK-1
- 实施日期：2026-12-03
- 任务性质：已确认安全风险的独立最小修复
- 实施模式：仅修改授权文件，**全程无 Git 写操作**
- 最终结论：**PASS WITH FOLLOW-UP**（follow-up 为浏览器级 E2E 补强，不影响修复有效性，见 §10）

---

## 1. 风险根因

修复前 `frontend/src/app/login/page.tsx` 的登录成功跳转：

```ts
const next = params.get("next") || "/";
// ...
storeAuth(resp.access_token, resp.refresh_token);
router.push(next);
```

`next` 来自 URL 查询参数，未经验证直接交给 `router.push`。虽然 middleware 与 api.ts 对 next 做了 `encodeURIComponent` 编码，但编码不等于安全校验。攻击者可构造：

```text
/login?next=//evil.example
/login?next=https://evil.example/phish
/login?next=javascript:alert(document.cookie)
```

诱导用户在真实站点完成登录后跳转到受控站点（钓鱼）或执行脚本协议，构成开放重定向（CWE-601）。注册页固定 `router.push("/")` 不受影响。

---

## 2. 修复前后的跳转行为

### 修复前

```text
params.get("next") || "/"  →  原样 router.push（任意 URL 均可）
```

### 修复后

新增模块内私有函数 `safeNextPath(raw)`（不导出，不扩大生产公共 API），登录成功只导航其返回值：

```text
params.get("next")  →  safeNextPath()  →  router.push(校验后的站内路径或 "/")
```

`safeNextPath` 的四层防线（不依赖单一正则，结合标准 URL 解析）：

1. **类型与空值**：非字符串或空串 → `/`（同时覆盖"未提供 next 默认 /"）。
2. **控制字符**：逐字符扫描，任何 `charCode <= 0x1f` 或 `0x7f`（NULL/TAB/换行/DEL 等）→ `/`。
3. **反斜杠混淆**：包含 `\` → `/`（浏览器可能把 `\` 规范化为路径分隔符，如 `/\evil.example`）。
4. **单斜杠前缀 + 标准 URL 同源校验**：
   - 必须以单个 `/` 开头；`//`、`///` 开头（协议相对 URL）直接拒绝；不以 `/` 开头（含 `javascript:`、`data:`、`https:` 等协议）直接拒绝。
   - 通过 `new URL(raw, window.location.origin)` 标准解析，解析异常 → `/`；解析后 `origin` 不等于当前站点 origin → `/`。
   - SSR 守卫：`typeof window === "undefined"` 时以 `http://localhost` 为基准，保证组件在服务端预渲染不抛错。

合法站内路径（含查询参数与 hash）原样保留返回，不做截断或重编码。

---

## 3. 非法输入处理规则

| 输入 | 处理结果 | 拦截防线 |
|---|---|---|
| `null` / 缺失 / 空串 | `/` | 空值守卫 |
| `https://evil.example` | `/` | 非 `/` 开头 |
| `http://evil.example` | `/` | 非 `/` 开头 |
| `//evil.example` | `/` | 协议相对前缀 |
| `///evil.example` | `/` | 协议相对前缀 |
| `javascript:alert(1)` | `/` | 非 `/` 开头 |
| `data:text/html,...` | `/` | 非 `/` 开头 |
| `/\evil.example`（反斜杠混淆） | `/` | 反斜杠防线 |
| `\\evil.example` | `/` | 反斜杠防线 |
| 含 TAB / NULL 等控制字符 | `/` | 控制字符防线 |
| 畸形 URL（URL 构造抛错） | `/` | try/catch 兜底 |
| `/reports`、`/settings/profile` | 原样放行 | 同源校验通过 |
| `/reports?page=2`、`/reports#history` | 原样保留 query/hash | 同源校验通过 |

---

## 4. 修改文件清单

| 文件 | 性质 | 说明 |
|---|---|---|
| `frontend/src/app/login/page.tsx` | 生产代码（授权范围内） | 新增私有 `safeNextPath`（约 23 行），`next` 取值改走校验；表单、防重提、错误展示、storeAuth 接线均未改 |
| `frontend/src/app/login/__tests__/login.page.test.tsx` | 测试（新建，授权范围内） | 18 个 RTL 用例 |
| `STAGE_17_RISK_1_LOGIN_REDIRECT_FIX_REPORT.md` | 本报告 | 新增交付文档 |

未修改：`auth.ts`、`api.ts`、`middleware.ts`、`register/page.tsx`、`components/**`、`backend/**`、`e2e/**`、`.github/**`、`package.json`、`package-lock.json`、`vitest.config.ts`、`setup.ts`。无新增依赖。

测试策略：`vi.mock("@/lib/api")` 拦截登录请求、`vi.mock("next/navigation")` 提供 `useRouter`（push spy）与 `useSearchParams`、`vi.mock("next/link")` 隔离 App Router 上下文；**`storeAuth` 使用真实 auth 模块**，通过 localStorage 副作用断言凭据写入。无 `skip`/`only`/吞异常（grep 红线扫描 No matches found）。

---

## 5. 合法路径测试结果（5/5 PASS）

| 用例 | next 输入 | router.push 实际参数断言 |
|---|---|---|
| 缺失 next 参数 | `null` | `"/"` |
| 普通站内路径 | `/reports` | `"/reports"` |
| 多级站内路径 | `/settings/profile` | `"/settings/profile"` |
| 保留查询参数 | `/reports?page=2` | `"/reports?page=2"` |
| 保留 hash | `/reports#history` | `"/reports#history"` |

每个用例都断言 `push` 的**真实参数**（`toHaveBeenCalledWith(expected)`），而非仅断言被调用。

---

## 6. 非法路径测试结果（9/9 PASS）

覆盖任务书要求的全部 8 类非法输入（控制字符拆 TAB/NULL 两例，共 9 例）：

| 用例 | 恶意输入 | 断言 |
|---|---|---|
| https 绝对外链 | `https://evil.example` | push 仅以 `"/"` 调用，且 `not.toHaveBeenCalledWith(恶意值)` |
| http 绝对外链 | `http://evil.example` | 同上 |
| 协议相对 URL | `//evil.example` | 同上 |
| 三斜杠协议相对 | `///evil.example` | 同上 |
| javascript 协议 | `javascript:alert(1)` | 同上 |
| data 协议 | `data:text/html,<script>...` | 同上 |
| 反斜杠混淆 | `/\evil.example` | 同上 |
| TAB 控制字符 | `/reports<TAB>?page=2` | 同上 |
| NULL 控制字符 | `/rep\x00orts` | 同上 |

恶意字符串在任何一条执行路径上都不会原样到达 `router.push`（双重断言：push 恰好 1 次且参数为 `/`，并显式否定恶意值）。

---

## 7. 登录流程回归结果（4/4 PASS）

14. **先存 Token 再导航**：在 `push` mock 实现内断言触发瞬间 localStorage 的 `bage.access_token` / `bage.refresh_token` 已落盘，固化"先凭据后跳转"顺序；同时校验登录请求 path、method=POST 与 body 中的 username/password。
15. **登录失败**：apiFetch reject 后红色错误文案出现、两个 LS key 均为 null、`push` 零调用。
16. **防重复提交**：连续两次 click 提交按钮，第二次命中 `disabled`，断言 apiFetch 与 push 均恰好 1 次。
17. **非法 next 不影响登录**：`next=//evil.example` 下登录仍成功、凭据正常写入，导航安全回退 `/`。

---

## 8. 全量测试结果（实测，工作目录 frontend）

| 顺序 | 命令 | 结果 | 退出码 |
|---|---|---|---|
| 1 | `npx vitest run src/app/login/__tests__/login.page.test.tsx` | **18/18 PASS** | 0 |
| 2 | `npm run test:unit`（全量 vitest run） | **4 文件 66/66 PASS**（P1 的 48 + 本次 18） | 0 |
| 3 | `npx tsc -p tsconfig.test.json` + Wave2.3 `node --test` | TAP **tests 10 / pass 10 / fail 0**，tsc 0 错 | 0 |
| 4 | `npx tsc --noEmit` | **0 错误** | 0 |
| 5 | `npm run build` | **构建成功**，22 路由，Middleware 34.5 kB | 0 |
| 6 | `git diff --check` | 无空白错误（仅 LF→CRLF 提示） | 0 |

测试总数变化：Vitest 48 → **66**；Wave2.3 node:test 维持 10/10，未被触碰或迁移。

---

## 9. Git 状态与文件边界

```text
branch          : master
HEAD            : 45b773ba0f0733ca12df2576ddf35191796b83b6（任务前后未变）
暂存区          : 空（git diff --cached --name-only 无输出）
Git 写操作      : 零（无 add/commit/push/checkout/restore/reset/clean/rebase/merge/tag）
```

已跟踪文件 diff：

```text
frontend/package-lock.json      # P0+P1 遗留，本轮未改
frontend/package.json           # P0+P1 遗留，本轮未改
frontend/src/lib/api.ts         # BUG-1 遗留，本轮未改
frontend/src/app/login/page.tsx # 本轮唯一生产代码改动
```

禁改路径核查（`git diff --name-only -- auth.ts api.ts middleware.ts register components package*.json vitest.config.ts backend e2e .github`）：仅输出历史遗留的 package 两个文件与 api.ts，本轮对它们零修改；register、middleware、auth、backend、e2e、.github 均无输出。新测试文件与本报告为未跟踪文件，未自动暂存。无新增依赖、无生产凭据或真实 Token（测试 token 为 `test-access-token` 等明确虚拟值）。P0+P1 与 BUG-1 的未提交变更完整保留。

---

## 10. 未解决风险

1. **FOLLOW-UP（E2E 补强）**：本修复的验证在 Vitest + happy-dom 组件层完成，`router.push` 是 mock。Next 运行时对异常输入的真实导航行为、以及 middleware 302 链路中 `?next=` 的端到端表现，建议在 P6 E2E 规范化阶段补一条真实浏览器用例（构造恶意 next 登录后断言最终停留在站内 `/`）。不阻塞本次修复。
2. **api.ts 401 跳转路径**：api.ts 中 `window.location.href = "/login?next=" + encodeURIComponent(...)` 的 next 来源是当前页面 pathname+search（非用户自由文本参数），且同样经过编码，本次核查未发现可利用入口；该文件在禁改清单内，保持不动，登记备查。
3. **历史风险项状态**：P2 设计报告登记的 RISK-2（`bage.user` 死 key）、RISK-3（`fetchMe` 死代码）、RISK-4（无服务端令牌吊销）、RISK-5（双端过期口径差）、RISK-6（middleware 重复解码）均不在本任务范围，维持原状态，未顺手修改。
4. 修复仅作用于登录页导航；服务端 JWT/RBAC/CORS/品牌隔离未触碰，无安全机制削弱。

---

## 11. 最终结论

**PASS WITH FOLLOW-UP**

- 开放重定向根因已消除：登录成功后的 `next` 必须通过类型/控制字符/反斜杠/单斜杠前缀/标准 URL 同源五层校验，任何非法值安全回退 `/`，合法站内路径（含 query/hash）完整保留。
- 18 个新测试全部通过，全量 66 个 Vitest 与 10 个 node:test 用例零回归，TypeScript 0 错，Next.js 生产构建成功。
- 改动严格限制在授权的登录页与其测试文件内，无新增依赖、无 Git 写操作、无其他业务模块改动。
- 唯一 follow-up 是 P6 阶段补真实浏览器 E2E 验收，不影响本修复的安全性判定。

任务到此停止，等待人工验收；不含 Git 提交，不包含 P2 Auth 测试实施，未顺手修改其他问题。
