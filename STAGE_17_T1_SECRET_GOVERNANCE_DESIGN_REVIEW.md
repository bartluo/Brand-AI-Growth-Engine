# STAGE 17 — T1 前端密钥与默认凭据治理设计审查报告

> 性质：只读审查 + 技术设计。未修改代码、未撤销/轮换任何密钥；报告中所有密钥仅脱敏显示。
> 审查日期：2026-12-01
> 目标：前端不再持有服务端静态 API Key；移除登录页默认凭据；给出密钥轮换预案（本次不执行）。

---

## 1. 任务目标

消除 `NEXT_PUBLIC_API_KEY` 进入浏览器 bundle 的暴露面，移除登录页硬编码默认账号密码，保留安全的管理员初始化机制，并制定（不执行）静态密钥轮换方案。

## 2. 当前实现情况（实测，密钥脱敏）

- `frontend/src/lib/api.ts:5` 读取 `API_KEY = process.env.NEXT_PUBLIC_API_KEY || ""`；`:56-57` 有 JWT 时走 `Authorization: Bearer`，**无 JWT 才回退 `X-API-Key`**。
- `frontend/.env.local:2` 含真实静态密钥 `bage_cD…Dis`（未跟踪，被 .gitignore 忽略）。
- 同一把密钥也出现在：根 `.env` 的 `API_KEYS`（未跟踪）、未跟踪脚本 `backend/scripts/verify_security_e.py:8`。
- `frontend/src/app/login/page.tsx:13-14` 用 `useState("admin")` / `useState("Admin@2026!Secure")` 受控预填，打开登录页即可一键提交。
- 后端静态密钥经 `app/auth/api_key_service.py:165-191` 恒定时间校验；收敛模式（`ENV_API_KEY_FULL_ACCESS=false` 默认）下仅认证身份、零品牌零权限。
- 无 seed/init 管理员脚本；公开 `register`（app/routers/auth.py）默认创建 org_admin；super_admin 只能由现存 super_admin 经 `rbac.py:368 POST /users` 创建（存在引导悖论）。
- `register` 在 `auth/middleware.py:47` 被无条件列入公共前缀，**无环境开关**，生产也开放匿名注册。
- Git 暴露面：`git grep bage_…` 在跟踪文件中零命中；`.env`/`.env.local`/`backend/scripts` 均未跟踪。

## 3. 已发现问题

- **P1**：`NEXT_PUBLIC_` 变量在构建期静态内联进客户端 JS；api.ts 被 20+ 个 `"use client"` 页面 import，真实密钥进入浏览器 bundle，任何访客可取。
- **P1**：登录页预填真实账号密码，打开即可一键登录。
- **P2**：生产环境匿名注册无开关，叠加预填凭据构成未授权访问面。
- **P2**：`verify_security_e.py` 硬编码密钥，一旦 `git add backend/scripts` 即入库泄露。
- 暴露评估：Git 跟踪文件无明文；但密钥存在于本地构建产物风险面与未跟踪文件。**是否已随某次前端部署对外暴露＝待核实**（需检查实际部署的浏览器 bundle / 构建历史）。

## 4. 根因分析

把"服务端信任密钥"放进了 `NEXT_PUBLIC_` 浏览器作用域；开发期便利（登录预填、静态密钥兜底）被原样保留到面向用户的代码，未在投产前收敛。

## 5. 推荐技术方案

### A. 前端密钥下架（核心，改动小）
1. 删除 `api.ts:5` 的 `API_KEY` 与 `:57` 的 `X-API-Key` 回退；前端统一只靠登录后的 JWT（Bearer）。未登录访问受保护接口由后端 401 → 现有跳登录流程处理。
2. 删除 `.env.local` 中 `NEXT_PUBLIC_API_KEY` 行；清理 `frontend/Dockerfile:11-14` 构建 ARG、`next.config.mjs`、`docker-compose.prod.yml:109` 的对应透传；同步更新 .env.example / SECURITY.md 文档。
3. 不引入服务端代理来迁就静态密钥——现有 JWT 认证已完整覆盖前端交互；匿名可访问范围明确限定为 `/login`、`/register`、`/ready`、docs 白名单（与后端 middleware 公共前缀一致）。
4. 绝不再用任何 `NEXT_PUBLIC_*` 存放服务端密钥。

