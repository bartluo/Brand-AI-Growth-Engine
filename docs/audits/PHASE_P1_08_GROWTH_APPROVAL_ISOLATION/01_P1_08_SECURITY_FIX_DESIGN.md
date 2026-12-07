# 01 · P1-08 Growth 审批跨品牌绑定与执行门安全修复设计

**任务编号：** `PHASE-P1-08-GROWTH-APPROVAL-TENANT-ISOLATION-001`
**授权基线：** `501744deafd0a80251f50eb7734dcaf9ef8238f5`
**风险编号：** P1-05-R4
**风险等级：** P1

---

## 1. R4 根因

P1-05 全后端攻击面审计确认：

- `POST /api/v1/growth/approvals`（`backend/app/routers/growth.py` · `create_approval`）
  直接使用 `ApprovalRequest(**payload.model_dump(), status="pending")` 落库，
  **从不读取 `payload.task_id` 对应的真实 `GrowthTask`**；
- 请求体 `brand_id` 与 `task_id` 可以指向不同品牌，审批记录因此可以写成
  「品牌 A 的审批 + 品牌 B 的任务」；
- `POST /api/v1/growth/approvals/{approval_id}/review`（`review_approval`）
  只按审批记录自身的 `brand_id` 做资源归属校验，**不校验审批与关联任务是否一致**，
  因此历史异常审批可以被直接批准；
- `backend/app/growth/executor.py` · `execute_task` 的审批门仅按
  `ApprovalRequest.task_id == task.id` + `status == "approved"` 查询，
  **不校验审批的 `brand_id` 与 `action_type`**，跨品牌审批会被 B 品牌任务采信。

三者叠加形成完整的跨租户审批注入链路：拥有品牌 A 权限的审批人可以为品牌 B 的任务
制造「合法」审批，并驱动品牌 B 的外部动作执行。

## 2. 跨品牌审批注入路径（修复前）

```
攻击者（品牌 A 审批权限）
  └─ POST /api/v1/growth/approvals
       body: { brand_id: A, task_id: B任务, action_type: <B任务的动作> }
       ├─ 全局中间件按 body.brand_id=A 放行（攻击者确有 A 权限）
       ├─ 端点未读取 B任务，未核对品牌/动作
       └─ 落库 ApprovalRequest(brand_id=A, task_id=B任务, action_type=...)
  └─ POST /approvals/{id}/review {status: approved}
       └─ 依赖按 approval.brand_id=A 校验通过 → 审批状态 approved
  └─ 品牌 B 任务执行（approved=True）
       └─ 执行器仅按 task_id + approved 查询 → 采信该审批 → 调用工具
```

## 3. 修复设计

### 3.1 审批创建：以真实任务为唯一事实来源

`create_approval` 在落库前完成：

1. `task_id` 非空时：
   - `db.get(GrowthTask, payload.task_id)`；
   - 任务不存在 → `404`，不创建任何记录；
   - `payload.brand_id != task.brand_id` → `422`；
   - `payload.action_type != task.suggested_action` → `422`；
   - `assert_brand_access(ctx, task.brand_id, "增长任务审批")` → 越权 `403`；
   - 落库时强制写入数据库真实 `brand_id` / `task_id` / `action_type`，
     不采信请求体字段。
2. `task_id` 为空时：
   - 保留既有「无关联任务审批」业务能力；
   - 使用 `assert_brand_access(ctx, payload.brand_id, "增长审批")` 校验真实品牌访问权；
   - 无品牌权限 → `403`，无副作用。

所有校验都在 `db.add()` / `db.commit()` 之前完成。

### 3.2 审批审核：fail-closed

`review_approval` 在修改 `status` / `reviewer` / `reviewed_at` 之前：

- `approval.task_id` 非空 → 读取真实 `GrowthTask`；
- 任务不存在 → `409`；
- `approval.brand_id != task.brand_id` → `422`；
- `approval.action_type != task.suggested_action` → `422`。

历史遗留的跨品牌/跨动作审批无法通过审核接口被进一步批准，
且拒绝时不会改写审批记录。

### 3.3 执行器最终审批门

`execute_task` 视为独立安全边界，以数据库任务事实为准：

- 审批查询条件同时限定：
  - `ApprovalRequest.task_id == task.id`
  - `ApprovalRequest.brand_id == task.brand_id`
  - `ApprovalRequest.action_type == task.suggested_action`
  - `ApprovalRequest.status == "approved"`
- `approved=True` 仅是调用方意图，不能替代数据库审批验证；
- 任一条件不满足 → `blocked`，只写 `approval_required` 日志，不置 `running`、
  不调用 `call_tool()`、不创建复测、不产生任何外部副作用。

### 3.4 顺序保证

```
读取 GrowthTask
→ 判断是否需要审批（requires_approval / EXTERNAL_ACTIONS）
→ 四字段完全匹配查询 ApprovalRequest
→ 校验失败 → blocked + 拒绝日志 → 返回
→ 校验通过 → running + start 日志
→ 调用工具
→ 写入成功/失败结果（成功时按原设计创建复测）
```

### 3.5 历史异常审批

- 审核接口拒绝批准；
- 执行器查询因 `brand_id` / `action_type` 不匹配而查不到记录；
- 不为兼容历史记录降低校验标准。

## 4. 不在本阶段范围内

- 不修改 `resource_guard.py` / `AuthContext` / Resolver / 中间件 / API Key；
- 不修改模型、迁移、Worker、前端、其他 RBAC 模块、其他 Growth API；
- 不修改 `EXTERNAL_ACTIONS`、不删除审批门、不把需要审批的任务改为不需要审批；
- 不实施 RLS，不处理 P3 观察项，不启动 P1-09 / P1-10。
