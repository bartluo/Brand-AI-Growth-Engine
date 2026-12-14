# P4-M08 内容资产编辑与审核工作台

## 1. 基线与交付范围

- 基线 SHA：`f94e52cbcb82729d1d0be0adb45afb8d3d4d2dcb`（`master`，推送前已 `git fetch` 复核远程 HEAD 未变化）。
- 代码提交 SHA：`104dec7f4952bbb73ee9c5f88f179ca5d4096365`（`feat(content): add M08 content workbench with versions and review`）。
- 本轮不改 P1-10E-R1 身份、RBAC、ToolExecutionContext 与 WordPress 连接器；无新建微服务；**无数据库结构变更**，Alembic 单头仍为 `0014`。

复用既有能力：`ContentTopic` / `ContentAsset` / `ContentVersion`、AI 生成与质量评估（`evaluate_asset`）、事实核验（`fact_check_report`）、审核状态机（`ALLOWED_TRANSITIONS` / `transition_asset`）、`PublishingRecord` / `PublishingConnection` 发布记录。仅补齐真实缺口。

## 2. 业务功能

### 2.1 内容资产列表（M08-01）
- `/content` 页品牌切换后按 `brand_id` 拉取资产；状态筛选 draft / reviewing / approved / rejected / published，每项带实时计数。
- 列表列展示标题、类型、更新时间、当前版本号、质量总分、生成状态与失败原因；分页、页大小、刷新、空态与错误态（可重试）。
- 生成中的资产 8 秒静默轮询，失败显示 `生成失败：<原因>`。
- 点击行进入详情工作台。

### 2.2 编辑器（M08-02）
- 可编辑标题、正文、大纲、关键词，并只读展示目标受众与目标问题。
- 保存提交差异字段（`title`/`body`/`outline`/`keywords`/`change_note`），后端 `current_version += 1` 并写入真实 `ContentVersion` 快照；无实际修改返回 422，避免制造空版本。
- 关键词或大纲变更后重新执行质量评估。
- 已发布资产禁止直接编辑（409），需先走版本恢复或新流程。

### 2.3 版本历史（M08-03）
- 展示全部版本：版本号、时间、创建人、状态、变更说明、质量分、待核实数量、是否当前版本。
- 支持查看历史正文与大纲（只读，无保存入口）、与当前版本逐字段及逐行对比。
- 恢复历史版本会**创建新版本**并把资产状态回落到 `draft`，历史版本保留不被覆盖。
- 所有版本查询（列表/详情/对比/恢复）均校验资产真实 `brand_id`，跨品牌返回 403/404。

### 2.4 审核工作台（M08-04）
- 提交审核、查看正文/事实核验/质量评分、批准、驳回（必须填写原因）、查看审核记录。
- 前端不提供自设 `approved`/`published` 入口，`AssetUpdate` 设 `extra="forbid"`，状态只能经状态机迁移端点变更，payload 无法绕过闸门。
- 存在未核实事实时批准需填写人工处理说明（否则 422）。
- 审核记录按版本列出动作、状态、时间、说明、质量分与待核实数，并返回当前 `publish_blockers`。

### 2.5 质量评估展示（M08-05）
- 展示总分、阈值、事实核验结论、无法核验项（原句 + 原因 + 严重度）、结构完整性问题与优化建议。
- 缺失数据显式标注为「未评估」，不虚构、不把缺失显示为通过。

### 2.6 发布联动（M08-06）
- 详情页发布面板展示是否已批准、是否已提交发布、发布状态、目标站点、外部 URL、失败原因。
- `unknown` 状态显示「需人工核对站点」提示，不自动重试、不宣称成功。
- 前端仅调用既有发布 API，不重复创建记录；草稿模式发布不会在界面标记为正式发布。

## 3. 新增 / 变更 API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/v1/content/assets` | 新增 `content_type`、`keyword` 参数；未知 `status` → 422；返回 `last_publish` |
| GET | `/api/v1/content/assets/status-counts` | 五状态计数（需品牌授权） |
| PATCH | `/api/v1/content/assets/{id}` | 保存编辑并生成新版本；已发布 → 409；无修改 → 422 |
| GET | `/api/v1/content/assets/{id}/versions` | 版本历史 |
| GET | `/api/v1/content/assets/{id}/versions/{version}` | 历史版本只读正文/大纲 |
| GET | `/api/v1/content/assets/{id}/versions/{version}/compare?against=` | 版本对比 |
| POST | `/api/v1/content/assets/{id}/versions/{version}/restore` | 恢复为新版本（已发布 → 409） |
| GET | `/api/v1/content/assets/{id}/reviews` | 审核记录 + `publish_blockers` |

所有写端点均沿用 `require_permission`（`content.edit` / `content.publish`）与 `require_resource_brand` / `assert_brand_access`，资源级授权未弱化。

## 4. 迁移说明

无新迁移。`alembic heads` 与 `alembic current` 均为 `0014 (head)`；`alembic upgrade head` 幂等通过。既有单链可升降特性未受影响。

## 5. 变更文件

- `backend/app/schemas/content.py`
- `backend/app/routers/content.py`
- `backend/app/content_factory/pipeline.py`
- `backend/tests/test_p4_m08_content_workbench.py`（新增）
- `frontend/src/app/content/page.tsx`
- `frontend/src/app/content/__tests__/content.page.test.tsx`（新增）
- 本报告

## 6. 测试结果

后端专项（`tests/test_p4_m08_content_workbench.py`，10 项，全部通过）：

- 列表与状态筛选、跨品牌列表 403
- 编辑生成版本快照、版本历史只读与恢复建新版本、版本跨品牌隔离
- 提交/批准/驳回全流程与审核记录
- 审核权限不足（降级为 viewer 后无 `content.publish`）
- 已发布资产编辑锁定、发布状态与记录联动

后端全量：`pytest tests -q --disable-warnings`，**700 tests，697 passed、3 skipped、0 failed、0 errors**，exit 0（233.346s）。3 项 skipped 为未配置真实站点凭证的集成测试。

前端：

- `tsc --noEmit` 通过。
- Vitest **13 files / 369 tests passed**（含新增 10 项内容工作台用例）。
- Next.js production build 通过（`/content 8.1 kB`）。

## 7. CI

- Run ID：`49228250372`，对应提交 `104dec7f4952bbb73ee9c5f88f179ca5d4096365`，结论 **success**。
- 三个 Job：
  - `Backend Tests (pytest)`：**success**
  - `Database Migrations (Alembic + pgvector)`：**success**
  - `Frontend Checks (tsc + Next build)`：**success**
- 报告提交 `e6065c02902dc8a23fa3ba5f8b721d7f85cb2e6a`（docs-only），对应 CI Run ID `49228952609`，结论 **success**，三个 Job（Backend Tests / Database Migrations / Frontend Checks）均为 success。
- 最终 HEAD：`e6065c02902dc8a23fa3ba5f8b721d7f85cb2e6a`。

## 8. NOT_VERIFIED

- **真实 WordPress 站点端到端发布：NOT_VERIFIED**。本轮发布联动仅验证状态读取与展示，未使用真实站点执行发布；连接器行为沿用 P4-M07-WP1 结论。
- 生产环境数据量下的版本历史与对比性能未压测。
- 真实多品牌租户的生产 RBAC 组合未做人工验收（测试覆盖为真实只读身份构造）。