### B. 默认登录凭据
1. login 页 `useState("")` 置空，占位符仅提示用户名格式，不出现真实密码。
2. 全仓确认无其它硬编码管理员；保留 register 创建首个 org_admin；super_admin 通过一次性、部署后手动执行的受控初始化（环境变量引导或临时脚本，执行后移除），不在代码固化密码。
3. （可选，需单独批准）为 register 增加生产开关 `ALLOW_PUBLIC_REGISTER`（生产默认 false）。此项触碰认证模块，按规则须独立设计审查，不在本任务擅自实施。

### C. 密钥轮换预案（本次只制定，不执行）
- 轮换对象：静态密钥 `bage_cD…Dis`（根 .env `API_KEYS` 与前端共用同一把）。
- 准备：先完成 A 下架并部署，确认前端不再依赖；盘点所有调用方（后端 env、文档、未跟踪脚本、外部集成）。
- 轮换：生成强随机新密钥 → 更新 `API_KEYS`（支持逗号多把，短期新旧并存灰度）→ 端到端验证 → 移除旧密钥。
- 验证：新密钥合法请求 200、旧密钥被拒 401、184 回归通过、审计正常。
- 防中断：利用多密钥并存窗口先双跑再切换；检查 Git 历史（当前未入库，风险低）与**历史前端构建产物/bundle**（待核实是否曾对外暴露，若是则必须轮换并视为已泄露）。
- 全程不打印完整密钥；撤销/重建属写操作，须负责人单独授权。

## 6. 涉及文件清单（规划，待批准）

- 修改：`frontend/src/lib/api.ts`、`frontend/src/app/login/page.tsx`、`frontend/.env.local`、`frontend/Dockerfile`、`frontend/next.config.mjs`、`docker-compose.prod.yml`、`.env.example`、`SECURITY.md`。
- 仅当采纳注册开关时另涉：`backend/app/core/config.py`、`backend/app/auth/middleware.py`（单列审批）。

## 7. 新增文件清单

- 无（受控初始化脚本若确有需要再单批申报）。

## 8. 数据库影响

- 无。静态 env 密钥本就不在数据库；不删除任何 DB 密钥记录。

## 9. API 接口影响

- 不改任何端点契约；仅前端不再发送 X-API-Key。后端继续接受该头（供非浏览器服务端客户端使用），保持兼容。

## 10. 前端影响

- 未登录时不再有静态密钥静默兜底，受保护数据请求要求先登录（本应如此）；登录页需手动输入账号。

## 11. 权限与租户隔离影响

- 不削弱任何权限，反而收敛一条零权限静态身份；多租户逻辑不变。

## 12. 安全风险

- 中。主要风险：下架后若存在"未登录即可用"且依赖静态密钥取数的页面会 401——经排查现有页面均在登录后使用，风险可控。
- 密钥轮换一旦执行不可回滚，故独立、谨慎、需授权。

## 13. 测试方案

- 前端 `npx tsc --noEmit` + `npm run build` 通过；grep 断言源码与构建产物无 `bage_` / `NEXT_PUBLIC_API_KEY`。
- 后端 184 全量回归不回退；复用现有 endpoint_permissions 用例验证 strict 下无凭证访问受保护接口 401。
- 登录页空值渲染检查。

## 14. 回滚方案

- 纯前端/配置改动，revert 对应 commit 即恢复；密钥轮换不可回滚（因此独立授权）。

## 15. 实施顺序与依赖关系

- A 下架应先于密钥轮换；与 T3 共享 `frontend/src/lib/api.ts`，建议 T1 与 T3 同批协调、T1 先改 T3 紧随，避免编辑冲突。
- 注册开关属独立后续审查，不阻塞本任务。
