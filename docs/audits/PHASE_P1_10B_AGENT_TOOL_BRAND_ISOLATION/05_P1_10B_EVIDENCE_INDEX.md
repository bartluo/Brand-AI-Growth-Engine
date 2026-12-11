# P1-10B 证据索引（TaskLog 快照最终校正版本）

- **阶段**：PHASE P1-10B Agent Tool 资源级品牌隔离 + R1 同组织补齐 + FINAL 快照校正 + TaskLog 快照最终校正
- **风险编号**：U6
- **原始授权基线**：`ccca81747b5940b7e132df8c2cc0d9e7eb2fd43a`
- **R1 阶段授权基线**：`eab94569a3c50d6a0644e439c9c0ee3653b9eec8`
- **TaskLog 校正阶段授权基线**：`132df2adf8a385510c9e5f7c27478ef883da6c09`

---

## 1. 版本 / SHA

| 项 | 值 |
|----|-----|
| 原始授权基线 HEAD | `ccca81747b5940b7e132df8c2cc0d9e7eb2fd43a` |
| R1 阶段授权基线 | `eab94569a3c50d6a0644e439c9c0ee3653b9eec8` |
| TaskLog 校正阶段授权基线 | `132df2adf8a385510c9e5f7c27478ef883da6c09` |
| P1-10B 代码修复提交 | `7aa13b45ca3acaf03d5337a7036d7188357221ce` |
| R1 同组织攻击补齐（代码） | `28872835b3fa6dc4eb3205dd8e6416a876f45321` |
| FINAL 快照校正（测试修正） | `c00c5cadf4e61352aef35bad983f77f4138f4fed` |
| FINAL 报告修正 | `132df2adf8a385510c9e5f7c27478ef883da6c09` |
| **TaskLog 快照最终校正（测试修正，证据截止 SHA）** | `9943cd62cc82da4302df674838ff537403830e5e` |
| **TaskLog 校正报告提交（本轮文档修订前）** | `7943569b633f4832c097a3f1bf9838b23ef7ef7a` — `docs(security): finalize P1-10B task log snapshot evidence`，CI Run `48799890470` |
| **本轮文档修订提交** | `docs(security): finalize P1-10B acceptance CI evidence`；其 SHA 在提交前无法预知，由提交后 GitHub Actions 实际结果确认 |
| **当前远程 HEAD（本轮文档修订前）** | `7943569b633f4832c097a3f1bf9838b23ef7ef7a` |

> SHA 口径：`9943cd6` 是**测试代码证据截止 SHA**，全部 24/94/461 本地测试结果与 Run `48785212737` 均基于该 SHA；`7943569` 与本次文档修订提交均只改文档，不得声称本地测试在其上重新执行。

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

## 3. 测试证据（TaskLog 快照最终校正后）

### 3.1 测试文件

`backend/tests/test_p1_10b_agent_tool_brand_isolation.py`（849 行）

| 区块 | 行号 | 说明 |
|------|------|------|
| env fixture（`task_logs` registry 仍在 L71 初始化，但已不参与快照查询） | L65–L109 | FK 依赖清理顺序，teardown 至 L109 |
| `_db_snapshot`（覆盖 tasks / approvals / diagnoses / assets / topics / task_logs） | L339–L399 | **TaskLog 分支 L374–L398**：`TaskLog.task_id.in_(g["growth_tasks"])`（L383）、六字段（L379–L382）、`order_by(created_at, id)`（L384）、空列表兜底（L397–L398） |
| `_assert_same_org_diff_brand` | L713–L723 | 真实 DB SQL 验证同组织不同品牌 |
| `_make_content_asset`（自动造 ContentTopic + 登记） | L177–L214 | ContentTopic ID 与 Asset ID 分别登记进 env |
| `_make_growth_task`（含 ApprovalRequest 登记） | L217–L257 | 已批准时 ApprovalRequest.id 登记进 env["approvals"] |
| **T22** 同组织 ContentAsset（一次攻击前后 ContentAsset + ContentTopic 快照） | L726–L755 | snap_before → 一次 attack → snap_after（L753）→ 比较（L754） |
| **T23** 同组织 GrowthTask（**五重证据**） | L758–L802 | snap_before L771（含 task_logs 键断言 L773–L774）→ count before L777 → attack L781 → executor spy 断言 L789–L790 → snap_after L792（键断言 L793）→ 整体快照相等 L794 → count after L798 → count 断言 L801–L802 |
| **T24** 同组织 GrowthDiagnosis（A + A2 双品牌 GrowthStrategy 数量对比） | L805–L849 | strats_a + strats_a2 before / after 双断言 |

### 3.2 测试场景分类

| 场景 | 覆盖用例 | 结果 |
|------|---------|------|
| 同组织同品牌正向 | T1, T7, T15, T21 | ✅ 正常执行 |
| **跨组织跨品牌攻击** | **T2, T8, T16** | ✅ 拒绝 |
| **同组织跨品牌攻击（R1 + FINAL 校正）** | **T22, T23, T24** | ✅ 拒绝（含 ContentTopic / TaskLog / 双品牌 GrowthStrategy） |
| 参数边界（不存在/非法 ID） | T3, T4, T9, T10, T17, T18 | ✅ 结构化失败 |
| 副作用验证（FINAL 多维度） | T5, T6, T11, T12, T13, T19, T20, T22, T23, T24 | ✅ DB 无变化 |
| 审批保留 | T14 | ✅ blocked（审批机制未被削弱） |

