# P1-10B 证据索引（含 R1 同组织补齐）

- **阶段**：PHASE P1-10B Agent Tool 资源级品牌隔离（含 R1 同组织验证补齐）
- **风险编号**：U6
- **原始授权基线**：`ccca81747b5940b7e132df8c2cc0d9e7eb2fd43a`
- **R1 阶段授权基线**：`eab94569a3c50d6a0644e439c9c0ee3653b9eec8`

---

## 1. 版本 / SHA

| 项 | 值 |
|----|-----|
| 授权基线 HEAD（P1-10B 原始） | `ccca81747b5940b7e132df8c2cc0d9e7eb2fd43a` |
| R1 阶段授权基线 | `eab94569a3c50d6a0644e439c9c0ee3653b9eec8` |
| P1-10B 代码修复提交 | `7aa13b45ca3acaf03d5337a7036d7188357221ce` |
| P1-10B 第一版报告提交 | `eaa48824281d6cd17c6670343e832318d25a217b` |
| P1-10B CI 证据补齐提交 | `eab94569a3c50d6a0644e439c9c0ee3653b9eec8` |
| **R1 同组织攻击补齐（代码）** | `28872835b3fa6dc4eb3205dd8e6416a876f45321` |
| **R1 报告更新（三次报告补 CI 结果）** | `e7e7d0e7bbcea7356f49fa225baab3960bf689ef` |
| **最终 HEAD** | `e7e7d0e7bbcea7356f49fa225baab3960bf689ef` |

## 2. 代码证据路径

| 证据 | 仓库相对路径 |
|------|------------|
| 共享工具函数 `_parse_uuid` / `_verify_resource_brand` | `backend/app/growth/tools.py` L94–L125 |
| `t_content_validate` 资源读取后断言 | `backend/app/growth/tools.py` L229–L237 |
| `t_task_execute` 资源读取后断言 + executor | `backend/app/growth/tools.py` L280–L301 |
| `t_growth_strategies` 资源读取后断言 | `backend/app/growth/tools.py` L325–L349 |
| executor 二次防御（`expected_brand_id` 参数） | `backend/app/growth/executor.py` L27–L43 |
| R1 同组织验证辅助函数 `_assert_same_org_diff_brand` | `backend/tests/test_p1_10b_agent_tool_brand_isolation.py` L680–L690 |

## 3. 测试证据

| 证据 | 仓库相对路径 | 数量 |
|------|------------|------|
| 专项测试文件 | `backend/tests/test_p1_10b_agent_tool_brand_isolation.py` | **24 tests / 770+ 行** |
| T1–T6 content_validate | L383–L447 | 6 |
| T7–T14 task_execute | L450–L585 | 8 |
| T15–T21 growth_strategies | L588–L673 | 7 |
| **T22 同组织跨组织 ContentAsset** | L693–L718 | R1 新增 |
| **T23 同组织跨组织 GrowthTask** | L721–L742 | R1 新增 |
| **T24 同组织跨组织 GrowthDiagnosis** | L745–L770 | R1 新增 |
| spy 覆盖（evaluate_asset / generate_strategies） | L285–L304 | — |
| executor_spy 覆盖 | L307–L325 | — |
| env fixture + FK 顺序清理 | L55–L108 | — |
| **同组织同品牌 DB 关系验证** | `_assert_same_org_diff_brand` L680–L690 | 真实 SQL |

### 测试场景分类

| 场景 | 覆盖用例 | 结果 |
|------|---------|------|
| 同组织同品牌正向 | T1, T7, T15, T21 | ✅ 正常执行 |
| **跨组织跨品牌攻击** | **T2, T8, T16** | ✅ 拒绝 |
| **同组织跨品牌攻击（R1 补齐）** | **T22, T23, T24** | ✅ 拒绝 |
| 边界（不存在/非法） | T3, T4, T9, T10, T17, T18 | ✅ 结构化失败 |
| 副作用验证 | T5, T6, T11, T12, T13, T19, T20, T22, T23, T24 | ✅ DB 无变化 |

