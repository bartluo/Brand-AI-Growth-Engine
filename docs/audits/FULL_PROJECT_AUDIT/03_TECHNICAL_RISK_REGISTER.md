# 03 技术风险与问题清单

**审计基线**：`0041885`
**状态口径**：已确认（代码可证）/ 高度疑似（需运行验证）/ 待验证 / 已解决
**严重度**：P0 紧急、P1 高、P2 中、P3 低

> 本清单只记录本次可在代码中定位的问题。未执行生产数据操作，未修改任何业务代码。

---

## 一、P0 紧急问题（4 项）

### P0-01 公开注册可加入任意既有组织并成为 org_admin（租户接管）

- **状态**：已确认
- **影响模块**：认证 / 多租户
- **代码证据**：
  - `backend/app/routers/auth.py:45` `POST /api/v1/auth/register` 为公开端点；
  - `auth.py:68-72` 用客户端提交的 `org_name` 生成 slug，并按 slug 查询**已存在**的组织；
  - `auth.py:73-80` 若组织已存在，直接把新用户写入 `user_org_members`，`role_code="org_admin"`；
  - `auth.py:83-91` 同时加入该组织"默认团队"，`role_code="org_admin"`；
  - 前端注册页只要求填写 `org_name`（`frontend/src/app/register/page.tsx:11-13, 39`），组织名通常是公开信息。
- **影响**：任何能访问注册接口的人，只要知道目标组织名称（slug 可推导），即可获得该组织管理员身份，读取/修改该组织全部品牌数据。属于**租户接管**。
- **产生原因**：把"创建组织"和"加入组织"合并在同一个公开端点，缺少邀请令牌或创建者身份校验。
- **修复方向**：注册只允许创建新组织；加入既有组织必须使用邀请码/管理员审批；组织 slug 冲突时返回 409 而不是静默加入。
- **是否阻塞后续开发**：**是**。在修复前不应开放任何真实租户使用。

### P0-02 角色字符串可写入 `super_admin`，`require_role` 仅比较字符串，导致全局提权

- **状态**：已确认（静态调用链完整）
- **影响模块**：RBAC / 认证
- **代码证据**：
  - `backend/app/routers/rbac.py:163-187` `add_org_member` 只校验角色存在于 `roles` 表，`super_admin` 是系统角色（迁移 `0011` 中 `("super_admin", ..., None)` 已 seed）；
  - `rbac.py:242-259` `add_team_member` **完全不校验** `role_code`；
  - `rbac.py:283-317` `grant_brand_access` 同样允许 `role_code="super_admin"`；
  - `backend/app/auth/resolver.py:111-118` 把 `UserBrandPermission.role_code` 直接加入 `self.roles`；
  - `resolver.py:164-177` `primary_role()` 取 `ROLE_PRIORITY` 最高者，`super_admin=6`（`resolver.py:12-20`）；
  - `backend/app/auth/dependencies.py:89-110` `require_role` 只判断 `ctx.role_code in allowed_roles`，**不校验 `ctx.is_super_admin` 布尔值**；
  - `rbac.py:368-387` `POST /api/v1/rbac/users` 仅要求 `require_role("super_admin")`，且允许 `is_super_admin=body.is_super_admin`。
- **利用链**：具备 `brand.manage_members`（brand_manager 即有）或 `org.manage_users`（org_admin 即有）的账号 → 给自己授予 `role_code=super_admin` → 下一次请求 `role_code` 变为 `super_admin` → 通过 `require_role("super_admin")` → 创建一个 `is_super_admin=true` 的新账号 → 获得平台级权限。
- **影响**：从单个品牌管理员升级为平台超级管理员，可跨所有组织读写。
- **产生原因**：把"角色名称"当成授权凭据，且角色写入接口没有禁止系统最高角色。
- **修复方向**：成员/品牌授权接口显式拒绝 `super_admin`；`require_role` 必须校验 `is_super_admin` 或使用不可伪造的权限位；`super_admin` 只能由现有 super_admin 直接授予用户级标志，不能通过组织/团队/品牌角色写入。
- **是否阻塞后续开发**：**是**。

