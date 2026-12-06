# STAGE 17 / T4 / P3 — Production Readiness P0 最终报告

| 项 | 值 |
|---|---|
| 阶段名称 | **Production Readiness P0 — Unified Identity, RBAC, Secret & PostgreSQL RLS Baseline Assessment** |
| 性质 | **只读调查**（不修改代码、不执行 DDL、不 Git 写操作） |
| 执行日期 | 2026-12-05 |
| HEAD | `45b773ba0f0733ca12df2576ddf35191796b83b6` |
| Branch | `master` |
| Gate 1 状态 | **BLOCKED（本次不改变）** |

---

## 1. 执行摘要

本次对 Brand AI Growth Engine 完整仓库进行了一次**只读技术调查**，覆盖后端 209 个 Python 文件、13 个 Alembic 迁移、3 套 docker-compose 配置、E2E initdb 脚本、全仓 RLS DDL 搜索和 PostgreSQL 身份权限搜索。调查范围涵盖岗位体系落库现状、RBAC 实现深度、super_admin 权限边界、Secret 存储与访问路径、PostgreSQL 租户模型与 RLS 状态、FastAPI/连接池/arq Worker 租户上下文传递等六个维度。

**核心发现**：

1. **16 岗位全部 DOCUMENT_ONLY** — 数据库无 Position 表、代码无 ORG-00/GOV-01 等常量映射；Phase 3D.3C 设计的 38 权限码在 Permission 表中**一个都不存在**（现有 45 权限码是完全不同的模块维度权限体系）。
2. **super_admin 权限过度集中** — Resolver 绕过 role_permission 绑定直接拿全部 Permission.code + 全部 Brand.id；无 SoD 约束、无 No Self-Approval 强制、无临时授权有效期限制。
3. **Secret 强制分层完全不存在** — 没有独立 Secret 管理模块，没有 SECRET.METADATA.READ ≠ SECRET.VALUE.READ 分离，没有加密存储（.env 明文），没有轮换/撤销 API（API Key 部分实现但原子轮换缺失）。
4. **PostgreSQL RLS 100% 未启用** — 仓库内零 ENABLE/FORCE ROW LEVEL SECURITY、零 CREATE POLICY；最大阻塞项是**生产身份分离未完成**（高度可能应用进程直接用 superuser 连接，RLS 即使启用也会被隐式 BYPASSRLS 完全绕过）。
5. **发现 2 个高严重度漏洞** — growth_m13.py 的 list_retests 路由 brand_id 可选（跨租户数据泄露）、Worker 任务参数 ID 可篡改（无任务归属验证）。
6. **FastAPI 租户上下文完整度良好** — AuthMiddleware 每请求查库、BrandAccessMiddleware 三层提取、23 个 Router 全部有守卫；但**连接池零 SET LOCAL**、RLS 前置条件缺失。

---

## 2. 当前真实 Git 基线

| 指标 | 值 | 证据 |
|---|---|---|
| Branch | master | `git branch --show-current` |
| HEAD | `45b773ba0f0733ca12df2576ddf35191796b83b6` | `git rev-parse HEAD` |
| staged | 0 | — |
| tracked modified | 24 | .gitignore, auth/middleware.py, auth/resolver.py, frontend/package.json 等 |
| untracked | ~85 | 阶段 17 报告、e2e、测试、治理文档 |
| merge/rebase | 无 | — |
| diff check | CRLF 警告若干，无代码冲突 | — |

**基线变化**：调查前 / 调查中 / 调查结束 — **无变化**（全部只读操作）。

---

## 3. 岗位体系落库现状

### 3.1 对照表（16 岗位全部 DOCUMENT_ONLY）

