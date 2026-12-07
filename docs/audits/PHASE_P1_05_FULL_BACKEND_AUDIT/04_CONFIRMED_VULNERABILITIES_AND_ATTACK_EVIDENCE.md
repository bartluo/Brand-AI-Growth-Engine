# 04 · 已确认漏洞与攻击证据（P1-05）

**审计基线：** `cdc615245e86fb15e98b14c90e7825119ea894bb`

**证据来源：**

- 攻击测试：`backend/tests/security_audit/test_p1_05_attack_surface.py`（新增 6 项，全部通过）
- 独立复现脚本（不提交）：同一隔离库，实测状态码与数据库副作用，见下表“实测”列
- 运行环境：`APP_ENV=dev`、`rbac_strict=False`（**生产强制为 true**，见 `app/core/config.py` L102-136）、
  本地回环隔离 PostgreSQL（`127.0.0.1:5434`），测试身份前缀 `p1a5` / `p1a5e`，结束后物理清理

**状态定义：**

- `CONFIRMED`：已用真实 API 调用复现，并验证真实数据库副作用
- `UNVERIFIED`：代码存在弱校验，但无法在不脱离本阶段授权边界的前提下安全复现

---

## CONFIRMED-1（R1）· 内容生成按 `topic_id` 跨品牌写入

| 字段 | 内容 |
|---|---|
| 风险编号 | P1-05-R1 |
| 等级 | **P1** |
| API | `POST /api/v1/content/assets/generate` |
| 代码位置 | `backend/app/routers/content.py` L84-119（`generate_asset`） |
| 资源模型 | `ContentTopic` → `ContentAsset`（`ContentAsset.brand_id` 取自 `topic.brand_id`） |
| 攻击前提 | 任意拥有 `content.edit` 的身份（本测试用 JWT org_admin 与受限 API Key 各验证一次） |
| 攻击身份 | 品牌 A 的 JWT 用户 / 仅授权品牌 A 的 API Key |
| 攻击路径 | 1) 取得受害品牌 B 的 `ContentTopic.id`；2) 提交 `{"topic_id": "<B 的 topic>"}`；3) 中间件因 body 无 `brand_id` 不拦截；4) 端点 `db.get(ContentTopic, topic_id)` 后直接创建 `ContentAsset(brand_id=B)` 并 `commit`；5) 仅在 `enqueue_content_generation` 的品牌复核处抛错 |
| 影响 | **跨品牌写入**：受害品牌被注入内容资产；受害选题 `status` 被改为 `generating`（拒绝服务/状态污染）；写入发生在任何品牌授权之前 |
| 现有防护 | `require_permission("content.edit")`；入队函数 `_verify_brand_access`（只在**写入之后**执行） |
| 缺失防护 | 未对 `ContentTopic.brand_id` 执行 `assert_brand_access` / `require_resource_brand` |
| 实测 | `HTTP 500`；`ContentAsset(brand=B)` 由 0 → 1；选题状态变为 `generating` |
| 测试证据 | `test_content_generate_cross_brand_topic_creates_asset_jwt`、`test_content_generate_cross_brand_topic_creates_asset_api_key` |
| 是否真实复现 | **是（CONFIRMED）** |
| 建议修复 | 在读取 topic 正文/创建资产/提交事务之前，先 `assert_brand_access(ctx, topic.brand_id, "POST /content/assets/generate")`；保留 404 语义（不存在→404，存在但越权→403）；授权失败不得写库、不得入队 |
| 修复优先级 | **P1（第一批）** |

---

## CONFIRMED-2（R2）· 品牌成员授权：body/path 品牌不一致导致跨品牌提权