### P0-03 `/api/v1/usage/{brand_id}` 与 `/api/v1/ai-costs/{brand_id}` 跨租户读取

- **状态**：已确认
- **影响模块**：商业化 / 用量与成本
- **代码证据**：
  - `backend/app/routers/commercial.py:37-40` `GET /api/v1/usage/{brand_id}` 直接调用 `get_brand_usage(brand_id)`；
  - `commercial.py:43-62` `GET /api/v1/ai-costs/{brand_id}` 直接按 `brand_id` 查询并返回；
  - `backend/app/auth/middleware.py:210-217` 路径提取只匹配 `/api/v1/brands/` 前缀；
  - 两个端点均未调用 `require_resource_brand`，也未做 `ctx.can_access_brand()`。
- **影响**：任何拥有 `report.view` 或 `cost.view` 的已认证用户，可枚举/读取其他组织的品牌用量与 AI 成本数据。
- **产生原因**：品牌 ID 放在非标准路径，绕过了统一中间件；端点未补资源级守卫。
- **修复方向**：给这两个端点增加 `require_resource_brand(Brand, "brand_id")` 或显式品牌归属校验。
- **是否阻塞后续开发**：**是**。

### P0-04 `POST /api/v1/knowledge/documents` 上传可跨租户写入

- **状态**：已确认（DB 提交发生在校验之前）
- **影响模块**：知识库
- **代码证据**：
  - `backend/app/routers/knowledge.py:33-42` 上传端点使用 `multipart/form-data`，`brand_id` 来自 `Form(...)`；
  - `knowledge.py:43-44` 只校验品牌存在，**没有调用 `_check_brand`**；
  - `knowledge.py:61-72` 直接把文件写入 `upload_path/{brand_id}/`；
  - `knowledge.py:74-88` 创建 `KnowledgeDocument` 并 **`db.commit()`**；
  - `knowledge.py:90` 之后才调用 `enqueue_document_processing(..., ctx=ctx)`，此时 `_verify_brand_access` 可能抛 `PermissionError`，但文件与 DB 记录已经落库；
  - `backend/app/auth/middleware.py:238-246` Body 提取仅 `json.loads`，无法解析 multipart。
- **影响**：拥有 `knowledge.upload` 的 content_editor/brand_manager，可向任意其他组织的品牌目录写入文件并创建文档记录，造成跨租户数据污染；即使请求最终返回 500，写入已发生。
- **产生原因**：中间件只支持 JSON，端点未做显式品牌校验；写操作与入队校验顺序错误。
- **修复方向**：写文件/落库前显式 `ctx.can_access_brand(brand_id)`；将入队校验前置；为上传端点增加资源级守卫测试。
- **是否阻塞后续开发**：**是**。

---

## 二、P1 高优先级问题（9 项）

### P1-01 `/api/v1/content/m12/optimizations/{brand_id}` 跨租户读取

- **状态**：已确认
- **证据**：`backend/app/routers/content_strategy.py:313-316` 直接 `generate_optimizations(str(brand_id))`，无品牌校验；路径不属于 `/api/v1/brands/`。
- **影响**：拥有 `content.view` 的用户可读取任意品牌的优化建议。
- **修复**：增加资源级品牌校验。

### P1-02 `/api/v1/growth/retests/create?task_id=` 跨租户写入

- **状态**：已确认
- **证据**：`backend/app/routers/growth_m13.py:113-116` 只接收 `task_id`，无 `require_resource_brand`；`app/growth/retest.py` 的 `create_retest_for_task` 直接按 task 创建复测。
- **影响**：拥有 `growth.run` 的用户可为其他租户的任务创建复测记录。
- **修复**：先按 `task_id` 解析 `brand_id` 并校验，或要求同时传 `brand_id` 并走资源守卫。