### 3.3 测试数量（证据截止 SHA `9943cd6` 真实执行）

| 套件（本轮执行方式） | 通过 | 时间 |
|------|------|------|
| **P1-10B 专项（T1–T24，单独运行）** | **24 / 24** | 1.87s |
| 6 个安全回归文件（P1-10F / 10E / 10A / P1-08 / 06 / 09，合并运行） | **94 / 94** | 55.74s |
| **全量后端 `pytest tests/`（真实执行）** | **461 / 461** | **140.42s** |

> 6 个文件的逐文件计数（10F=21、10E=15、10A=15、08=12、06=8、09=23，合计 94）来自上一阶段 `132df2a` 的逐文件单独验证；本轮文件未改动，故只做合并运行，不重复宣称逐文件结果。
> Growth Orchestrator / Priority / Tenant Isolation Baseline / P1-04 / P1-07 等历史回归本轮未逐文件单独执行，其覆盖已包含在全量 461 内，不单列未经本轮验证的数字。

数据清理零残留（独立三层扫描，详见 02 报告 §5）：p1b10 根实体全部 = 0；8 张 brand_id 子表孤儿全部 = 0；TaskLog 孤儿 = 0；结论 ZERO_RESIDUE。

## 4. Git 提交链（P1-10B 相关 11 次提交）

| # | SHA | 消息 | 类型 |
|---|-----|------|------|
| 1 | `7aa13b4` | fix(security): enforce agent tool resource brand isolation | 业务代码 + 测试 |
| 2 | `eaa4882` | docs(security): record P1-10B agent tool isolation closure | 报告 v1 |
| 3 | `eab9456` | docs(security): finalize P1-10B CI run evidence | 报告 CI 补齐 |
| 4 | `2887283` | test(security): cover same-org cross-brand agent attacks | R1 测试补齐 |
| 5 | `e7e7d0e` | docs(security): complete P1-10B same-org attack evidence | R1 报告 v1 |
| 6 | `f35a8e6` | docs(security): finalize R1 same-org attack CI evidence | R1 报告 CI |
| 7 | `c00c5ca` | test(security): strengthen P1-10B side-effect assertions | FINAL 快照校正 |
| 8 | `132df2a` | docs(security): finalize P1-10B R1 acceptance evidence | FINAL 报告校正 |
| 9 | `9943cd6` | test(security): query task logs by growth task ids | **TaskLog 快照最终校正（证据截止 SHA）** |
| 10 | `7943569` | docs(security): finalize P1-10B task log snapshot evidence | **TaskLog 报告校正（本轮文档修订前）** |
| 11 | 本轮文档修订提交 `docs(security): finalize P1-10B acceptance CI evidence`（SHA 提交后由 GitHub Actions 确认） | — | **文档证据收尾** |

## 5. CI 证据（10 次 Run / 30 个 Job，全部 success）

### P1-10B 原始三次 CI（3 Run / 9 Job）

| Run ID | SHA | Frontend | DB Migrations | Backend Tests |
|--------|-----|----------|--------------|--------------|
| 48751035889 | `7aa13b45ca3acaf03d5337a7036d7188357221ce` | ✅ 149866557788 | ✅ 149866558305 | ✅ 149866558542 |
| 48751676507 | `eaa48824281d6cd17c6670343e832318d25a217b` | ✅ 149868714183 | ✅ 149868714811 | ✅ 149868714602 |
| 48752647893 | `eab94569a3c50d6a0644e439c9c0ee3653b9eec8` | ✅ 149872008044 | ✅ 149872008137 | ✅ 149872007530 |

### R1 同组织补齐 CI（3 Run / 9 Job）

| Run ID | SHA | Frontend | DB Migrations | Backend Tests |
|--------|-----|----------|--------------|--------------|
| 48754909186 | `28872835b3fa6dc4eb3205dd8e6416a876f45321` | ✅ 149879748290 | ✅ 149879748567 | ✅ 149879748687 |
| 48755378064 | `e7e7d0e7bbcea7356f49fa225baab3960bf689ef` | ✅ 149881353949 | ✅ 149881353566 | ✅ 149881354210 |
| 48756066822 | `f35a8e616499305f8d5d2018b157f8a7cea24a7d` | ✅ 149883709089 | ✅ 149883708964 | ✅ 149883708538 |

### FINAL 快照校正 + TaskLog 快照最终校正 CI（4 Run / 12 Job）

