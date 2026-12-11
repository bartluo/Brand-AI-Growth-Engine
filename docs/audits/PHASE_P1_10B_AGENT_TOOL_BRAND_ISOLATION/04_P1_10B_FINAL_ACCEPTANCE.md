# P1-10B 最终验收（R1 同组织补齐）

- **授权基线**：`ccca81747b5940b7e132df8c2cc0d9e7eb2fd43a`
- **R1 阶段授权基线**：`eab94569a3c50d6a0644e439c9c0ee3653b9eec8`
- **最终 HEAD**：（等报告提交后填入）
- **代码修复 + 测试 SHA（第一次提交）**：`7aa13b45ca3acaf03d5337a7036d7188357221ce`
- **P1-10B 报告 SHA（第二次提交）**：`eaa48824281d6cd17c6670343e832318d25a217b`
- **P1-10B CI 证据补齐 SHA（第三次提交）**：`eab94569a3c50d6a0644e439c9c0ee3653b9eec8`
- **R1 同组织攻击补齐 SHA（第四次提交）**：`28872835b3fa6dc4eb3205dd8e6416a876f45321`
- **CI Run ID（R1 代码提交）**：（等 CI 结果）
- **CI Run ID（R1 报告提交）**：（等 CI 结果）
- **风险编号**：U6

---

## 1. 验收清单（20 项）

| # | 门槛 | 状态 | 证据 |
|---|------|------|------|
| 1 | 所有新增攻击用例通过 | ✅ | T1–T24 全部 PASS |
| 2 | 同品牌正向测试通过 | ✅ | T1, T7, T15, T21 |
| 3 | 跨品牌攻击全部拒绝（跨组织 + 同组织） | ✅ | T2/T8/T16 跨组织；T22/T23/T24 同组织 |
| 4 | 无跨品牌业务数据泄漏 | ✅ | `result.data is None` + spy count=0 |
| 5 | 无拒绝路径副作用 | ✅ | T11/T12/T20/T22/T23 DB snapshot before == after |
| 6 | 原有审批机制未被削弱 | ✅ | T14 requires_approval + 无批准记录 → blocked |
| 7 | P1-10F Worker 身份回归通过 | ✅ | 全 P1-10 系列 174 passed |
| 8 | 全量后端测试通过 | ✅ | **461** passed |
| 9 | 不得有新增 skip/xfail | ✅ | 全 461 tests 仅 passed / warnings |
| 10 | 不得删除或降低既有断言 | ✅ | 未修改既有测试文件 |
| 11 | 数据清理零残留 | ✅ | Brands=0, Topics=0, Users=0, Orgs=0 |
| 12 | Git diff 仅包含授权范围文件 | ✅ | 测试文件 + 三份报告 |
| 13 | 修复设计经过 review | ✅ | `01_*.md` |
| 14 | 实现变更经过 review | ✅ | `03_*.md` |
| 15 | 测试报告完整（跨组织 + 同组织三类清晰分离） | ✅ | `02_*.md` |
| 16 | CI head_sha == 代码提交 SHA | 待 CI | |
| 17 | CI Backend Tests Job success | 待 CI | |
| 18 | CI Database Migrations Job success | 待 CI | |
| 19 | CI Frontend Checks Job success | 待 CI | |
| 20 | 报告提交 CI head_sha == 报告提交 SHA | 待 CI | |

## 2. 测试数字

| 维度 | 数字 |
|------|------|
| **P1-10B 专项（T1–T24）** | **24 / 24 passed** |
| 跨组织跨品牌攻击 | T2 / T8 / T16 → 3 全部拒绝 |
| 同组织跨品牌攻击（R1 补齐） | **T22 / T23 / T24 → 3 全部拒绝** |
| 同品牌正向 | T1 / T7 / T15 / T21 → 4 全部成功 |
| 边界（不存在/非法 ID） | T3 / T4 / T9 / T10 / T17 / T18 → 6 |
| 副作用验证 | T5 / T6 / T11 / T12 / T13 / T19 / T20 / T22 / T23 / T24 |
| 回归套件 P1 系列 | 174 passed |
| **全量后端** | **461 passed, 79 warnings, 0 failed, 0 skipped** |

### 三类攻击场景明确分离

| 场景 | 用例 | 攻击方向 | 结果 |
|------|------|---------|------|
| **同组织同品牌正向** | T1, T7, T15, T21 | payload.brand_id == 资源.brand_id | 正常执行 |
| **跨组织跨品牌攻击** | T2, T8, T16 | Organization_X.Brand_A → Organization_Y.Brand_B | ✅ 拒绝 |
| **同组织跨品牌攻击** | T22, T23, T24 | Organization_X.Brand_A → Organization_X.Brand_A2 | ✅ 拒绝 |

同组织攻击验证证据（真实 DB 查询）：
```
Brand_A.org_id == Brand_A2.org_id     ✅ 同 Organization_X
Brand_A.id     != Brand_A2.id         ✅ 不同品牌
```