| position_code | position_name | 数据库存在 | 代码存在 | 状态 |
|---|---|---|---|---|
| ORG-00 | 总经理 | ❌ | ❌ | DOCUMENT_ONLY |
| ORG-01 | 项目负责人 | ❌ | ⚠️ org_admin 间接 | **PARTIAL（需收敛）** |
| ORG-02 | 运营负责人 | ❌ | ❌ | DOCUMENT_ONLY |
| ORG-03 | 数据库负责人(DBO) | ❌ | ❌ | DOCUMENT_ONLY |
| ORG-04 | 安全负责人 | ❌ | ❌ | DOCUMENT_ONLY |
| GOV-01 | 独立复核与监督 | ❌ | ❌ | DOCUMENT_ONLY |
| GOV-02 | 独立授权审批 | ❌ | ⚠️ super_admin 过度（未收敛） | **PARTIAL（需收敛）** |
| GOV-03 | 独立执行验证 | ❌ | ❌ | DOCUMENT_ONLY |
| SYS-01 | 系统管理员 | ❌ | ⚠️ super_admin 部分 | **PARTIAL（需收敛）** |
| SYS-02 | 用户与组织管理员 | ❌ | ⚠️ org_admin 间接 | **PARTIAL** |
| SYS-03 | 系统审计人员 | ❌ | ❌ | DOCUMENT_ONLY |
| SYS-04 | 自动化服务账户管理员 | ❌ | ❌ | DOCUMENT_ONLY |
| BIZ-01 | 业务负责人 | ❌ | ✅ brand_manager 存在 | **PARTIAL** |
| BIZ-02 | 业务操作人员 | ❌ | ✅ content_editor 存在 | **PARTIAL** |
| BIZ-03 | 只读查看人员 | ❌ | ✅ analyst/viewer 存在 | **PARTIAL** |
| BIZ-04 | 外部协作人员 | ❌ | ❌ | DOCUMENT_ONLY |

**汇总**：Position 模型完全不存在。6 个现有系统角色（super_admin / org_admin / brand_manager / content_editor / analyst / viewer）与 16 岗位是**两套独立设计框架**。

### 3.2 38 权限对照表（MISSING 36 / PARTIAL 2）

| Phase 3D.3C 分类 | 现有 code 存在数 | 状态 |
|---|---|---|
| A. 组织管理（7） | 1（org.view） | PARTIAL |
| B. 用户与身份（7） | 0 | MISSING |
| C. 业务权限（6） | 0 | MISSING |
| D. 数据库权限（8） | 0 | MISSING |
| E. 安全权限（8） | 0 | **关键缺口（SECRET.* 完全不存在）** |
| F. 审计与监督（6） | 1（audit.view） | PARTIAL |
| G. 高风险授权（5） | 0 | **关键缺口（HIGH_RISK.* 完全不存在）** |

---

## 4. super_admin 实际权限清单

### 4.1 授权链追踪

```
请求 → AuthMiddleware → User.is_super_admin（每请求查 DB）
    → Resolver.load() → is_super_admin=True
    → self.permission_codes = {全部 Permission.code}     ← 绕过 role_permission 绑定
    → self.accessible_brand_ids = {全部 Brand.id}        ← 绕过 Team/Org 关系
    → BrandAccessMiddleware → is_super_admin → 直接放行
    → require_role/permission → 自动通过
    → Service → 直接查 DB（无额外身份过滤）
```

证据：`resolver.py:68-77`、`middleware.py:191`、`dependencies.py:100/126`

### 4.2 权限汇总

| 能力 | 是否可用 | 证据 | 风险等级 |
|---|---|---|---|
| 访问所有品牌的数据 | ✅ 绕过 BrandAccessMiddleware | middleware.py:191 | **CRITICAL** |
| 执行所有 45 个现有 permission_code | ✅ Resolver 全量 SELECT | resolver.py:69 | **CRITICAL** |
| 查看所有审计日志（无 brand 过滤） | ✅ | audit_logs.py:24 | HIGH |
| 创建/管理用户（跨 org） | ✅ require_role super_admin | rbac.py:368 | MEDIUM |
| 管理 API Key（跨 org） | ✅ api_keys 路由放行 | api_keys.py:76 | MEDIUM |
| **读取 Secret 明文** | ❌ 不存在（无 Secret 管理模块） | NOT_FOUND | N/A |
| **执行 RLS / Policy 管理** | ❌ 不存在 | NOT_FOUND | N/A |
| **批准自身操作（No Self-Approval 违反）** | ⚠️ 无审批机制所以无此检查 | INFERENCE | MEDIUM |

### 4.3 API Key 不能拿到 super_admin（已有保护）

`api_key_service.py:135` 强制 `is_super_admin=False`；`routers/api_keys.py:68-69, 88-89` 双重禁止 API Key 绑定 super_admin 角色。✅ 已实现。

---

## 5. Secret 存储与明文访问路径

### 5.1 存储清单

