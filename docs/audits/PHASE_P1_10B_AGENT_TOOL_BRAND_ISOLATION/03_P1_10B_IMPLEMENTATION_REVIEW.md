# P1-10B 代码实现审查

- **Git HEAD**：`7aa13b45ca3acaf03d5337a7036d7188357221ce`（代码提交）
- **基线 HEAD**：`ccca81747b5940b7e132df8c2cc0d9e7eb2fd43a`
- **变更规模**：3 files, +775 / -15

---

## 1. 代码变更逐项走查

### 1.1 `backend/app/growth/tools.py`（+103 行 / -？行）

**import 补充**（~L21）：
```python
from app.models import (
    ...
    ApprovalRequest,
    GrowthDiagnosis,
    GrowthStrategy,
    GrowthTask,
    ...
)
```
这四个模型在三个工具内通过 `db.get()` / `select()` 使用，必须显式 import。

**`_parse_uuid` 新增**（~L94）：
- 统一处理 payload 传入的字符串 → UUID 对象
- 非法格式返回 None，调用方据此返回 `_fail("tool", "...非法")`
- **覆盖所有 tool 入口**：brand_id + resource_id 都经此函数归一

**`_verify_resource_brand` 新增**（~L104）：
- 资源 brand_id（DB ORM 自带）与 expected_brand_id（UUID 对象）直接比较
- 返回 None 表示一致；返回错误消息字符串表示不一致
- 所有比较在 UUID 对象层面，避免字符串表示差异

**`t_content_validate` 修改**（原 L219–243）：
```
(1) payload.brand_id → _parse_uuid → brand_uuid
(2) payload.asset_id  → _parse_uuid → asset_uuid
(3) db.get(ContentAsset, asset_uuid) → None → _fail("内容不存在")
(4) _verify_resource_brand(asset.brand_id, brand_uuid) → mismatch → _fail
(5) 一致才访问 asset.generation_meta["sources"]、历史资产查询、evaluate_asset
```
原业务逻辑（sources 提取、历史资产查询、evaluate_asset 调用、_ok 返回）**全部保留**，仅前置两个断言步骤。

**`t_task_execute` 修改**（原 L277–301）：
```
(1) payload.brand_id → _parse_uuid → brand_uuid
(2) payload.task_id  → _parse_uuid → task_uuid
(3) db.get(GrowthTask, task_uuid) → None → _fail("任务不存在")
(4) _verify_resource_brand(task.brand_id, brand_uuid) → mismatch → _fail
(5) executor.execute_task(str(task_uuid), approved=approved, expected_brand_id=brand_uuid)
```
原 `approved` 参数语义不变，新增 `expected_brand_id` 二次防御。

**`t_growth_strategies` 修改**（原 ~L315–380）：
```
(1) payload.brand_id → _parse_uuid → brand_uuid
(2) 无 diagnosis_id → 保持原 run_diagnosis 内部流程
(3) 有 diagnosis_id → _parse_uuid → diag_uuid
(4) db.get(GrowthDiagnosis, diag_uuid) → None → _fail("诊断不存在")
(5) _verify_resource_brand(d.brand_id, brand_uuid) → mismatch → _fail
(6) 一致才读取 problems/opportunities → generate_strategies
```

### 1.2 `backend/app/growth/executor.py`（+14 行 / -1 行）

```python
def execute_task(task_id: str, *, approved: bool = False,
                 expected_brand_id: uuid.UUID | None = None) -> dict:
```
- 新增 keyword-only 可选参数，默认 None
- 防御断言放在：task 存在检查之后、审批读取 / 状态检查 / 外部动作之前
- 断言失败 → raise PermissionError → 被 call_tool 捕获 → 统一 _fail 结构

**兼容性审查**：
- 所有现有调用（不带 expected_brand_id）继续走原路径
- executor 自身的审批 / 状态流转逻辑不变
- 不改变 approved 参数含义
- 不关闭任何已有防御层

### 1.3 新增测试 `backend/tests/test_p1_10b_agent_tool_brand_isolation.py`（673 行）

核心设计：
- `env` fixture（scope="module"）：registry + autouse 清理，p1b10 前缀，FK 顺序删除
- `pipeline_spy` / `executor_spy`（function scope）：包裹原函数 + 调用计数，不替换原函数
- 双组织双品牌场景（跨组织 + 同组织双品牌）
- 每个攻击用例同时验证：ok=False / data=None / spy count=0 / DB 无变化
- fixture scope=module：所有测试共享 env registry，清理在 teardown 一次性执行

## 2. 资源品牌断言位置表

| 工具 | DB 查询 | 品牌断言位置 | 业务逻辑边界 |
|------|--------|------------|------------|
| `t_content_validate` | `db.get(ContentAsset, uuid)` | 查询后立即（tools.py ~L234） | 断言失败后不碰 sources / 不调 evaluate_asset |
| `t_task_execute` | `db.get(GrowthTask, uuid)` | 查询后立即（tools.py ~L295） | 断言失败后不调 executor |
| 同（executor 层）| 同上 | executor.py ~L39 | 断言失败后不读审批 / 不改状态 |
| `t_growth_strategies` | `db.get(GrowthDiagnosis, uuid)` | 查询后立即（tools.py ~L346） | 断言失败后不碰 problems / 不调 generate_strategies |

## 3. 兼容性审查矩阵

| 约束 | 状态 |
|------|------|
| call_tool 统一入口不变 | ✅ |
| TOOL_SPECS / TOOL_IMPLS / IMPL 注册机制不变 | ✅ |
| 成功返回结构不变（`_ok("tool", data)`） | ✅ |
| 失败返回结构不变（`_fail("tool", error)`） | ✅ |
| 同品牌正常业务调用不变 | ✅ |
| AgentRun → orchestrator → call_tool 链路不变 | ✅ |
| GrowthTask → executor → call_tool 链路不变 | ✅ |
| GrowthTask 审批和执行机制不变 | ✅ |
| P1-10F Worker API Key 身份验证不变 | ✅ |
| JWT / API Key / system 三种 Worker source 不修改 | ✅ |
| 租户授权 Resolver 不修改 | ✅ |
| 不引入数据库迁移 | ✅ |
| 不修改前端 | ✅ |

## 4. 残余风险（登记）

| 工具 | 缺口 | 本阶段 |
|------|------|-------|
| `t_content_generate` | 有 brand_id 上下文 + topic_id，但未做 resource.brand_id 断言 | 登记 |
| `t_growth_retest` | TOOL_SPECS.required 只有 retest_id，**无 brand_id**，结构上无法断言 | 登记（需修复工具契约，不在本阶段） |
| `t_authority_scan` | 有 brand_id + source_id，但未做 resource.brand_id 断言 | 登记 |
| `_verify_resource_brand` 仅在三个工具内使用 | 其他工具未来修改可能遗漏 | 建议全仓 audit，但授权限制内不扩 |

**这些风险不影响 U6 关闭**（U6 定义范围就是三个明确工具），需要后续 P1-10C / P1-10D 等阶段处理。
