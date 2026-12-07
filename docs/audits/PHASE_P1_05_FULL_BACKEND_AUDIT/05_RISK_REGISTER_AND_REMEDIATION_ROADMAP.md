# 05 · 风险登记与修复路线（P1-05）

**审计基线：** `cdc615245e86fb15e98b14c90e7825119ea894bb`

**本阶段边界：** P1-05 只审计、测试、出报告，**不修改任何业务源码**。以下修复阶段均为
后续独立任务，必须逐阶段授权、逐阶段回归，不得合并为一个无限范围的“修复全部安全问题”。

---

## 1. 风险登记表

| ID | 风险 | 等级 | 可利用性 | 影响面 | 状态 | 修复阶段 |
|---|---|---|---|---|---|---|
| P1-05-R1 | 内容生成按 `topic_id` 跨品牌写入 | **P1** | 任意 `content.edit`（JWT/API Key） | 跨品牌数据写入 + 状态污染 | CONFIRMED | **P1-06** |
| P1-05-R2 | 品牌成员授权 body/path 不一致导致跨品牌提权 | **P1** | 同组织 + 单品牌 `brand.manage_members` | 跨品牌读写权限获取 | CONFIRMED | **P1-07** |
| P1-05-R3 | 品牌成员撤销仅组织校验 | **P2** | 同组织 + 单品牌 `brand.manage_members` | 跨品牌 ACL 破坏 | CONFIRMED | **P1-07** |
| P1-05-R4 | 审批记录跨品牌绑定 / 执行器审批门绕过 | **P2** | 单品牌 `growth.approve` + 执行链 | 审批完整性破坏 | CONFIRMED | **P1-08** |
| P1-05-U1 | `create_fact.product_id` 跨品牌引用 | P3 | 需 `fact.edit` | 引用完整性 | UNVERIFIED | P1-09 |
| P1-05-U2 | 文档上传 `product_id` 跨品牌引用 | P3 | 需 `knowledge.upload` | 引用完整性 | UNVERIFIED | P1-09 |
| P1-05-U3 | `diagnosis_id` 跨品牌关联 | P3 | 需 `growth.run` | 引用完整性 | UNVERIFIED | P1-09 |
| P1-05-U4 | `GET /rbac/organizations` 空组织上下文全量返回 | P3 | 仅宽松匿名模式 | 组织枚举（生产不可达） | UNVERIFIED | P1-10 |
| P1-05-U5 | 宽松模式匿名可访问品牌 query 接口 | P3 | 仅 `RBAC_STRICT=false` | 跨品牌读取（生产不可达） | UNVERIFIED | P1-10 |
| P1-05-U6 | Agent 工具层按 ID 查库无品牌校验 | P3 | 当前无外部入口 | 潜在跨租户 | UNVERIFIED | P1-10 |
| P1-05-U7 | `competitors._check_brand` 跳过 API Key | P3 | 中间件已覆盖 | 防御纵深不足 | UNVERIFIED | P1-10 |
| P1-05-U8 | `POST /content/m12/fact-verify` 为桩 | P3 | — | 功能未完成 | UNVERIFIED | P1-10 |
| P1-05-U9 | `create_retest_for_task` 内部无品牌校验 | P3 | 仅内部调用 | 防御纵深不足 | UNVERIFIED | P1-10 |
| P1-05-U10 | API Key 创建 Brand 无 org 归属 | P3 | 需 `brand.create` Key | 数据治理 | UNVERIFIED | P1-10 |
| P1-05-U11 | API Key 触发异步任务被 Worker 拒绝 | P3 | 任意 API Key | 可用性（fail-closed） | UNVERIFIED | P1-10 |

**分布：** P0 = 0；P1 = 2；P2 = 2；P3 = 11（含 1 项无租户数据的桩接口观察）。

---

## 2. 修复路线（按独立阶段拆分）

### P1-06 · 内容工厂 topic 资源级授权（R1）

| 项 | 内容 |
|---|---|
| 范围 | 仅 `POST /api/v1/content/assets/generate` 及其直接调用链 |
| 修改点 | `backend/app/routers/content.py` `generate_asset`：读取 topic 后、创建 `ContentAsset` 前调用 `assert_brand_access(ctx, topic.brand_id, ...)`；保持“不存在 404 / 越权 403 / 合法 200/202”的既有语义 |
| 禁止 | 不改 `ContentAsset` 模型、不改入队协议、不改 `AuthContext`/中间件、不改其他内容路由 |
| 测试 | 新增 `tests/test_p1_06_content_generate_isolation.py`：同品牌成功、跨品牌 403 且无 `ContentAsset` 新增且 topic 状态不变、API Key 作用域、super_admin、匿名 strict 401 |
| 验收 | 新测试全绿；P0/P1/P1-04/API Key 回归全绿；全量无新增失败；CI 三 Job success |
| 优先级 | **最高（第一批）** |

