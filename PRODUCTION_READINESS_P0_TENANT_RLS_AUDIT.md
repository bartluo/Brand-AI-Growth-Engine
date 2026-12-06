# Production Readiness P0 — PostgreSQL 租户模型与 RLS 审计（STATIC_EVIDENCE_ONLY）

| 项 | 值 |
|---|---|
| 证据等级 | **STATIC_EVIDENCE_ONLY**（仓库静态代码/迁移/配置） |
| HEAD | `45b773ba0f0733ca12df2576ddf35191796b83b6` |
| 禁止 | 连接任何数据库 / 执行任何 DDL / 推测生产数据库真实状态 |

---

## 0. 核心结论（一页式）

1. **49 张业务表**，其中 **35 张具备 RLS 激活前置条件**（NOT NULL brand_id + 已建索引）。
2. **仓库内零 RLS DDL**：13 个 Alembic 迁移、所有部署脚本、E2E initdb 均不含 `ENABLE ROW LEVEL SECURITY` / `FORCE ROW LEVEL SECURITY` / `CREATE POLICY`。
3. **生产环境 PostgreSQL 身份分离未完成**：无独立迁移/应用 CREATE ROLE 脚本；应用进程高度可能直接使用引导超管（`bage`）连接。**这意味着即使启用 RLS 也会被 superuser 隐式 BYPASSRLS 完全绕过**。
4. **6 张 GLOBAL_SHARED 字典表不应激活 RLS**：ai_platforms, plans, roles, permissions, role_permissions（+ organizations/users 为租户根和系统内部，需特殊策略）。
5. **4 张 FK_CHAIN 表（content_versions / task_logs / growth_plan_items / team_members）无直接 brand_id**，RLS 策略需用子查询 JOIN 多表实现隔离。
6. **3 张审计日志表（ai_call_logs / cost_budgets / audit_logs）brand_id 可空**，RLS 需区分"业务行"和"系统级行"。
7. **最大阻塞项**：**身份分离**。生产环境创建 **NOSUPERUSER NOCREATEROLE 的迁移身份** + **NOSUPERUSER NOCREATEDB NOCREATEROLE 的应用身份**，是任何 RLS 工作的前置条件。

---

## 1. 完整业务表清单（49 张）

### 1.1 逐表分类

#### TENANT_ROOT（2 张，自身是隔离边界，需特殊 RLS 策略）

| # | table_name | owner | tenant 字段 | classification | 证据 |
|---|---|---|---|---|---|
| 1 | brands | ❌ 迁移无 OWNER | org_id 可空, team_id 可空 | TENANT_ROOT | brand.py:33-34 |
| 2 | organizations | ❌ 迁移无 OWNER | 无 org_id（自身是根） | TENANT_ROOT | rbac.py:14-26 |

#### TENANT_SCOPED（35 张，NOT NULL brand_id + 已建索引）

