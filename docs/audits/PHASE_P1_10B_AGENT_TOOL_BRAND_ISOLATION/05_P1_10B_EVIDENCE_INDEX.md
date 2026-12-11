# P1-10B 证据索引（FINAL 快照校正版本）

- **阶段**：PHASE P1-10B Agent Tool 资源级品牌隔离 + R1 同组织补齐 + FINAL 快照校正
- **风险编号**：U6
- **原始授权基线**：`ccca81747b5940b7e132df8c2cc0d9e7eb2fd43a`
- **R1 阶段授权基线**：`eab94569a3c50d6a0644e439c9c0ee3653b9eec8`

---

## 1. 版本 / SHA

| 项 | 值 |
|----|-----|
| 原始授权基线 HEAD | `ccca81747b5940b7e132df8c2cc0d9e7eb2fd43a` |
| R1 阶段授权基线 | `eab94569a3c50d6a0644e439c9c0ee3653b9eec8` |
| P1-10B 代码修复提交 | `7aa13b45ca3acaf03d5337a7036d7188357221ce` |
| R1 同组织攻击补齐（代码） | `28872835b3fa6dc4eb3205dd8e6416a876f45321` |
| FINAL 快照校正（测试修正） | `c00c5cadf4e61352aef35bad983f77f4138f4fed` |
| **FINAL 报告修正** | 即包含本报告的提交；提交内部不写自身 SHA（避免循环引用），其 SHA 见最终执行报告 |
| **当前最终 HEAD** | 本报告提交推送后的 HEAD，见最终执行报告（截止提交前 HEAD = `c00c5ca`） |

## 2. 代码证据路径（业务代码零改动）

| 证据 | 仓库相对路径 |
|------|------------|
| 共享工具 `_parse_uuid` / `_verify_resource_brand` | `backend/app/growth/tools.py` L94–L111 |
| `t_content_validate` 资源级品牌断言 | `backend/app/growth/tools.py` L233–L237（函数 L219–L243） |
| `t_task_execute` 资源级品牌断言 | `backend/app/growth/tools.py` L290–L298（函数 L280–L304） |
| `t_growth_strategies` 资源级品牌断言 | `backend/app/growth/tools.py` L338–L349（函数 L321–L355） |
| executor 二次防御（`expected_brand_id`） | `backend/app/growth/executor.py` L39–L43（函数 L27 起） |
| TaskLog 模型 | `backend/app/models/growth.py` L95–L111 |
| executor 中 TaskLog 写入位置 | `backend/app/growth/executor.py` L20（_log 定义）, L61, L67, L75, L85, L90, L94, L99 |

## 3. 测试证据（FINAL 校正后）

### 3.1 测试文件

`backend/tests/test_p1_10b_agent_tool_brand_isolation.py`（828 行）

| 区块 | 行号 | 说明 |
|------|------|------|
| env fixture（含 task_logs registry，L68–L72） | L65–L109 | FK 依赖清理顺序，teardown 至 L109 |
| `_db_snapshot`（FINAL 覆盖 ContentTopic + TaskLog） | L339–L382 | tasks / approvals / diagnoses / assets / **topics（L368–L373）** / **task_logs（L374–L381）** |
| `_assert_same_org_diff_brand` | L696–L706 | 真实 DB SQL 验证同组织不同品牌 |
| `_make_content_asset`（自动造 ContentTopic + 登记） | L177–L214 | ContentTopic ID 在 L194 进 env["content_topics"]，Asset ID 在 L213 进 env["content_assets"] |
| `_make_growth_task`（含 ApprovalRequest 登记） | L217–L257 | 已批准时 ApprovalRequest.id 在 L253 进 env["approvals"]，reviewer 字段 L248 |
| **T22** 同组织 ContentAsset（一次攻击前后 ContentAsset + ContentTopic 快照） | L709–L738 | **FINAL 校正**：snap_before（L722）→ 一次 attack（L724）→ snap_after（L736） |
| **T23** 同组织 GrowthTask（GrowthTask + ApprovalRequest + **TaskLog count**） | L741–L781 | **FINAL 校正**：TaskLog 专项 count(task_id==target)，before L757 / after L777，断言 L780 |
| **T24** 同组织 GrowthDiagnosis（A + A2 双品牌 GrowthStrategy 数量对比） | L784–L828 | **FINAL 校正**：strats_a + strats_a2 before（L795–L800）/ after（L819–L824），双断言 L825–L828 |

