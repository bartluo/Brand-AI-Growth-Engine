# 02 P1-10E-R1 Tool Policy Matrix

- 授权基线 SHA：`80578ee825c8a08ccc118a3bd4ef597a58876296`
- 实施提交 SHA：待首轮提交后回填
- 权限码来源：`backend/alembic/versions/0011_rbac_complete.py`、`backend/alembic/versions/0012_api_key_scoping_audit_context.py`
- 代码定义：`TOOL_PERMISSIONS`（`backend/app/auth/tool_authorization.py:43`），`TOOL_POLICIES`（`backend/app/auth/tool_authorization.py:106`）

全部 17 个工具均使用现有权限码，未发明新权限码，未使用通配权限。所有策略的 `allowed_execution_sources` 均为生产 sources `{http, orchestrator, executor, worker_user, worker_api_key}` 加测试 source `{test}`（`backend/app/auth/tool_authorization.py:37`）。

| # | 工具 | required_permission | brand_source | resource_loader | side_effect | requires_approval | 结论 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | brand_init | brand.edit | payload | - | write | false | 放行：具备权限且在品牌范围内 |
| 2 | brand_scan | brand.view | payload | - | read | false | 放行 |
| 3 | website_audit | website_audit.run | payload | - | write | false | 放行；授权先于写库/HTTP |
| 4 | knowledge_search | knowledge.view | payload | knowledge_search | read | false | 放行；跨品牌块存在则拒绝 |
| 5 | content_generate | content.edit | payload | content_topic | write | false | 放行；Topic 真实品牌必须匹配 |
| 6 | content_validate | content.edit | payload | content_asset | read | false | 放行；Asset 真实品牌必须匹配 |
| 7 | authority_scan | authority.edit | payload | authority_source | external | **true** | 放行；审批 action=`authority_scan` 且 checker 未授权前不调用 |
| 8 | ai_test_run | ai_test.run | payload | - | external | false | 放行；授权先于写库/外部调用 |
| 9 | competitor_scan | competitor.view | payload | - | read | false | 放行 |
| 10 | growth_plan | growth.run | payload | - | write | false | 放行 |
| 11 | task_execute | growth.run | payload | growth_task | external | **true** | 放行；真实任务/品牌/动作/reviewer 绑定 |
| 12 | growth_report | report.view | payload | - | read | false | 放行 |
| 13 | growth_diagnose | growth.run | payload | - | read | false | 放行 |
| 14 | growth_strategies | growth.run | payload | - | write | false | 放行 |
| 15 | growth_plan_create | growth.edit | payload | - | write | false | 放行 |
| 16 | growth_retest | growth.run | **resource** | growth_retest | read | false | 放行；品牌从 `GrowthRetest.brand_id` 解析 |
| 17 | growth_cockpit | dashboard.view | payload | - | read | false | 放行 |

## 资源品牌解析证据

- `authority_source`：按 `AuthoritySource.source_id` 查询真实 `brand_id`（`backend/app/auth/tool_authorization.py:241`）。
- `growth_retest`：按 `retest_id` 查询 `GrowthRetest.brand_id`，`brand_source="resource"`（`backend/app/auth/tool_authorization.py:128`）。
- `content_topic` / `content_asset`：分别按 `topic_id` / `asset_id` 查询真实品牌。
- `growth_task`：按 `task_id` 查询任务品牌并保留真实审批检查（`backend/app/auth/tool_authorization.py:263`）；审核主体由认证身份写入 reviewer（`backend/app/routers/growth.py:223-245`）。
- `knowledge_search`：在 embedding 前检查是否存在 `KnowledgeChunk.brand_id == target_brand` 但 `KnowledgeDocument.brand_id != target_brand` 的跨品牌块，存在即拒绝。

## 未获策略而 fail-closed 的工具

无。17 个工具均有语义匹配的现有权限码；本轮没有因缺少权限码而拒绝的工具。