| 字段 | 内容 |
|---|---|
| 风险编号 | P1-05-R2 |
| 等级 | **P1** |
| API | `POST /api/v1/rbac/brands/{brand_id}/members` |
| 代码位置 | `backend/app/routers/rbac.py` L303-335（`grant_brand_access`）；组织级判定 L33-50 |
| 资源模型 | `Brand` + `UserBrandPermission` |
| 攻击前提 | 攻击者拥有品牌 A 的 `brand.manage_members`（如 `brand_manager` / `content_editor` 之上的直接品牌授权），且品牌 A、B 同属一个组织 |
| 攻击身份 | 同组织内仅被授权品牌 A 的用户（本测试用 `UserOrgMember(viewer)` + `UserBrandPermission(A, brand_manager)`） |
| 攻击路径 | 1) 路径 `brand_id=B`（目标），body 填 `brand_id=A`（自身有权限）；2) 全局中间件从 body 提取 `brand_id=A` 并放行；3) 端点使用 **path** 的 B 执行 `_assert_org_access`（只比较 `ctx.org_id`）；4) 写入 `UserBrandPermission(user=攻击者, brand=B)` |
| 影响 | **跨品牌权限提升**：攻击者立即获得受害品牌 B 的完整访问能力（读取/写入取决于其角色），品牌级隔离失效（组织边界内） |
| 现有防护 | `require_permission("brand.manage_members")` + `_assert_org_access`（组织粒度） |
| 缺失防护 | 未按 `path.brand_id` 校验 `ctx.can_access_brand`；未校验 body/path 品牌一致性 |
| 实测 | `HTTP 200`；`UserBrandPermission(user, B)` 新增 1 条；随后 `GET /api/v1/brands/B` 由 403 变为 200 |
| 测试证据 | `test_rbac_grant_brand_member_body_path_mismatch_escalates`（含正向对照 `test_rbac_grant_own_brand_positive_control`） |
| 是否真实复现 | **是（CONFIRMED）** |
| 建议修复 | 以 **path 品牌** 为唯一授权依据：先取 `brand = db.get(Brand, brand_id)` → `assert_brand_access(ctx, brand.brand_id, ...)`（或 `require_resource_brand(Brand, "brand_id")`）；拒绝 body.brand_id 与 path.brand_id 不一致（422）；仅组织管理员可绕过品牌级校验 |
| 修复优先级 | **P1（第一批）** |

---

## CONFIRMED-3（R3）· 品牌成员撤销：仅组织校验导致跨品牌撤销

| 字段 | 内容 |
|---|---|
| 风险编号 | P1-05-R3 |
| 等级 | **P2** |
| API | `DELETE /api/v1/rbac/brands/{brand_id}/members/{user_id}` |
| 代码位置 | `backend/app/routers/rbac.py` L338-355（`revoke_brand_access`） |
| 资源模型 | `UserBrandPermission` / `Brand` |
| 攻击前提 | 攻击者拥有同组织内另一品牌的 `brand.manage_members` |
| 攻击身份 | 同组织、仅被授权品牌 A 的用户 |
| 攻击路径 | 1) DELETE 无 body，路径为 `/api/v1/rbac/brands/...`，不落入中间件品牌前缀；2) 端点仅 `_assert_org_access(ctx, brand.org_id)`；3) 删除品牌 B 的 `UserBrandPermission` |
| 影响 | **跨品牌 ACL 破坏**：受害品牌 B 的成员被越权移除，造成业务中断/权限拒绝；无数据读取 |
| 现有防护 | `require_permission("brand.manage_members")` + 组织归属 |
| 缺失防护 | 未校验 `ctx.can_access_brand(path brand_id)` |
| 实测 | `HTTP 200`；受害用户对品牌 B 的授权记录 1 → 0；其后续访问返回 403 |
| 测试证据 | `test_rbac_revoke_brand_member_cross_brand` |
| 是否真实复现 | **是（CONFIRMED）** |
| 建议修复 | 与 R2 同批修复：统一按 path 品牌做 `assert_brand_access`；撤销语义可保留 404/403 既有约定 |
| 修复优先级 | **P2（与 R2 同一修复阶段，代码同域）** |

---

## CONFIRMED-4（R4）· 审批记录跨品牌绑定并影响执行器审批门