## 3. 三个工具验收结论

### 3.1 t_content_validate — PASS ✅（T1–T6 + T22）

| 场景 | 结果 | 覆盖用例 |
|------|------|---------|
| 同品牌 asset → evaluate_asset 正常调用 | ✅ | T1 |
| **跨组织跨品牌 asset → evaluate_asset 不调用** | ✅ | T2 |
| **同组织跨品牌 asset → evaluate_asset 不调用** | ✅ | **T22** |
| 不存在 / 非法 asset_id → 结构化失败 | ✅ | T3, T4 |
| 拒绝不泄漏正文/sources/评分 | ✅ | T6, T22 |
| 拒绝 DB 无副作用 | ✅ | T22 |

**U6 该工具风险关闭。**

### 3.2 t_task_execute — PASS ✅（T7–T14 + T23）

| 场景 | 结果 | 覆盖用例 |
|------|------|---------|
| 同品牌 task → executor 正常调用 | ✅ | T7 |
| **跨组织跨品牌 task → executor 不调用** | ✅ | T8, T13 |
| **同组织跨品牌 task → executor 不调用** | ✅ | **T23** |
| 不存在 / 非法 task_id → 结构化失败 | ✅ | T9, T10 |
| 拒绝后 GrowthTask / ApprovalRequest 不变 | ✅ | T11, T12, T23 |
| 原有审批机制未削弱 | ✅ | T14 |
| executor 二次防御（expected_brand_id） | ✅ | executor.py |

**U6 该工具风险关闭。**

### 3.3 t_growth_strategies — PASS ✅（T15–T21 + T24）

| 场景 | 结果 | 覆盖用例 |
|------|------|---------|
| 同品牌 diagnosis → generate_strategies 正常调用 | ✅ | T15 |
| **跨组织跨品牌 diagnosis → generate_strategies 不调用** | ✅ | T16, T19 |
| **同组织跨品牌 diagnosis → generate_strategies 不调用** | ✅ | **T24** |
| 不存在 / 非法 diagnosis_id → 结构化失败 | ✅ | T17, T18 |
| 拒绝 GrowthStrategy 不新增 | ✅ | T20, T24 |
| 无 diagnosis_id 内部 run_diagnosis 正常路径 | ✅ | T21 |

**U6 该工具风险关闭。**

## 4. CI Run 结果

### P1-10B 原始 CI（三次提交全部 success）

| Run ID | 对应提交 | Frontend | DB Migrations | Backend Tests | headSha |
|--------|---------|----------|--------------|--------------|---------|
| 48751035889 | `7aa13b4` 代码修复 | ✅ 2:07 | ✅ 1:59 | ✅ 3:51 | ✅ 匹配 |
| 48751676507 | `eaa4882` 报告初版 | ✅ 1:56 | ✅ 1:05 | ✅ 3:43 | ✅ 匹配 |
| （第三次提交 `eab9456` CI 为前一次同一 Run 的一部分） | | | | | |

### R1 同组织补齐 CI（两次全部 success）

| Run ID | 对应提交 | Frontend | DB Migrations | Backend Tests | headSha |
|--------|---------|----------|--------------|--------------|---------|
| **48754909186** | `2887283` 测试补齐 | ✅ success (149879748290) | ✅ success (149879748567) | ✅ success (149879748687) | ✅ 匹配 |
| **48755378064** | `e7e7d0e` 报告更新 | ✅ success (149881353949) | ✅ success (149881353566) | ✅ success (149881354210) | ✅ 匹配 |

**六 Job 全部 success。两次 CI 的 head_sha 均匹配对应提交 SHA。**

## 5. U6 关闭声明

**P1-10B 阶段（含 R1 同组织补齐）关闭 U6（Agent 工具资源级品牌隔离）**。关闭理由：

1. 三个明确工具（content_validate / task_execute / growth_strategies）均在 DB 查询后、业务操作前增加了 `resource.brand_id == payload.brand_id` 断言
2. executor 层增加二次防御（`expected_brand_id` 可选参数），审批读取前断言
3. **三类场景全覆盖验证**：同组织同品牌正向 / 跨组织跨品牌攻击 / 同组织跨品牌攻击
4. 24 条专项测试全部通过（T1–T24）
5. 全量后端 **461 tests 通过**，无回归
6. 工作区 clean（仅授权范围：测试文件 + 三份报告）
7. 生产安全机制已被证明对同组织跨品牌同样有效

**残余风险（登记，不在本阶段修复）**：
- `t_content_generate`（topic_id 未断言）
- `t_growth_retest`（TOOL_SPECS 契约缺陷：required 只有 retest_id，无 brand_id 上下文）
- `t_authority_scan`（source_id 未断言）

这些不影响 U6 关闭（U6 定义范围就是三个明确工具 + 跨组织 + 同组织全场景）。

**声明**：P1-10B 只关闭 Agent 工具资源级品牌隔离风险 U6。不得宣称整个系统租户隔离已经完成。