### P1-03 API Key 创建（restricted 模式）缺少请求者组织/品牌子集校验

- **状态**：已确认
- **证据**：
  - `backend/app/routers/api_keys.py:85-131` `create_key` 只在 `brand_scope_mode == "organization_all"` 时调用组织校验；
  - `api_keys.py:154` 仅在 `revoke_key` 调用 `_resolve_requester_org`；
  - `backend/app/auth/api_key_service.py:76-84` 校验 `scoped_brand_ids` 属于**请求体传入的 org**，但不校验该 org/品牌是否属于请求者；
  - `api_key.manage` 已授予 `org_admin` 与 `brand_manager`（迁移 `0012` 第 44-52 行）。
- **影响**：
  - 同一组织内，仅管理品牌 A 的 brand_manager 可为品牌 B 创建 Key（组织内跨品牌提权）；
  - 若知道目标组织 UUID 与品牌 UUID，可为其他组织创建 Key（跨租户）。
- **修复**：restricted 模式也必须校验 `body.org_id == ctx.org_id`（super_admin 除外），并校验 `scoped_brand_ids ⊆ ctx.brand_ids`。

### P1-04 后端测试在收集阶段失败，CI 连续红灯

- **状态**：已确认
- **证据**：
  - `backend/tests/test_p0a1_v1_asgi.py:138,156` 在模块导入时执行 `client.get(None)`，抛 `TypeError: Invalid type for url ... got NoneType`；
  - 本次实测：`pytest tests/test_p0a1_v1_asgi.py` 退出码 2，`Interrupted: 1 error during collection`；
  - `pytest tests/test_p0a1_v3_startup.py` 同样退出码 2；
  - `.github/workflows/ci.yml:85-88` 执行 `pytest --junitxml=...`，收集失败导致整个 Job 失败；
  - GitHub Actions 最近 6 次运行均为 failure，HEAD 运行 `47751118099` 的 Backend Tests 退出码 2（Database/前端 Job 通过）。
- **影响**：当前没有任何一次完整的后端测试通过记录；"184 用例基线"不成立。
- **修复**：把脚本改为 `if __name__ == "__main__"` 或迁移到 `scripts/`；修复 `None` URL；让 CI 在干净环境可复现。

### P1-05 测试相互污染，单文件通过、全量失败

- **状态**：已确认
- **证据**：
  - 全量运行（排除 P1-04 文件）：241 例中 217 通过、13 失败、11 错误；
  - 逐文件隔离运行：36 个文件中 31 个通过；2 个收集错误；1 个失败（`test_stage16_1_startup_policy.py::test_production_compliant_passes`，因本地 `.env` 的弱密码触发）；2 个文件收集 0 例（`test_p0a1_v2_integration.py`、`test_p0a_security_fixes.py`，实际是脚本）；
  - `backend/tests/test_p0a1_v3_startup.py` 在导入时 `reload config` 并写入文件；`test_risk_be1_role_demotion.py` 修改全局环境变量。
- **影响**：测试结果依赖执行顺序，不能作为回归证据。
- **修复**：测试隔离（fixture 恢复 env/config）、脚本移出 `test_` 命名、禁止模块级副作用。

### P1-06 模型与数据库/迁移结构漂移（`alembic check` 失败）

- **状态**：已确认
- **证据**：本次执行 `alembic check` 返回失败，检测到：
  - `brand_plan_quotas` 外键在 DB 与模型间不一致（删除/重建）；
  - `cost_budgets.brand_id`、`growth_retests.attribution_warning`、`knowledge_chunks.embedding` 可空性不一致；
  - DB 中存在但模型未声明的索引/约束：`ix_knowledge_chunks_embedding_hnsw`、`teams_org_name_uniq`、`ubp_user_brand_uniq`、`ix_website_audit_pages_brand`。
