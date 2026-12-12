# P1-10D 攻击面：`content_generate` 工具

**任务编号：** `PHASE-P1-10D-AGENT-CONTENT-GENERATE-BRAND-ISOLATION-AUDIT-001`
**审计基线 HEAD：** `41b295efe11152c1486ca297e3140b3248dc6240`
**事实校正基线（R1）：** `55db4737464d2d592ff34efb99e86aefdad3c9d9`
**审计性质：** 只读（未修改任何代码、测试、模型、迁移、前端）
**审计日期：** 2026-12-11（Asia/Shanghai）

> **R1 校正说明：** 本文 §2.2 原文只区分了"调用方两处"，未把"已注册 / 可经 `call_tool` 内部调用 /
> 生产业务流程实际调用 / 外部可控入口"四种性质分开表述。本次校正按四层重写该节，并把结论
> 严格限定在**已检查的仓库代码与当前提交**，不对仓库外脚本、未来新增入口作否定性断言。

---

## 1. 审计范围与边界

本轮只审计 Agent 工具 `content_generate`（`backend/app/growth/tools.py:200-216`）的品牌隔离。

明确不在本轮范围：

| 对象 | 状态 |
|---|---|
| P1-10B / U6（Agent 工具品牌隔离） | 已关闭，不重新打开 |
| P1-10C-R1（Competitors API Key 防御纵深） | 已关闭并通过独立验收，不重新打开 |
| `t_authority_scan` | 不属于本轮 |
| `t_growth_retest` | 不属于本轮 |
| HTTP 路由 `POST /api/v1/content/assets/generate` | 已有 P1-06 修复与测试，仅作为对照基线引用 |

---

## 2. 入口清单（源码实证）

### 2.1 工具注册与分发

| 元素 | 位置 | 事实 |
|---|---|---|
| 工具声明 | `backend/app/growth/tools.py:55` | `"content_generate": ToolSpec(..., ("brand_id", "topic_id"), "write")`，`requires_approval` 默认 `False` |
| 实现映射 | `backend/app/growth/tools.py:378` | `"content_generate": t_content_generate` |
| 实现函数 | `backend/app/growth/tools.py:200-216` | 见 §3 |
| 参数校验 | `backend/app/growth/tools.py:86-91` | 只检查 `brand_id`/`topic_id` **存在且非空**，不检查二者关系 |
| 统一入口 | `backend/app/growth/tools.py:394-404` | `call_tool(name, payload)`，**签名不含 `AuthContext`/身份参数** |
| 工具清单 | `backend/app/routers/growth.py:35-38` | `GET /api/v1/growth/tools` 仅返回元数据，不执行 |

### 2.2 可达性必须分四层判断（不得把"已注册"写成"生产可达"）

对 `backend/` 全量检索 `call_tool` / `content_generate` / `t_content_generate`，结果如下。
结论范围：**仅限已检查的仓库代码与当前提交 `55db4737464d2d592ff34efb99e86aefdad3c9d9`**。

| 层 | 性质 | 事实 | 证据 |
|---|---|---|---|
| L-1 | **工具已注册** | `TOOL_SPECS` 与 `IMPL` 均含 `content_generate` → `t_content_generate` | `tools.py:55`、`tools.py:378` |
| L-2 | **可经 `call_tool` 内部调用** | 任意进程内代码调用 `call_tool("content_generate", payload)` 即可执行：`call_tool` 只校验工具名在 `TOOL_SPECS` 中与必填字段非空，**没有调用方身份/白名单校验**（`tools.py:394-404`）；测试代码即大量直接调用，证明该路径真实可用 | `tools.py:394-404`；`tests/test_p1_10b_*.py` 24 处直接调用 |
| L-3 | **当前生产业务流程是否实际调用** | **否**：生产代码（`backend/app/`）内 `call_tool` 调用点只有 3 处，均不会传入 `content_generate`（见下表） | 全仓检索结果 |
| L-4 | **是否存在外部可控入口** | **未发现**：无 HTTP 路由、无队列任务、无后台调度、无动态工具分发会把外部输入映射到 `content_generate` | 见 §2.3、`02_…` §4-§6 |

