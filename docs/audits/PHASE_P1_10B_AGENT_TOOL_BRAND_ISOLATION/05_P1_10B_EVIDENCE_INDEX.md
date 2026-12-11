# P1-10B 证据索引

- **阶段**：PHASE P1-10B Agent Tool 资源级品牌隔离
- **风险编号**：U6
- **授权基线**：`ccca81747b5940b7e132df8c2cc0d9e7eb2fd43a`

---

## 1. 版本 / SHA

| 项 | 值 |
|----|-----|
| 授权基线 HEAD | `ccca81747b5940b7e132df8c2cc0d9e7eb2fd43a` |
| 代码提交 HEAD | `7aa13b45ca3acaf03d5337a7036d7188357221ce` |
| 报告提交 HEAD | 待第二次 push |

## 2. 代码证据路径

| 证据 | 仓库相对路径 |
|------|------------|
| 共享工具函数 `_parse_uuid` / `_verify_resource_brand` | `backend/app/growth/tools.py` L94–L125 |
| `t_content_validate` 资源读取后断言 | `backend/app/growth/tools.py` L229–L237 |
| `t_task_execute` 资源读取后断言 | `backend/app/growth/tools.py` L280–L298 |
| `t_task_execute` → `executor.execute_task(expected_brand_id=...)` | `backend/app/growth/tools.py` L300 |
| `t_growth_strategies` 资源读取后断言 | `backend/app/growth/tools.py` L325–L349 |
| executor 二次防御断言 | `backend/app/growth/executor.py` L27–L43 |
| 模型 import 补充 | `backend/app/growth/tools.py` L21–L38 |
| 三个模型 brand_id 字段定义 | `backend/app/models/growth_strategy.py` (GrowthDiagnosis / GrowthStrategy), `backend/app/models/content.py` (ContentAsset), `backend/app/models/growth.py` (GrowthTask / ApprovalRequest) |

## 3. 测试证据

| 证据 | 仓库相对路径 | 数量 |
|------|------------|------|
| 专项测试文件 | `backend/tests/test_p1_10b_agent_tool_brand_isolation.py` | 21 tests / 673 行 |
| T1–T6 content_validate | L383–L447 | 6 |
| T7–T14 task_execute | L450–L585 | 8 |
| T15–T21 growth_strategies | L588–L667 | 7 |
| spy 覆盖（evaluate_asset / generate_strategies） | L285–L304 | — |
| executor_spy 覆盖 | L307–L325 | — |
| env fixture + FK 顺序清理 | L55–L108 | — |
| 基线攻击复现 | 02 报告 §1 | 3 用例（T2/T8/T16） |
| 修复后专项 21/21 | 02 报告 §2 | 21 |
| 全量后端 458/458 | 02 报告 §4 | 458 |
| 数据清理零残留 | 02 报告 §5 | Brands=0 |

## 4. Git 提交

| 提交 | 消息 | 文件数 | 插入 | 删除 |
|------|------|--------|------|------|
| 第一次（代码 + 测试） | `fix(security): enforce agent tool resource brand isolation` | 3 | +775 | -15 |
| 第二次（报告） | `docs(security): record P1-10B agent tool isolation closure` | 5 | 待填入 | — |

第一次提交包含：
- `backend/app/growth/executor.py` — 14 行变（+ expected_brand_id）
- `backend/app/growth/tools.py` — 103 行变（+ 共享工具 + 断言）
- `backend/tests/test_p1_10b_agent_tool_brand_isolation.py` — 新增 673 行

## 5. CI 证据

### 第一次 CI（代码提交 Run ID = 48751035889）

| Job | ID | 结论 |
|-----|-----|------|
| Frontend Checks (tsc + Next build) | 149866557788 | ✅ success |
| Database Migrations (Alembic + pgvector) | 149866558305 | ✅ success |
| Backend Tests (pytest) | 149866558542 | 🔄 in_progress |

headSha = `7aa13b45ca3acaf03d5337a7036d7188357221ce`（匹配）

### 第二次 CI（报告提交，Run ID = 48751676507，headSha = `eaa48824281d6cd17c6670343e832318d25a217b`）

| Job | ID | 结论 | 时长 |
|-----|-----|------|------|
| Frontend Checks (tsc + Next build) | 149868714183 | ✅ success | 1 min 56 sec |
| Database Migrations (Alembic + pgvector) | 149868714811 | ✅ success | 1 min 05 sec |
| Backend Tests (pytest) | 149868714602 | ✅ success | 3 min 43 sec |

两次 CI 的三 Job 全部 success，headSha 均匹配对应提交 SHA。

## 6. 风险 → 需求 → 用例 映射

| 风险 U6 子项 | 授权需求 | 测试用例 |
|-------------|---------|---------|
| t_content_validate 跨品牌 asset 读取 | 资源级 brand_id 断言 | T1 (同品牌), T2/T5 (跨组织跨品牌拒绝), T3 (不存在), T4 (非法), T6 (无泄漏) |
| t_task_execute 跨品牌 task 执行 | 资源级 brand_id 断言 + executor 二次防御 | T7 (同品牌), T8/T13 (跨品牌拒绝), T9 (不存在), T10 (非法), T11/T12 (无副作用), T14 (审批保留) |
| t_growth_strategies 跨品牌 diagnosis 读取 | 资源级 brand_id 断言 + 无 diagnosis_id 路径保留 | T15 (同品牌), T16/T19/T20 (跨品牌拒绝), T17 (不存在), T18 (非法), T21 (无 diagnosis_id 路径) |

## 7. 残余风险（登记，不在本阶段修复）

| 工具 | 缺口 | 本阶段 |
|------|------|-------|
| t_content_generate | topic_id 未做 resource.brand_id 断言 | 登记 |
| t_growth_retest | TOOL_SPECS.required 仅 retest_id，无 brand_id 上下文 | 登记（需修复工具契约） |
| t_authority_scan | source_id 未做 resource.brand_id 断言 | 登记 |