- **影响**：任何人执行 `alembic revision --autogenerate` 都会生成"删除 HNSW 索引/唯一约束"的危险迁移；模型不是 schema 的可靠真相源。
- **修复**：把 DB 侧索引/约束补进模型，或在迁移中显式声明；将 `alembic check` 纳入 CI。

### P1-07 数据库无 RLS，隔离完全依赖应用层

- **状态**：已确认
- **证据**：13 个迁移中检索不到 `ROW LEVEL SECURITY` / `CREATE POLICY`；README:212 也写明"RLS 行级安全策略在后续阶段启用"。
- **影响**：应用层任一遗漏（如 P0-03/P0-04）就直接等于跨租户数据泄露；没有第二道防线。
- **修复**：为所有带 `brand_id` 的业务表建立 RLS 策略，并让连接使用租户上下文；在此之前不要把应用层校验视为充分。

### P1-08 当前 HEAD 缺少有效 E2E 证据

- **状态**：已确认
- **证据**：所有 E2E 结果文件生成于 2026-12-03（`e2e/artifacts/e2e_results.json` preflight 时间戳），而最后一次代码提交 `7b5a91e` 在 2026-12-06 修改了认证中间件、Resolver 与多个路由；`e2e_results.json` 仍包含 `E2E-06-REAL` FAIL。
- **影响**：不能用历史 E2E 证明当前 HEAD 的登录、导出、CORS、品牌隔离可用。
- **修复**：在 CI 或固定环境重跑并归档与 HEAD 绑定的 E2E 报告。

### P1-09 RBAC 修复停留在文档，代码未落地

- **状态**：已确认
- **证据**：`git log --name-only 7b5a91e..HEAD` 中 `backend/app`、`backend/alembic`、`frontend` 为空；24 个提交均为 `.md` + 治理脚本；`STAGE_17_RBAC_P1_IMPLEMENTATION_AUTHORIZATION_CHECKLIST.md` 记录 10 项必修与 14 项业务决策待批准。
- **影响**：文档中列出的 P0/P1（含本次独立发现的 P0-01/02/03/04）没有对应代码修复，项目状态被高估。
- **修复**：把设计转为实施任务，并以回归测试作为完成标准。

---

## 三、P2 中优先级问题

| 编号 | 问题 | 证据 | 影响 | 建议 |
|---|---|---|---|---|
| P2-01 | 审计日志仅 super_admin 可读，`audit.view` 对 org_admin 无效 | `routers/audit_logs.py:24,100`；迁移 0011 给 org_admin 授予 `audit.view` | 组织管理员无法查看本组织审计记录 | 增加按 org 过滤的组织级审计视图 |
| P2-02 | 仅有品牌级权限的用户品牌列表为空 | `routers/brands.py:34-38`；`AuthContext.org_id` 仅来自组织角色 | 受邀品牌成员登录后看不到品牌 | 列表按 `ctx.brand_ids` 过滤，而非仅按 org |
| P2-03 | 组织成员能看到组织内全部品牌名称 | `brands.py:34-38` 只按 org 过滤 | 违反最小可见性 | 叠加 `ctx.brand_ids` 过滤 |
| P2-04 | 前端单测未纳入 CI，且在本机 Node 26 下大量失败 | `.github/workflows/ci.yml:159-189` 仅 `tsc` + build；`npm run test:unit` 实测 202/353 | 前端回归无门禁 | CI 增加 vitest；固定 Node 22 |
| P2-05 | E2E 覆盖窄、存在 route-mock 与互相冲突的结果 | `e2e/browser_auth.py`、`e2e/artifacts/auth_results.json`（E2E-11 FAIL）与 `e2e_results.json`（PASS）冲突 | 不能证明业务主线 | 统一结果格式、标注 mock/real、覆盖品牌→知识→内容的真实链路 |
| P2-06 | 4 个 `test_*.py` 实际是脚本，导入即执行 | `test_p0a1_v1/v2/v3`、`test_p0a_security_fixes.py` 均 0 个 `def test_` | 收集阶段产生副作用、污染结果 | 移至 `scripts/` 或加 `if __name__ == "__main__"` |
| P2-07 | 文档严重膨胀且与代码漂移 | 350 个 md，根目录 320 个；README 写 6 页面/7 测试 | 维护成本高、误导审计 | 收敛到 `docs/`，保留单一状态页 |
| P2-08 | Worker 真实运行未验证 | `workers/main.py`、`app/worker/queue.py` 存在；本轮未启动 Worker | 异步链路可靠性未知 | 增加 Worker 集成测试与健康指标 |
| P2-09 | 迁移可回滚函数齐全，但未做回滚演练 | 13 个迁移均有 `downgrade`；未执行 `downgrade` | 回滚可能因数据失败 | 在临时库做一次全链升降级演练 |
| P2-10 | 无数据库备份/恢复演练证据 | 部署文档与脚本存在，但无执行记录 | 灾难恢复能力未知 | 增加恢复演练记录 |