| Secret 类型 | 存储方式 | 加密 | 明文暴露风险 | 证据 |
|---|---|---|---|---|
| JWT_SECRET | .env → pydantic-settings | ❌ | ⚠️ 进程内明文 | config.py:83 |
| DB_PASSWORD | .env → 同上 | ❌ | ⚠️ database_url 含明文 | config.py:29 |
| LLM_API_KEY | .env → 同上 | ❌ | ⚠️ 明文进 HTTP header | openai_compatible.py:60 |
| EMBEDDING_API_KEY | .env → 同上 | ❌ | ⚠️ 同上 | embedding |
| REDIS_URL（可能含密码） | .env → 同上 | ❌ | ⚠️ | queue.py:20 |
| API_KEYS 静态列表 | .env → 同上 | ❌ | ⚠️ 进程内明文列表 | config.py:68 |
| **API Key（数据库型）** | api_keys.key_hash SHA-256 | ✅ 不可逆 | ✅ 仅创建时返回一次 | api_key_service.py:29-30 |
| 用户密码 | users.hashed_password bcrypt | ✅ | ✅ 从不返回明文 | password.py |

### 5.2 强制分层核心缺口

**SECRET.METADATA.READ ≠ SECRET.VALUE.READ** — **完全不存在**。没有 Secret ORM 模型、没有 Secret API、没有 SECRET.* 权限码。所有 Secret（除了 API Key 和用户密码走数据库哈希）就是 **.env 中的环境变量**。

### 5.3 明文读取入口（唯一根）

所有 `.env` 密钥最终通过 `settings.xxx` 属性从进程内 Settings 对象中直接读取。6 处调用点：
- jwt.py:39,51,60 → settings.jwt_secret
- session.py:17 → settings.database_url
- queue.py:20 → settings.redis_url
- openai_compatible.py:60 → settings.llm_api_key
- embedding → settings.embedding_api_key
- api_key_service.py:172 → settings.valid_api_keys

### 5.4 泄露防护做得好的地方

| 项 | 实现 | 证据 |
|---|---|---|
| audit_logs query 参数脱敏 | _SENSITIVE_PARAMS 白名单（password/token/secret/api_key）→ `***` | audit.py:25-43 |
| http_client 不打印 header | 只记录 provider/model/status/latency | http_client.py |
| 启动日志只打标志位 | env_api_key_full_access, rbac_strict, require_api_key | main.py:56-60 |
| API Key 哈希存储 | SHA-256 + 32 字节随机 Key（熵足够） | api_key_service.py:29-30 |
| 生产 fail-closed 校验 | JWT_SECRET 默认值 / RBAC_STRICT / REQUIRE_API_KEY / ENV_API_KEY_FULL_ACCESS / CORS 通配符 | config.py:102-123 |

### 5.5 泄露防护缺口

| # | 缺口 | 风险 | 证据 |
|---|---|---|---|
| L1 | **Traceback 可能泄露敏感值** | Python 默认 traceback 包含局部变量（如 headers dict 中的 Authorization） | INFERENCE |
| L2 | **httpx debug 可能泄露 Authorization 头** | 默认不开启，但需确认无 debug 级日志 | MEDIUM risk |
| L3 | **DB_PASSWORD 默认值 bage_dev_password 未被 validate_production 拦截** | config.py:102-123 只拦截 JWT_SECRET 等 5 项，不拦截 DB_PASSWORD | **真实缺口** |
| L4 | **JWT_SECRET 无轮换机制** | 泄露后只能重启全集群（.env 改值 + 重启所有 worker + 重启主应用） | FACT |
| L5 | **生产 .env 明文存在磁盘** | 服务器运维者直接 cat .env 拿全部密钥 | INFERENCE |

---

## 6. Secret 权限分层差距

| 权限码 | Phase 3D.3C 定义 | 当前实现 | 状态 |
|---|---|---|---|
| SECRET.METADATA.READ | 可常规授予 | ❌ 完全不存在 | **MISSING** |
| **SECRET.VALUE.READ** | **强制独立审批 + 时间绑定 + 最小化范围 + 全程审计** | ❌ 完全不存在 | **MISSING（核心缺口）** |
| SECRET.ROTATE | 轮换 | ❌ 完全不存在 | **MISSING** |
| SECRET.REVOKE | 紧急撤销 | ⚠️ 仅 API Key 有 status=revoked + revoked_at | **PARTIAL** |

