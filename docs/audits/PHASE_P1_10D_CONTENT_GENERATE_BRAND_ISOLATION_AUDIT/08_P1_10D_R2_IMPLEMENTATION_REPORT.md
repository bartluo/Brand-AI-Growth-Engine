# P1-10D-R2 实施报告：`t_content_generate` 资源品牌一致性防御与专项安全测试

**阶段：** PHASE P1-10D-R2（最终文档提交 CI 证据补录 R2-R2）
**P1-10D-R2 授权基线 HEAD：** `b96e713d6b4ec5bb2668f2ed7df88d1a033bf8de`
**P1-10D-R2-R1 授权基线 HEAD：** `68bdfa0fe28d545ad0fe436d009f6dc4905940ad`
**P1-10D-R2-R2 授权基线 HEAD：** `6d4e43aab9168bda2a552a0fcd6abeb1df6fe2bf`
**代码实施提交 SHA：** `3467e2eb9caf1352818ae71351c92a917bba37d8`
**代码验收 HEAD SHA：** `68bdfa0fe28d545ad0fe436d009f6dc4905940ad`
**代码验收 HEAD CI Run ID：** `48950169054`（head_sha = `68bdfa0fe28d545ad0fe436d009f6dc4905940ad`）
**最终文档补证提交 SHA：** `6d4e43aab9168bda2a552a0fcd6abeb1df6fe2bf`
**最终文档提交 CI Run ID：** `48953315628`（head_sha = `6d4e43aab9168bda2a552a0fcd6abeb1df6fe2bf`）
**状态：** 代码修改、T01–T11 专项测试、本地全量测试、代码验收 HEAD CI 与最终文档提交 CI 均通过

---

## 1. 实际基线 HEAD

- 实施前实测 `git rev-parse HEAD` = `b96e713d6b4ec5bb2668f2ed7df88d1a033bf8de`，与授权基线完全一致。
- 实施前 `git status --porcelain` 无输出，工作区干净。
- 实施前最近提交：`b96e713 docs(security): correct P1-10D audit status codes and reachability evidence (R1)`。
- 未重新打开 P1-10B / U6、P1-10C-R1，未修改其任何报告或测试。
- 本轮 R2-R2 实施前复验：本地 HEAD 与 `git ls-remote origin refs/heads/master` 均为 `6d4e43aab9168bda2a552a0fcd6abeb1df6fe2bf`，与授权基线完全一致；`git status --porcelain` 无输出。

## 2. 实施提交 SHA

- 首次提交（代码 + 专项测试 + 本报告初稿）：`3467e2eb9caf1352818ae71351c92a917bba37d8`。
- 首次提交 CI Run `48949697318` 的 `head_sha` = `3467e2eb9caf1352818ae71351c92a917bba37d8`，三 Job 均 `success`；该 Run 只验证首次代码提交，**不是代码验收 HEAD CI，也不是最终文档提交 CI**。
- 最终代码 HEAD（CI 证据补录提交后）：`68bdfa0fe28d545ad0fe436d009f6dc4905940ad`。
- 代码验收 HEAD CI Run：`48950169054`，其 `head_sha` = `68bdfa0fe28d545ad0fe436d009f6dc4905940ad`，与代码验收 HEAD **完全一致**；该 Run 为代码验收证据（详见 §9.1）。
- 最终文档补证提交（本轮授权基线）：`6d4e43aab9168bda2a552a0fcd6abeb1df6fe2bf`。
- 最终文档提交 CI Run：`48953315628`，其 `head_sha` = `6d4e43aab9168bda2a552a0fcd6abeb1df6fe2bf`，与最终文档补证提交 SHA **完全一致**；该 Run 验证最终文档提交，不重新执行代码修改（详见 §9.3）。

## 3. 修改文件清单

| 文件 | 类型 | 说明 |
|---|---|---|
| `backend/app/growth/tools.py` | 修改 | 补 `import logging`；加固 `t_content_generate` |
| `backend/tests/test_p1_10d_content_generate_brand_isolation.py` | 新增 | T01–T11 专项安全测试 |
| `docs/audits/PHASE_P1_10D_CONTENT_GENERATE_BRAND_ISOLATION_AUDIT/08_P1_10D_R2_IMPLEMENTATION_REPORT.md` | 新增 | 本报告 |

