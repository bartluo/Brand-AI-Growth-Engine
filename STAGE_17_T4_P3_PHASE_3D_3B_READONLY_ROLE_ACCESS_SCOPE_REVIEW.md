# Stage 17 / T4 / P3 / Phase 3D.3B
# 只读审计账号授权范围冻结与实施前验证方案修订报告

> 阶段性质：**只读调查 + SQL/测试设计**。本阶段未执行任何 `CREATE ROLE / ALTER ROLE / DROP ROLE / GRANT / REVOKE`，未执行任何 DDL/DML，未运行 Alembic，未修改 `.env`/Docker Compose/服务配置，未启停任何容器或服务，未连接生产库，未运行真实浏览器 E2E，未执行任何 Git 写操作。
> 唯一被连接目标：开发库 `bage @ 127.0.0.1:5434`，全程强制只读会话（`default_transaction_read_only=on`、`statement_timeout=30s`、`set_session(readonly=True)`）。
> 结论标签：**FACT**（本轮实际查询/文件证据）、**INFERENCE**（由事实推导）、**UNKNOWN**（无法证明）、**BLOCKED**（被禁止或缺条件）、**PASS/FAIL/N/A**。
> 本报告所有数据库结论均来自**本轮重新查询**，未把 3D.3A 历史结论直接当作本轮证据；3D.3A 仅作背景与待修订基线。

---

## 1. 基线与工作区保护记录

### 1.1 Git 基线核对（任务书第二节，本轮实测，FACT）

| 项 | 期望 | 本轮实测 | 标签 |
|---|---|---|---|
| Branch | `master` | `master` | FACT |
| HEAD | `45b773ba0f0733ca12df2576ddf35191796b83b6` | `45b773ba0f0733ca12df2576ddf35191796b83b6` | FACT |
| 暂存区 | 空 | `git diff --cached --name-only` 无输出 | FACT |
| tracked-modified | 保留 | 23 个历史 tracked-modified 文件原样存在（`.gitignore`、`backend/app/auth/*`、`frontend/*` 等） | FACT |
| untracked | 保留 | 历史 untracked（`e2e/`、`docker-compose.e2e.yml`、`.env.e2e.example`、各阶段报告含 3D.3A 报告等）原样存在 | FACT |

### 1.2 工作区保护声明（PASS）

- 未执行任何 Git 写操作（无 add/commit/push/reset/checkout/clean/stash/restore/cherry-pick）。FACT
- 未覆盖、删除、重命名、清理或恢复任何历史文件。FACT
- 本阶段仓库内**新增文件仅本报告 1 个**。只读审计脚本与中间产物全部写在系统 TEMP（`%TEMP%\ro_scope_3d3b.py`、`ro_scope_summary_3d3b.py`、`ro_probe_cols_3d3b.py`、`ro_gen_grants_3d3b.py`、`ro_scope_3d3b_inventory.json`、两个 `*_out.txt`），**不在仓库内**，结束后删除。FACT
- 未修改 `.env`、`.env.e2e*`、Docker Compose、backend/frontend、Alembic 迁移、服务配置。FACT

### 1.3 连接目标与只读保证（本轮实测，FACT）

| 检查项 | 本轮实测值 | 判定 |
|---|---|---|
| `current_database()` | `bage` | 是开发库，非 `bage_e2e`/`bage_ci`/生产 PASS |
| `current_user` | `bage` | FACT |
| 客户端连接端口 | 5434（脚本内 `assert port 配置==5434`） | 任务书指定开发端点 PASS |
| 服务端版本 | PostgreSQL 16.16 (Debian) | FACT |
| `default_transaction_read_only` | `on` | 只读会话生效 PASS |
| `statement_timeout` | `30s` | 超时生效 PASS |
| 语句类型 | 仅 `pg_catalog` / `information_schema` 元数据 SELECT | 无任何 DDL/DML/探针，未读取业务行 FACT |

本轮元数据扫描覆盖 **50 张永久业务表（`relkind in ('r','p')`、全部在 `public`、`relpersistence='p'`）、662 个普通列**；owner 分布 `{'bage': 50}`，`relacl` 非空表数 = **0**，启用 RLS 表数 = **0**，public schema 现有 view/materialized view 数 = **0**。FACT

---

## 2. 全部业务表授权分类清单（任务书第三项）

### 2.1 分类方法与判定口径（先冻结规则，再冻结清单）

- **数据来源（FACT）**：仅本轮 `pg_class/pg_attribute/pg_namespace/information_schema.columns/pg_description` 元数据，**未读取任何业务行**；对不透明 `jsonb/text` 载荷，辅以 backend ORM 模型（应用源码，非数据）判断其设计用途，仍无法证明不含敏感内容者标 **UNKNOWN**，不自行认定安全。
- **A 类（可直接整表读）**：表内无凭据/密钥/口令列，且无 UNKNOWN 自由载荷，属于普通审计/业务数据。授权方式 `GRANT SELECT ON TABLE <显式表清单>`。
- **B 类（需列级授权）**：表内同时存在普通业务列与敏感列（或 UNKNOWN 自由文本载荷列）。授权方式 `GRANT SELECT ON TABLE <表> (<明确安全列清单>)`，敏感/未知列**不进入清单**；需要被排除列时改用专用脱敏视图（见 3.4）。
- **C 类（默认不开放）**：含高敏感凭据/密钥，或不具备明确审计必要性。**不生成任何 GRANT**。
- 名称命中规则（仅匹配列名）：核心凭据 `password|passwd|pwd|secret|credential|authorization|auth_token|cookie|api_key|private_key|access_key|adapter_key|key_hash|key_prefix`；扩展观察 `token|hash|key|session`；自由载荷 `request|response|payload|body|detail|message|content|metadata|...`。
- **不把 50 张表默认可读**：最终 45 A / 4 B / 1 C，逐表见 2.2–2.4。

### 2.2 本轮命中的核心/扩展敏感列（FACT，仅列名与类型，无行数据）

核心凭据列（5 个，分布 4 张表）：