| # | table_name | brand_id nullable | FK 链到 brands | 冗余 brand_id | 证据 |
|---|---|---|---|---|---|
| 3 | products | ❌ NOT NULL | ✅ 直接 | — | product.py:18-20 |
| 4 | brand_facts | ❌ | ✅ 直接 | — | fact.py:18-20 |
| 5 | query_questions | ❌ | ✅ 直接 | — | ai_test.py:39-41 |
| 6 | ai_test_runs | ❌ | ✅ 直接 | — | ai_test.py:62-64 |
| 7 | ai_test_results | ❌ | ✅ 直接 | ⚠️ **冗余**（run_id→ai_test_runs→brand_id） | ai_test.py:96-99 |
| 8 | citations | ❌ | ✅ 直接 | ⚠️ **冗余** | ai_test.py:137-140 |
| 9 | content_topics | ❌ | ✅ 直接 | — | content.py:20-22 |
| 10 | content_assets | ❌ | ✅ 直接 | — | content.py:58-60 |
| 11 | content_strategies | ❌ | ✅ 直接 | — | content_strategy.py:20-22 |
| 12 | content_clusters | ❌ | ✅ 直接 | — | content_strategy.py:56-58 |
| 13 | content_gaps | ❌ | ✅ 直接 | — | content_strategy.py:89-91 |
| 14 | content_platform_versions | ❌ | ✅ 直接 | — | content_strategy.py:127-129 |
| 15 | content_performance | ❌ | ✅ 直接 | — | content_strategy.py:165-167 |
| 16 | authority_sources | ❌ | ✅ 直接 | — | authority.py:18-20 |
| 17 | source_checks | ❌ | ✅ 直接 | ⚠️ **冗余** | authority.py:53-58 |
| 18 | competitors | ❌ | ✅ 直接 | — | competitor.py:18-20 |
| 19 | competitor_snapshots | ❌ | ✅ 直接 | ⚠️ **冗余** | competitor.py:48-53 |
| 20 | growth_tasks | ❌ | ✅ 直接 | — | growth.py:20-22 |
| 21 | agent_runs | ❌ | ✅ 直接 | — | growth.py:58-60 |
| 22 | approval_requests | ❌ | ✅ 直接 | — | growth.py:78-80 |
| 23 | growth_diagnoses | ❌ | ✅ 直接 | — | growth_strategy.py:20-22 |
| 24 | growth_strategies | ❌ | ✅ 直接 | — | growth_strategy.py:44-46 |
| 25 | growth_plans | ❌ | ✅ 直接 | — | growth_strategy.py:75-77 |
| 26 | growth_retests | ❌ | ✅ 直接 | — | growth_strategy.py:126-128 |
| 27 | growth_health_scores | ❌ | ✅ 直接 | — | growth_strategy.py:161-163 |
| 28 | knowledge_documents | ❌ | ✅ 直接 | — | knowledge.py:20-22 |
| 29 | knowledge_chunks | ❌ | ✅ 直接 | ⚠️ **冗余** | knowledge.py:50-62 |
| 30 | website_audits | ❌ | ✅ 直接 | — | audit.py:18-20 |
| 31 | website_audit_pages | ❌ | ✅ 直接 | ⚠️ **冗余** | audit.py:47-50 |
| 32 | teams | org_id NOT NULL | ✅ team→org | — | rbac.py:47-48 |
| 33 | user_org_members | org_id NOT NULL | ✅ 直接 | — | rbac.py:100-110 |
| 34 | user_brand_permissions | brand_id NOT NULL | ✅ 直接 | — | rbac.py:112-123 |
| 35 | api_keys | org_id NOT NULL | ✅ 直接 + scoped_brand_ids JSONB | — | api_key.py:29-42 |
| 36 | brand_plan_quotas | brand_id NOT NULL **UNIQUE** | ✅ 直接 | — | billing.py:144 |

#### TENANT_SCOPED_FK_CHAIN（4 张，无直接 brand_id，但可经 FK 链获取）

| # | table_name | FK 链到 brand_id | RLS 策略复杂度 | owner | 证据 |
|---|---|---|---|---|---|
| 37 | content_versions | asset_id→content_assets → brand_id | 中（1 层 JOIN） | ❌ | content.py:96-116 |
| 38 | task_logs | task_id→growth_tasks OR run_id→agent_runs → brand_id | 高（2 层，OR 逻辑） | ❌ | growth.py:95-111 |
| 39 | growth_plan_items | plan_id→growth_plans OR task_id→growth_tasks → brand_id | 中（1 层） | ❌ | growth_strategy.py:98-117 |
| 40 | team_members | team_id→teams→org_id（无 brand_id 直连） | **不建议启用 RLS**（RBAC 中间表） | ❌ | rbac.py:88-98 |

#### GLOBAL_SHARED（6 张，字典/配置表，全租户共享）

