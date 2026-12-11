# P1-10B 安全修复设计 — Agent 工具资源级品牌隔离

- **风险编号**：U6（Agent 工具按资源 ID 读取业务资源，缺失 `resource.brand_id == payload.brand_id` 断言）
- **授权基线**：`ccca81747b5940b7e132df8c2cc0d9e7eb2fd43a`
- **阶段**：PHASE P1-10B，独立安全加固阶段

---

## 1. U6 原始问题

Agent 工具按资源 ID 从数据库读取业务资源，读取后使用 payload 中的业务参数（brand_id + resource_id）继续执行业务逻辑。问题在于：工具入口只校验参数格式，没有在 **读取资源之后、执行业务操作之前** 验证资源真实所属品牌是否等于 payload.brand_id。

攻击者在拥有 Brand A 凭证的前提下，传入 Brand B 的 resource_id 即可：

| 工具 | 输入 payload | 读资源 | 业务操作 | 漏洞效果 |
|------|-------------|--------|---------|---------|
| content_validate | brand_id=A, asset_id=B | ContentAsset B | evaluate_asset → 事实核验 + 评分 | 获取 Brand B 内容正文、sources、事实核验报告、评分 |
| task_execute | brand_id=A, task_id=B | GrowthTask B | executor.execute_task → 状态流转 + 外部动作 | 跨品牌执行任务（审批绕过） |
| growth_strategies | brand_id=A, diagnosis_id=B | GrowthDiagnosis B | generate_strategies → 持久化策略记录 | 读取 Brand B 的 problems/opportunities，为 Brand A 写新策略记录 |

**三个工具都通过同一个入口 `call_tool(name, payload)` 暴露**：上层 AgentRun → orchestrator → call_tool；GrowthTask → executor → call_tool 是另外一条链路。payload.brand_id 由调用方传入，工具自身不做资源归属断言。

## 2. 当前调用链

```
AgentRun 执行
   │
   ▼
orchestrator.run()                    # app/growth/orchestrator.py
   ├─ LLM 生成 TOOL_CALL 消息
   ├─ ToolExecutor.execute()
   │     └─ call_tool(name, payload)  # app/growth/tools.py:L394-L404
   │           ├─ _validate(name, payload)   # 仅格式校验 + TOOL_SPECS.required 检查
   │           └─ IMPL[name](payload)         # 直接分派到具体工具
   │                 ├─ t_content_validate  (payload → db.get ContentAsset → evaluate_asset)
   │                 ├─ t_task_execute      (payload → execute_task(task_id, approved))
   │                 └─ t_growth_strategies (payload → db.get GrowthDiagnosis → generate_strategies)
   │
   ▼
统一 _ok / _fail 结构返回
```

**GrowthTask → executor → call_tool 链路**：
```
executor.execute_task(task_id, approved)
   ├─ db.get(GrowthTask, task_id)       # 验证 task 存在
   ├─ 审批检查 + 状态检查
   ├─ 构建 TOOL_CALL payload，自动从 task.brand_id 取 brand_id
   └─ call_tool(name, payload)          # brand_id 来自 DB，安全
```

这条链路本来已经安全（executor 用 task.brand_id 构造 payload），但本阶段仍加防御——万一未来有人手动调 call_tool 构造不一致的 payload。

## 3. 资源信任边界

修复前的信任边界：
```
payload.brand_id ──→ 工具入口参数校验（格式 OK） ──→ 业务逻辑执行
                                                    │
                                                     无边界：工具内部不校验资源归属
```

修复后的信任边界：
```
payload.brand_id ──→ UUID 归一化 (_parse_uuid)
                    ──→ db.get(Model, id) 读取资源
                    ──→ _verify_resource_brand(resource.brand_id, brand_uuid)
                         ├─ 一致 → 业务逻辑继续
                         └─ 不一致 → 立即 _fail，不读敏感内容、不调 pipeline、不写数据
```

## 4. 修复设计

### 4.1 共享工具函数（tools.py 新增）

```python
def _parse_uuid(value: Any, label: str, entity_label: str) -> uuid.UUID | None:
    """字符串 → UUID；非法格式返回 None（调用方 _fail）。"""

def _verify_resource_brand(resource_brand_id, expected_brand_id, entity_label, tool) -> str | None:
    """resource.brand_id == payload.brand_id → None；不一致 → _fail 消息字符串。"""
```

### 4.2 三个工具内资源读取后立即断言