**未修改：** `call_tool` 签名、`AuthContext`、认证中间件、API Key 机制、Worker 授权流程、`orchestrator.py`、`executor.py`、`ACTION_TO_TOOL`、Agent 模式计划、增长任务动作映射、HTTP 内容生成路由、数据库模型/迁移、前端、`t_authority_scan`、`t_growth_retest`、其他工具。

## 4. 每项代码修改的原因与准确位置

### 4.1 `import logging`（`backend/app/growth/tools.py:10`）

- **原因：** `_parse_uuid()` 的异常分支（`tools.py:100`，原 `L99`）使用 `logging.getLogger("agent.tools")`，但导入区只有 `asyncio` / `uuid` / `dataclass` / `typing` / `sqlalchemy.select`，没有导入 `logging`。非法 UUID 会抛 `NameError: name 'logging' is not defined`，被 `call_tool` 兜底为 `{"ok": false, "error": "NameError: ..."}`，丢失"非法 UUID"的真实语义，并影响已使用 `_parse_uuid()` 的 `content_validate` / `task_execute` / `growth_strategies`。
- **修改：** 在 `import asyncio` 与 `import uuid` 之间新增 `import logging`。
- **约束符合性：** 未改变日志行为；`_parse_uuid` 仍返回 `None`；未使用宽泛异常捕获；未改变任何工具的输入输出契约。

### 4.2 `t_content_generate` 加固（`backend/app/growth/tools.py:201-231`）

| 位置 | 修改 | 原因 |
|---|---|---|
| L202–205 | `_parse_uuid(payload.get("brand_id"), ...)` → 为 `None` 时 `_fail("brand_id 非法")` | `brand_id` 必须合法；不得依赖 `_verify_resource_brand()` 对 `None` 的放行语义 |
| L206–208 | `_parse_uuid(payload.get("topic_id"), ...)` → 为 `None` 时 `_fail("topic_id 非法")` | `topic_id` 必须合法；原实现直接 `uuid.UUID(payload["topic_id"])` 会抛裸 `ValueError` |
| L211–213 | `db.get(ContentTopic, topic_uuid)`，不存在时保持 `_fail("选题不存在")` | 查询真实资源，保持既有失败语义 |
| L214–219 | `_verify_resource_brand(topic.brand_id, brand_uuid, "ContentTopic", "content_generate")`，不一致立即 `_fail` | 资源品牌一致性防御核心；位置在 `db.add` / `db.commit` / `generate_asset_for_topic` 之前 |
| L220–226 | `ContentAsset(brand_id=topic.brand_id, ...)` | 保持原样：创建资产仍使用数据库真实 `topic.brand_id`，不使用 payload 值覆盖 |
| L227–231 | `db.add` → `db.commit` → `asyncio.run(generate_asset_for_topic(...))` | 原流程不变，仅在全部检查通过后才执行 |

- 检查顺序严格符合要求：解析 `brand_id` → 解析 `topic_id` → UUID 非法即拒绝 → 查询 Topic → 不存在即拒绝 → 品牌一致性断言 → 才构造资产。
- `_verify_resource_brand()` 使用真实签名 `(resource_brand_id, expected_brand_id, entity_label, tool)`；两个参数均已归一为 UUID，`None` 放行语义被前置校验阻断。
- 品牌不一致时不写入 `ContentAsset` / `ContentVersion`，不触发 embedding、LLM、队列、外部 API 或存储副作用。

## 5. 修改前后的安全行为差异

