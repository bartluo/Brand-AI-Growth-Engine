# 05 · P1-10 修复阶段拆分方案

**授权基线：** `3f352166cfd04bcebdc434cfc1c84dfd3cdc3709`
**说明：** 本轮不实施修复；以下为待授权的独立阶段建议。

---

## 1. 拆分总览

| 阶段 | 风险 | 类型 | 优先级 | 依赖 |
|---|---|---|---|---|
| P1-10A | U4（+ U5 测试固化） | 真实漏洞 + 生产边界固化 | 高 | 无 |
| P1-10E | U10 | 数据归属治理 | 高 | 需决策“API Key 是否允许建品牌” |
| P1-10F | U11 | 可用性修复（fail-closed 不变） | 高 | 与 P1-10E 的 API Key 身份模型协同 |
| P1-10B | U6 | 防御纵深 | 中 | 无 |
| P1-10C | U7 | 防御纵深 | 中 | 无 |
| P1-10D | U9 | 防御纵深（低） | 低 | 无 |
| P1-10G | U8 | 产品决策 | 中 | 需产品确认 |

建议执行顺序：**A → E → F → B → C → G → D**（先关闭真实漏洞与可用性缺陷，再做纵深与功能决策）。

## 2. P1-10A：组织列表空上下文 + 品牌级组织角色治理

**关闭风险：** U4；**固化：** U5。

最小改动：

1. `backend/app/routers/rbac.py` `list_orgs`：非 super_admin 且 `ctx.org_id is None` → 返回空列表或 403（推荐 403 更显式）。
2. `grant_brand_access`：按产品决策限制品牌级不得授予 `org_admin`，或引入角色层级检查（授予者角色 ≥ 被授予角色）。
3. 保留 super_admin 全量列表。

测试（新增专项文件）：

- 无组织用户 + 品牌级 `org_admin` → 不再枚举组织；
- 正常 org_admin → 仅本组织；
- super_admin → 全量；
- strict 匿名 `brand_id` 列表 → 401；
- 品牌级 `org_admin` 授予行为按决策断言。

兼容性风险：中。若有客户依赖品牌级 `org_admin`，需先做数据盘点（`user_brand_permissions.role_code='org_admin'`）。

## 3. P1-10E：API Key 创建 Brand 的组织归属

**关闭风险：** U10。

推荐方案（优先）：非 JWT 主体（`ctx.user_id is None`）禁止创建 Brand（403），理由：品牌归属依赖组织成员关系，API Key 无用户主体，无法安全确定归属。

备选方案：使用 `ctx.org_id` 写入归属并补充组织校验；同时限制 API Key 的 `role_code` 不得高于请求者角色（防止 `brand_manager` 铸造 `org_admin` Key）。

修改文件：`backend/app/routers/brands.py`（主）；若采纳备选或角色限制，涉及 `backend/app/routers/api_keys.py`。

兼容性风险：中。需审计历史 `brands.org_id IS NULL` 数据；**本轮不新增迁移**，数据修复需单独授权。

测试：API Key 建品牌被拒（或归属正确）；JWT org_admin 正常；brand_manager 铸造 org_admin Key 被拒；历史孤儿品牌盘点脚本（只读）。

## 4. P1-10F：API Key 异步任务上下文端到端

**关闭风险：** U11。

方案：新增受信 `source="api_key"`：

1. `_build_job_params` 写入 `api_key_id`、`org_id`、品牌作用域快照；
2. `_verify_entity_and_authorize` 对 `source="api_key"` 重新加载 Key，校验 `status/revoked_at/expires_at/brand_scope_mode/scoped_brand_ids`；
3. 保留实体品牌一致校验；
4. **不得**关闭 fail-closed，**不得**把 `source` 改为 `system`。

修改文件：`backend/app/worker/queue.py`（主）；可能只读复用 `backend/app/auth/api_key_service.py`。

测试：知识处理、AgentRun、内容生成、官网审计、AI 测试的 API Key 端到端；Key 撤销/过期/越权品牌反例。

兼容性风险：中。需确保 JWT 路径不变、system 路径不变。

## 5. P1-10B：Agent 工具资源级品牌断言

**风险：** U6（DEFENSE_IN_DEPTH）。

- `t_content_validate`、`t_task_execute`、`t_growth_strategies` 增加资源品牌与 `payload["brand_id"]` 一致性断言。
- 修改文件：`backend/app/growth/tools.py`。
- 测试：直接 `call_tool` 跨品牌拒绝 + 同品牌正向。
- 兼容性风险：低。

## 6. P1-10C：competitors API Key 显式校验

**风险：** U7（DEFENSE_IN_DEPTH）。

- `_check_brand` 对所有已认证身份（含 API Key）执行 `ctx.can_access_brand`；匿名仅非 strict 放行。
- 修改文件：`backend/app/routers/competitors.py`。
- 测试：API Key 跨品牌 GET/POST/compare → 403；同品牌正向。
- 兼容性风险：低。

## 7. P1-10G：fact-verify 桩接口决策

**风险：** U8（FUNCTIONAL_GAP）。

三个选项：

1. 返回 501（明确未实现）；
2. 下线路由；
3. 补全实现（复用 `verify_statements` 与 `ContentAsset`，增加资源级授权）。

需产品与前端确认；修改文件：`backend/app/routers/content_strategy.py`（+ 前端如下线）。兼容性风险：中。

## 8. P1-10D：内部复测资源归属断言

**风险：** U9（NOT_REPRODUCIBLE）。

- 为 `create_retest_for_task` 增加可选 `ctx/expected_brand_id` 断言；内部调用传入可信 Task 品牌。
- 修改文件：`backend/app/growth/retest.py`、`backend/app/routers/growth_m13.py`、`backend/app/growth/executor.py`。
- 兼容性风险：中低；不得改变自动复测流程。

## 9. 明确不做

- 不启动 RLS。
- 不修改数据库模型 / 外键 / 迁移（除非 P1-10E 数据治理另行授权）。
- 不放宽 Worker fail-closed。
- 不关闭 strict 模式。
- 不重复修复 P1-02 已修复的路由授权。