生产代码（`backend/app/`）内 `call_tool` 的全部调用点（3 处，均已逐一核对）：

| 调用方 | 位置 | 传入工具 | 能否传入 `content_generate` |
|---|---|---|---|
| Agent 编排 `_step` | `backend/app/growth/orchestrator.py:25` | 由 `plan` 元组决定 | **否**：四种模式计划均未包含该工具 |
| Agent 编排兜底 | `backend/app/growth/orchestrator.py:82` | 硬编码 `"brand_scan"` | **否**（字面量固定） |
| 增长任务执行器 | `backend/app/growth/executor.py:81` | `ACTION_TO_TOOL[task.suggested_action]` | **否**：`ACTION_TO_TOOL`（`executor.py:105-111`）只映射 5 个动作，无 `content_generate` |

Agent 计划（`orchestrator.py:50-77`）：

| 模式 | 工具序列 |
|---|---|
| INIT | `brand_init` → `brand_scan` |
| AUDIT | `brand_scan` → `website_audit` → `competitor_scan` |
| GROWTH | `growth_plan` → `growth_report` |
| MONITOR | `ai_test_run` → `growth_report` |

`MODE_PLAN`（`orchestrator.py:17`）为空字典，未被使用。

增长任务动作（`executor.py:105-111`）：

```python
ACTION_TO_TOOL = {
    "generate_geo_content": "growth_plan",
    "review_content": "content_validate",
    "authority_scan": "authority_scan",
    "run_ai_test": "ai_test_run",
    "website_audit": "website_audit",
}
```

`generate_geo_content` 映射到 `growth_plan`（生成任务），**不是** `content_generate`（生成内容）。
`app/growth/signals.py` 生成的动作集合同样不含 `content_generate`。

**边界声明：** 上述 L-3/L-4 结论仅覆盖本仓库当前提交的静态检索。仓库外脚本、部署环境中的
临时任务、未来新增的通用工具执行入口**不在**本结论范围内（见 `06_…` §4.2"尚未证实事项"）。

### 2.3 HTTP 路由层

| 路由 | 位置 | 是否调用工具 | 说明 |
|---|---|---|---|
| `POST /api/v1/content/assets/generate` | `backend/app/routers/content.py:84-122` | 否 | 成功响应 **202**（`status_code=202`，异步入队）；直接创建 `ContentAsset` 后调用 `enqueue_content_generation`，与工具函数无共用代码 |
| `POST /api/v1/growth/runs` | `backend/app/routers/growth.py:41-60` | 间接（仅计划内工具） | 入队 `run_growth_agent` |
| `POST /api/v1/growth/tasks/{task_id}/execute` | `backend/app/routers/growth.py:161-169` | 间接（`ACTION_TO_TOOL`） | 不含 `content_generate` |
| `GET /api/v1/growth/tools` | `backend/app/routers/growth.py:35-38` | 否 | 只读元数据 |

**结论（限定于已检查的仓库代码与当前提交 `55db473`）：当前不存在任何 HTTP 路由、Agent 模式计划、
增长任务动作、队列任务或动态工具分发可以执行 `t_content_generate`。该工具"已注册"且"可经
`call_tool` 在进程内调用"，但**不是生产可达**。

---

## 3. 实现代码（`tools.py:200-216`）

```python
def t_content_generate(payload: dict) -> dict:
    with SessionLocal() as db:
        topic = db.get(ContentTopic, uuid.UUID(payload["topic_id"]))
        if not topic:
            return _fail("content_generate", "选题不存在")
        asset = ContentAsset(
            brand_id=topic.brand_id, topic_id=topic.id, product_id=topic.product_id,
            ...
            generation_meta={"status": "queued", "triggered_by": "agent"},
        )
        db.add(asset)
        db.commit()
        asset_id = str(asset.id)
    result = asyncio.run(generate_asset_for_topic(asset_id))
    return _ok("content_generate", result)
```