| 场景 | 修改前 | 修改后 |
|---|---|---|
| `brand_id` 缺失 | `call_tool._validate` 返回"缺少必填参数: brand_id" | 不变（仍由 `_validate` 结构化拒绝） |
| `brand_id` 非法（如 `not-a-uuid`） | `_validate` 通过；工具完全不校验该值 | `_parse_uuid` 返回 `None`，`_fail("brand_id 非法")`，并正常记录 warning |
| `topic_id` 非法 | 裸 `ValueError` 被 `call_tool` 兜底为 `{"error": "ValueError: ..."}` | `_fail("topic_id 非法")`，结构化失败 |
| `topic_id` 合法但不存在 | `_fail("选题不存在")` | 不变 |
| Topic 与声明品牌不一致 | **无比较**，直接创建资产并触发生成 pipeline | 在 `db.add` 之前 `_fail`，零写入、零外部调用 |
| 资产品牌归属 | `brand_id=topic.brand_id`（真实品牌） | 不变，且断言保证调用参数声明值一致 |
| `_parse_uuid()` 非法输入 | `NameError: name 'logging' is not defined` | 记录 warning 后返回 `None` |
| 工具层身份授权 | 无 `AuthContext` | **仍无**，本轮未改变 |

## 6. T01–T11 测试结果

所有测试均真实调用 `call_tool("content_generate", payload)`（T10 直接调用 `_parse_uuid` 属指定例外，T11 调用既有工具），使用真实 PostgreSQL 测试数据，pipeline / embedding / LLM / 队列通过 spy 计次隔离。

| 编号 | 测试 | 结果 |
|---|---|---|
| T01 | 同品牌合法生成：资产 `brand_id == topic.brand_id`，pipeline 调用 1 次，embedding/LLM 各 ≥1 次 | PASS |
| T02 | 同组织不同品牌攻击：拒绝，资产/版本数不变，pipeline/embedding/LLM/queue 均 0 次 | PASS |
| T03 | 跨组织攻击：拒绝，所有业务写入与外部调用为 0 | PASS |
| T04 | 伪造声明品牌（合法 UUID 但不等于真实品牌）：在资产创建前拒绝 | PASS |
| T05 | 缺失 `brand_id`：结构化失败，错误含 `brand_id`，零副作用 | PASS |
| T06 | 非法 `brand_id`：结构化失败，无 `NameError`，warning 日志分支执行 | PASS |
| T07 | 非法 `topic_id`：结构化失败，错误含 `topic_id`，零副作用 | PASS |
| T08 | 不存在的 Topic：保持 `_fail("选题不存在")` 语义，零副作用 | PASS |
| T09 | 零副作用集中验证：7 个拒绝场景的 DB 快照与 4 类外部调用计数完全不变 | PASS |
| T10 | `_parse_uuid` 非法输入回归：返回 `None`、日志可执行、无 `NameError`、合法输入仍返回 UUID | PASS |
| T11 | 现有工具回归：`content_validate` / `task_execute` / `growth_strategies` 合法与非法路径行为不变 | PASS |

**本地专项测试结果：`11 passed`（`tests/test_p1_10d_content_generate_brand_isolation.py`）。**

## 7. 零副作用证据

- 每个拒绝路径在调用前后分别执行 `_db_state(env, spies)` 快照，比较：
  - `ContentAsset` 的 `(id, brand_id, status)` 集合；
  - `ContentVersion` 的 `id` 集合；
  - `ContentTopic` 的 `(id, status)` 集合；
  - 4 类调用计数：`generate_asset_for_topic` / `build_generation_context` / `generate_content` / `create_pool`。
- T09 对 T02–T08 全部 7 个拒绝场景逐一断言 `after["calls"] == before["calls"] == (0, 0, 0, 0)`，且 DB 快照完全相等。
- 所有 spy 通过 `monkeypatch.setattr` 绑定：
  - `tools_module.generate_asset_for_topic` 用 async wrapper 计次并调用原 pipeline；
  - `app.content_factory.pipeline.build_generation_context` / `generate_content` / `evaluate_asset` 为计次 stub，避免真实 embedding / LLM；
  - `app.worker.queue.create_pool` 为计次 stub，验证无队列副作用。
- 结论：品牌不一致及其他拒绝路径均在 `ContentAsset` 构造与 `db.commit()` 之前返回，不存在业务写入或外部调用。

## 8. 本地测试结果

| 测试范围 | 命令 | 结果 |
|---|---|---|
| 新增 P1-10D-R2 专项 | `pytest tests/test_p1_10d_content_generate_brand_isolation.py -q` | **11 passed** |
| P1-10B / U6 专项 | 与 P1-10C-R1、P1-06 合并执行 | 合并 **50 passed** |
| P1-10C-R1 专项 | 同上 | 合并 **50 passed** |
| P1-06 HTTP 内容生成隔离 | 同上 | 合并 **50 passed** |
| 完整后端 pytest | `pytest -q` | **490 passed** |