### P1-07 · RBAC 品牌成员管理品牌级授权（R2 + R3）

| 项 | 内容 |
|---|---|
| 范围 | 仅 `POST /api/v1/rbac/brands/{brand_id}/members` 与 `DELETE /api/v1/rbac/brands/{brand_id}/members/{user_id}` |
| 修改点 | 统一以 **path `brand_id`** 为授权依据：取 `Brand` → `assert_brand_access`（super_admin / org_admin 语义保持）；`POST` 额外拒绝 body.brand_id 与 path.brand_id 不一致；组织校验保留作为“同组织”前置 |
| 禁止 | 不改 `_assert_org_access` 的通用语义、不改 Key 创建逻辑、不改中间件品牌提取规则 |
| 测试 | 新增 `tests/test_p1_07_rbac_brand_membership_isolation.py`：body/path 不一致 422/403、跨品牌 grant/revoke 403 且无副作用、同品牌合法 200、org_admin 合法、API Key 作用域、匿名 strict 401 |
| 验收 | 同 P1-06；并确认 `tests/stage16_1_1_bidirectional_auth.py` 现有正向用例不回归 |
| 优先级 | **高（第一批，与 P1-06 同批授权、分开提交）** |

### P1-08 · 增长审批品牌绑定与执行门加固（R4）

| 项 | 内容 |
|---|---|
| 范围 | `POST /api/v1/growth/approvals` + `backend/app/growth/executor.py` 审批查询 |
| 修改点 | 创建审批时校验 `task_id` 存在且 `GrowthTask.brand_id == body.brand_id`，并 `assert_brand_access`；执行器查询 approved 审批时追加 `ApprovalRequest.brand_id == task.brand_id` |
| 禁止 | 不改审批状态机、不改外部动作白名单、不改 Agent 计划 |
| 测试 | 新增 `tests/test_p1_08_growth_approval_brand_binding.py`：跨品牌 task_id 被拒且无审批记录；自有品牌审批正常；执行器不回采信跨品牌审批 |
| 验收 | 同 P1-06；`tests/test_m13_growth.py` 等既有增长测试不回归 |
| 优先级 | **中（第二批）** |

### P1-09 · 间接引用完整性（U1-U3）

| 项 | 内容 |
|---|---|
| 范围 | `facts.create_fact`、`knowledge.upload_document`、`growth_m13.api_generate_strategies` |
| 修改点 | `product_id` / `diagnosis_id` 必须与主体 `brand_id` 一致，否则 422/404；不改业务算法 |
| 测试 | 三个模块的跨品牌引用拒绝用例 + 同品牌成功用例 |
| 优先级 | 低（第三批） |

### P1-10 · 防御纵深与运维项（U4-U11）

| 项 | 内容 |
|---|---|
| 范围 | 组织列表空上下文、宽松模式说明、Agent 工具层品牌断言、competitors 内联断言补齐、fact-verify 实现或下线决策、retest 内部断言、Brand 归属治理、API Key 异步可用性 |
| 原则 | 只增加断言/治理，不放宽任何现有判定；生产 `RBAC_STRICT=true` 保持不变 |
| 优先级 | 低（排期型） |

---

## 3. 顺序依据

1. **R1 先修**：攻击门槛最低（任何 `content.edit`），且直接写入他品牌数据；修复面最小（单端点）。
2. **R2/R3 同域同批**：同一文件、同一授权语义，分开修会产生重复审查成本；但必须保持两个独立提交与独立测试。
3. **R4 次之**：需要执行链配合，攻击门槛较高；但涉及审批语义，必须在 RLS 之前闭环。
4. **P3 项不得与上述高风险合并**：避免“一个修复任务无限扩大范围”。
5. **RLS / P2 数据库结构改造本阶段禁止启动**；是否进入 RLS 由项目负责人在 P1-06~P1-08 验收后决定。

---

## 4. 每阶段共同验收门槛

- 仅本地回环隔离 PostgreSQL；禁止 production；测试数据前缀隔离并物理清理；
- 先写攻击测试复现，再改业务代码；修复后同一测试必须由“复现漏洞”转为“拒绝越权且无副作用”；
- P0 / P1-01~P1-04 / API Key 回归全绿；
- 全量 `pytest` 无新增失败，`--collect-only` 无错误；
- CI `Backend Tests` / `Database Migrations` / `Frontend Checks` 三 Job 成功，且 `head_sha` 与最新提交一致；
- 报告必须记录修复前/后证据，不得以“CI 通过”代替资源级授权证明。