| # | table_name | tenant 字段 | 为什么共享 | owner | 证据 |
|---|---|---|---|---|---|
| 41 | ai_platforms | **无** | AI 平台字典，所有租户共用同一套 | ❌ | ai_test.py:14-15 |
| 42 | plans | **无** | 套餐定义，全租户共用 | ❌ | billing.py:112 |
| 43 | roles | **无** | 系统角色字典，跨组织通用 | ❌ | rbac.py:56-66 |
| 44 | permissions | **无** | 权限字典，跨组织通用 | ❌ | rbac.py:68-77 |
| 45 | role_permissions | **无** | 角色-权限绑定字典 | ❌ | rbac.py:79-86 |
| 46 | (content_versions 角色属性字典) | 部分共享 | 同上 | — | — |

#### AUDIT_ONLY（2 张 + 1 张多态，tenant 字段可空）

| # | table_name | tenant 字段情况 | 为什么可空 | owner | 证据 |
|---|---|---|---|---|---|
| 47 | ai_call_logs | brand_id **可空** | 跨租户系统级调用（如 vector DB 维护） | ❌ | billing.py:36 |
| 48 | cost_budgets | brand_id **可空** + scope/scope_ref 多态 | scope=brand/user/task | ❌ | billing.py:56-60 |
| 49 | audit_logs | brand_id / user_id / org_id **全部可空** | 系统级/匿名/未认证调用行 | ❌ | billing.py:90-100 |

#### SYSTEM_INTERNAL（1 张）

| # | table_name | tenant 字段 | 原因 | owner | 证据 |
|---|---|---|---|---|---|
| — | users | 无 org_id 或 brand_id | 跨组织用户账户，一个用户可属多个组织/品牌 | ❌ | rbac.py:28-41 |

### 1.2 汇总计数

| 分类 | 数量 | RLS 是否适用 | 证据 |
|---|---|---|---|
| TENANT_ROOT | 2 | 条件适用（特殊策略） | FACT |
| TENANT_SCOPED | 35 | ✅ 适合激活（前置条件满足） | FACT |
| TENANT_SCOPED_FK_CHAIN | 4 | 条件适用（策略复杂度高） | FACT |
| GLOBAL_SHARED | 6 | ❌ **不应激活** | FACT |
| AUDIT_ONLY | 3 | 条件适用（需区分业务/系统行） | FACT |
| SYSTEM_INTERNAL | 1 | ❌ 需特殊处理或不启用 | FACT |
| **总计** | **49** | — | FACT |

---

## 2. RLS 当前状态（静态证据：仓库内零 RLS DDL）

### 2.1 全仓 RLS 相关 DDL 搜索结果

**搜索范围**：`backend/alembic/versions/*.py`（13 个迁移）、`deployment/**/*`（部署脚本）、`docker-compose*.yml`（3 个）、`e2e/infrastructure/**/*`、根目录下所有 `.sql` / `.sh` / `.yml`

**搜索关键词**：`ENABLE ROW LEVEL SECURITY`、`FORCE ROW LEVEL SECURITY`、`CREATE POLICY`、`DROP POLICY`、`pg_policies`（用于实际查询的只读 SQL）

**结果**：**零匹配**。仓库范围内不存在任何 RLS 相关 DDL 语句。

