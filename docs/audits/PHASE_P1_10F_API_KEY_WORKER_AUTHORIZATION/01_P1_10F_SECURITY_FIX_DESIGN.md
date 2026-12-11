# P1-10F 安全修复设计（API Key Worker 可信身份闭环）

- 任务编号：`PHASE-P1-10F-API-KEY-WORKER-IDENTITY-CLOSURE-001`
- 风险编号：`U11`（API Key 异步任务入队成功、Worker 执行拒绝）
- 授权基线：`8642081684b483fded70d5b6df62977e64290578`（origin/master）
- 前置阶段：P1-10A（组织列表与角色边界，已验收）、P1-10E（API Key 品牌归属与角色委派边界，已验收）
- 本阶段范围：仅 U11。不涉及 P1-10B/C/D/G、不涉及 RLS。

## 1. 问题定义（修复前证据）

前置审计确认的失败链路：

```
API Key
  ↓ 合法品牌作用域请求
POST /api/v1/{knowledge,content,growth,ai-tests,website-audits}
  ↓ HTTP 202
enqueue_*
  ↓ _build_job_params()
source="user" + user_id=None
  ↓ Redis
Worker.process_document / run_website_audit / run_ai_test_task /
       generate_content_asset / run_growth_agent
  ↓ _validate_job_params() → _verify_entity_and_authorize()
if source == "user": 缺少 user_id → PermissionError
  ↓
{"status": "rejected", "reason": "[xxx] 用户触发任务缺少 user_id"}
```

在原始基线上复现的实测输出（`test_p1_10f_api_key_worker_authorization.py`，未修复代码）：

```text
FAILED test_t7_api_key_enqueue_carries_db_key_id
  AssertionError: T7 入队 source 错误: user
FAILED test_t10_restricted_key_worker_authorized
  AssertionError: T10 合法 restricted Key 被拒:
  {'status': 'rejected', 'reason': '[generate_content_asset] 用户触发任务缺少 user_id'}
FAILED test_t22_knowledge_document_api_key_end_to_end  assert 'user' == 'api_key'
FAILED test_t24_ai_visibility_test_api_key_end_to_end   assert 'user' == 'api_key'
FAILED test_t25_content_generation_api_key_end_to_end   assert 'user' == 'api_key'
FAILED test_t26_growth_agent_api_key_end_to_end         assert 'user' == 'api_key'
11 failed, 10 passed
```

结论：这是可用性缺陷（合法 API Key 无法使用五类异步能力），而不是授权缺口。
因此修复方向只能是“给出可信的第三种身份类型并保留全部授权校验”，
不得通过关闭 `_verify_entity_and_authorize()` 或放宽 `user_id` 校验来“修复”。

## 2. 设计目标与不可让步项

| 目标 | 约束 |
|---|---|
| 合法 API Key 可触发五类异步任务 | 入队与执行两段都必须建立可信身份 |
| JWT 行为不变 | `source="user"` + 真实 `user_id`，执行期重新解析品牌权限 |
| system 行为不变 | 仍只做实体品牌一致性校验，不允许持证主体冒充 |
| 撤销/过期即时生效 | 已入队未执行的任务也必须被拒绝 |
| 不信任队列快照 | `role_code` / `org_id` / `scoped_brand_ids` / `status` / `expires_at` 快照不作为授权依据 |
| fail-closed | 任何字段缺失、格式错误、查库失败、未知枚举 → 拒绝执行，不降级 |

## 3. 三种可信主体模型

| source | 身份来源 | 入队携带 | Worker 执行期校验 |
|---|---|---|---|
| `user` | JWT（`AuthContext.auth_type == "jwt"`） | `user_id`、`org_id`、`role_code`、`auth_type`、`is_super_admin` | 重新加载 `ResolvedUser`，校验当前品牌访问权 |
| `api_key` | 数据库 `api_keys` 记录（`ctx.api_key_id`） | `api_key_id`、`org_id`、`auth_type` | 重新加载 `ApiKey` 记录 + 真实 `Brand`，校验状态/撤销/过期/组织/作用域 |
| `system` | 可信内部系统调用（无可信身份上下文） | 仅 `entity_id`、`brand_id` | 保持既有语义：仅实体品牌一致性 |

未知 source（含 `batch`、`cron` 等）在入队和 Worker 两侧都直接拒绝。

## 4. 入队阶段设计（`_build_job_params` / `_resolve_source`）

新增内部函数 `_resolve_source(ctx, source, entity_label)`，**source 由已认证身份推导，
不信任调用方传入的字符串**：

1. `source` 不在 `{user, api_key, system}` → `PermissionError`（拒绝入队）。
2. `source == "system"`：仅允许 `ctx is None` 或 `ctx` 未认证；已认证主体 → 拒绝（防伪装）。
3. 其余 source 必须有已认证 ctx，否则拒绝（未认证主体不得入队）。
4. `ctx.auth_type == "api_key"`：
   - `is_static_env_key` 或 `api_key_id is None` → 拒绝（静态 .env Key 无数据库身份，Worker 无法复核）；
   - 输出 `source="api_key"`，携带 `api_key_id`（仅来自 `ctx.api_key_id`）、`org_id`、`auth_type`。
   - 路由层沿用既有默认 `source="user"` 调用方式时，由本函数按 ctx 归一为 `api_key`，
     因此不改变 7 处既有调用点的签名，也不会把 API Key 写成 `user`。
5. `ctx.auth_type == "jwt"`：
   - 显式传 `source="api_key"` → 拒绝（JWT 不得伪造 api_key 身份）；
   - 输出 `source="user"` 并携带真实 `user_id`（保持与修复前完全一致）。