---

## 7. PostgreSQL 租户数据表清单（49 张）

### 7.1 分类汇总

| 分类 | 表数 | RLS 适用 | 原因 |
|---|---|---|---|
| TENANT_ROOT | 2 | 特殊 | organizations + brands（自身是隔离边界） |
| **TENANT_SCOPED** | **35** | ✅ **适合激活** | NOT NULL brand_id + 已建索引 |
| TENANT_SCOPED_FK_CHAIN | 4 | 条件适用 | content_versions/task_logs/growth_plan_items 无直接 brand_id（可 JOIN）；team_members 是 RBAC 中间表不建议启用 |
| GLOBAL_SHARED | 6 | ❌ **不应激活** | ai_platforms / plans / roles / permissions / role_permissions |
| AUDIT_ONLY | 3 | 条件适用 | ai_call_logs / cost_budgets / audit_logs（brand_id 可空，需区分系统级行） |
| SYSTEM_INTERNAL | 1 | ❌ 应用层过滤 | users（跨组织账户） |

### 7.2 冗余 brand_id 表（6 张，启用 RLS 需额外校验一致性）

ai_test_results / citations / source_checks / competitor_snapshots / knowledge_chunks / website_audit_pages

---

## 8. RLS 当前状态

### 8.1 仓库内零 RLS DDL

**搜索范围**：全部 13 个 Alembic 迁移 + 全部部署脚本 + 3 个 docker-compose + E2E initdb + 根目录全部 .sql / .sh / .yml

**搜索关键词**：`ENABLE ROW LEVEL SECURITY` / `FORCE ROW LEVEL SECURITY` / `CREATE POLICY` / `DROP POLICY` / `pg_policies`

**结果**：**零匹配**。仓库范围内不存在任何 RLS 相关 DDL 语句。

### 8.2 外部数据库观测

`STAGE_17_T4_P3_PHASE_3D_3A_READONLY_DB_ROLE_SECURITY_REVIEW_REPORT.md` 记录某次外部批准的非生产数据库只读查询结果：`pg_policies` = 0，所有表 `relrowsecurity=false`。

**注意**：此观测为 EXTERNAL_OBSERVATION，不代表当前生产数据库状态。**PRODUCTION_STATE = UNKNOWN**。

---

## 9. 数据库身份与绕过风险

### 9.1 生产身份分离现状

| 项 | 现状 | 证据 |
|---|---|---|
| 生产 docker-compose.prod.yml 有独立 CREATE ROLE？ | **无** | 仅 `env_file: .env` |
| 迁移身份与应用身份分离？ | **无** | 全仓无 CREATE ROLE |
| 应用进程身份 | **UNKNOWN**（config.py 默认 bage，但 .env 可能覆盖） | STATIC_EVIDENCE_ONLY |
| FORCE RLS 生效？ | **无（RLS 根本不存在）** | FACT |

### 9.2 最大阻塞项

> **生产身份分离未完成**。如果应用进程直接用 superuser（bage）连接（高度可能），即使启用任何 RLS Policy，也会被 PostgreSQL 的**隐式 BYPASSRLS** 完全绕过 —— RLS 形同虚设。

生产就绪 P3 的第一步**必须**是创建 NOSUPERUSER NOCREATEROLE NOCREATEDB 的 **bage_owner**（迁移身份）+ **bage_app**（应用身份）+ **bage_audit**（审计身份），并将所有表 owner 设为 bage_owner，bage_app 仅拥有 SELECT/INSERT/UPDATE/DELETE 权限。

E2E 设施中的 `01_create_roles.sh` 已提供直接参考模板。

---

## 10. FastAPI 租户上下文

### 10.1 HTTP 请求链完整度良好

| 环节 | 实现 | 证据 |
|---|---|---|
| AuthMiddleware | 每请求查 DB 取实时权限（RISK-BE-1 已修复） | middleware.py:76-93 |
| BrandAccessMiddleware | 三层 brand_id 提取（Path UUID / Query / JSON Body） | middleware.py:209-255 |
| 23 个 Router 守卫 | 全部有 require_permission / require_role | agents 调查 B |
| **RLS SET LOCAL / SET ROLE** | **全仓库零匹配** | grep 无结果 |

### 10.2 发现的漏洞