### 3.2 测试场景分类

| 场景 | 覆盖用例 | 结果 |
|------|---------|------|
| 同组织同品牌正向 | T1, T7, T15, T21 | ✅ 正常执行 |
| **跨组织跨品牌攻击** | **T2, T8, T16** | ✅ 拒绝 |
| **同组织跨品牌攻击（R1 + FINAL 校正）** | **T22, T23, T24** | ✅ 拒绝（含 ContentTopic / TaskLog / 双品牌 GrowthStrategy） |
| 参数边界（不存在/非法 ID） | T3, T4, T9, T10, T17, T18 | ✅ 结构化失败 |
| 副作用验证（FINAL 多维度） | T5, T6, T11, T12, T13, T19, T20, T22, T23, T24 | ✅ DB 无变化 |
| 审批保留 | T14 | ✅ blocked（审批机制未被削弱） |

### 3.3 测试数量（本轮真实执行）

| 套件 | 通过 | 时间 |
|------|------|------|
| **P1-10B 专项（T1–T24）** | **24 / 24** | 1.94s |
| P1-10F Worker API Key 身份（单独运行） | 21 / 21 | 8.23s |
| P1-10E API Key 品牌归属（单独运行） | 15 / 15 | 9.91s |
| P1-10A Org List / Role Boundary（单独运行） | 15 / 15 | 10.91s |
| P1-08 Growth Approval 隔离（单独运行） | 12 / 12 | 6.02s |
| P1-06 Content Generate 隔离（单独运行） | 8 / 8 | 4.33s |
| P1-09 Indirect Reference Integrity（单独运行） | 23 / 23 | 10.75s |
| 上述 6 个安全回归文件合计（合并运行） | 94 / 94 | 44.87s |
| **全量后端 `pytest tests/`（重新真实执行）** | **461 / 461** | **165.14s** |

> Growth Orchestrator / Priority / Tenant Isolation Baseline / P1-04 / P1-07 等历史回归本轮未逐文件单独执行，其覆盖已包含在全量 461 内，不单列未经本轮验证的数字。

数据清理零残留（独立三层扫描，详见 02 报告 §5）：p1b10 根实体全部 = 0；8 张 brand_id 子表孤儿全部 = 0；TaskLog 孤儿 = 0；结论 ZERO_RESIDUE。

## 4. Git 提交链（P1-10B 相关 8 次提交）

| # | SHA | 消息 | 类型 |
|---|-----|------|------|
| 1 | `7aa13b4` | fix(security): enforce agent tool resource brand isolation | 业务代码 + 测试 |
| 2 | `eaa4882` | docs(security): record P1-10B agent tool isolation closure | 报告 v1 |
| 3 | `eab9456` | docs(security): finalize P1-10B CI run evidence | 报告 CI 补齐 |
| 4 | `2887283` | test(security): cover same-org cross-brand agent attacks | R1 测试补齐 |
| 5 | `e7e7d0e` | docs(security): complete P1-10B same-org attack evidence | R1 报告 v1 |
| 6 | `f35a8e6` | docs(security): finalize R1 same-org attack CI evidence | R1 报告 CI |
| 7 | `c00c5ca` | test(security): strengthen P1-10B side-effect assertions | **FINAL 快照校正**（本次） |
| 8 | 本报告所在提交（自身 SHA 不写入，避免循环引用，见最终执行报告） | docs(security): finalize P1-10B R1 acceptance evidence | **FINAL 报告校正**（本次） |

## 5. CI 证据（FINAL 校正版本）

### P1-10B 原始三次 CI（全部 success）