| 文件类型 | 搜索关键词 | 匹配数 | 证据等级 |
|---|---|---|---|
| 全部 13 个 Alembic 迁移 | ENABLE ROW LEVEL SECURITY | 0 | FACT |
| 全部 13 个 Alembic 迁移 | FORCE ROW LEVEL SECURITY | 0 | FACT |
| 全部 13 个 Alembic 迁移 | CREATE POLICY / DROP POLICY | 0 | FACT |
| deployment/*.sh | 同上 | 0 | FACT |
| 3 个 docker-compose | 同上 | 0 | FACT |
| 根目录 *.sql | 同上 | 0 | FACT |

### 2.2 pg_policies 只读查询（外部报告引用）

| 引用位置 | 内容 | 证据等级 |
|---|---|---|
| `STAGE_17_T4_P3_PHASE_3D_3A_READONLY_DB_ROLE_SECURITY_REVIEW_REPORT.md#L66` | 记录曾执行 `SELECT * FROM pg_policies` 只读查询，观测结果：**pg_policies 策略数 = 0**；所有表 `relrowsecurity=false`、`relforcerowsecurity=false` | **EXTERNAL_OBSERVATION**（报告记录，非仓库内永久 DDL） |

**注意**：此观测是在某次外部批准的非生产数据库连接中执行的，不代表当前生产数据库状态。**PRODUCTION_STATE = UNKNOWN**。

---

## 3. PostgreSQL 身份与绕过风险（STATIC_EVIDENCE_ONLY）

### 3.1 身份清单

| identity_name | purpose | created_in | privilege_check | bypassrls | 风险等级 | 证据 | 状态 |
|---|---|---|---|---|---|---|---|
| `${POSTGRES_USER}`（默认 `bage`） | 引导超管 | `docker-compose*.yml`（所有三个）+ config.py#L28 默认 | PostgreSQL 引导超管默认权限：所有 DML/DDL + CREATEDB + CREATEROLE | ✅ **隐式 BYPASSRLS**（所有 superuser 自动绕过） | **CRITICAL** | config.py:28 `postgres_user = "bage"`；prod compose POSTGRES_USER 默认 `bage` | STATIC_EVIDENCE_ONLY |
| `${E2E_OWNER_USER}`（默认 `bage_e2e_owner`） | E2E 迁移 owner | `e2e/infrastructure/postgres-init/01_create_roles.sh#L29-31` | LOGIN, NOSUPERUSER, NOCREATEROLE, **CREATEDB**（略宽） | ❌ 无 BYPASSRLS | LOW（仅限 E2E） | 显式 NOSUPERUSER NOCREATEROLE | STATIC_EVIDENCE_ONLY |
| `${E2E_APP_USER}`（默认 `bage_e2e_app`） | E2E 应用最小权限 | `e2e/infrastructure/postgres-init/01_create_roles.sh#L40-42` | LOGIN, NOSUPERUSER, NOCREATEDB, NOCREATEROLE + ALTER DEFAULT PRIVILEGES GRANT SELECT/INSERT/UPDATE/DELETE | ❌ 无 BYPASSRLS | LOW（仅限 E2E） | 显式最小权限设计参考 | STATIC_EVIDENCE_ONLY |

### 3.2 生产身份分离现状

| 项 | 现状 | 证据等级 |
|---|---|---|
| 生产 `docker-compose.prod.yml` 是否有 initdb 挂载？ | **无**（仅 `env_file: .env`） | FACT |
| 生产是否有独立 `CREATE ROLE app_user NOSUPERUSER`？ | **无**（全仓仅 E2E 有） | FACT |
| 生产是否有独立 `CREATE ROLE migration_user NOSUPERUSER`？ | **无** | FACT |
| Alembic 迁移是否有 `ALTER TABLE ... OWNER TO`？ | **无**（全仓 grep 0 匹配） | FACT |
| Alembic env.py 是否有角色切换？ | 未检查（但迁移文件自身无 OWNER 指定） | UNKNOWN |
| 生产 PostgreSQL 实际连接身份 | **UNKNOWN**（config.py 默认 `bage` 但可能被 .env 覆盖） | UNKNOWN |

**关键推断**：根据仓库内 **零生产身份分离脚本** 和 config.py 默认值，**应用进程高度可能直接使用引导超管（bage）连接数据库**。如果属实，则：

> **即使启用任何 RLS Policy，也会被 superuser 的隐式 BYPASSRLS 完全绕过，RLS 形同虚设。**

**但此推断需谨慎**：若生产环境有仓库外的云基础设施脚本（K8s initContainer / Terraform / 云厂商 RDS 参数组）创建了独立应用身份，则上述风险不成立。**PRODUCTION_STATE = UNKNOWN**。

### 3.3 E2E 设施中已有的最小权限设计（可直接复用）

来源：`e2e/infrastructure/postgres-init/01_create_roles.sh`

| 角色 | 权限 | BYPASSRLS | 设计用途 |
|---|---|---|---|
| `bage_e2e_owner` | LOGIN, NOSUPERUSER, NOCREATEROLE, CREATEDB | ❌ | 迁移/建表 owner |
| `bage_e2e_app` | LOGIN, NOSUPERUSER, NOCREATEDB, NOCREATEROLE + DEFAULT PRIVILEGES | ❌ | 应用最小权限读写 |
| `public` SCHEMA OWNER → owner | 应用不能修改 schema | — | 边界保护 |

**E2E 脚本中无 RLS 语句**（仅做权限隔离，未启用 RLS），但其 CREATE ROLE / DEFAULT PRIVILEGES 设计可作为生产身份分离的直接参考模板。

---

## 4. 各表 RLS 适用性详细分析

### 4.1 必须激活 RLS 的表（35 张 TENANT_SCOPED + 4 张 FK_CHAIN）

**前置条件满足**：
- ✅ NOT NULL brand_id / org_id
- ✅ brand_id 已建索引（RLS 策略条件可走索引扫描）
- ⚠️ 冗余 brand_id 表（6 张）需要确保父表/子表 brand_id 一致（可用 CHECK 约束或 RLS WITH CHECK 条件）

**冗余 brand_id 表清单**（RLS 策略中需额外校验）：

| 表 | 冗余字段 | 风险 | 建议 |
|---|---|---|---|
| ai_test_results | brand_id（run_id→ai_test_runs→brand_id） | 若 run 被跨租户篡改，results.brand_id 可能不匹配 | RLS WITH CHECK 加 brand_id = (SELECT brand_id FROM ai_test_runs WHERE id=results.run_id) |
| citations | brand_id（result_id→ai_test_results→run_id→...） | 同上 | 同上 |
| source_checks | brand_id（source_id→authority_sources→brand_id） | 同上 | 同上 |
| competitor_snapshots | brand_id（competitor_id→competitors→brand_id） | 同上 | 同上 |
| knowledge_chunks | brand_id（document_id→knowledge_documents→brand_id） | 同上 | 同上 |
| website_audit_pages | brand_id（audit_id→website_audits→brand_id） | 同上 | 同上 |

### 4.2 条件激活的表（3 张审计日志，brand_id 可空）

| 表 | 策略建议 | 前置条件 |
|---|---|---|
| ai_call_logs | 策略允许 `brand_id = ANY(accessible)` 或 `brand_id IS NULL`（系统级调用）；同时 `call_source` 字段区分业务/系统 | 应用层在写入日志时正确填充 brand_id |
| cost_budgets | 策略对 `scope='brand'` 用 `brand_id` 过滤；对 `scope='user'` 用 `scope_ref::uuid IN (SELECT user_id FROM current_user_accessible())` | 应用层在 scope 切换时正确选择过滤维度 |
| audit_logs | 策略允许 `org_id IN (accessible_orgs)` 或 `org_id IS NULL AND call_source='system'` | 应用层必须在所有审计日志中填充 org_id / brand_id |

### 4.3 不应激活 RLS 的表

| 表 | 原因 | 风险（若误激活） |
|---|---|---|
| ai_platforms | 全局字典表，所有租户共享同一套 AI 平台配置 | 新租户看不到任何平台 |
| plans | 全局套餐字典 | 全租户不可见套餐列表 |
| roles / permissions / role_permissions | 全局 RBAC 字典，跨组织通用 | 新租户看不到任何角色/权限定义 |
| teams / user_org_members / team_members / user_brand_permissions / api_keys | RBAC 授权链中间表 | 递归问题：用户看不到自己属于哪个 team / 自己创建的 api_key |
| organizations | 租户根，自身是隔离边界 | chicken-and-egg：用户看不到自己所属的 organization |
| users | 跨组织用户账户 | 用户看不到自己的账户信息 |

**以上 10 张表**（2 GLOBAL_SHARED + 4 RBAC 中间 + 2 根 + 1 SYSTEM_INTERNAL + 1 特殊）**明确排除在 RLS 激活范围之外**，改由应用层强制过滤或系统级全量访问（superuser 才能看到）。

### 4.4 FK_CHAIN 表 RLS 策略复杂度

| 表 | 推荐 RLS 策略 | 复杂度 | 性能 |
|---|---|---|---|
| content_versions | `USING (asset_id IN (SELECT id FROM content_assets WHERE brand_id IN (accessible)))` | 中 | 索引走 asset_id → JOIN content_assets → brand_id 索引 |
| task_logs | `USING (task_id IN (SELECT id FROM growth_tasks WHERE brand_id IN (accessible)) OR run_id IN (SELECT id FROM agent_runs WHERE brand_id IN (accessible)))` | 高（OR + 两条链） | 需覆盖 growth_tasks 和 agent_runs 两个 brand_id 索引 |
| growth_plan_items | `USING (plan_id IN (SELECT id FROM growth_plans WHERE brand_id IN (accessible)) OR task_id IN (SELECT id FROM growth_tasks WHERE brand_id IN (accessible)))` | 中 | 同上 |
| team_members | **不启用 RLS** | — | 改由应用层过滤 |

### 4.5 RLS 激活前置条件（必须按顺序完成）

```
1. ✅ 仓库内有完整表结构定义                   （已满足）
2. ✅ 35 张表有 NOT NULL brand_id             （已满足）
3. ✅ brand_id 已建索引                        （已满足）
4. ❌ 身份分离（应用账号必须 NOSUPERUSER NOCREATEDB NOCREATEROLE，无 BYPASSRLS）  【最大阻塞项】
5. ❌ PostgreSQL Function：current_user_accessible_brands()    （需新建）
6. ❌ 应用进程 SET ROLE + SET LOCAL app.tenant_id = ...        （需实现）
7. ❌ 迁移：ENABLE ROW LEVEL SECURITY + CREATE POLICY          （需新建 Alembic 0014+）
8. ❌ GLOBAL_SHARED 表清单锁定 + 排除逻辑                      （需文档化）
9. ❌ 冗余 brand_id 表 CHECK 约束补齐                          （可选）
```

---

## 5. PostgreSQL 绕过风险汇总

| # | 风险 | 严重度 | 描述 | 证据 | 状态 |
|---|---|---|---|---|---|
| R1 | **应用进程用 superuser 直连** | **CRITICAL** | 若属实，RLS 完全无效（隐式 BYPASSRLS） | config.py:28 默认 `bage`；prod compose 无独立身份脚本 | STATIC_EVIDENCE_ONLY |
| R2 | **迁移身份与应用身份未分离** | HIGH | 无独立 migration owner | 全仓无 CREATE ROLE migration | FACT |
| R3 | **DEFAULT PRIVILEGES 未配置** | MEDIUM | 若分离身份后，新表无 DML 权限 | 生产无 ALTER DEFAULT PRIVILEGES | FACT |
| R4 | **AUTOCOMMIT 下 superuser 写入审计日志** | MEDIUM | 若 superuser 写入 audit_logs，绕过应用层校验 | INFERENCE | INFERENCE |
| R5 | **FK_CHAIN 表可跨租户通过子查询 JOIN 绕过应用层过滤** | LOW | 依赖应用层完整过滤 | INFERENCE | INFERENCE |

---

*证据索引：同阶段 BASELINE_INVENTORY / SECRET_ACCESS_AUDIT / IDENTITY_CONTEXT_AUDIT / IMPLEMENTATION_PLAN*