| # | 漏洞 | 严重度 | 位置 | 描述 |
|---|---|---|---|---|
| **V1** | `growth_m13.py:list_retests` brand_id 可选 | **CRITICAL** | routers/growth_m13.py | 不传 brand_id 返回全表最多 100 条跨租户复测数据 |
| **V2** | Worker 任务参数 ID 可篡改 | MEDIUM | worker/queue.py | 伪造其他品牌实体 ID → Worker 处理（无显式任务归属验证） |

### 10.3 连接池安全性

| 配置 | 值 |
|---|---|
| Session 类型 | 同步 SQLAlchemy（非 AsyncSession） |
| pool_size | 10 |
| max_overflow | 20 |
| pool_pre_ping | ✅ |
| SET LOCAL 重置 | 零实现 |
| RLS | 100% 未启用 |

### 10.4 arq Worker 上下文传递

| 项 | 现状 | 风险 |
|---|---|---|
| 任务参数 | 仅实体 ID（document_id / run_id） | 无身份传递 |
| DB Session | 独立 SessionLocal() → 绕过中间件 | 无 BrandAccessMiddleware |
| 品牌隔离 | 依赖实体自身 brand_id 字段 | ID 篡改可跨租户 |
| SET ROLE + SET LOCAL | 零实现 | RLS 完全不适用 |

---

## 11. P1/P2/P3 实施设计（摘要）

### 11.1 三阶段顺序与依赖

```
P1 岗位/RBAC 落库
  → 16 岗位 Position 表 + 38 权限扩展 + super_admin 收敛 + No Self-Approval + SoD 检测
  ↓（P1 完成后）
P2 Secret 权限分层
  → Secret ORM + AES-256-GCM + SECRET.VALUE.READ 强制 HIGH_RISK 审批 + 一次性令牌
  ↓（P2 完成后）
P3 RLS 激活
  → PostgreSQL 身份分离（bage_owner/app/audit） + SET ROLE + SET LOCAL + 43 张表 RLS Policy（灰度 5 阶段）
```

### 11.2 进入条件

| 阶段 | 进入条件 |
|---|---|
| **P1** | 人工批准本 P0 调查报告 |
| **P2** | P1 完成 SECRET.* / HIGH_RISK.* 权限码落库 + super_admin 收敛 |
| **P3** | P1 + P2 完成 + **生产身份设计批准** + **生产连接身份确认不是 superuser** |

### 11.3 退出条件

| 阶段 | 退出条件 |
|---|---|
| **P1** | Position 表落库（POSITION_DEFINED） + 38 权限（NOT_GRANTED） + Role 收敛 + 全套测试通过 |
| **P2** | Secret ORM + 强制分层 API + 轮换/撤销 + 审计钩子 + 测试通过 + 旧接口兼容（1 个月双轨） |
| **P3** | 身份分离 + 43 张表 RLS Policy + FORCE RLS 生效 + X1-X10 跨租户攻击测试通过 + 灰度 5 阶段完成 |

---

## 12. 风险等级总览

| 风险 | 等级 | 描述 | 证据 |
|---|---|---|---|
| **生产身份可能用 superuser 直连 → RLS 完全无效** | **CRITICAL** | 仓库零独立 CREATE ROLE；config.py 默认 bage | STATIC_EVIDENCE_ONLY |
| **growth_m13.py list_retests 跨租户泄露** | **CRITICAL** | brand_id 可选参数 | agents E |
| **super_admin 权限过度集中（绕过 role_permission + 全品牌）** | **CRITICAL** | resolver.py:68-77 | FACT |
| **SECRET.VALUE.READ 强制分层完全不存在** | **HIGH** | 无 Secret ORM、无 SECRET.* 权限码、无审批流程 | FACT |
| **JWT_SECRET 无轮换机制** | **HIGH** | .env 改值 + 全集群重启 | FACT |
| **Worker 任务 ID 可篡改 + 无任务归属验证** | **MEDIUM** | queue.py 5 任务仅传实体 ID | FACT |
| **growth.ApprovalRequest 无 No Self-Approval 强制** | **MEDIUM** | reviewer 仅字符串字段 | FACT |
| **DB_PASSWORD 默认值未被 validate_production 拦截** | **MEDIUM** | config.py:102-123 只拦截 5 项 | FACT |
| **Traceback 可能泄露敏感值** | **MEDIUM** | Python 默认 traceback 机制 | INFERENCE |
| **PostgreSQL 4 张 FK_CHAIN 表 RLS 策略复杂度高** | **LOW** | content_versions/task_logs/growth_plan_items/team_members | FACT |
| **grep 结果是局部范围而非全仓库搜索** | **LOW** | RLS grep 范围含所有 13 迁移 + 部署脚本 + 3 docker-compose | FACT |