---

## 四、P3 低优先级问题

| 编号 | 问题 | 说明 |
|---|---|---|
| P3-01 | `create_organizations` 未做显式组织归属校验 | 创建新组织本身风险低，但建议限制普通用户创建数量/权限 |
| P3-02 | 文档中路径引用/阶段编号混乱 | 多份报告引用已移动的文档或旧 SHA |
| P3-03 | 代码注释中英文混用、部分历史注释过期 | 影响可读性 |
| P3-04 | E2E 产物包含本地绝对路径与品牌 UUID | 不含密钥，但建议脱敏 |
| P3-05 | README 端口（5434/6380）与本地实际（5432/6379）不一致 | 易误导新人 |

---

## 五、安全与敏感信息专项

| 检查项 | 结果 | 说明 |
|---|---|---|
| 硬编码密钥扫描 | 未发现 | 对 `*.py/*.ts/*.tsx/*.yml/*.md/*.json` 扫描 `sk-*`、`sk-or-v1-*`、`AKIA*`、`AIza*`、私钥头，均无命中 |
| `.env` 是否入库 | 未入库 | `git ls-files` 无 `.env`；`git check-ignore` 确认被忽略 |
| 本地 `.env` | 存在真实形态的值（未打印） | 仅记录长度；建议不要在共享环境复用，必要时轮换 |
| 日志脱敏 | 已实现 | `core/audit.py:25-39` 对 password/token/api_key/secret/authorization 脱敏 |
| 生产启动保护 | 已实现 | `core/config.py:102-136` 拒绝默认 JWT、弱 DB 密码、RBAC_STRICT=false、通配 CORS |
| 前端暴露敏感配置 | 未发现 | 前端使用 `NEXT_PUBLIC_API_BASE`，无内置 Key |

> 本次未打印任何真实凭据；如本地 `.env` 曾提交到其他仓库或共享给他人，应视为已泄露并轮换。

---

## 六、已解决的问题（供对照）

| 问题 | 状态 | 证据 |
|---|---|---|
| 前端静态 API Key / 默认账号 | 已解决 | `11dc8eb` |
| 跨域导出 401（CORS 预检被品牌中间件拦截） | 已解决（代码） | `a6c95ac`、`middleware.py:161-164` |
| 导出文件名不可读 | 已解决（代码） | `cae9210`、`w23` 结果 |
| 生产环境弱配置启动 | 已解决 | `core/config.py:102-136` |
| 迁移多 head | 已解决 | `alembic heads` 仅 `0013` |

---

## 七、风险总览

| 等级 | 数量 | 是否阻塞交付 |
|---|---:|---|
| P0 | 4 | 是 |
| P1 | 9 | 是 |
| P2 | 10 | 部分 |
| P3 | 5 | 否 |

**最高优先处理顺序**：P0-01 → P0-02 → P0-04 → P0-03 → P1-03 → P1-04/05 → P1-06/07 → P1-01/02 → 其余。
