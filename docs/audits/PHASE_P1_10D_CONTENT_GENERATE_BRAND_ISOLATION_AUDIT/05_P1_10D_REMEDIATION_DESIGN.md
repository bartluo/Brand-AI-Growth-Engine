# P1-10D 修复设计（未实施）

**审计基线 HEAD：** `41b295efe11152c1486ca297e3140b3248dc6240`
**状态：** 仅设计，**未修改任何代码**；实施需项目负责人另行授权。

---

## 1. 设计目标

在不改变 API Key 授权语义、不修改 Worker 授权机制、不改模型/迁移/API 契约的前提下，
让 `t_content_generate` 在**任何写入之前**，用"真实 Topic 品牌 vs 调用方声明品牌"做资源级断言，
与 P1-10B 已加固的三个工具保持同一模式。

---

## 2. 最小修复（建议方案 R1）

### 2.1 变更点（单文件）

`backend/app/growth/tools.py` 的 `t_content_generate`（L200-216）：

```python
def t_content_generate(payload: dict) -> dict:
    topic_id = _parse_uuid(payload.get("topic_id"), "content_generate", "topic_id")
    if isinstance(topic_id, dict):          # _parse_uuid 已返回 _fail 结构
        return topic_id
    with SessionLocal() as db:
        topic = db.get(ContentTopic, topic_id)
        if not topic:
            return _fail("content_generate", "选题不存在")
        denied = _verify_resource_brand(
            "content_generate", topic.brand_id, payload.get("brand_id")
        )
        if denied:
            return denied
        # …以下保持原样：创建 ContentAsset → generate_asset_for_topic
```

### 2.2 断言语义

| 输入 | 结果 |
|---|---|
| `payload.brand_id` == `topic.brand_id` | 继续执行 |
| `payload.brand_id` != `topic.brand_id` | `_fail("content_generate", "资源不属于当前品牌，拒绝执行")`，零写入、零外部调用 |
| `payload.brand_id` 缺失/非法 | `_fail(...)`，零写入 |
| `topic_id` 非法 | `_fail(...)`（不再抛裸 `ValueError`） |
| `topic_id` 不存在 | 保持现有 `_fail("选题不存在")` |

### 2.3 与既有模式一致性

- `_verify_resource_brand`（`tools.py:104-117`）已存在，语义为"真实资源品牌 != 声明品牌 → 拒绝"。
- `_parse_uuid`（`tools.py:94-101`）已存在，但**当前引用未导入的 `logging`**（`tools.py:7-14` 无 `import logging`），
  非法 UUID 路径会抛 `NameError` 并被 `call_tool` 兜底捕获。若 R1 复用该函数，需同步补 `import logging`。
  该缺陷属本轮审计发现的范围外观察，是否一并修复需授权方决定。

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
| 运行时行为 | 当前无可达路径，因此线上行为零变化；仅未来接入时生效 |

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
2. 明确 `_parse_uuid` 的 `logging` 未导入缺陷是否纳入同一变更。
3. 确认修复后仍不将 `content_generate` 加入任何 Agent 计划或 `ACTION_TO_TOOL`（避免在缺少工具级身份的情况下扩大可达面）。

---

## 7. 残余风险（修复后仍存在）

- 工具层仍无 `AuthContext`，`brand_id` 仍是"声明值"，仅靠资源比较兜底。
- 若未来新增计划步骤直接使用模型输出中的 `topic_id`，攻击者可通过污染上游数据间接影响 `brand_id`/`topic_id` 组合；
  资源比较能阻止跨品牌，但无法阻止"同品牌内的任意选题生成"。
- `ContentAsset.topic_id` 可空且无同品牌约束，属数据完整性层面的长期改进项。