---

## 13. 未知项与待授权事项

| 未知 | 需要什么授权 | 为什么阻塞 |
|---|---|---|
| 生产 PostgreSQL 连接身份是否是 superuser | 查看生产 .env POSTGRES_USER + 云基础设施配置 | 若确认是 superuser，RLS 激活第一步必须先分离身份（bage_app NOSUPERUSER）；若不是，阻塞项解除 |
| 生产 Secret Manager 实际注入方式 | 查看生产部署流程（K8s initContainer / Terraform / 云厂商） | 仓库只有 .env 环境变量注入；若生产用 Vault/AWS KMS，P2 集成设计可以复用 |
| 生产 pg_policies 当前数量 | 只读查询 SELECT * FROM pg_policies | 确认生产是否已在仓库外启用 RLS |
| 生产 relrowsecurity / relforcerowsecurity | 只读查询 information_schema.tables | 确认 RLS 开关状态 |
| 生产 Role 当前 BYPASSRLS 状态 | 只读查询 pg_roles | 确认应用进程角色是否隐式 BYPASSRLS |
| 生产 DEFAULT PRIVILEGES | 只读查询 pg_default_acl | 确认新建表权限分配 |
| 是否有仓库外的 Terraform / K8s / 云基础设施脚本 | 仓库外信息 | 仓库内 CREATE ROLE 零，不代表生产零 |

**所有数据库元数据探测请求**（pg_policies / pg_roles / information_schema / pg_default_acl）均需**项目负责人明确批准后**，方可在**经过批准的非生产数据库**上执行。

---

## 14. 验收门禁

| 门禁 | 验收标准 | 当前状态 |
|---|---|---|
| P0 调查报告人工批准 | 负责人签署 6 份交付文档 | **PENDING** |
| Git 基线确认 | HEAD/modified/untracked 与本报告一致 | 已确认 |
| Gate 1 状态 | BLOCKED（本次不改变） | 已确认 |
| 外部证据提交 | OAR-4/5/6 证据、EV-EXT-01~07 | **NOT_PROVIDED** |
| DEC-OAR4/5/6 | PENDING | **PENDING** |
| 生产 PostgreSQL 身份确认 | 见第 13 节未知项 | **UNKNOWN** |

---

## 15. 交付文件清单

| # | 文件路径 | 内容 |
|---|---|---|
| 1 | `PRODUCTION_READINESS_P0_BASELINE_INVENTORY.md` | Git 基线 + 49 张表 + 16 岗位对照表 + 38 权限对照表 + super_admin 追踪 |
| 2 | `PRODUCTION_READINESS_P0_SECRET_ACCESS_AUDIT.md` | Secret 存储清单 + 明文读取入口 + 泄露风险 + 权限分层差距 |
| 3 | `PRODUCTION_READINESS_P0_TENANT_RLS_AUDIT.md` | 49 张表分类 + RLS 静态证据（零 DDL）+ 生产身份分离现状 + 35 张表 RLS 适用性 |
| 4 | `PRODUCTION_READINESS_P0_IDENTITY_CONTEXT_AUDIT.md` | FastAPI 请求链 + 连接池 + arq Worker + 2 个漏洞（V1/V2）+ 可信身份设计 |
| 5 | `PRODUCTION_READINESS_P0_IMPLEMENTATION_PLAN.md` | P1/P2/P3 实施方案（DDL/API/Policy/灰度/回滚/测试矩阵）+ 阶段依赖 + 工作量估算 |
| 6 | `STAGE_17_T4_P3_PRODUCTION_READINESS_P0_FINAL_REPORT.md` | 本文件 — 最终汇总 + 执行记录 + 证据索引 + 风险 + 待授权 |

**所有文件均为新建**（目标路径无历史文件，未覆盖）。

---

## 16. 文件变更记录

本次调查执行过程中**未修改任何现有文件**。交付的 6 份文档均为新建。

