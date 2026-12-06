# STAGE 17 — T3 报告导出鉴权修复设计审查报告

> 性质：只读审查 + 技术设计。未修改任何代码、API、权限或数据库。
> 审查日期：2026-12-01
> 目标：修复报告导出绕过统一认证、硬编码本机地址的缺陷；复用现有 JWT/权限/租户体系；不改 API 契约、不新增权限。

---

## 1. 任务目标

让报告导出请求经由统一 API 客户端携带 JWT、使用环境化后端地址，并保持现有 `report.export` 权限与多租户隔离有效；优先选择改动小、不破坏现有接口的方案。

## 2. 当前实现情况（实测）

- 前端 `frontend/src/app/reports/page.tsx:38-40` 的 `exportUrl()` **硬编码** `http://127.0.0.1:8000`，未使用 env / apiBase。
- 同文件 `:60-64` 三个原生 `<a href target="_blank">`（markdown/csv/json），属浏览器顶层导航，**无法附加 Authorization / X-API-Key 头**，也不带 localStorage 中的 JWT；同页普通查询走统一 apiFetch，导出完全绕过。
- 全前端 grep 无 blob / createObjectURL / download=，无现成文件下载封装。
- 后端 `backend/app/routers/dashboard.py:65-81`：`GET /api/v1/reports/export`，查询参数 brand_id/report_type/period/format（均有正则约束）；守卫 `dependencies=[Depends(require_permission("report.export"))]`（:66）；**函数体内无品牌归属复核**，隔离依赖全局 BrandAccessMiddleware。
- 中间件链（main.py:73-84，外→内）：SecurityHeaders → CORS → RateLimit → Audit → BrandAccess → Auth → 路由。Auth 识别 Bearer / X-API-Key / query api_key，统一写 request.state.auth。
- 响应：数据即时生成、全量内存（各 section 带 limit 5/10，体量小）；返回普通 `Response`（非 Streaming/FileResponse）；固定 ASCII 文件名 report.{json,csv,md}，**无中文文件名、无 filename*/RFC5987**；CSV 带 utf-8 BOM。
- 审计：router 内无显式 AuditLog 调用，仅 AuditMiddleware 每请求落 path 级记录（method/path/脱敏 query/status/brand_id/auth_type/user_id），无独立 report.export 动作码。
- 多租户：brand_id 完全取自 query，reports.py 所有查询以该 brand_id WHERE；越权防护唯一闸门是 BrandAccessMiddleware 的 can_access_brand。

## 3. 已发现问题

1. 硬编码 `127.0.0.1:8000`，非本机部署环境导出不可用。
2. 裸 `<a>` 不带凭证：strict 下必然 401（功能损坏）；而 `rbac_strict` 默认 False（config.py:88），宽松模式下匿名/越权不拦截（失防）。
3. 租户隔离全部押在全局中间件的 strict 开关，端点层缺纵深防御。

## 4. 根因分析

导出采用浏览器顶层导航而非受控 fetch，脱离了 apiFetch 的认证注入、401 刷新与跳转逻辑；安全上未在端点内做归属复核，形成对单一中间件开关的强依赖。

## 5. 推荐技术方案（两方案比较）

### 方案 A：统一客户端 fetch + Blob 下载（推荐）

- 在 `frontend/src/lib/api.ts` 新增 `apiFetchBlob(path)`：复用现有 BASE（来自 NEXT_PUBLIC_API_BASE，非硬编码）、Bearer 注入、401 刷新/跳登录；`resp.blob()` 后 `URL.createObjectURL` + 临时 `<a download>` 触发下载并 revoke。
- reports 页三个 `<a>` 改为按钮，onClick 调 `apiFetchBlob('/api/v1/reports/export?...')`。
- 优点：**零后端改动、零契约变更、零新权限**；天然携带 JWT、走完整中间件与 strict 隔离；多环境靠 env；改动集中在 2 个前端文件。
- 局限：大文件占内存——当前报表即时生成且带 limit、体量小，足够。

### 方案 B：后端签发短时签名下载链接（不推荐，记为演进）

- 新增端点签发带 expiry/HMAC 的一次性 URL，再由 `<a>` 访问。
- 优点：支持超大文件/CDN/外链。
- 缺点：需新增后端端点、签名/过期/兑换机制、新审计与归属校验，触碰 API 与认证模块，超出"小改动、复用现有体系"，且当前无大文件需求。

**结论：采用方案 A。** 另建议（独立、可选、需批准）在导出端点函数体补一道 `_assert_org_access`/品牌归属显式校验作为纵深防御；因触碰后端 router，单列为后续项，不阻塞方案 A。

## 6. 涉及文件清单（规划，待批准）

- 修改：`frontend/src/lib/api.ts`（新增 apiFetchBlob）、`frontend/src/app/reports/page.tsx`（改按钮、去硬编码）。

## 7. 新增文件清单

- 无（方案 B 才需后端新文件，本方案不采纳）。

## 8. 数据库影响

- 无。

## 9. API 接口影响

- 无。URL/方法/参数/状态码/Content-Type 全不变；凭证走 Authorization 头，**不使用 query api_key**（避免 token 进入日志/浏览器历史）。

## 10. 前端影响

- 导出由新窗口导航改为受控下载；文件名沿用后端 Content-Disposition 的 report.*；ASCII 文件名无中文编码问题，内容 UTF-8/BOM 正常。

## 11. 权限与租户隔离影响

- 仍由 `report.export` 权限码 + BrandAccessMiddleware 把关；携带 JWT 后 strict 下替换 brand_id 仍 403，AuditMiddleware 照常记录 user_id/api_key_id/brand_id。不新增、不修改任何权限。

## 12. 安全风险

- 低–中。注意：Blob URL 用完即 revoke；不把 JWT 拼进 URL；401/403 错误响应须走 apiFetch 统一处理，避免把 JSON 错误体当作文件下载。

## 13. 测试方案

- 前端 tsc/build；浏览器验证登录后三种格式下载成功、文件名正确。
- 后端 184 回归不回退；复用现有 strict 跨品牌 403 用例验证导出隔离；新增一条 strict 下未认证调 export 返回 401。
- 断言下载请求头含 Bearer、不含 query api_key。

## 14. 回滚方案

- revert 上述两个前端文件即恢复（后端无改动，无需回滚）。

## 15. 实施顺序与依赖关系

- 与 T1 都改 `frontend/src/lib/api.ts`，须串行或同批合并：建议 T1 先下架密钥、T3 紧随在干净的 api.ts 上增加 Blob。
- 不依赖 T2，但宜在 T2 CI 落地后实施，借门禁兜底。