| 工具 | DB 查询 | 断言位置 | 断言失败后禁止 |
|------|--------|---------|--------------|
| `t_content_validate` | `db.get(ContentAsset, asset_uuid)` | 查询后立即 | `asset.sources`、历史资产查询、`evaluate_asset` 调用、事实核验结果返回 |
| `t_task_execute` | `db.get(GrowthTask, task_uuid)` | 查询后立即 | executor.execute_task 调用、审批读取、状态修改、外部动作 |
| `t_growth_strategies` | `db.get(GrowthDiagnosis, diag_uuid)` | 查询后立即 | `problems`/`opportunities` 读取、`generate_strategies` 调用、策略持久化 |

**工具代码模式**：
```python
brand_uuid = _parse_uuid(payload.get("brand_id"), "tool_name", "payload.brand_id")
resource_uuid = _parse_uuid(payload.get("resource_id"), "tool_name", "payload.resource_id")
if resource_uuid is None: return _fail("tool_name", "resource_id 非法")
if brand_uuid is None:     return _fail("tool_name", "brand_id 非法")
with SessionLocal() as db:
    resource = db.get(Model, resource_uuid)
    if not resource: return _fail("tool_name", "资源不存在")
    mismatch = _verify_resource_brand(resource.brand_id, brand_uuid, "Model", "tool_name")
    if mismatch: return _fail("tool_name", mismatch)
# 以下才是业务逻辑
```

### 4.3 executor 二次防御（executor.py）

`execute_task` 签名新增可选参数，调用方（`t_task_execute`）在品牌断言通过后传入，executor 内部在 **审批读取 / 状态修改之前** 做防御：

```python
def execute_task(task_id: str, *, approved: bool = False,
                 expected_brand_id: uuid.UUID | None = None) -> dict:
    task_uuid = uuid.UUID(task_id)
    with SessionLocal() as db:
        task = db.get(GrowthTask, task_uuid)
        if not task: raise FileNotFoundError(...)
        # —— P1-10B 新增 ——
        if expected_brand_id is not None and task.brand_id != expected_brand_id:
            raise PermissionError(...)
        # 原有审批 + 状态逻辑
```

**兼容性**：`expected_brand_id` 默认 None，现有调用全部零参数变化。

### 4.4 GrowthDiagnosis 无 diagnosis_id 分支

`t_growth_strategies` 当 payload 未提供 `diagnosis_id` 时，保持原有内部 `run_diagnosis` 流程。内部生成的 GrowthDiagnosis 由 `run_diagnosis` 使用传入的 brand_id 构造，brand_id 一致，无需额外断言。

### 4.5 统一失败结构

沿用项目规范：
```json
{
  "ok": false,
  "tool": "工具名称",
  "data": null,
  "error": "GrowthTask 所属品牌 X != 预期品牌 Y，拒绝执行"
}
```

## 5. 修改范围清单

| 文件 | 变更类型 | 具体变更 |
|------|---------|---------|
| `backend/app/growth/tools.py` | 修改 | ① import GrowthDiagnosis/GrowthTask/GrowthStrategy/ApprovalRequest；② `_parse_uuid` + `_verify_resource_brand`；③ `t_content_validate` 查询后断言；④ `t_task_execute` 查询后断言；⑤ `t_growth_strategies` 查询后断言 |
| `backend/app/growth/executor.py` | 修改 | `execute_task` 签名新增可选参数，函数体新增防御断言（早于审批逻辑） |
| `backend/tests/test_p1_10b_agent_tool_brand_isolation.py` | 新增 | 21 条专项攻击/回归测试，真实 DB，双组织多品牌，p1b10 前缀 |

**未修改的授权外文件**：
- orchestrator.py（已审计，不包含资源级 read）
- TOOL_SPECS / TOOL_IMPLS / IMPL 注册表（结构不变）
- 其他 router / model / auth 模块
- 前端

## 6. 残余风险（登记，不纳入本阶段）

| 工具 | 资源 | TOOL_SPECS.required | 本阶段处理 |
|------|------|--------------------|-----------|
| `t_content_generate` | ContentTopic.topic_id | (brand_id, topic_id) | ✅ 有 brand_id 上下文，但未覆盖 |
| `t_growth_retest` | GrowthRetest.retest_id | **仅 retest_id** | ❌ 结构上无 brand_id 上下文，需要修复工具契约 |
| `t_authority_scan` | AuthoritySource.source_id | (brand_id, source_id) | ✅ 有 brand_id 上下文，但未覆盖 |
| `t_website_audit` | 无资源读 | (brand_id, target_url) | 不涉及 |
| `t_knowledge_search` | 无资源读 | (brand_id, query) | 不涉及 |

这些风险登记但不在本阶段修复——授权明确只覆盖三个工具。