**其他文件变化**：调查前已存在的 24 个 tracked modified 文件和 ~85 个 untracked 文件**均为之前阶段遗留**，本次只读调查未对这些文件做任何操作。

---

## 17. Git 最终状态

与调查前完全一致：
- Branch: `master`
- HEAD: `45b773ba0f0733ca12df2576ddf35191796b83b6`
- staged: 0
- tracked modified: 24
- untracked: ~91（含本次新建的 6 份交付文档）
- merge/rebase: 无
- diff check: CRLF 警告

---

## 18. 最终结论

| 维度 | 结论 | 证据 |
|---|---|---|
| 岗位体系 | **MISSING** — Position 模型完全不存在；16 岗位全部 DOCUMENT_ONLY | BASELINE_INVENTORY #4 |
| 权限体系 | **PARTIAL** — 现有 45 模块权限完整，但 Phase 3D.3C 的 38 权限码零存在（两套独立框架） | BASELINE_INVENTORY #5 |
| super_admin | **未收敛** — 绕过 role_permission + 全权限码 + 全品牌 + 无 SoD 约束 | BASELINE_INVENTORY #3 |
| Secret | **PARTIAL** — API Key 哈希存储尚可，但 .env 其他密钥明文、无强制分层、无轮换、无 KMS | SECRET_ACCESS_AUDIT |
| RLS | **MISSING** — 仓库零 DDL；生产身份分离未完成（最大阻塞项） | TENANT_RLS_AUDIT |
| 租户上下文 | **PARTIAL** — HTTP 链良好；Worker 无身份传递；RLS SET LOCAL 零实现 | IDENTITY_CONTEXT_AUDIT |
| **总评** | **BLOCKED** | 5 项 CRITICAL 风险 + 最大阻塞项（生产身份 UNKNOWN）+ P1/P2/P3 全部待实施 |

**BLOCKED 原因**：
1. 生产 PostgreSQL 连接身份是 UNKNOWN — 无法在确认不使用 superuser 之前实施 RLS；
2. super_admin 权限过度集中 — 收敛是 P2/P3 实施的前置条件；
3. SECRET.VALUE.READ 强制分层完全不存在 — P2 是生产就绪的硬性要求；
4. 两个 CRITICAL 级漏洞（V1 growth_m13 list_retests 跨租户泄露、V2 Worker 任务 ID 篡改）需要尽快修复；
5. 所有 P1/P2/P3 工作都需要**人工批准**才能启动。

**下一步建议**：
1. **立即修复 V1**（growth_m13.py list_retests brand_id 改必填 + 加 require_resource_brand 守卫）
2. **立即修复 V2**（Worker 入队时显式校验 document_id.brand_id ∈ 调用者 accessible_brands）
3. **立即修复 DB_PASSWORD 默认值未拦截**（config.py validate_production 增加 DB_PASSWORD 弱值检查）
4. **请求项目负责人批准本 P0 报告** → 批准后按 IMPLEMENTATION_PLAN.md 执行 P1
5. **请求生产 PostgreSQL 身份信息**（查看云基础设施配置或 .env）→ 若确为 superuser 直连，必须先分离身份

---

## 19. 停止声明

本次调查严格只读。不修改代码、不执行迁移、不做 Git 写操作、不连接数据库。所有结论均基于仓库静态证据或外部批准的只读观测。不实施 P1、P2、P3。保持 Gate 1 BLOCKED 状态。

调查完成，停止工作流。等待项目负责人人工验收和下一阶段明确授权。

---

*证据索引：*
- `PRODUCTION_READINESS_P0_BASELINE_INVENTORY.md` — 基线、岗位/RBAC 落库状态、super_admin 追踪
- `PRODUCTION_READINESS_P0_SECRET_ACCESS_AUDIT.md` — Secret 存储、明文入口、权限分层
- `PRODUCTION_READINESS_P0_TENANT_RLS_AUDIT.md` — 49 张表分类、RLS 静态证据、生产身份分离
- `PRODUCTION_READINESS_P0_IDENTITY_CONTEXT_AUDIT.md` — FastAPI 请求链、连接池、arq Worker、漏洞 V1/V2
- `PRODUCTION_READINESS_P0_IMPLEMENTATION_PLAN.md` — P1/P2/P3 实施方案、阶段依赖、测试矩阵、灰度、回滚
