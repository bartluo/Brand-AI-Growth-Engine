# 03 · P1-08 实施审查

**授权基线：** `501744deafd0a80251f50eb7734dcaf9ef8238f5`
**代码提交：** `29a3b4c51c62fe4aba525a4755b46e05623379fb`

---

## 1. 实际修改文件

| 文件 | 类型 | 说明 |
|---|---|---|
| `backend/app/routers/growth.py` | 业务修改 | `create_approval` / `review_approval` 增加真实任务归属与动作一致性校验 |
| `backend/app/growth/executor.py` | 业务修改 | 审批门改为 task_id/brand_id/action_type/status 四字段匹配 |
| `backend/tests/test_p1_08_growth_approval_tenant_isolation.py` | 新增测试 | T1-T12 专项隔离测试 |
| `backend/tests/security_audit/test_p1_05_attack_surface.py` | 历史测试更新 | 仅 `test_growth_approval_cross_brand_task_reference_bypasses_gate`（L389-475） |
| `docs/audits/PHASE_P1_08_GROWTH_APPROVAL_ISOLATION/` | 新增报告 | 本目录 5 份文档 |

未修改：`resource_guard.py`、`AuthContext`、Resolver、BrandAccessMiddleware、API Key、
模型/迁移、Worker、前端、其他 RBAC 或其他 Growth API。代码提交 `git diff --stat`：
4 个文件，673 insertions(+)，22 deletions(-)。

## 2. 关键源码位置

### 2.1 `backend/app/routers/growth.py`

| 行号 | 内容 |
|---|---|
| L12 | `from app.auth.resource_guard import assert_brand_access, require_resource_brand` |
| L173-174 | `create_approval(payload, db, ctx)` 注入 `AuthContext` |
| L175 | `data = payload.model_dump()`（仅在全部校验通过后才用于落库） |
| L176-180 | `task_id` 非空 → `db.get(GrowthTask)` → 不存在 `404` |
| L181-182 | `payload.brand_id != task.brand_id` → `422` |
| L183-184 | `payload.action_type != task.suggested_action` → `422` |
| **L185** | `assert_brand_access(ctx, task.brand_id, "增长任务审批")` |
| L186-188 | 强制以真实任务字段覆盖 `data` 的 brand_id/task_id/action_type |
| **L189-190** | 无任务审批：`assert_brand_access(ctx, payload.brand_id, "增长审批")` |
| L191-195 | 校验全部通过后才 `db.add` / `commit` / `refresh` / 返回 |
| L213-217 | `review_approval` 读取审批，不存在 `404` |
| L218-222 | 审批关联任务非空 → 读取真实任务；不存在 `409` |
| L223-224 | `approval.brand_id != task.brand_id` → `422` |
| L225-226 | `approval.action_type != task.suggested_action` → `422` |
| L227-231 | 校验通过后才写 status/reviewer/review_note/reviewed_at 并 commit |

### 2.2 `backend/app/growth/executor.py`

| 行号 | 内容 |
|---|---|
| L27-34 | `execute_task` 读取真实 GrowthTask；running/done 幂等返回 |
| L36 | 审批门条件：`requires_approval or suggested_action in EXTERNAL_ACTIONS` |
| **L39-46** | 审批查询同时限定 `task_id` + `brand_id` + `action_type` + `status="approved"` |
| L47-52 | 无匹配审批 → `blocked` + `approval_required` 日志 + commit + 返回（无工具调用） |
| L54-57 | 审批门通过后才置 `running` 并写 `start` 日志 |
| L59-66 | 无工具动作 → `waiting_human`（原语义保留） |
| L69 | `call_tool()`（发生在审批校验之后） |
| L70-82 | 成功/失败结果、复测创建（原业务逻辑保留） |

## 3. 授权顺序审查

### 3.1 `create_approval`

```
读取真实 GrowthTask（404）
→ brand_id 一致性（422）
→ action_type 一致性（422）
→ assert_brand_access（403）
→ 以真实任务字段覆盖请求体
→ 创建 ApprovalRequest + commit
```

**不存在先写入后授权。**

### 3.2 `review_approval`

```
读取 ApprovalRequest（404）
→ 关联任务存在性（409）
→ brand_id 一致性（422）
→ action_type 一致性（422）
→ 写 status/reviewer/reviewed_at + commit
```

**不存在在一致性校验前修改审批状态。**

### 3.3 `execute_task`

```
读取 GrowthTask
→ 判断是否需审批
→ 四字段完全匹配查询 ApprovalRequest
→ 匹配失败：blocked + 拒绝日志（不 running / 不工具 / 不复测）
→ 匹配成功且 approved=True：running + start 日志
→ 调用工具
→ 成功/失败结果与复测
```

**不存在先调用工具后审批。**

## 4. 逐项核查

| 审查项 | 结论 | 依据 |
|---|---|---|
| 是否存在先写入后授权 | **否** | growth.py L176-190 全部校验先于 L191-195 落库 |
| 是否存在先调用工具后审批 | **否** | executor.py 审批门 L36-52 先于 running L54 与 `call_tool` L69 |
| 是否存在仅按 task_id 查询审批的残留 | **否** | executor.py L39-46 同时限定 task_id/brand_id/action_type/status |
| 是否存在跨品牌历史审批被采信路径 | **否** | 执行器查询过滤 brand_id/action_type；审核接口 L218-226 fail-closed |
| 历史异常审批能否被审核批准 | **否** | T7 → 422，状态保持 pending |
| 是否破坏合法审批创建 | **否** | T2 → 201，落库字段与真实任务一致 |
| 是否破坏合法审批执行 | **否** | T10 → done，工具恰好 1 次，复测 1 条 |
| 是否破坏无审批普通任务 | **否** | T12 → done，工具 1 次（`growth_plan`） |
| 是否放宽 `EXTERNAL_ACTIONS` / 删除审批门 | **否** | 未修改常量与判断结构，仅收紧查询条件 |
| 是否把需要审批的任务改为不需要审批 | **否** | 未修改 `requires_approval` 语义 |
| 是否改动授权范围外文件 | **否** | 见第 1 节 |
| 历史测试是否只改指定函数 | **是** | P1-05 仅 R4 函数 L389-475；R1/R2/R3 未变 |

## 5. 兼容性说明

- `approved=False` 的既有语义保持不变：即使数据库存在匹配审批，调用方未声明 `approved=True`
  仍会被拒绝（T11 覆盖缺审批场景，原逻辑未被放宽）。
- `waiting_human` 人工动作分支、running/done 幂等、TaskLog、自动复测、`ACTION_TO_TOOL`
  映射均未改动；Growth/M13 回归 27 passed。