| Run ID | SHA | Frontend | DB Migrations | Backend Tests |
|--------|-----|----------|--------------|--------------|
| **48767540383**（FINAL 测试修正） | `c00c5cadf4e61352aef35bad983f77f4138f4fed` | ✅ 149922998806 | ✅ 149922998495 | ✅ 149922998929 |
| **48780677085**（FINAL 报告修正） | `132df2adf8a385510c9e5f7c27478ef883da6c09` | ✅ 149967953348 | ✅ 149967953734 | ✅ 149967953577 |
| **48785212737**（TaskLog 快照校正，证据截止 SHA） | `9943cd62cc82da4302df674838ff537403830e5e` | ✅ 149983689192 | ✅ 149983689527 | ✅ 149983689007 |
| **48799890470**（本轮文档修订前的报告提交） | `7943569b633f4832c097a3f1bf9838b23ef7ef7a` | ✅ 150034790100 | ✅ 150034789682 | ✅ 150034790418 |

**head_sha 匹配证明**：
- Run 48751035889 headSha = `7aa13b45ca3acaf03d5337a7036d7188357221ce` ✅
- Run 48751676507 headSha = `eaa48824281d6cd17c6670343e832318d25a217b` ✅
- Run 48752647893 headSha = `eab94569a3c50d6a0644e439c9c0ee3653b9eec8` ✅
- Run 48754909186 headSha = `28872835b3fa6dc4eb3205dd8e6416a876f45321` ✅
- Run 48755378064 headSha = `e7e7d0e7bbcea7356f49fa225baab3960bf689ef` ✅
- Run 48756066822 headSha = `f35a8e616499305f8d5d2018b157f8a7cea24a7d` ✅
- Run 48767540383 headSha = `c00c5cadf4e61352aef35bad983f77f4138f4fed` ✅
- Run 48780677085 headSha = `132df2adf8a385510c9e5f7c27478ef883da6c09` ✅
- Run 48785212737 headSha = `9943cd62cc82da4302df674838ff537403830e5e` ✅
- Run 48799890470 headSha = `7943569b633f4832c097a3f1bf9838b23ef7ef7a` ✅

**已完成累计**：10 次 CI Run（P1-10B 原始 3 + R1 3 + FINAL 2 + TaskLog 2），30 个 Job 全部 success，全部 head_sha 与对应提交 SHA 完全一致。本轮文档修订提交触发的 Run 由提交后 GitHub Actions 实际结果确认，不在文档中猜测。

## 6. 快照校正内容

| 实体 | 原版本 | FINAL 校正 | **TaskLog 快照最终校正（本轮）** | 证据 |
|------|--------|-----------|------------------------------|------|
| **ContentTopic（T22）** | ❌ 未快照 | ✅ `_db_snapshot` 新增 topics 键 | ✅ 不变 | env["content_topics"] 自动登记 |
| **TaskLog（T23）** | ❌ 未验证 | ⚠️ 仅 count 断言；快照用 `TaskLog.id.in_(g["task_logs"])`，而该 registry 恒为空 → 查询集合恒空 | ✅ **改为 `TaskLog.task_id.in_(g["growth_tasks"])` 反查**（L383），六字段 + 稳定排序，并**保留** count 断言 | 探针实证可捕获真实日志；executor 未调用 → 不写 TaskLog |
| **双品牌 GrowthStrategy（T24）** | ❌ 只查 Brand A | ✅ Brand A + Brand A2 同时对比 | ✅ 不变 | strats_a_before==after + strats_a2_before==after |
| **T22 快照时机** | ❌ 先攻后快照、再二次攻击 | ✅ 一次攻击前后对比 | ✅ 不变 | snap_before → attack → snap_after |

### T23 五重证据（L758–L802）

1. GrowthTask 快照一致（`items["tasks"]`）
2. ApprovalRequest 快照一致（`items["approvals"]`）
3. TaskLog 完整记录列表快照一致（`items["task_logs"]`，键存在性断言 L773 / L793）
4. TaskLog count 独立断言保留（L777 / L798，断言 L801–L802）
5. executor spy 不增加（L789–L790）

## 7. 风险 → 需求 → 用例 映射（最终版）

| 风险 U6 子项 | 跨组织 | 同组织 | 正向 | 副作用覆盖 |
|-------------|--------|-------------------|------|----------|
| t_content_validate | T2, T5 | T22（ContentAsset + ContentTopic 快照） | T1 | T6 + T22 |
| t_task_execute | T8, T13 | T23（GrowthTask + ApprovalRequest + **TaskLog 完整记录 + count**） | T7 | T11, T12 + T23 |
| t_growth_strategies | T16, T19, T20 | T24（GrowthDiagnosis 快照 + 双品牌 GrowthStrategy） | T15, T21 | T20 + T24 |

## 8. 残余风险（登记，不在本阶段修复）

| 工具 | 缺口 | 建议阶段 |
|------|------|---------|
| t_content_generate | topic_id 未做 resource.brand_id 断言 | P1-10C |
| t_growth_retest | TOOL_SPECS.required 仅 retest_id，**无 brand_id 上下文**（结构缺陷） | P1-10D（需修复工具契约） |
| t_authority_scan | source_id 未做 resource.brand_id 断言 | P1-10C |

这些风险不影响 U6 关闭——U6 定义范围为三个明确工具 + 跨组织 + 同组织 FINAL 快照校正后的全场景覆盖，已完成。
