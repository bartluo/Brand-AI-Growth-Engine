# P1-10D 修复设计（未实施）

**审计基线 HEAD：** `41b295efe11152c1486ca297e3140b3248dc6240`
**事实校正基线（R1）：** `55db4737464d2d592ff34efb99e86aefdad3c9d9`
**状态：** 仅设计，**未修改任何代码**；实施需项目负责人另行授权。

> **R1 校正说明：** 原文示例代码中 `_verify_resource_brand` 的参数顺序与真实签名不一致
> （真实签名：`_verify_resource_brand(resource_brand_id, expected_brand_id, entity_label, tool)`，
> `tools.py:104-117`），且未说明 `_parse_uuid` 返回 `None` 时 `_verify_resource_brand`
> **不会**拒绝（`tools.py:111-113`）。本次校正已按真实签名重写示例，并补充
> "资源品牌一致 ≠ 调用方已获授权"的原则声明与 `_parse_uuid` 前置问题登记。

---

## 1. 设计目标

在不改变 API Key 授权语义、不修改 Worker 授权机制、不改模型/迁移/API 契约的前提下，
让 `t_content_generate` 在**任何写入之前**，用"真实 Topic 品牌 vs 调用方声明品牌"做资源级断言，
与 P1-10B 已加固的三个工具保持同一模式。

### 1.1 设计原则（不可省略的边界）

1. **资源真实品牌与声明品牌一致，不等于已经证明调用方拥有该品牌的授权。**
   `payload.brand_id` 是**声明值**，不是可信身份；`_verify_resource_brand` 只回答
   "这次操作的目标资源是否属于被声明的品牌"，**不回答**"谁有权操作该品牌"。
2. **`payload.brand_id` 不得被描述为可信身份。** 工具层没有 `AuthContext`、没有
   `api_key_id`、没有 `permission_codes`（`tools.py:394` `call_tool(name, payload)`）。
3. **当前最小修复只是防御纵深措施**：它把"跨品牌资源写入"从"无门槛"降到"需要声明匹配"，
   但**不能替代完整的工具级身份授权**（R3/R4 仍待独立架构任务）。
4. **工具层仍然缺少 `AuthContext`**，本设计不引入、也不宣称解决该问题。
5. 修复不得扩大可达面：不得借修复之机把 `content_generate` 加入任何 Agent 计划或 `ACTION_TO_TOOL`。

---

## 2. 最小修复（建议方案 R1）

### 2.1 变更点（单文件）

`backend/app/growth/tools.py` 的 `t_content_generate`（L200-216）：

```python
def t_content_generate(payload: dict) -> dict:
    topic_uuid = _parse_uuid(payload.get("topic_id"), "content_generate", "payload.topic_id")
    brand_uuid = _parse_uuid(payload.get("brand_id"), "content_generate", "payload.brand_id")
    if topic_uuid is None:
        return _fail("content_generate", "topic_id 非法")
    if brand_uuid is None:
        # 必须显式拒绝：_verify_resource_brand 对 None 不做判断（tools.py:111-113）
        return _fail("content_generate", "brand_id 非法")
    with SessionLocal() as db:
        topic = db.get(ContentTopic, topic_uuid)
        if not topic:
            return _fail("content_generate", "选题不存在")
        mismatch = _verify_resource_brand(
            topic.brand_id, brand_uuid, "ContentTopic", "content_generate"
        )
        if mismatch:
            return _fail("content_generate", mismatch)
        # …以下保持原样：创建 ContentAsset → generate_asset_for_topic
```

执行位置要求：上述断言必须位于**任何数据库写入（`db.add` / `commit`）与任何外部调用
（`build_generation_context` 的 embedding、`generate_content` 的 LLM）之前**。
当前函数在 `tools.py:213` 提交资产、在 `tools.py:215` 同步触发生成，因此断言插在
`db.get(ContentTopic, …)` 之后、构造 `ContentAsset` 之前即可满足"跨品牌时 pipeline 零调用"。

### 2.2 断言语义

| 输入 | 结果 |
|---|---|
| `payload.brand_id` == `topic.brand_id` | 继续执行（**仅表示资源归属一致，不表示调用方已获授权**） |
| `payload.brand_id` != `topic.brand_id` | `_fail("content_generate", mismatch)`，零写入、零外部调用、pipeline 零调用 |
| `payload.brand_id` 缺失/非法 | 显式 `_fail(...)`，零写入（不得依赖 `_verify_resource_brand` 对 `None` 的放行） |
| `topic_id` 非法 | `_fail("content_generate", "topic_id 非法")`（不再抛裸 `ValueError`） |
| `topic_id` 不存在 | 保持现有 `_fail("选题不存在")` |

### 2.3 与既有模式一致性

- `_verify_resource_brand`（`tools.py:104-117`）真实签名为
  `(resource_brand_id, expected_brand_id, entity_label, tool) -> str | None`；
  语义为"真实资源品牌 != 声明品牌 → 返回拒绝消息"。已在 `content_validate`（`tools.py:234-237`）、
  `task_execute`、`growth_strategies` 中使用。
- `_parse_uuid`（`tools.py:94-101`）真实签名为 `(value, label, entity_label) -> uuid.UUID | None`。

### 2.4 独立实施前置问题：`_parse_uuid` 引用未导入的 `logging`