- 数据库迁移检查：由 CI Database Job 覆盖，本地未单独执行。
- 前端检查：本轮无前端改动，以 CI Frontend Job 结果为准。
- 已知警告：Starlette `anyio.abc.BlockingPortal` 弃用提示、`datetime.utcnow()` 弃用提示、SQLAlchemy `SADeprecationWarning`，均为既有警告，与本轮修改无关。

## 9. CI Run ID 与各 Job 结果

三次 CI 证据边界如下，互不替代：

| 顺序 | 证据类别 | 对应提交 SHA | CI Run ID | 用途边界 |
|---|---|---|---|---|
| 1 | 首次代码提交 CI | `3467e2eb9caf1352818ae71351c92a917bba37d8` | `48949697318` | 历史记录，不是代码验收 HEAD CI |
| 2 | 代码验收 HEAD CI | `68bdfa0fe28d545ad0fe436d009f6dc4905940ad` | `48950169054` | P1-10D-R2 代码验收证据 |
| 3 | 最终文档提交 CI | `6d4e43aab9168bda2a552a0fcd6abeb1df6fe2bf` | `48953315628` | 验证最终文档补证提交，不是新的代码安全测试结论 |

### 9.1 代码验收 HEAD CI（代码验收证据）

- **代码验收 HEAD：** `68bdfa0fe28d545ad0fe436d009f6dc4905940ad`
- **代码验收 CI Run ID：** `48950169054`（workflow: CI，push 触发）
- **CI Run 实际 `head_sha`：** `68bdfa0fe28d545ad0fe436d009f6dc4905940ad`
- **一致性：** CI Run 的 `head_sha` 与代码验收 HEAD **完全一致**；该 Run 验证代码验收 HEAD，是 P1-10D-R2 的代码验收证据。
- **Run 结论：** `success`
- **三个 Job：**
  - Frontend Checks (tsc + Next build)：`success`
  - Database Migrations (Alembic + pgvector)：`success`
  - Backend Tests (pytest)：`success`

### 9.2 首次代码提交 CI（历史记录，非最终验收证据）

- **Run ID：** `48949697318`
- **`head_sha`：** `3467e2eb9caf1352818ae71351c92a917bba37d8`（首次代码提交）
- **结论：** `success`
- **三个 Job：** Frontend Checks (tsc + Next build)、Database Migrations (Alembic + pgvector)、Backend Tests (pytest) 均 `success`
- **边界：** 该 Run 仅验证首次代码提交，**不得冒充代码验收 HEAD CI**；代码验收以 §9.1 的 Run `48950169054` 为准。

### 9.3 最终文档提交 CI 验收记录

- **最终文档补证提交 SHA（本轮授权基线）：** `6d4e43aab9168bda2a552a0fcd6abeb1df6fe2bf`
- **对应 CI Run ID：** `48953315628`
- **CI 地址：** https://github.com/bartluo/Brand-AI-Growth-Engine/actions/runs/48953315628
- **CI Run 实际 `head_sha`：** `6d4e43aab9168bda2a552a0fcd6abeb1df6fe2bf`
- **一致性：** CI Run 的 `head_sha` 与最终文档补证提交 SHA **完全一致**。
- **Run 结论：** `success`
- **三个 Job：**
  - Frontend Checks (tsc + Next build)：`success`
  - Database Migrations (Alembic + pgvector)：`success`
  - Backend Tests (pytest)：`success`
- **验证边界：** 该 Run 验证的是最终文档提交 `6d4e43aab9168bda2a552a0fcd6abeb1df6fe2bf`，不是重新执行代码修改，也不是新的代码安全测试结论；代码安全验收仍以 §9.1 的 Run `48950169054` 为准。

区分：以上为 **CI** 结果，非本地结果；本地结果见 §8。**不得将本地通过写成 CI 通过。**

## 10. 是否存在未授权扩大范围

