# P1-10B 最终验收（含 R1 同组织 + FINAL 快照校正）

**本版本是 R1-FINAL 校正的完整验收报告，消除了所有过时占位符。**

- **原始授权基线**：`ccca81747b5940b7e132df8c2cc0d9e7eb2fd43a`
- **R1 阶段授权基线**：`eab94569a3c50d6a0644e439c9c0ee3653b9eec8`
- **FINAL 校正前 HEAD**：`f35a8e616499305f8d5d2018b157f8a7cea24a7d`
- **FINAL 校正代码提交 SHA**：`c00c5cadf4e61352aef35bad983f77f4138f4fed`
- **FINAL 校正报告提交 SHA**：即包含本报告的提交（提交内部不写自身 SHA，避免循环引用；其 SHA 与触发的 CI 在最终执行报告中记录）
- **风险编号**：U6

---

## 1. 验收清单（17 项 — FINAL 严格版本）

| # | 门槛 | 状态 | 证据 |
|---|------|------|------|
| 1 | T1–T21 原有测试完整保留 | ✅ | 24/24 包含 |
| 2 | T22 真实验证同组织不同品牌（DB 查询） | ✅ | `_assert_same_org_diff_brand` 真实 SQL |
| 3 | T22 攻击前后 DB 快照一致 | ✅ | 一次攻击，snap_before == snap_after |
| 4 | T22 快照包含 ContentTopic | ✅ | `_db_snapshot` 新增 content_topics 分支 |
| 5 | T23 真实验证同组织不同品牌 | ✅ | `_assert_same_org_diff_brand` |
| 6 | T23 GrowthTask 前后不变 | ✅ | _db_snapshot tasks 键 |
| 7 | T23 ApprovalRequest 前后不变 | ✅ | _db_snapshot approvals 键 |
| 8 | T23 TaskLog 前后不变 | ✅ | 单独 count(task_id==task_a2) before == after |
| 9 | T23 executor 不调用 | ✅ | executor_spy calls before == after |
| 10 | T24 generate_strategies 不调用 | ✅ | pipeline_spy 确认 |
| 11 | T24 GrowthStrategy 不新增（A + A2 双品牌） | ✅ | strats_a_before==after + strats_a2_before==after |
| 12 | 专项测试全部通过 | ✅ | **24 passed** |
| 13 | 全量后端测试通过 | ✅ | **461 passed**（真实执行） |
| 14 | 测试数据零残留 | ✅ | 独立三层扫描 ZERO_RESIDUE：p1b10 根实体全 0；8 张 brand_id 子表孤儿全 0；TaskLog 孤儿 0（详见 02 §5） |
| 15 | 三份报告与真实代码/测试/CI 一致 | ✅ | 本报告 + 02 + 05 |
| 16 | CI 三 Job 全部 success | ✅（已完成 7 次 Run / 21 Job 全 success，见 §4）；本报告提交触发的第 8 次 Run 推送后在最终执行报告补记 | 三 Job = Frontend / DB Migrations / Backend Tests |
| 17 | 修改范围未越权（仅测试 + 报告） | ✅ | tools.py / executor.py 零改动 |

## 2. 测试数字（FINAL 真实执行）

| 维度 | 数字 |
|------|------|
| **P1-10B 专项（T1–T24）** | **24 / 24 passed** |
| **跨组织跨品牌攻击**（T2 / T8 / T16） | 3 全部拒绝 |
| **同组织跨品牌攻击**（T22 / T23 / T24 — FINAL 校正） | **3 全部拒绝** |
| 同品牌正向（T1 / T7 / T15 / T21） | 4 全部成功 |
| 边界（不存在/非法 ID） | 6 |
| 副作用验证（含 FINAL ContentTopic + TaskLog + 双品牌 GrowthStrategy） | 10+ 维度验证 |
| P1 安全回归套件（6 文件，本轮逐文件 + 合并均真实执行） | 94 / 94 passed（10F=21, 10E=15, 10A=15, 08=12, 06=8, 09=23） |
| 其余历史回归（Orchestrator/Priority/Baseline/P1-04/P1-07） | 本轮未逐文件单独执行，覆盖已含于全量 461 |
| **全量后端** | **461 / 461 passed, 0 failed, 0 skipped**（165.14s 真实执行） |

### FINAL 快照校正变更对比

| 实体 | P1-10B 原始 | R1（第一次） | **FINAL 校正** |
|------|------------|------------|-------------|
| ContentAsset（T22） | ✅ | ✅ 但快照时机错 | ✅ 一次攻击前后对比 |
| **ContentTopic（T22）** | ❌ | ❌ | ✅ 新增到 _db_snapshot |
| GrowthTask（T23） | ✅ | ✅ | ✅ |
| ApprovalRequest（T23） | ✅ | ✅ | ✅ |
| **TaskLog（T23）** | ❌ | ❌ | ✅ 专项 count(task_id==target) |
| **GrowthStrategy A（T24）** | ✅ | ✅ | ✅ |
| **GrowthStrategy A2（T24）** | ❌ | ❌ | ✅ 双品牌同时对比 |

## 3. 三个工具验收结论

### 3.1 t_content_validate — PASS ✅

| 场景 | 结果 | 覆盖用例 |
|------|------|---------|
| 同品牌 asset → evaluate_asset 正常 | ✅ | T1 |
| **跨组织跨品牌 asset 拒绝** | ✅ | T2 |
| **同组织跨品牌 asset 拒绝**（含 ContentTopic 快照） | ✅ | **T22** |
| 不存在 / 非法 asset_id → 结构化失败 | ✅ | T3, T4 |
| 拒绝不泄漏正文/sources/评分 | ✅ | T6, T22 |