| 字段 | 内容 |
|---|---|
| 风险编号 | P1-05-R4 |
| 等级 | **P2** |
| API | `POST /api/v1/growth/approvals`（消费方：`POST /api/v1/growth/tasks/{task_id}/execute` → `execute_task`） |
| 代码位置 | `backend/app/routers/growth.py` L171-178（`create_approval`）；`backend/app/growth/executor.py` L36-48（审批门） |
| 资源模型 | `ApprovalRequest.brand_id` 与 `ApprovalRequest.task_id → GrowthTask.brand_id` 未强制一致 |
| 攻击前提 | 攻击者在品牌 A 拥有 `growth.approve`；受害品牌 B 存在 `requires_approval` 或外部动作任务；B 侧存在执行者（人工/Agent） |
| 攻击身份 | 品牌 A 审批人 |
| 攻击路径 | 1) 提交 `{brand_id: A, task_id: B 的任务}` → 中间件只校验 A 放行；2) 端点未校验 task 归属，写入审批；3) 攻击者审批通过（审批记录的 brand_id=A，通过自身 `growth.approve`）；4) 执行器 `execute_task(B)` 以 `task_id` 查 `status=approved`，不校验审批品牌，采信该跨品牌审批 |
| 影响 | **跨品牌审批完整性破坏 / 审批门绕过**：A 品牌审批人可为其无权访问的 B 品牌外部动作提供“合法审批”；单独不泄露数据，但与执行链组合可放行 B 的外部动作 |
| 现有防护 | 中间件校验 body.brand_id 属于请求者；审批通过需要 `growth.approve` |
| 缺失防护 | 未校验 `task_id` 存在且 `GrowthTask.brand_id == body.brand_id`；执行器审批查询未加品牌条件 |
| 实测 | `HTTP 201`；返回 `brand_id=A`、`task_id=B`；`execute_task(B, approved=True)` 未返回 `blocked`（审批门被采信） |
| 测试证据 | `test_growth_approval_cross_brand_task_reference_bypasses_gate` |
| 是否真实复现 | **是（CONFIRMED）** |
| 建议修复 | 创建审批前取 `task = db.get(GrowthTask, task_id)`，校验 `task.brand_id == body.brand_id` 且 `assert_brand_access`；执行器查询审批时追加 `ApprovalRequest.brand_id == task.brand_id` |
| 修复优先级 | **P2（第二批）** |

---

## UNVERIFIED 候选（不构成已确认漏洞）

| 编号 | 候选 | 代码位置 | 未验证原因 | 分类 |
|---|---|---|---|---|
| U-1 | `create_fact` 的 `product_id` 未校验同品牌 | `backend/app/routers/facts.py` L43-59 | 仅形成跨品牌引用字段，未发现跨品牌数据读取/写入；需产品归属枚举验证 | P3 |
| U-2 | 文档上传 `product_id` 未校验同品牌 | `backend/app/routers/knowledge.py` L44-110 | 同上；`brand_id` 已由 `_check_brand` 覆盖 | P3 |
| U-3 | `diagnosis_id` 未校验品牌（策略生成） | `backend/app/routers/growth_m13.py` L73-82 | `brand_id` 已受中间件约束；`diagnosis_id` 仅作关联字段写入 | P3 |
| U-4 | `GET /rbac/organizations` 在 `ctx.org_id is None` 时不过滤 | `backend/app/routers/rbac.py` L115-123 | 仅宽松匿名模式（`org.view` 对匿名放行）可达；生产强制 `RBAC_STRICT=true` 且启动校验拒绝宽松配置 | P3（配置依赖） |
| U-5 | 宽松模式下匿名可访问 query `brand_id` 接口 | 全局中间件 L182-184 | 同一配置前提；生产不可达。**本阶段不修改中间件** | P3（配置依赖） |
| U-6 | Agent 工具层按 ID 查库不做品牌校验 | `backend/app/growth/tools.py` L238-290 | 无外部可控工具调用入口；`run_agent` 计划为静态常量 | P3（防御纵深） |
| U-7 | `competitors._check_brand` 跳过 API Key 身份 | `backend/app/routers/competitors.py` L22-27 | 中间件已对 query/body `brand_id` 覆盖 API Key；内联函数是冗余层 | P3（防御纵深） |
| U-8 | `POST /content/m12/fact-verify` 为桩实现 | `backend/app/routers/content_strategy.py` L164-186 | 不读取任何租户资源，返回固定空结果 | P3（未完成功能） |
| U-9 | `create_retest_for_task` 内部不校验品牌 | `backend/app/growth/retest.py` L45-91 | 仅由已授权路由（P1-02）或已授权 executor 调用 | P3（防御纵深） |
| U-10 | API Key 创建的 Brand 无 org 归属 | `backend/app/routers/brands.py` L44-72 | `BrandCreate` 不含 `org_id`；产生 org 为空的品牌，属数据治理问题 | P3 |
| U-11 | API Key 触发异步任务被 Worker 拒绝 | `backend/app/worker/queue.py` L282-295 | fail-closed 可用性问题，不是越权 | P3 |

---

## 证据完整性声明

1. 上述 4 项 CONFIRMED 均由真实 HTTP 调用产生，并直接查询数据库验证副作用；未使用 mock 替代授权逻辑。
2. 6 项新增攻击测试在未修改任何业务源码的基线上执行通过（见报告 06 的回归与 CI 证据）。
3. **没有** 将 P3/UNVERIFIED 写成已确认漏洞；**没有** 将本模块级审计表述为全系统租户隔离验收。