### 执行结果

| 套件 | 通过 |
|------|------|
| **P1-10B 专项（T1–T24）** | **24 / 24** |
| P1-10F Worker 身份 | 22 |
| P1-10E / P1-10A / P1-06 / P1-08 / P1-09 | ✅ |
| Growth Orchestrator + Priority | ✅ |
| Tenant Isolation + P1-04 + P1-07 | ✅ |
| 全 P1 回归套件 | **174 / 174** |
| **全量后端** | **461 / 461** |

数据清理零残留：`p1b10 Brands=0, Topics=0, Assets=0, Users=0, Orgs=0`

## 4. Git 提交链

| # | SHA | 消息 | 文件 |
|---|-----|------|------|
| 1 | `7aa13b4` | `fix(security): enforce agent tool resource brand isolation` | tools.py + executor.py + 测试 |
| 2 | `eaa4882` | `docs(security): record P1-10B agent tool isolation closure` | 01–05 报告 |
| 3 | `eab9456` | `docs(security): finalize P1-10B CI run evidence` | 04/05 CI 证据 |
| 4 | `2887283` | `test(security): cover same-org cross-brand agent attacks` | **测试文件 +97 行**（T22–T24） |
| 5 | （本次） | `docs(security): complete P1-10B same-org attack evidence` | 02/04/05 报告更新 |

## 5. CI 证据

### P1-10B 原始三次 CI（全部 success）

| Run ID | Run 消息 | headSha | Frontend | DB Migrations | Backend |
|--------|---------|---------|----------|--------------|---------|
| 48751035889 | fix(security): enforce agent tool resource brand isolation | `7aa13b4` | ✅ | ✅ | ✅ |
| 48751676507 | docs(security): record P1-10B agent tool isolation closure | `eaa4882` | ✅ | ✅ | ✅ |
| 48752647893 | docs(security): finalize P1-10B CI run evidence | `eab9456` | ✅ | ✅ | ✅ |

### R1 同组织补齐 CI（两次全部 success，六 Job 全绿）

| Run ID | Run 消息 | headSha | Frontend | DB Migrations | Backend Tests |
|--------|---------|---------|----------|--------------|---------|
| **48754909186** | test(security): cover same-org cross-brand agent attacks | `2887283` | ✅ (149879748290) | ✅ (149879748567) | ✅ (149879748687) |
| **48755378064** | docs(security): complete P1-10B same-org attack evidence | `e7e7d0e` | ✅ (149881353949) | ✅ (149881353566) | ✅ (149881354210) |

## 6. 风险 → 需求 → 用例 映射

| 风险 U6 子项 | 授权需求 | 跨组织攻击 | **同组织攻击（R1）** | 正向 | 边界 | 副作用 |
|-------------|---------|----------|-------------------|------|------|-------|
| t_content_validate | 资源级 brand_id 断言 + evaluate_asset spy | T2, T5 | **T22** | T1 | T3, T4 | T6, T22 |
| t_task_execute | brand_id 断言 + executor 二次防御 | T8, T13 | **T23** | T7 | T9, T10 | T11, T12, T14, T23 |
| t_growth_strategies | brand_id 断言 + run_diagnosis 保留 | T16, T19, T20 | **T24** | T15, T21 | T17, T18 | T20, T24 |

## 7. 残余风险（登记，不在本阶段修复）

| 工具 | 缺口 | 建议阶段 |
|------|------|---------|
| t_content_generate | topic_id 未做 resource.brand_id 断言 | P1-10C |
| t_growth_retest | TOOL_SPECS.required 仅 retest_id，**无 brand_id 上下文**，结构上无法断言 | P1-10D（需修复工具契约） |
| t_authority_scan | source_id 未做 resource.brand_id 断言 | P1-10C |

这些风险不影响 U6 关闭——U6 定义范围为三个明确工具 + 跨组织 + 同组织全场景覆盖，已完成。