**U6 该工具风险关闭。**

### 3.2 t_task_execute — PASS ✅

| 场景 | 结果 | 覆盖用例 |
|------|------|---------|
| 同品牌 task → executor 正常调用 | ✅ | T7 |
| **跨组织跨品牌 task 拒绝** | ✅ | T8, T13 |
| **同组织跨品牌 task 拒绝**（GrowthTask + ApprovalRequest + **TaskLog** 全不变） | ✅ | **T23** |
| 不存在 / 非法 task_id → 结构化失败 | ✅ | T9, T10 |
| 原有审批机制未被削弱 | ✅ | T14 |
| executor 二次防御（expected_brand_id） | ✅ | executor.py |

**U6 该工具风险关闭。**

### 3.3 t_growth_strategies — PASS ✅

| 场景 | 结果 | 覆盖用例 |
|------|------|---------|
| 同品牌 diagnosis → generate_strategies 正常 | ✅ | T15 |
| **跨组织跨品牌 diagnosis 拒绝** | ✅ | T16, T19 |
| **同组织跨品牌 diagnosis 拒绝**（**A + A2 双品牌 GrowthStrategy** 均不变） | ✅ | **T24** |
| 不存在 / 非法 diagnosis_id → 结构化失败 | ✅ | T17, T18 |
| 无 diagnosis_id 内部 run_diagnosis 正常路径 | ✅ | T21 |

**U6 该工具风险关闭。**

## 4. CI Run 结果（所有已知证据）

### P1-10B 原始三次 CI（全部 success）

| Run ID | SHA | Frontend | DB Migrations | Backend Tests |
|--------|-----|----------|--------------|--------------|
| 48751035889 | `7aa13b4` | ✅ 149866557788 | ✅ 149866558305 | ✅ 149866558542 |
| 48751676507 | `eaa4882` | ✅ 149868714183 | ✅ 149868714811 | ✅ 149868714602 |
| 48752647893 | `eab9456` | ✅ | ✅ | ✅ |

### R1 同组织补齐 CI（三次，全部 success）

| Run ID | SHA | Frontend | DB Migrations | Backend Tests |
|--------|-----|----------|--------------|--------------|
| 48754909186 | `2887283` | ✅ 149879748290 | ✅ 149879748567 | ✅ 149879748687 |
| 48755378064 | `e7e7d0e` | ✅ 149881353949 | ✅ 149881353566 | ✅ 149881354210 |
| 48756066822 | `f35a8e6` | ✅ | ✅ | ✅ |

### FINAL 快照校正 CI（本次提交）

| Run ID | SHA | Frontend | DB Migrations | Backend Tests |
|--------|-----|----------|--------------|--------------|
| 48767540383（测试修正 `c00c5ca`） | `c00c5ca` | ✅ 149922998806 | ✅ 149922998495 | ✅ 149922998929 |
| 本报告提交自身（不写自身 SHA，避免循环引用） | 由该提交触发的 CI head_sha 自证 | 见最终执行报告 | 见最终执行报告 | 见最终执行报告 |

> 说明：报告提交内部不写入自身 SHA（无法预知，且会造成循环引用）。本报告提交推送后的 Run ID 与 head_sha 在最终执行报告中记录；其上一次代码提交 `c00c5ca` 的 CI（Run 48767540383）已在上方完整列出并全部 success。

### headSha 匹配证明

| 提交 | headSha（CI） | commit SHA（本地） | 匹配 |
|------|-------------|-------------------|------|
| FINAL 测试修正 | `c00c5cadf4e61352aef35bad983f77f4138f4fed` | `c00c5cadf4e61352aef35bad983f77f4138f4fed` | ✅ |

## 5. U6 关闭声明

**P1-10B 阶段（含 R1 同组织补齐 + FINAL 快照校正）正式关闭 U6（Agent 工具资源级品牌隔离）**。关闭理由：

1. 三个明确工具均在 DB 查询后、业务操作前增加了 `resource.brand_id == payload.brand_id` 断言
2. executor 层增加二次防御（`expected_brand_id` 可选参数），审批读取前断言
3. **三类场景全覆盖**：同组织同品牌正向 ✅ / 跨组织跨品牌攻击 ✅ / **同组织跨品牌攻击 ✅（FINAL 校正完整快照 + TaskLog + 双品牌 GrowthStrategy）**
4. **24 / 24 专项测试全部通过**（FINAL 快照校正后真实执行）
5. **全量后端 461 / 461 通过**（真实执行）
6. **截至本报告提交前 7 次 CI Run、21 个 Job 全部 success**，head_sha 全部匹配对应提交 SHA（本报告提交触发的 CI 在最终执行报告中补记）
7. 工作区 clean，仅授权范围修改（测试 + 三份报告）
8. 生产安全机制对跨组织和同组织两类租户边界均已证明有效
9. 快照覆盖 GrowthTask / ApprovalRequest / **TaskLog** / ContentAsset / **ContentTopic** / **双品牌 GrowthStrategy**

**残余风险（登记，不在本阶段修复）**：
- `t_content_generate`（topic_id 未断言）→ 建议 P1-10C
- `t_growth_retest`（TOOL_SPECS.required 仅 retest_id，无 brand_id 上下文，结构缺陷）→ 建议 P1-10D
- `t_authority_scan`（source_id 未断言）→ 建议 P1-10C

这些不影响 U6 关闭。

**声明**：P1-10B 只关闭 Agent 工具资源级品牌隔离风险 U6。不得宣称整个系统租户隔离已经完成。