**否。** P1-10D-R2 代码实施相对授权基线 `b96e713d6b4ec5bb2668f2ed7df88d1a033bf8de` 的完整 diff 仅包含：
- `backend/app/growth/tools.py`：`import logging` + `t_content_generate` 函数体；
- `backend/tests/test_p1_10d_content_generate_brand_isolation.py`：新增专项测试；
- 本报告。

本轮 R2-R2 相对授权基线 `6d4e43aab9168bda2a552a0fcd6abeb1df6fe2bf` 只修改本报告一处文件，未修改代码、测试、数据库模型或迁移、`AuthContext`、`call_tool` 签名、认证中间件、API Key / Worker 授权、`orchestrator.py`、`executor.py`、`ACTION_TO_TOOL`、Agent 计划、动作映射、HTTP 路由、前端、`t_authority_scan`、`t_growth_retest`，未重构其他工具。

## 11. 是否存在未完成事项

- 无未完成事项。P1-10D-R2 的代码修改、T01–T11 专项测试、本地全量后端测试（**490 passed**）、代码验收 HEAD CI（Run `48950169054`，三 Job 全部 `success`，`head_sha` 与代码验收 HEAD 完全一致）与最终文档提交 CI（Run `48953315628`，三 Job 全部 `success`，`head_sha` 与最终文档补证提交 `6d4e43aab9168bda2a552a0fcd6abeb1df6fe2bf` 完全一致）均已完成并通过。
- R2-R1 只补充代码验收 HEAD CI 证据；本轮 R2-R2 只补充最终文档提交 CI 证据，均未修改代码或测试。剩余的工具层可信身份授权属于独立架构问题，不在本轮授权范围内。

## 12. 剩余风险（必须保留）

1. **工具层目前没有可信 `AuthContext`。** `call_tool(name, payload)` 不接收调用者身份；本轮未引入、未伪造、未从不可信 payload 推导任何 `AuthContext`。
2. **`payload.brand_id` 仍然不是可信身份。** 它只是调用参数中的声明值；本轮只把它用于资源归属一致性比较。
3. **本轮资源品牌一致性校验不等于完整调用者身份授权。** `payload.brand_id == topic.brand_id` 只证明"目标资源属于被声明的品牌"，不证明"调用方有权操作该品牌"，不能替代 API Key / JWT / system 身份授权。
4. **当前仓库生产调用路径是否可达，仍以实际仓库检索为准。** 本轮未扩大 `content_generate` 的可达面，未将其加入任何 Agent 计划或动作映射；可达性结论沿用 R1 审计的检索范围。
5. **不得宣称整个系统的多租户隔离已经完成。** 本轮只修复 `t_content_generate` 的资源品牌一致性防御；其他工具、HTTP 路由、Worker 与数据层的完整隔离仍需独立审计与授权。

本轮 R2-R2 仅补录文档提交 CI 证据，不改变上述任何剩余风险；文档提交 CI 的 `success` 不消除工具层身份授权缺口。

## 最终结论

P1-10D-R2 的代码修改已完成；T01–T11 专项测试全部通过；本地全量后端测试为 **490 passed**；代码验收 HEAD `68bdfa0fe28d545ad0fe436d009f6dc4905940ad` 对应的 CI Run `48950169054` 已通过，`head_sha` 与该 HEAD 完全一致，三个 Job（Frontend Checks、Database Migrations、Backend Tests）均为 `success`。最终文档补证提交 `6d4e43aab9168bda2a552a0fcd6abeb1df6fe2bf` 对应的 CI Run `48953315628` 也已通过，`head_sha` 与该文档提交 SHA 完全一致，三个 Job 均为 `success`；该 Run 验证文档提交，不构成新的代码安全测试结论。R2-R1 只补充代码验收 HEAD CI 证据，本轮 R2-R2 只补充最终文档提交 CI 证据，均未修改任何代码或测试。

工具层可信身份授权仍是独立剩余风险：`call_tool` 没有可信 `AuthContext`，`payload.brand_id` 不是可信身份凭据，资源品牌一致性不等于完整身份授权；不得宣称整个系统多租户隔离已经完成。

**最终原则：** 只补证据，不动代码；只确认已验证事实，不扩大安全结论。