| Run ID | SHA | Frontend | DB Migrations | Backend Tests |
|--------|-----|----------|--------------|--------------|
| 48751035889 | `7aa13b4` | ✅ 149866557788 | ✅ 149866558305 | ✅ 149866558542 |
| 48751676507 | `eaa4882` | ✅ 149868714183 | ✅ 149868714811 | ✅ 149868714602 |
| 48752647893 | `eab9456` | ✅ | ✅ | ✅ |

### R1 同组织补齐 CI（全部 success）

| Run ID | SHA | Frontend | DB Migrations | Backend Tests |
|--------|-----|----------|--------------|--------------|
| 48754909186 | `2887283` | ✅ 149879748290 | ✅ 149879748567 | ✅ 149879748687 |
| 48755378064 | `e7e7d0e` | ✅ 149881353949 | ✅ 149881353566 | ✅ 149881354210 |
| 48756066822 | `f35a8e6` | ✅ | ✅ | ✅ |

### FINAL 快照校正 CI（全部 success）

| Run ID | SHA | Frontend | DB Migrations | Backend Tests | 总耗时 |
|--------|-----|----------|--------------|--------------|--------|
| **48767540383** | `c00c5ca` | ✅ **149922998806** | ✅ **149922998495** | ✅ **149922998929** | 4min 2s |
| 本报告提交自身（Run ID/head_sha 不写入，避免循环引用，见最终执行报告） | 本报告提交 | 见最终执行报告 | 见最终执行报告 | 见最终执行报告 | — |

**head_sha 匹配证明**：Run 48767540383 headSha = `c00c5cadf4e61352aef35bad983f77f4138f4fed`，与提交 SHA 完全一致。

**已完成累计**：截至本报告提交前，7 次 CI Run（原始 3 + R1 3 + FINAL 测试修正 1），21 个 Job 全部 success。本报告提交触发的第 8 次 Run 在最终执行报告中补记。

## 6. R1 快照校正内容

| 实体 | 原版本 | FINAL 校正 | 证据 |
|------|--------|-----------|------|
| **ContentTopic（T22）** | ❌ 未快照 | ✅ `_db_snapshot` 新增 topics 键 | env["content_topics"] 自动登记 |
| **TaskLog（T23）** | ❌ 未验证 | ✅ 专项 count(task_id==target) before==after | executor 未调用 → 不写 TaskLog |
| **双品牌 GrowthStrategy（T24）** | ❌ 只查 Brand A | ✅ Brand A + Brand A2 同时对比 | strats_a_before==after + strats_a2_before==after |
| **T22 快照时机** | ❌ 先攻后快照、再二次攻击 | ✅ 一次攻击前后对比 | snap_before → attack → snap_after |

## 7. 风险 → 需求 → 用例 映射（FINAL）

| 风险 U6 子项 | 跨组织 | 同组织（R1 + FINAL） | 正向 | 副作用覆盖 |
|-------------|--------|-------------------|------|----------|
| t_content_validate | T2, T5 | T22（含 ContentTopic 快照） | T1 | T6 + T22 |
| t_task_execute | T8, T13 | T23（GrowthTask + ApprovalRequest + TaskLog） | T7 | T11, T12 + T23 |
| t_growth_strategies | T16, T19, T20 | T24（GrowthDiagnosis 快照 + 双品牌 GrowthStrategy） | T15, T21 | T20 + T24 |

## 8. 残余风险（登记，不在本阶段修复）

| 工具 | 缺口 | 建议阶段 |
|------|------|---------|
| t_content_generate | topic_id 未做 resource.brand_id 断言 | P1-10C |
| t_growth_retest | TOOL_SPECS.required 仅 retest_id，**无 brand_id 上下文**（结构缺陷） | P1-10D（需修复工具契约） |
| t_authority_scan | source_id 未做 resource.brand_id 断言 | P1-10C |

这些风险不影响 U6 关闭——U6 定义范围为三个明确工具 + 跨组织 + 同组织 FINAL 快照校正后的全场景覆盖，已完成。