6. 其他 `auth_type` → 拒绝。

队列参数中不写入任何明文 Key、Hash、Secret、签名或密码字段。
入队前的品牌访问校验由 `if source == "user"` 调整为 `if source != "system"`，
即 API Key 与 JWT 一样必须在入队阶段通过 `ctx.can_access_brand(brand_id)`（fail-closed）。

## 5. Worker 执行阶段设计

### 5.1 `_validate_job_params`

- 旧格式（str）→ 拒绝（保持 P0-A 行为）。
- 缺 `entity_id` / `brand_id` / `source` → 拒绝。
- `source` 不在白名单 → 拒绝（不再把未知 source 交给下游）。
- `brand_id` 非 UUID → 转为 `PermissionError`（修复前会抛出未捕获的 `ValueError`，
  导致任务异常重试而非结构化拒绝）。
- 返回 `api_key_id`（仅作为**身份标识**，不承载授权状态）。

### 5.2 `_verify_api_key_authorization`（新增）

Worker 用独立 `SessionLocal()` **重新加载数据库记录**，逐项校验：

1. `api_key_id` 缺失 → 拒绝。
2. `api_key_id` 非 UUID → 拒绝。
3. 记录不存在 → 拒绝。
4. `status != "active"` → 拒绝。
5. `revoked_at is not None` → 拒绝。
6. `expires_at` 非空且已过期（时区归一后比较）→ 拒绝。
7. `org_id` 缺失 → 拒绝。
8. 真实 `Brand` 不存在 → 拒绝（实体归属二次确认）。
9. `Brand.org_id != ApiKey.org_id` → 拒绝（跨组织一律拒绝）。
10. `brand_scope_mode == "organization_all"`：组织已校验一致 → 放行。
11. `brand_scope_mode == "restricted"`：`scoped_brand_ids` 必须是列表且可解析为 UUID，
    目标 `brand_id` 必须命中；否则拒绝（空作用域 = 拒绝所有品牌）。
12. 其他 `brand_scope_mode` → 拒绝。

`_verify_entity_and_authorize` 的执行顺序固定为：

```
1. entity.brand_id == 任务参数 brand_id          （保留，未放宽）
2. source == user   → ResolvedUser 当前品牌权限
   source == api_key → 数据库 ApiKey 当前状态 + Brand 归属 + 作用域
   source == system  → 保持既有语义
   其他             → 拒绝
```

任一项失败都抛 `PermissionError`，由 Worker 现有 `except PermissionError` 转换为
`{"status": "rejected", ...}`，**不会吞异常后继续执行业务 pipeline**。

### 5.3 五类 Worker 入口

`process_document`、`run_website_audit`、`run_ai_test_task`、`generate_content_asset`、
`run_growth_agent` 统一把 `parsed["api_key_id"]` 传入授权函数；
业务 pipeline 仍在其后调用，因此拒绝路径天然不触达业务代码。

## 6. 撤销 / 过期即时生效

由于授权状态来自执行期数据库读取，以下时序成立：

```
API Key 创建 → 合法异步请求 → 202 → 任务入队 → 撤销/过期 Key
  → Worker 执行 → 重新查库发现 revoked_at / expires_at → rejected
```

已入队任务不再信任入队时刻的状态快照。

## 7. 兼容性分析（全仓库调用点）

`enqueue_document_processing|enqueue_website_audit|enqueue_ai_test|enqueue_content_generation|enqueue_agent_run`
在 `backend/app` 内的真实调用点共 7 处，全部显式传 `ctx`、未显式传 `source`
（即默认 `"user"`）：

| 文件 | 行 | 说明 |
|---|---|---|
| `app/routers/knowledge.py` | 117 | 上传文档 |
| `app/routers/knowledge.py` | 175 | 重新处理文档 |
| `app/routers/content.py` | 121 | 选题生成内容 |
| `app/routers/growth.py` | 59 | 增长 Agent 运行 |
| `app/routers/ai_tests.py` | 95 | AI 可见性测试 |
| `app/routers/website_audits.py` | 43 | 创建官网审计 |
| `app/routers/website_audits.py` | 110 | 重跑官网审计 |

- 这些调用点无需修改：JWT 仍得到 `source="user"`，API Key 由 `_resolve_source` 归一为 `api_key`。
- 生产代码中不存在 `source="system"` 的调用点（仅 `backend/scripts/p0a1_v2_integration.py`
  以 `ctx=None` 形式验证），因此 system 语义保持不变且不会被误伤。
- 既有 `_verify_entity_and_authorize` 调用（含脚本）通过 `api_key_id_str=None` 默认参数保持兼容。

## 8. 修改文件清单

| 文件 | 变更 |
|---|---|
| `backend/app/worker/queue.py` | 新增 `_resolve_source`、`_verify_api_key_authorization`、`_parse_job_uuid`；扩展 `_build_job_params` / `_validate_job_params` / `_verify_entity_and_authorize`；5 个 Worker 入口传递 `api_key_id` |
| `backend/tests/test_p1_10f_api_key_worker_authorization.py` | 新增专项测试（T6-T26，T1-T5 五类任务矩阵由 T22-T26 承载） |

未修改（禁止范围）：`app/auth/context.py`、`resolver.py`、`middleware.py`、`dependencies.py`、
`api_key_service.py`、`resource_guard.py`、`app/models/**`、`backend/alembic/**`、`frontend/**`。
未修改数据库模型、未新增迁移、未改动 Key 哈希/认证算法与权限解析逻辑。