| 项 | 内容 |
|---|---|
| **代码位置** | `backend/app/growth/tools.py:94-101`，具体为 L99 `logger = logging.getLogger("agent.tools")` |
| **根因** | 文件导入区（`tools.py:9-14`）只有 `asyncio` / `uuid` / `dataclass` / `typing` / `sqlalchemy.select`，**没有 `import logging`** |
| **触发条件** | 调用 `_parse_uuid()` 且传入值无法解析为 UUID（`ValueError` / `TypeError` / `AttributeError`） |
| **当前错误表现** | `except` 分支内抛 `NameError: name 'logging' is not defined`；该异常被 `call_tool`（`tools.py:401-404`）兜底，对外表现为 `{"ok": false, "error": "NameError: name 'logging' is not defined"}`，丢失"非法 UUID"的真实语义 |
| **是否影响 `content_generate` 的非法 UUID 处理** | **当前不影响**：`t_content_generate` 未使用 `_parse_uuid`，直接 `uuid.UUID(payload["topic_id"])`（`tools.py:202`），非法值抛 `ValueError` 并被 `call_tool` 捕获为 `{"ok": false, "error": "ValueError: …"}`；**若 R1 复用 `_parse_uuid`，则必然触发该缺陷**（D-06 用例会失败） |
| **影响面** | 已加固的三个工具（`content_validate` / `task_execute` / `growth_strategies`）的非法 UUID 路径同样受影响，错误消息被 `NameError` 覆盖 |
| **建议** | 实施时补 `import logging`（最小改动）；或改为不依赖日志的 `return None` + 调用方统一错误消息；两者均不改契约 |
| **本轮处理** | **不修复**，仅登记为实施前置问题 |

---

## 3. 备选方案（不推荐本轮实施）

| 方案 | 说明 | 不推荐原因 |
|---|---|---|
| R2：仅以 `topic.brand_id` 为准，删除 `brand_id` 必填 | 减少"声明品牌"这一不可信输入 | 需修改 `TOOL_SPECS`（L55）与潜在调用方契约，影响面大于收益 |
| R3：`call_tool(name, payload, ctx=None)` 传递 `AuthContext` | 从根上解决"工具无身份" | 改动工具签名、编排器、执行器与全部工具，超出单工具审计范围，应作为独立架构任务 |
| R4：工具内做权限码校验 | 与路由层 `require_permission` 对齐 | 需要确定工具层权限模型（`call_tool` 当前不接收 `permission_codes`），属架构决策 |

---

## 4. 影响面分析

| 维度 | 影响 |
|---|---|
| Worker / 队列 | 无改动（`queue.py` 不动） |
| 数据模型 / Alembic | 无改动 |
| API 契约 / 前端 | 无改动 |
| Agent 计划 / `ACTION_TO_TOOL` | 无改动（`content_generate` 仍不在其中） |
| 现有测试 | 无删除、无弱化；新增测试独立文件 |
| 运行时行为 | 当前生产调用路径不可达（已检查的仓库代码与当前提交 `55db473`），因此线上行为零变化；仅在未来接入调用方后生效 |

---

## 5. 建议新增测试（供后续授权实施时使用）

| 编号 | 场景 | 断言 |
|---|---|---|
| D-01 | 同品牌 Topic | `ok=True`；`ContentAsset.brand_id == topic.brand_id`；pipeline 被调用 1 次 |
| D-02 | 同组织跨品牌 Topic | `ok=False`；`ContentAsset` 计数不变；`ContentVersion` 计数不变；pipeline 零调用 |
| D-03 | 跨组织 Topic | 同上 |
| D-04 | `payload.brand_id` 与 `topic.brand_id` 不一致 | 同上（核心用例） |
| D-05 | `topic_id` 不存在 | `ok=False`，错误语义为"选题不存在"，零写入 |
| D-06 | `topic_id` 非法 | `ok=False`，无 `ValueError`/`NameError` 泄露，零写入 |
| D-07 | 同组织跨品牌攻击前后字段快照 | `topic.status`、资产数、版本数、`updated_at` 全部不变 |

测试基础设施应复用 `tests/test_p1_10b_agent_tool_brand_isolation.py` 的 `env` / `brands` / `pipeline_spy` 模式，
不另建隔离环境。

---

## 6. 实施前置条件

1. 项目负责人明确授权修改 `backend/app/growth/tools.py` 与新增测试。
2. 明确 `_parse_uuid` 的 `logging` 未导入缺陷（见 §2.4）是否纳入同一变更；
   若不纳入，R1 中非法 UUID 用例（D-06）会以 `NameError` 形式失败。
3. 确认修复后仍不将 `content_generate` 加入任何 Agent 计划或 `ACTION_TO_TOOL`
   （避免在缺少工具级身份的情况下扩大可达面）。
4. 确认对外表述口径：最小修复只提供**资源归属防线**，不构成完整的身份授权；
   不得以"已修复品牌隔离"为由宣称工具层已具备可信身份。

---

## 7. 残余风险（修复后仍存在）

- **工具层仍无 `AuthContext`**：`brand_id` 仍是"声明值"，仅靠资源比较兜底；
  "声明匹配"只证明目标资源归属，不证明调用方授权。
- 若未来新增计划步骤直接使用模型输出中的 `topic_id`，攻击者可通过污染上游数据间接影响 `brand_id`/`topic_id` 组合；
  资源比较能阻止跨品牌，但无法阻止"同品牌内的任意选题生成"。
- `ContentAsset.topic_id` 可空且无同品牌约束，属数据完整性层面的长期改进项。
- 最小修复**不覆盖** RISK-P1-10D-02（工具无身份）与 RISK-P1-10D-05（无权限码绑定）。