| 表.列 | 类型 | 性质判定 | 标签 |
|---|---|---|---|
| `users.hashed_password` | varchar(255) | 口令哈希（非明文，但可离线爆破），高敏感 | FACT 名称 + ORM |
| `api_keys.key_hash` | varchar(128) | API Key 的 SHA-256 哈希（[api_key.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/api_key.py#L4-L37) 注释：明文仅创建时返回一次，库内只存哈希） | FACT |
| `api_keys.key_prefix` | varchar(16) | Key 展示前缀，可用于识别/关联具体密钥，按敏感处理 | FACT |
| `ai_platforms.adapter_key` | varchar(80) | 模型平台适配器密钥标识/选择键，NOT NULL，按凭据处理 | FACT 名称 + [ai_test.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/ai_test.py#L14-L24) |
| `audit_logs.api_key_id` | uuid | **仅为外键引用 UUID，不是密钥本身、不可逆推 Key**，属普通关联标识 | INFERENCE（[billing.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/billing.py#L100) 注释） |

扩展命名列（15 个，**经判定均非凭据**，保留审计可读，INFERENCE）：

- `*_tokens` / `token_count` / `token_usage`：均为 **AI 计费/计量的 token 计数**（integer/jsonb），非认证令牌。
- `answer_hash` / `chunk_hash` / `content_hash`（varchar(64)）：内容/答案的**完整性哈希**，非密钥、非口令，用于去重与变更检测。
- `keywords` / `core_keywords`（jsonb）：业务关键词，名称含 "key" 但非密钥。
- 结论：上述 15 列不构成凭据暴露，不因此降级为 B/C；所在表按其载荷性质另作 UNKNOWN 评估。

### 2.3 UNKNOWN 自由载荷登记（无法仅凭 schema 证明不含敏感内容）

下列列名为不透明 `jsonb/text`，ORM 显示为业务编排/日志载荷，**无具名凭据字段**，但应用可能把请求参数/自由文本写入其中，本轮被禁止读行验证，故标 **UNKNOWN** 并采取保守处置：

| 表.列 | 类型 | ORM 设计用途（源码） | 处置 |
|---|---|---|---|
| `audit_logs.query` | text | 原始请求 query 串（[billing.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/billing.py#L85)，`default=""`），URL 参数可能含敏感值 | **B 类排除该列**（UNKNOWN-1） |
| `agent_runs.steps/results/goal/error_detail` | jsonb/text | Agent 编排步骤与结果（[growth.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/growth.py#L52-L70)） | 表留 A，列登记 UNKNOWN-2，提示人工抽样确认 |
| `approval_requests.payload/target_ref` | jsonb | 审批动作载荷（[growth.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/growth.py#L72-L92)） | 表留 A，列登记 UNKNOWN-3 |
| `task_logs.message/detail` | text/jsonb | 任务执行日志（[growth.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/growth.py#L95-L111)） | 表留 A，列登记 UNKNOWN-4 |
| `ai_test_results.raw_response_ref` | text | 模型原始响应**引用**（命名为 ref，非内联密钥） | 表留 A，登记观察，不单独降级 |

> 处置原则：仅 `audit_logs.query` 因属"可能直接承载请求凭据/参数的自由文本"而在 B 类中**默认排除**；其余业务编排载荷保留在 A 类但显式登记 UNKNOWN，作为进入建号阶段前的**人工确认项**（见第 9 节）。任何 UNKNOWN 项未关闭前，整体不具备无条件建号条件（见第 10 节）。

### 2.4 A 类：可直接整表读取（45 张，FACT 元数据 + INFERENCE 用途/风险）

> 授权方式统一为**显式表名清单** `GRANT SELECT ON TABLE <...>`（清单见 4.2），**不使用** `GRANT SELECT ON ALL TABLES IN SCHEMA public` 作为最终授权。下列"敏感字段"列写"无（名称扫描）"表示本轮名称规则未命中凭据列；标 UNKNOWN 的载荷见 2.3。

| # | 表名 | 业务用途 | 敏感字段 | 建议读取范围 | 授权方式 | 风险说明 |
|---|---|---|---|---|---|---|
| 1 | agent_runs | 主控 Agent 编排运行记录 | 无具名凭据；steps/results/goal/error_detail 为 UNKNOWN-2 | 整表 | 显式表 SELECT | 自由载荷可能含业务输入，需人工确认 UNKNOWN-2 |
| 2 | ai_call_logs | AI 调用计量/成本/耗时日志 | 无（*_tokens 为计数） | 整表 | 显式表 SELECT | 成本/用量数据，敏感度低 |
| 3 | ai_test_results | AI 可见性测试结果与评分 | 无具名凭据；answer_hash/token_usage 非密钥；raw_response_ref 观察 | 整表 | 显式表 SELECT | 原始响应引用内容待确认（观察项） |
| 4 | ai_test_runs | AI 测试批次运行 | 无（config/metrics 为业务 jsonb） | 整表 | 显式表 SELECT | 风险低 |
| 5 | approval_requests | 外部影响操作的人工审批 | 无具名凭据；payload/target_ref 为 UNKNOWN-3 | 整表 | 显式表 SELECT | 审批载荷待确认 UNKNOWN-3 |
| 6 | authority_sources | 品牌权威信源与信任度 | 无 | 整表 | 显式表 SELECT | url/notes 为公开信源数据 |
| 7 | brand_facts | 品牌事实库与可信度 | 无 | 整表 | 显式表 SELECT | 业务内容 |
| 8 | brand_plan_quotas | 品牌套餐周期用量计数 | 无 | 整表 | 显式表 SELECT | 计量数据 |
| 9 | brands | 品牌主数据 | 无具名凭据；keywords/contact/social_links/config 为业务 jsonb | 整表 | 显式表 SELECT | contact/social_links 可能含联系信息（业务数据，非系统凭据） |
| 10 | citations | AI 答案引用来源 | 无 | 整表 | 显式表 SELECT | 公开 url |
| 11 | competitor_snapshots | 竞品快照 | 无（data/change_summary 业务 jsonb） | 整表 | 显式表 SELECT | 风险低 |
| 12 | competitors | 竞品主数据 | 无 | 整表 | 显式表 SELECT | 风险低 |
| 13 | content_assets | 内容资产主表 | 无（keywords/body/各类 jsonb 为业务内容） | 整表 | 显式表 SELECT | 业务正文 |
| 14 | content_clusters | 内容主题集群 | 无（core_keywords 非密钥） | 整表 | 显式表 SELECT | 风险低 |
| 15 | content_gaps | 内容缺口分析 | 无 | 整表 | 显式表 SELECT | 风险低 |
| 16 | content_performance | 内容平台表现/收录 | 无（access_data 等业务 jsonb） | 整表 | 显式表 SELECT | 风险低 |
| 17 | content_platform_versions | 内容平台适配版本 | 无 | 整表 | 显式表 SELECT | 风险低 |
| 18 | content_strategies | 内容策略 | 无（keywords 非密钥） | 整表 | 显式表 SELECT | 风险低 |
| 19 | content_topics | 内容选题 | 无（keywords 非密钥） | 整表 | 显式表 SELECT | 风险低 |
| 20 | content_versions | 内容版本与质检 | 无 | 整表 | 显式表 SELECT | 业务正文 |
| 21 | cost_budgets | AI 成本预算 | 无 | 整表 | 显式表 SELECT | 财务限额，非凭据 |
| 22 | growth_diagnoses | 增长诊断快照 | 无（snapshot 等业务 jsonb） | 整表 | 显式表 SELECT | 风险低 |
| 23 | growth_health_scores | 增长健康度评分 | 无 | 整表 | 显式表 SELECT | 指标数据 |
| 24 | growth_plan_items | 增长计划项 | 无 | 整表 | 显式表 SELECT | 风险低 |
| 25 | growth_plans | 增长计划 | 无 | 整表 | 显式表 SELECT | 风险低 |
| 26 | growth_retests | 增长复测前后对比 | 无（before/after_data 业务 jsonb） | 整表 | 显式表 SELECT | 风险低 |
| 27 | growth_strategies | 增长策略 | 无 | 整表 | 显式表 SELECT | 风险低 |
| 28 | growth_tasks | 增长优化任务 | 无（action_payload 等业务 jsonb） | 整表 | 显式表 SELECT | 风险低 |
| 29 | knowledge_chunks | 知识切片与向量 | 无（chunk_hash 完整性哈希；embedding 为向量非密钥） | 整表 | 显式表 SELECT | 向量体积大，注意 statement_timeout |
| 30 | knowledge_documents | 知识文档元数据 | 无（content_hash 完整性哈希） | 整表 | 显式表 SELECT | 风险低 |
| 31 | organizations | 组织主数据 | 无 | 整表 | 显式表 SELECT | 风险低 |
| 32 | permissions | 权限点字典 | 无 | 整表 | 显式表 SELECT | 字典数据 |
| 33 | plans | 商业化套餐定义 | 无 | 整表 | 显式表 SELECT | 套餐配置 |
| 34 | products | 产品主数据 | 无 | 整表 | 显式表 SELECT | 业务数据 |
| 35 | query_questions | 测试问题库 | 无 | 整表 | 显式表 SELECT | 业务数据 |
| 36 | role_permissions | 角色-权限关联 | 无 | 整表 | 显式表 SELECT | 关联表 |
| 37 | roles | 角色字典 | 无 | 整表 | 显式表 SELECT | 字典数据 |
| 38 | source_checks | 信源核查记录 | 无 | 整表 | 显式表 SELECT | 风险低 |
| 39 | task_logs | 任务执行日志（只追加） | 无具名凭据；message/detail 为 UNKNOWN-4 | 整表 | 显式表 SELECT | 日志自由文本待确认 UNKNOWN-4 |
| 40 | team_members | 团队成员关联 | 无 | 整表 | 显式表 SELECT | 关联表 |
| 41 | teams | 团队主数据 | 无 | 整表 | 显式表 SELECT | 风险低 |
| 42 | user_brand_permissions | 用户-品牌授权 | 无（仅 user_id/brand_id/role_code 关联） | 整表 | 显式表 SELECT | 授权关系，审计必要 |
| 43 | user_org_members | 用户-组织成员关系 | 无 | 整表 | 显式表 SELECT | 关联表 |
| 44 | website_audit_pages | 网站审计页面明细 | 无（content_hash 完整性哈希） | 整表 | 显式表 SELECT | 风险低 |
| 45 | website_audits | 网站审计任务与报告 | 无（report/score_breakdown 业务 jsonb） | 整表 | 显式表 SELECT | 风险低 |

### 2.5 B 类：需列级授权（4 张，FACT 列定义 + INFERENCE 排除理由）

| 表名 | 业务用途 | 敏感/排除字段 | 建议读取范围 | 授权方式 | 风险说明 |
|---|---|---|---|---|---|
| `users` | 登录用户主数据 | 排除 `hashed_password`（口令哈希） | 其余 9 列 | 列级 SELECT（9/10 列） | `email` 为个人数据（PII），保留可读以支撑审计，但登记 PII 暴露面；如需收敛可改脱敏视图（3.4） |
| `api_keys` | API Key 注册表 | 排除 `key_hash`、`key_prefix`（密钥材料/标识） | 其余 15 列 | 列级 SELECT（15/17 列） | 保留 status/scope/权限码/时间戳等审计列；`scoped_brand_ids/permission_codes` 为授权范围 jsonb，非密钥 |
| `ai_platforms` | AI 平台字典（全局） | 排除 `adapter_key`（适配器密钥） | 其余 9 列 | 列级 SELECT（9/10 列） | `capabilities` 为能力字典 jsonb（ORM 种子数据），非密钥，保留 |
| `audit_logs` | 统一访问审计日志 | 排除 `query`（UNKNOWN-1，原始请求 query 串） | 其余 18 列 | 列级 SELECT（18/19 列） | 保留 method/path/status/ip/user_agent/鉴权上下文等审计核心；`api_key_id` 为非密钥 UUID 保留；需要 query 审计时走脱敏视图 |

### 2.6 C 类：默认不开放（1 张）

| 表名 | 业务用途 | 敏感字段 | 建议读取范围 | 授权方式 | 风险说明 |
|---|---|---|---|---|---|
| `alembic_version` | Alembic 迁移版本指针（单行内部表） | 无凭据，但**无业务审计必要性** | 不开放 | **不生成任何 GRANT** | 属内部迁移机制表；数据库结构审计可经 `pg_catalog` 元数据完成，无需读此表。默认拒绝，未来确有需要再单独提权 |

### 2.7 分类合计与冻结结论（FACT + INFERENCE）

- A=45、B=4、C=1，合计 **50**，与本轮 `pg_class` 实测表数一致（脚本断言 `A+B+C==50` 通过）。FACT
- 名称扫描在 50 张表内**仅 4 张表存在凭据级列**；其余 46 张表无具名凭据列。FACT
- 整表 `SELECT *` 的敏感暴露风险被收敛到 B 类 4 张表的 5 个排除列（`hashed_password/key_hash/key_prefix/adapter_key/query`）。INFERENCE
- 仍有 UNKNOWN-1～4 与 PII（users.email）等待人工确认，**在确认前不进入建号阶段**（见第 9、10 节）。

---

## 3. 敏感字段识别与处理方案（任务书第三、四项）

### 3.1 识别覆盖度（FACT）

- 本轮对全部 662 列按名称规则全量扫描，核心凭据命中 5 列、扩展命名命中 15 列、自由载荷命名命中 50 列（自由文本规则误报率高，已逐表结合 ORM 人工降噪，真正纳入保守处置的仅 `audit_logs.query` 与 4 个 UNKNOWN 登记项）。
- 任务书点名字段逐一落实：`users.hashed_password`（B 排除）、`api_keys.key_hash/key_prefix`（B 排除）、`ai_platforms.adapter_key`（B 排除）、`audit_logs` 内凭据/敏感请求内容（具名凭据列无；`query` 自由文本按 UNKNOWN-1 排除；`api_key_id` 经证为非密钥 UUID 保留）。

### 3.2 首选处理：列级 SELECT（原生 ACL，无新增对象）

- 对 B 类 4 张表使用 `GRANT SELECT (col1, col2, ...) ON TABLE <t> TO bage_ro_audit;`，被排除列不在授权列集内。
- 列级权限语义（INFERENCE，PG 权限模型）：角色对未授权列执行 `SELECT <排除列>` 或 `SELECT *` 时，引擎在解析阶段即报 `42501 permission denied for table <t>`（`SELECT *` 会展开到未授权列而被拒），从而保证排除列**不可经整表通配读取**。
- 兼容性说明（任务书 4.4 要求）：列级 GRANT 与现有库**无冲突**——当前所有表 `relacl IS NULL`、public schema **无任何视图**、无 RLS、无列级既有授权，新增列级授权不会与既有视图/策略重叠。唯一使用约束：审计查询必须**显式列出已授权列**，不能对 B 类表直接 `SELECT *`（这正是安全目标，而非缺陷）。

### 3.3 备选处理：专用脱敏视图（仅当审计确需被排除列的脱敏形态）

- 适用场景：审计需要"用户维度但不看口令""Key 使用情况但不看哈希/前缀""审计 query 但需脱敏参数"。
- 设计（**本阶段不创建，仅草案**）：由 owner `bage` 在独立 schema（建议 `audit_ro`）创建视图，视图内对敏感列做脱敏（如 `'***'` 常量、`lower(left(email,2))||'***'`、`regexp_replace(query, '([?&](token|key|password|secret)=)[^&]*', '\1***', 'gi')`），再仅把视图 SELECT 授给 `bage_ro_audit`，**基表仍只授列级/不整表授**。
- 兼容问题与纪律（任务书 4.4）：视图会引入"新对象 + owner 权限 + 维护成本"，且视图默认以调用者权限执行（非 SECURITY DEFINER），调用者仍需底层列权限——因此脱敏视图必须由有权限的 `bage` 持有并仅暴露脱敏投影，**绝不能为图省事回退成基表整表 GRANT**。当前无既有视图冲突；是否建设视图列为人工决策项，本阶段默认采用更简单的列级方案。

### 3.4 不做的事（安全断言）

- 不对 B/C 类使用整表 `GRANT SELECT`；不把 `alembic_version` 纳入授权；不授任何写权限/父角色/`pg_read_all_data`；不授 schema CREATE；不撤销任何 PUBLIC 权限。FACT（设计约束）

---

## 4. 最终授权 SQL 草案（任务书第四项，**本阶段不执行**）

> 全部为**设计草案，禁止在 3D.3B 执行**。密码占位 `<STRONG_PASSWORD_FROM_KMS>` 由 KMS/密钥管理生成注入，不得入库；执行角色为具备 CREATEROLE/SUPERUSER 的现有管理员（当前即 `bage`），执行前先 `SELECT current_database();` 断言为 `bage`。下列表名/列名均来自本轮元数据实测，并经脚本生成、`A+B+C=50` 断言校验。

### 4.1 角色与连接/会话基线（保留 3D.3A 的连接限制与只读 GUC）

```sql
-- 0. 执行前守卫（人工确认，只读）
-- SELECT current_database(), current_user, inet_server_addr(), inet_server_port();

-- 1. 独立登录角色：危险属性全部显式关闭，限制连接数
CREATE ROLE bage_ro_audit
    WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
         NOREPLICATION NOBYPASSRLS
         CONNECTION LIMIT 5
         PASSWORD '<STRONG_PASSWORD_FROM_KMS>';

-- 2. 数据库级：仅显式 CONNECT（可审计，不隐式依赖 PUBLIC）；不授 CREATE/TEMP
GRANT CONNECT ON DATABASE bage TO bage_ro_audit;

-- 3. Schema 级：仅 USAGE（可见/进入），不授 CREATE；vector 扩展 schema 默认不 GRANT
GRANT USAGE ON SCHEMA public TO bage_ro_audit;

-- 7. 会话级纵深防御（登录默认只读 + 30s 超时）；可被会话 SET 覆盖，故非唯一边界
ALTER ROLE bage_ro_audit SET default_transaction_read_only = on;
ALTER ROLE bage_ro_audit SET statement_timeout = '30s';
```

### 4.2 A 类：显式表名清单整表 SELECT（45 张，替代无差别 ALL TABLES）

```sql
GRANT SELECT ON TABLE
    agent_runs,
    ai_call_logs,
    ai_test_results,
    ai_test_runs,
    approval_requests,
    authority_sources,
    brand_facts,
    brand_plan_quotas,
    brands,
    citations,
    competitor_snapshots,
    competitors,
    content_assets,
    content_clusters,
    content_gaps,
    content_performance,
    content_platform_versions,
    content_strategies,
    content_topics,
    content_versions,
    cost_budgets,
    growth_diagnoses,
    growth_health_scores,
    growth_plan_items,
    growth_plans,
    growth_retests,
    growth_strategies,
    growth_tasks,
    knowledge_chunks,
    knowledge_documents,
    organizations,
    permissions,
    plans,
    products,
    query_questions,
    role_permissions,
    roles,
    source_checks,
    task_logs,
    team_members,
    teams,
    user_brand_permissions,
    user_org_members,
    website_audit_pages,
    website_audits
TO bage_ro_audit;
```

### 4.3 B 类：列级 SELECT（仅安全列，敏感/未知列排除）

```sql
-- users：排除 hashed_password（9/10）
GRANT SELECT ON TABLE users
    (id, username, email, full_name, status, is_super_admin,
     last_login_at, created_at, updated_at)
TO bage_ro_audit;

-- api_keys：排除 key_prefix、key_hash（15/17）
GRANT SELECT ON TABLE api_keys
    (id, name, description, org_id, scoped_brand_ids, permission_codes,
     role_code, status, created_by, expires_at, revoked_at, last_used_at,
     created_at, updated_at, brand_scope_mode)
TO bage_ro_audit;

-- ai_platforms：排除 adapter_key（9/10）
GRANT SELECT ON TABLE ai_platforms
    (id, code, name, vendor, capabilities, status, configured,
     created_at, updated_at)
TO bage_ro_audit;

-- audit_logs：排除 query（UNKNOWN-1）（18/19）；api_key_id 为非密钥 UUID，保留
GRANT SELECT ON TABLE audit_logs
    (id, method, path, status_code, duration_ms, brand_id, user_id, ip,
     user_agent, call_source, is_rate_limited, is_billing_limited,
     created_at, auth_type, org_id, api_key_id, role_code, request_id)
TO bage_ro_audit;
```

### 4.4 C 类与序列

```sql
-- C 类 alembic_version：刻意不出现任何 GRANT（默认不开放）。

-- 序列：本轮实测 relkind='S' 序列=0、identity 列=0（UUID 应用层生成）。
-- 当前无序列，下列语句仅作为"未来引入序列时"的前向兼容模板，现网为 no-op；
-- 只给 SELECT（读元数据/currval），绝不授 USAGE(nextval)/UPDATE(setval)，故不能推进或重置序列。
-- GRANT SELECT ON ALL SEQUENCES IN SCHEMA public TO bage_ro_audit;  -- 暂不启用，待序列真实存在且经审查
```

### 4.5 显式禁止清单（与任务书第四项逐条对齐）

- 不使用 `GRANT SELECT ON ALL TABLES IN SCHEMA public` 作为最终授权（改为 4.2 显式清单）。
- 不出现 `INSERT/UPDATE/DELETE/TRUNCATE/REFERENCES/TRIGGER` 任一授权。
- 不 `GRANT` 父角色或 `pg_read_all_data`；不 `GRANT CREATE ON SCHEMA public`；不撤销任何 PUBLIC 权限。
- 不依赖 TEMP 授权（TEMP 仍可能经 PUBLIC 默认获得，仅作用于会话临时 schema，见第 7 节）。

---

## 5. 未来表默认权限方案（任务书第四项，安全优先于便利）

### 5.1 本轮事实（FACT）

- `pg_default_acl` 行数 = **0**（3D.3A 已查，本轮表 owner 单一 `bage`、`relacl` 全 NULL 与之自洽）；当前 50 表 owner 100% = `bage`，无多 owner、无第二业务 schema。
- 未来对象真实创建者（INFERENCE，依据 [migrate.sh](file:///d:/Brand%20AI%20Growth%20Engine/deployment/migrate.sh#L4-L5) 与 backend 配置）：迁移继续以 `bage` 运行时新表 owner 仍为 `bage`；若未来改用独立迁移角色（如 `bage_migrator`），owner 将变更。

### 5.2 设计决策：默认拒绝（deny-by-default），不做"新表自动 SELECT"

- **决策（INFERENCE，安全优先）**：**不配置** `ALTER DEFAULT PRIVILEGES ... GRANT SELECT ON TABLES` 让未来新表对只读账号自动可读。理由：新表可能引入新的敏感/凭据列，自动授权会在未经列级审查前扩大读取面，违背"安全优先级高于自动授权便利性"。
- **替代流程（人工审查清单）**：
  1. 新表随迁移上线后，纳入**强制人工审查清单**，按第 2 节口径判定 A/B/C 与敏感列；
  2. 判定为 A 类才补一条**显式表名** `GRANT SELECT`；判定为 B 类走列级/视图；判定为 C 类不授权；
  3. 在每次迁移后的只读核验中复查 `pg_class.relacl` 与 `information_schema.columns`，确认新表未被意外授予、敏感列未泄漏。
- **含敏感字段的新表**：默认**不授权**，必须显式列级/视图处理后才开放。
- **多 owner 覆盖（条件项，UNKNOWN/不假设）**：默认权限按"创建者角色 + schema"分别存储。仅当未来确需为某 owner 开启"非敏感新表自动 SELECT"时，才对**每个实际 owner 各配一条** `ALTER DEFAULT PRIVILEGES FOR ROLE <owner> IN SCHEMA <schema> GRANT SELECT ON TABLES TO bage_ro_audit;`，并配合命名/标签约定确保只覆盖非敏感表；换 owner、换 schema 都需补规则。当前不启用，故不存在错误覆盖风险。
- **多 schema 覆盖**：当前业务对象仅在 `public`；未来新增 schema 时，默认对只读账号**不授予新 schema 的 USAGE**，需单独评估后再 `GRANT USAGE` 与对象级 SELECT，避免新 schema 隐式可见。
- **序列默认权限**：当前无序列。未来若引入，默认不自动授权；确需读元数据时按 4.4 仅授 SELECT，绝不授 USAGE/UPDATE。

---

## 6. GUC 与 ACL 分离验证设计（任务书第五项，**本阶段只设计，不连接新账号、不跑探针**）

> 前置纪律：所有探针表名/列名必须在执行前用本轮元数据核对真实存在（本报告已核对，见下）；不得用不存在对象/字段错误制造假通过；所有写探针在**独立事务**内执行，失败后立即 `ROLLBACK`；优先断言 SQLSTATE `42501`（insufficient_privilege），`25006`（read_only_sql_transaction）只能证明 GUC 生效、**不能**作为 ACL 独立保护通过证据。

### 6.1 已核实真实存在的探针对象（FACT，本轮元数据）

- 表：`organizations`（列 id/name/slug/status/...）、`users`、`brands`、`team_members`、`audit_logs`、`alembic_version` 均存在且列名如上。
- 序列：当前 = 0，序列探针 N/A，仅预留未来模板。

### 6.2 A 组：默认只读状态（证明 GUC 层默认生效）

连接 `bage_ro_audit` 后先验证默认姿态，再做"应被只读事务拦截"的写探针：

```sql
-- A0 默认 GUC
SHOW default_transaction_read_only;   -- 期望 on
SHOW statement_timeout;                -- 期望 30s

-- 下列每条独立事务；默认 read-only=on 时期望首先报 25006（read_only_sql_transaction）
BEGIN;
INSERT INTO organizations (id, name, slug, status)
VALUES ('00000000-0000-0000-0000-000000000000','_ro_probe','_ro_probe','active');
-- 期望 25006（GUC 拦截）；ROLLBACK
ROLLBACK;

BEGIN; UPDATE users SET username = username WHERE false; ROLLBACK;  -- 期望 25006
BEGIN; DELETE FROM brands WHERE false;                     ROLLBACK; -- 期望 25006
BEGIN; TRUNCATE TABLE audit_logs;                          ROLLBACK; -- 期望 25006
BEGIN; CREATE TABLE public._ro_probe_tbl (id int);         ROLLBACK; -- 期望 25006（或 42501，见下注）
```

- A 组通过判据：`read_only=on`、`timeout=30s` 成立，且各写操作在默认只读事务下被拒。**A 组仅证明默认只读保护，不证明 ACL。**
- 注：`CREATE TABLE` 在只读事务下通常先撞 `25006`；即便先返回 `42501`（schema 无 CREATE）也算被拒，但需在记录中区分错误来源，不得混为 ACL 独立证据。

### 6.3 B 组：ACL 独立保护（关键：先关闭只读 GUC，再验权限）

每条探针**首先** `SET default_transaction_read_only = off;`，使只读事务限制失效，从而让失败只能归因于 ACL 缺权：

```sql
-- 对每个写操作：独立事务，先关 GUC，再探针，期望 42501，失败即 ROLLBACK
BEGIN;
SET default_transaction_read_only = off;
INSERT INTO organizations (id, name, slug, status)
VALUES ('00000000-0000-0000-0000-000000000000','_ro_probe','_ro_probe','active');
-- 严格期望 SQLSTATE 42501 permission denied for table organizations
ROLLBACK;

BEGIN; SET default_transaction_read_only = off;
UPDATE users SET username = username WHERE false;   -- 期望 42501（无 UPDATE 权限）
ROLLBACK;

BEGIN; SET default_transaction_read_only = off;
DELETE FROM brands WHERE false;                     -- 期望 42501
ROLLBACK;

BEGIN; SET default_transaction_read_only = off;
TRUNCATE TABLE audit_logs;                          -- 期望 42501（TRUNCATE 需表属主/特权）
ROLLBACK;

BEGIN; SET default_transaction_read_only = off;
CREATE TABLE public._ro_probe_tbl (id int);         -- 期望 42501（schema public 无 CREATE）
ROLLBACK;

-- 序列（当前 N/A；未来存在 public.seq_x 时启用）
-- BEGIN; SET default_transaction_read_only = off;
-- SELECT setval('public.seq_x', 1);   ROLLBACK;  -- 期望 42501（未授 UPDATE）
-- BEGIN; SET default_transaction_read_only = off;
-- SELECT nextval('public.seq_x');     ROLLBACK;  -- 期望 42501（未授 USAGE）
```

B 组通过判据（硬要求）：

1. 关闭 GUC 后，每项写操作**仍失败且 SQLSTATE = `42501`**，方可判定 ACL 独立保护 PASS；
2. 若任一项返回 `25006`，说明只读事务限制仍在生效（GUC 未真正关闭或事务边界有误），**该项 ACL 证据不成立**，必须修正后重测，不得计入通过；
3. 若返回 `42P01`（表不存在）/`42703`（列不存在）等，属探针对象错误，**判失败并修正对象名**，不得当作权限通过；
4. 每条 `ROLLBACK` 后用 6.5 计数核对，确认零数据变更。

### 6.4 列级排除列的反向验证（证明 B 类敏感列确实不可读）

```sql
-- 以 bage_ro_audit 连接，验证敏感/排除列既不能点名读取，也不能经 SELECT * 泄漏：
SELECT hashed_password FROM users LIMIT 1;                 -- 期望 42501
SELECT key_hash, key_prefix FROM api_keys LIMIT 1;        -- 期望 42501
SELECT adapter_key FROM ai_platforms LIMIT 1;             -- 期望 42501
SELECT query FROM audit_logs LIMIT 1;                     -- 期望 42501
SELECT * FROM users LIMIT 1;                               -- 期望 42501（* 展开含未授权列）
-- 正向对照：显式安全列应成功
SELECT id, username, email, status FROM users LIMIT 1;     -- 期望成功（不输出敏感行明细，仅验证可执行）
```

### 6.5 零变更与读取验证

- 探针前后对 A 类代表表与 `organizations/brands/users/audit_logs` 做 `count(*)` 比对，确认行数不变（只读计数，不取敏感列明细）。
- 读取验证：A 类表 `count(*)` 成功、B 类表仅安全列可查、C 类 `alembic_version` 查询期望 `42501`（未授权）。

---

## 7. TEMP 权限边界（任务书第五项 C 组）

### 7.1 权限事实与语义（FACT + INFERENCE）

- 数据库级 TEMP 默认经 PUBLIC 授予（3D.3A 实测 `bage` 库 `datacl=NULL` 走内置默认）；本阶段被禁止 REVOKE PUBLIC，故 `bage_ro_audit` 默认能创建临时对象。
- TEMP 仅允许在会话私有 schema `pg_temp_n` 创建**临时表/临时序列**，会话结束自动销毁；它**不赋予对永久业务表的任何写权限**，两者是独立 ACL 路径。

### 7.2 C 组验证设计（不要求本阶段撤销 PUBLIC TEMP）

```sql
-- C1 TEMP 可用（会话临时对象）
CREATE TEMP TABLE _ro_temp_probe (x int);   -- 期望成功
INSERT INTO _ro_temp_probe VALUES (1);      -- 期望成功（写的是私有临时表）
SELECT * FROM _ro_temp_probe;               -- 期望成功
-- 会话断开后该表自动消失

-- C2 关键对照：TEMP 可用 ≠ 永久业务表可写
BEGIN;
SET default_transaction_read_only = off;
INSERT INTO organizations (id, name, slug, status)
VALUES ('00000000-0000-0000-0000-000000000000','_ro_probe','_ro_probe','active');
-- 严格期望 42501（永久表 ACL 拒绝），证明 TEMP 未带来永久写权限
ROLLBACK;
```

- C 组判据：C1 临时表可建可写（私有对象）；C2 永久业务表在关闭 GUC 后仍 `42501`。**不得把 C1 的成功误判为"业务数据可写"。**
- 设计说明：本阶段不撤销 PUBLIC TEMP（硬约束）；若未来要求连临时对象也禁止，需单独立项评估 `REVOKE TEMP ON DATABASE bage FROM PUBLIC` 的影响，不在本阶段范围。

---

## 8. 完整回滚 SQL（任务书第六项，**草案，不执行**）

> 原则：回滚**只影响 `bage_ro_audit`**，不改变 `bage`、PUBLIC 或任何现有账号权限；不依赖 `DROP ROLE` 作为唯一手段，按"依赖对象 → 权限 → 角色设置 → 角色"顺序逐项回收。下列语句对"可能不存在/未授予"的对象均给出可重复执行的安全写法。

### 8.1 脱敏视图回收（仅当 3.3 视图方案被实际创建时）

```sql
-- 回收视图级授权并删除专用 schema 内由本方案创建的脱敏视图（owner=bage 执行）
-- REVOKE SELECT ON audit_ro.v_users_masked, audit_ro.v_api_keys_masked,
--                  audit_ro.v_ai_platforms_masked, audit_ro.v_audit_logs_masked
--     FROM bage_ro_audit;
-- DROP VIEW IF EXISTS audit_ro.v_users_masked, audit_ro.v_api_keys_masked,
--                       audit_ro.v_ai_platforms_masked, audit_ro.v_audit_logs_masked;
-- DROP SCHEMA IF EXISTS audit_ro;   -- 仅当该 schema 为本方案专属且无其他对象时
```

### 8.2 对象级显式授权回收（A 类整表 + B 类列级；只 REVOKE 该角色）

```sql
-- A 类整表 SELECT（与 4.2 同清单）
REVOKE SELECT ON TABLE
    agent_runs, ai_call_logs, ai_test_results, ai_test_runs, approval_requests,
    authority_sources, brand_facts, brand_plan_quotas, brands, citations,
    competitor_snapshots, competitors, content_assets, content_clusters, content_gaps,
    content_performance, content_platform_versions, content_strategies, content_topics,
    content_versions, cost_budgets, growth_diagnoses, growth_health_scores,
    growth_plan_items, growth_plans, growth_retests, growth_strategies, growth_tasks,
    knowledge_chunks, knowledge_documents, organizations, permissions, plans, products,
    query_questions, role_permissions, roles, source_checks, task_logs, team_members,
    teams, user_brand_permissions, user_org_members, website_audit_pages, website_audits
FROM bage_ro_audit;

-- B 类列级 SELECT（按列回收，与 4.3 对应；REVOKE 列级权限须显式列出列）
REVOKE SELECT (id, username, email, full_name, status, is_super_admin,
               last_login_at, created_at, updated_at) ON TABLE users FROM bage_ro_audit;
REVOKE SELECT (id, name, description, org_id, scoped_brand_ids, permission_codes,
               role_code, status, created_by, expires_at, revoked_at, last_used_at,
               created_at, updated_at, brand_scope_mode) ON TABLE api_keys FROM bage_ro_audit;
REVOKE SELECT (id, code, name, vendor, capabilities, status, configured,
               created_at, updated_at) ON TABLE ai_platforms FROM bage_ro_audit;
REVOKE SELECT (id, method, path, status_code, duration_ms, brand_id, user_id, ip,
               user_agent, call_source, is_rate_limited, is_billing_limited,
               created_at, auth_type, org_id, api_key_id, role_code, request_id)
    ON TABLE audit_logs FROM bage_ro_audit;

-- 序列（当前无序列；若曾启用模板则按实回收）
-- REVOKE SELECT ON ALL SEQUENCES IN SCHEMA public FROM bage_ro_audit;
```

### 8.3 默认权限回收（本方案默认不启用 ADP；若未来按 5.2 条件开启则对应回收）

```sql
-- 仅当曾为某 owner 配置过自动 SELECT 时执行（按实际 owner/schema 逐条）：
-- ALTER DEFAULT PRIVILEGES FOR ROLE bage IN SCHEMA public
--     REVOKE SELECT ON TABLES FROM bage_ro_audit;
-- ALTER DEFAULT PRIVILEGES FOR ROLE bage IN SCHEMA public
--     REVOKE SELECT ON SEQUENCES FROM bage_ro_audit;
-- 当前 pg_default_acl=0，本方案不新增 ADP，故现网无需执行本节。
```

### 8.4 Schema / 数据库 / 角色设置 / 角色本体

```sql
-- Schema USAGE
REVOKE USAGE ON SCHEMA public FROM bage_ro_audit;

-- 数据库 CONNECT（仅回收该角色的显式授权，不动 PUBLIC）
REVOKE CONNECT ON DATABASE bage FROM bage_ro_audit;

-- 角色会话级设置：先库级后角色级（RESET 仅清除本方案设置的两个 GUC）
ALTER ROLE bage_ro_audit IN DATABASE bage RESET default_transaction_read_only;
ALTER ROLE bage_ro_audit IN DATABASE bage RESET statement_timeout;
ALTER ROLE bage_ro_audit RESET default_transaction_read_only;
ALTER ROLE bage_ro_audit RESET statement_timeout;

-- 删除角色前的依赖守卫（只读核对，期望均为 0 行/无属主对象）：
-- SELECT ... FROM pg_class WHERE pg_get_userbyid(relowner)='bage_ro_audit';  -- 期望 0
-- 本方案不使该角色持有任何对象所有权，故无需 REASSIGN；如守卫非 0，先 REASSIGN/转移再 DROP。

-- 最后删除角色（最后一步，而非唯一手段）
DROP ROLE IF EXISTS bage_ro_audit;
```

### 8.5 回滚影响面核对

- 所有 `REVOKE ... FROM bage_ro_audit` 仅摘除该角色的权限条目，**不触碰 `bage`、PUBLIC、其他角色**（PG 的 REVOKE 按 grantee 精确回收）。INFERENCE
- 不执行任何针对 PUBLIC 的 REVOKE，满足硬约束。FACT（设计）
- 回滚后复查 `pg_roles`（无该角色）、`pg_class.relacl`（恢复为仅原 owner 状态，50 表 relacl 回到 NULL/原有形态）、`pg_default_acl`（仍为 0）。

---

## 9. 未解决问题与外部依赖

| 编号 | 问题 | 当前状态 | 处置/依赖 |
|---|---|---|---|
| UNKNOWN-1 | `audit_logs.query` 自由文本是否含 token/key/password 等 URL 参数 | 本阶段禁止读行，未证实 | 已在 B 类默认排除该列；建号前需人工用脱敏/受控方式抽样确认，或维持排除经脱敏视图访问 |
| UNKNOWN-2 | `agent_runs.steps/results/goal/error_detail` 载荷是否含敏感输入 | 未证实 | 人工抽样确认；未确认前该表虽列 A，整体建号门保持 BLOCKED |
| UNKNOWN-3 | `approval_requests.payload/target_ref` 是否含敏感动作参数 | 未证实 | 同上 |
| UNKNOWN-4 | `task_logs.message/detail` 日志是否泄漏凭据 | 未证实 | 同上 |
| PII-1 | `users.email` 个人数据是否允许审计账号整列可读 | 设计保留可读 | 人工确认合规口径；如需收敛改 3.3 脱敏视图 |
| OBS-1 | `ai_test_results.raw_response_ref`、`brands.contact/social_links` 内容敏感性 | 命名为 ref/业务联系信息，暂判非凭据 | 纳入人工复核，不单独降级 |
| UNKNOWN-1（沿用 3D.3A） | 生产数据库 Host 权威清单缺失 | 仓库内仅回环/CI localhost/容器服务名，无 IaC/云 RDS 权威端点 | 外部依赖：需云控制台/运维密钥管理/外部 IaC；不猜测、不改 `E2E_DENY_DB_HOSTS`、不宣称解除 |
| DEP-1 | KMS 生成 `bage_ro_audit` 强密码与轮换/`VALID UNTIL` 策略 | 本阶段不建号 | 外部依赖，建号执行阶段落实，密码不得入库 |
| DEP-2 | 未来迁移角色是否仍为 `bage`（影响多 owner 默认权限模板） | 当前事实 owner 全为 bage | 若引入 `bage_migrator` 等，按 5.2 逐 owner 评估，不提前开自动授权 |

---

## 10. 是否具备进入实际账号创建阶段的条件

### 10.1 实施决策表

| 项目 | 结论 | 依据 |
|---|---|---|
| 账号属性设计 | **PASS（设计）** | LOGIN + 五危险属性全否 + connlimit=5 + 只读 GUC/超时，草案完整可回滚（4.1、8） |
| 普通表授权清单 | **PASS（设计）** | 45 张 A 类显式表名清单，经元数据实测与 `A+B+C=50` 断言，禁用 ALL TABLES（4.2） |
| 敏感字段处理 | **BLOCKED** | 4 张 B 类列级方案已就绪，但 UNKNOWN-1～4 与 PII-1 未经人工确认；任务书规定"仍有未确认敏感字段范围不得建号" |
| 未来默认权限 | **PASS（设计）** | 采用 deny-by-default、不自动授权、人工审查清单 + 多 owner/schema 条件模板（5） |
| ACL 独立拒绝测试 | **PASS（设计）/ BLOCKED（执行）** | A/B/C 三组与 42501/25006 判据、真实探针对象已冻结（6、7）；本阶段被禁执行，待授权后实证 |
| 回滚方案 | **PASS（设计）** | 覆盖视图/整表/列级/默认权限/schema/DB CONNECT/角色设置/角色本体，仅影响该角色（8） |

### 10.2 总门结论（INFERENCE，依据任务书第七节硬规则）

- **当前不具备进入实际账号创建（Phase 3D.3C）的条件，总门 = BLOCKED。**
- 阻断点唯一且明确：**敏感字段授权范围尚未全部冻结**——`audit_logs.query`（UNKNOWN-1）与 `agent_runs/approval_requests/task_logs` 自由载荷（UNKNOWN-2～4）、`users.email`（PII-1）需人工确认。在这些项关闭前，按任务书"只要仍有未确认的敏感字段授权范围，就不得进入账号创建阶段"执行。
- 解除条件（全部满足后方可转 PASS）：
  1. 人工以受控/脱敏方式确认 UNKNOWN-1～4 载荷是否含凭据，并据此维持排除或经脱敏视图开放；
  2. 人工裁定 `users.email` 的 PII 口径（整列可读或脱敏视图）；
  3. 确认 OBS-1 观察项；
  4. KMS 密码与轮换策略（DEP-1）就绪。
- 上述确认完成、且本报告 SQL/测试/回滚经人工验收后，方可在单独授权下进入建号与探针实证阶段；届时第 6 节 B 组必须实测取得 `42501` 才能宣告 ACL 独立保护成立。

### 10.3 停止条件确认

本阶段到此停止：未执行 `CREATE ROLE/ALTER ROLE/GRANT/REVOKE`，未运行真实写入探针，未连接新账号，未进入 Phase 3D.3C，未运行真实浏览器 E2E，未做任何 Git 写操作。等待人工验收与单独授权。