关键事实：

1. `payload["brand_id"]` 在函数体内**从未被读取**，只在 `_validate` 中被要求"非空"。
2. `ContentTopic` 按 `topic_id` 主键直查，**无品牌过滤**。
3. 写入的 `ContentAsset.brand_id` 取 `topic.brand_id`（真实资源品牌），因此"数据归属"不会写错品牌；
   但**发起方是否有权操作该品牌，没有任何校验**。
4. 与同文件已加固的工具相比，缺少 `_parse_uuid` 归一与 `_verify_resource_brand` 断言：
   - `t_content_validate`（`tools.py:219-244`）
   - `t_task_execute`（`tools.py:280-305`）
   - `t_growth_strategies`（`tools.py:321-356`）

---

## 4. 副作用清单与发生顺序

`t_content_generate` 的完整副作用（按代码顺序）：

| # | 副作用 | 位置 | 类型 | 是否早于任何授权判断 |
|---|---|---|---|---|
| S1 | 读取 `ContentTopic`（跨品牌可读） | `tools.py:202` | 读 | — |
| S2 | 创建 `ContentAsset`（`brand_id=topic.brand_id`） | `tools.py:205-213` | **DB 写入 + commit** | 是（全程无授权判断） |
| S3 | `build_generation_context(brand_id=asset.brand_id, …)`：品牌知识库/事实/产品检索，含 **embedding 外部调用** | `pipeline.py:69-74` → `app/content_factory/context.py` | 外部调用 + 读 | 是 |
| S4 | `generate_content(...)`：**LLM 外部调用** | `pipeline.py:85` → `app/content_factory/generator.py` | 外部调用（计费） | 是 |
| S5 | 回写 `asset.body` / `fact_check_report` / `quality_scores` / `generation_meta` | `pipeline.py:97-108` | DB 写入 | 是 |
| S6 | 插入 `ContentVersion` 快照 | `pipeline.py:109` → `_snapshot`（`pipeline.py:23-35`） | DB 写入 | 是 |

**不存在"授权失败 → 零副作用"路径**：函数内没有授权分支，唯一的失败分支是 `topic` 不存在（此时尚未写入）。

对比 HTTP 路由（`content.py:84-122`）：

| 检查 | 工具 `t_content_generate` | HTTP `POST /content/assets/generate` |
|---|---|---|
| 权限码 | 无 | `require_permission("content.edit")`（`content.py:85`） |
| 品牌授权 | **无** | `assert_brand_access(ctx, topic.brand_id, …)`（`content.py:93`） |
| 未完成资产冲突检查 | **无** | `content.py:94-101` |
| 更新 `topic.status="generating"` | **无** | `content.py:119-120` |
| 异步执行 | 同步 `asyncio.run` | `enqueue_content_generation`（`content.py:121`） |

---

## 5. 攻击面结论

1. **工具自身缺少品牌归属断言**：`payload.brand_id` 不参与任何判断，任意 `topic_id` 都会按其真实品牌创建资产并触发生成。
2. **当前不可达（生产路径）**：Agent 模式计划、`ACTION_TO_TOOL`、HTTP 路由、队列任务均不调用
   `content_generate`，因此该缺陷目前是**潜在**的，不是已发生的越权。此处"不可达"专指
   **生产业务流程**，不等于"无法调用"——进程内任何代码仍可直接调用 `call_tool`。
3. **一旦接入不可信调用方即为高危**：任何新增计划步骤、任务动作映射、内部调用或未来的通用工具
   执行端点，只要允许外部输入 `topic_id`，就会直接形成"跨品牌写入 + 跨品牌知识库读取 +
   外部模型调用"。
4. **测试零覆盖**：`content_generate` 在 `backend/tests` 中仅出现于 HTTP 路由测试（`tests/security_audit/test_p1_05_attack_surface.py` 2 处）与工具名断言（`tests/test_growth_priority.py` 1 处），**没有任何针对 `t_content_generate` 的隔离测试**。
