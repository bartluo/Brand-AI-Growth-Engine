# Production Readiness P0 — P1/P2/P3 实施方案与阶段依赖

| 项 | 值 |
|---|---|
| 前置证据 | BASELINE_INVENTORY / SECRET_ACCESS_AUDIT / TENANT_RLS_AUDIT / IDENTITY_CONTEXT_AUDIT |
| 实施范围 | P1 岗位/RBAC 落库 → P2 Secret 权限分层 → P3 RLS 激活 |
| 本阶段 | **只读设计，不实施** |

---

## 0. 阶段依赖关系

```
                    ┌───────────────────────────┐
                    │   P1: 岗位体系与 RBAC       │
                    │   数据模型落库               │
                    │   （16岗位+38权限+SoD+生命周期）│
                    └───────────┬───────────────┘
                                │ 依赖 P1 定义的权限码
                                ▼
                    ┌───────────────────────────┐
                    │   P2: Secret 权限分层        │
                    │   （Secret 模型+METADATA/   │
                    │    VALUE 分离+轮换+撤销+审批） │
                    └───────────┬───────────────┘
                                │ 依赖 P1 收敛 super_admin
                                ▼
                    ┌───────────────────────────┐
                    │   P3: RLS 激活               │
                    │   （身份分离+SET LOCAL+     │
                    │    CREATE POLICY+FORCE RLS） │
                    └───────────────────────────┘

并行可设计：
  P1 权限码定义  ←→  P2 Secret 模型  ←→  P3 RLS Policy
  （三者都是数据模型定义，可并行设计，但串行实施）
```

### 0.1 进入条件

| 阶段 | 进入条件 | 证据 |
|---|---|---|
| **P1** | 人工批准本 P0 调查报告；Gate 1 仍为 BLOCKED（不影响）；无生产环境变更约束 | 项目治理基线 |
| **P2** | P1 完成 38 权限码落库 + SECRET.* 权限定义 + super_admin 收敛 | BASELINE_INVENTORY #5 |
| **P3** | P1 完成（身份分离依赖 DB.ROLE/ACL.MANAGE 权限）；P2 完成（Secret 轮换支持身份轮换）；**生产环境身份设计批准** | TENANT_RLS_AUDIT #3 |

### 0.2 退出条件

| 阶段 | 退出条件 |
|---|---|
| **P1** | 16 岗位 Position 表落库（POSITION_DEFINED 状态）+ 38 权限 Permission 表落库（NOT_GRANTED）+ Role 收敛 + super_admin 降为紧急安全网 |
| **P2** | Secret ORM 模型落库 + SECRET.METADATA.READ / SECRET.VALUE.READ 强制分层 API + 轮换/撤销 API + 审计钩子 |
| **P3** | 生产身份分离（应用账号 NOSUPERUSER NOCREATEDB NOCREATEROLE）+ 35 张表 ENABLE ROW LEVEL SECURITY + FORCE ROW LEVEL SECURITY + Policy 覆盖 |

---

## 1. P1：岗位体系与 RBAC 数据模型落库

### 1.1 需要新增的数据表

| 表名 | 说明 | 文件 | 前置 |
|---|---|---|---|
| `positions` | 岗位目录（16 岗位） | alembic 0014+ | 无 |
| `position_assignments` | 岗位人员分配（含状态机） | alembic 0014+ | positions 表 |
| `position_role_mappings` | 岗位→现有系统角色映射 | alembic 0014+ | positions + roles |
| `high_risk_requests` | HIGH_RISK 四阶段 SoD 请求 | alembic 0014+ | positions + users |
| `high_risk_request_stages` | 四阶段状态（REQUEST/APPROVE/EXECUTE/VERIFY） | alembic 0014+ | high_risk_requests |
| `sod_conflicts` | SoD 冲突检测结果 | alembic 0014+ | 同上 |
| `permissions` 扩展 | 新增 38 个权限码（覆盖现有 + 新分类） | alembic 0014+ | permissions 表已存在 |

### 1.2 已存在且可复用的数据表

| 表 | 复用方式 | 证据 |
|---|---|---|
| `roles`（6 系统角色） | 保留不删除；Position 与 Role 建立映射（position_role_mappings） | rbac.py:56-66 |
| `permissions`（45 权限码） | **扩展** + 新增 Phase 3D.3C 38 权限码；旧权限保留向后兼容 | 0011 seed 31 + 0012 seed 14 = 45 |
| `users` / `organizations` / `teams` | 复用；Position 关联到 User（position_assignments.user_id） | rbac.py |
| `role_permissions` | 扩展；岗位映射角色后复用权限绑定 | rbac.py:79-86 |
| `audit_logs` | 扩展；SoD 四阶段审计字段 | billing.py |

### 1.3 16 岗位落库方案（全部 POSITION_DEFINED，不分配人员）

```sql
-- positions 表种子数据（幂等）
INSERT INTO positions (code, name, category, status, description) VALUES
-- 管理岗位
('ORG-00', '总经理', 'MANAGEMENT', 'POSITION_DEFINED', '组织最高决策岗'),
('ORG-01', '项目负责人', 'MANAGEMENT', 'POSITION_DEFINED', '项目交付总负责'),
('ORG-02', '运营负责人', 'MANAGEMENT', 'POSITION_DEFINED', '日常运营总负责'),
('ORG-03', '数据库负责人(DBO)', 'MANAGEMENT', 'POSITION_DEFINED', '数据库安全与运维'),
('ORG-04', '安全负责人', 'MANAGEMENT', 'POSITION_DEFINED', '安全治理总负责'),
-- 独立治理岗位
('GOV-01', '独立复核与监督负责人', 'GOVERNANCE', 'POSITION_DEFINED', '独立复核监督职责'),
('GOV-02', '独立授权审批负责人', 'GOVERNANCE', 'POSITION_DEFINED', '独立授权审批职责'),
('GOV-03', '独立执行验证负责人', 'GOVERNANCE', 'POSITION_DEFINED', '独立执行验证职责'),
-- 系统管理岗位
('SYS-01', '系统管理员', 'SYSTEM', 'POSITION_DEFINED', '基础设施运维'),
('SYS-02', '用户与组织管理员', 'SYSTEM', 'POSITION_DEFINED', '用户/组织/角色/岗位管理'),
('SYS-03', '系统审计人员', 'SYSTEM', 'POSITION_DEFINED', '系统级审计'),
('SYS-04', '自动化服务账户管理员', 'SYSTEM', 'POSITION_DEFINED', '自动化服务账户管理'),
-- 业务操作岗位
('BIZ-01', '业务负责人', 'BUSINESS', 'POSITION_DEFINED', '业务线总负责'),
('BIZ-02', '业务操作人员', 'BUSINESS', 'POSITION_DEFINED', '日常业务操作'),
('BIZ-03', '只读查看人员', 'BUSINESS', 'POSITION_DEFINED', '只读查看'),
('BIZ-04', '外部协作人员', 'BUSINESS', 'POSITION_DEFINED', '外部协作角色')
ON CONFLICT (code) DO NOTHING;
```

### 1.4 38 权限落库方案（NOT_GRANTED）

```sql
-- 方案：扩展现有 permissions 表（code 已 UNIQUE，新增用 ON CONFLICT DO NOTHING）
-- Phase 3D.3C 定义的 38 权限，按现有 code 前缀对齐
INSERT INTO permissions (code, category, name, is_system) VALUES
-- A. 组织管理（7）
('ORG.VIEW', 'org', '查看组织', true),
('ORG.MANAGE', 'org', '管理组织', true),
('ORG.POLICY.APPROVE', 'org', '批准组织策略', true),
('POSITION.CREATE', 'org', '创建岗位', true),
('POSITION.UPDATE', 'org', '更新岗位', true),
('POSITION.ASSIGN', 'org', '分配岗位', true),
('POSITION.REVOKE', 'org', '撤销岗位', true),
-- B. 用户与身份（7）
('IDENTITY.VIEW', 'identity', '查看用户身份', true),
('IDENTITY.CREATE', 'identity', '创建用户身份', true),
('IDENTITY.UPDATE', 'identity', '更新用户身份', true),
('IDENTITY.DISABLE', 'identity', '禁用用户身份', true),
('MEMBERSHIP.MANAGE', 'identity', '管理成员关系', true),
('ROLE.ASSIGN', 'identity', '分配系统角色', true),
('ROLE.REVOKE', 'identity', '撤销系统角色', true),
-- C. 业务权限（6）
('BUSINESS.VIEW', 'business', '查看业务数据', true),
('BUSINESS.CREATE', 'business', '创建业务内容', true),
('BUSINESS.UPDATE', 'business', '更新业务内容', true),
('BUSINESS.DELETE', 'business', '删除业务内容', true),
('BUSINESS.APPROVE', 'business', '审批业务内容', true),
('BUSINESS.EXPORT', 'business', '导出业务数据', true),
-- D. 数据库权限（8）
('DB.METADATA.READ', 'db', '查看数据库元数据', true),
('DB.DATA.READ', 'db', '读取业务数据（原始查询）', true),
('DB.DATA.WRITE', 'db', '写入业务数据（直接操作）', true),
('DB.MIGRATION.EXECUTE', 'db', '执行数据库迁移', true),
('DB.BACKUP.EXECUTE', 'db', '执行数据库备份', true),
('DB.RESTORE.EXECUTE', 'db', '执行数据库恢复', true),
('DB.ROLE.MANAGE', 'db', '管理数据库角色与权限（极高风险）', true),
('DB.ACL.MANAGE', 'db', '管理数据库访问控制（极高风险）', true),
-- E. 安全权限（8）
('SECURITY.POLICY.VIEW', 'security', '查看安全策略', true),
('SECURITY.POLICY.MANAGE', 'security', '管理安全策略', true),
('SECRET.METADATA.READ', 'security', '查看 Secret 元数据', true),
('SECRET.VALUE.READ', 'security', '查看 Secret 明文（极高风险）', true),
('SECRET.ROTATE', 'security', '轮换 Secret', true),
('SECRET.REVOKE', 'security', '紧急撤销 Secret', true),
('SECURITY.AUDIT.READ', 'security', '查看安全审计日志', true),
('SECURITY.INCIDENT.MANAGE', 'security', '管理安全事件', true),
-- F. 审计与监督（6）
('AUDIT.RECORD.READ', 'audit', '查看审计记录', true),
('AUDIT.EVIDENCE.READ', 'audit', '查看审计证据', true),
('AUDIT.REVIEW.CREATE', 'audit', '创建审计复核', true),
('AUDIT.FINDING.CREATE', 'audit', '创建审计发现', true),
('AUDIT.REMEDIATION.REVIEW', 'audit', '审计整改复核', true),
('AUDIT.REPORT.APPROVE', 'audit', '批准审计报告', true),
-- G. 高风险授权（5）
('HIGH_RISK.REQUEST', 'high_risk', '发起高风险操作请求', true),
('HIGH_RISK.APPROVE', 'high_risk', '独立审批高风险请求', true),
('HIGH_RISK.EXECUTE', 'high_risk', '执行高风险操作', true),
('HIGH_RISK.VERIFY', 'high_risk', '独立验证高风险执行', true),
('HIGH_RISK.REVOKE', 'high_risk', '撤销已授权操作', true)
ON CONFLICT (code) DO NOTHING;
```

**注意**：旧权限码（brand.view / content.edit 等 45 个）**全部保留**，不删除、不重命名。新旧两套体系在 Role-Permission 层共存（旧 API 用旧权限，新治理机制用新权限）。

### 1.5 Role 收敛（关键）

| 现状 | 目标 | 证据 |
|---|---|---|
| super_admin = 绕过 role_permission + 全部权限码 + 全部品牌 | 收敛为"紧急安全网"：默认禁用；仅 GOV-02 + ORG-00 联合授权可临时启用（有效期 ≤ 15 分钟） | Phase 3D.3C；resolver.py:68-77 |
| org_admin = 全权限 | 收敛为"组织日常管理员"：**不包含** SECRET.VALUE.READ / DB.* / HIGH_RISK.* | 同上 |
| brand_manager 等 | 保持现状（现有业务权限覆盖足够） | 同上 |

**收敛实施步骤**：
1. 数据库层：role_permissions 表中删除 super_admin 关联的所有 permission_code
2. Resolver 层：super_admin 不再全量 SELECT * FROM permissions，改为**空权限集**；仅当用户同时满足"is_super_admin=True" + "有有效临时授权令牌"时才放行
3. 新增表：`super_admin_emergency_grants`（有效期/授权人/审计）

### 1.6 No Self-Approval 强制机制

```python
# 必须在 require_role / require_permission 之后，Service 层之前插入
def enforce_no_self_approval(ctx: AuthContext, approver_id: UUID, requester_id: UUID):
    if approver_id == requester_id and ctx.is_super_admin:
        raise HTTPException(403, "No Self-Approval: super_admin 不能批准自己的请求")
```

**覆盖范围**：所有 HIGH_RISK.APPROVE / SECRET.VALUE.READ / DB.ROLE.MANAGE / DB.ACL.MANAGE 路由。

### 1.7 SoD 数据模型与检查逻辑

```python
# 5 类 SoD 硬约束
SOD_CONFLICTS = [
    # GOV-02 ≠ GOV-03：审批人≠验证人
    ("GOV-02", "GOV-03"),
    # DB.ROLE.MANAGE ≠ DB.ACL.MANAGE
    ("DB.ROLE.MANAGE", "DB.ACL.MANAGE"),
    # 高风险四阶段各角色分离
    ("HIGH_RISK.REQUEST", "HIGH_RISK.APPROVE"),
    ("HIGH_RISK.APPROVE", "HIGH_RISK.EXECUTE"),
    ("HIGH_RISK.EXECUTE", "HIGH_RISK.VERIFY"),
]
```

### 1.8 P1 测试矩阵

| # | 测试项 | 类型 | 覆盖 |
|---|---|---|---|
| T1 | 16 岗位全部落库（POSITION_DEFINED） | unit | 种子数据幂等性 |
| T2 | 38 权限全部落库（NOT_GRANTED） | unit | 种子数据幂等性 |
| T3 | super_admin 收敛后权限集为空 | integration | Resolver 行为 |
| T4 | super_admin 临时授权 15 分钟后失效 | integration | expires_at 校验 |
| T5 | No Self-Approval 拦截 | integration | Service 层 |
| T6 | SoD 冲突检测 5 类全命中 | unit | SoD 逻辑 |
| T7 | 旧 45 权限不受影响 | regression | 现有 API 测试 |
| T8 | 旧 Role-Permission 绑定不变 | regression | 现有 auth 测试 |
| T9 | 现有 23 个 router 守卫不变 | regression | 现有接口测试 |
| T10 | growth.ApprovalRequest 升级为四阶段 SoD | integration | HIGH_RISK.* 流程 |

### 1.9 回滚策略

| 场景 | 回滚方式 |
|---|---|
| 新增表有数据问题 | DROP TABLE 或 ALTER ... RENAME TO |
| 种子数据幂等性失败 | 清理后 ON CONFLICT DO NOTHING 重跑 |
| super_admin 收敛导致系统无法运行 | 紧急授予 super_admin 临时授权 + 恢复 role_permissions 关联 |
| 旧权限 API 报错 | 确认新旧权限码映射；保持旧 45 权限不删除 |

---

## 2. P2：Secret 权限分层

### 2.1 当前 Secret 存储架构

| Secret 类型 | 存储方式 | 加密 | 读取方式 | 证据 |
|---|---|---|---|---|
| JWT_SECRET | .env → pydantic-settings 进程内明文 | ❌ 无 | settings.jwt_secret 属性 | config.py:83 |
| DB_PASSWORD | .env → 同上 | ❌ 无 | settings.database_url 属性 | config.py:29 |
| LLM_API_KEY | .env → 同上 | ❌ 无 | settings.llm_api_key 属性 | config.py:50 |
| EMBEDDING_API_KEY | .env → 同上 | ❌ 无 | settings.embedding_api_key 属性 | config.py:45 |
| REDIS_URL | .env → 同上 | ❌ 可能含密码 | settings.redis_url 属性 | config.py:34 |
| API_KEYS 静态列表 | .env → 同上 | ❌ 无 | settings.valid_api_keys 属性 | config.py:68 |
| API Key（数据库型） | api_keys 表 key_hash SHA-256 | ✅ 不可逆哈希 | authenticate() 时 db 查 | api_key_service.py:29-30 |
| 用户密码 | users 表 hashed_password bcrypt | ✅ | authenticate() 时验 | password.py |

### 2.2 所有明文读取入口

| 函数/属性 | 类型 | 位置 | 调用方 | 证据 |
|---|---|---|---|---|
| `settings.jwt_secret` | config 属性 | jwt.py:39,51,60 | JWT 签发/验签 | FACT |
| `settings.database_url` | config property | session.py:17 | DB 连接 | FACT |
| `settings.redis_url` | config 属性 | queue.py:20 | Redis 连接 | FACT |
| `settings.llm_api_key` | config 属性 | openai_compatible.py:60 | LLM 调用 header | FACT |
| `settings.embedding_api_key` | config 属性 | embedding/openai_compatible.py | Embedding header | FACT |
| `settings.valid_api_keys` | config 属性 | api_key_service.py:172-176 | 静态 API Key 认证 | FACT |
| `api_key_service.create_api_key()` | Service 函数 | api_key_service.py:86-104 | 返回一次明文 | FACT |

### 2.3 API 和 Service 改造范围

#### 2.3.1 Secret ORM 模型（需新建）

```python
class Secret(Base):
    __tablename__ = "secrets"

    id: Mapped[UUID]
    brand_id: Mapped[UUID]                      # 租户归属
    category: Mapped[str]                       # jwt / db_password / llm_api_key / embedding_api_key / redis_url / api_key_static
    name: Mapped[str]                           # 友好名称（如 "生产 LLM API Key"）
    description: Mapped[str | None]             # 元数据描述
    encrypted_value: Mapped[bytes]              # AES-256-GCM 加密后的密文
    encryption_key_id: Mapped[str]              # KMS 主密钥标识
    rotation_policy_days: Mapped[int | None]    # 轮换周期建议
    status: Mapped[str] = MappedColumn(Enum)    # ACTIVE / ROTATED / REVOKED
    revoked_at: Mapped[DateTime | None]
    revoked_by: Mapped[UUID | None]
    created_at / updated_at                     # 时间戳
```

#### 2.3.2 权限编码强制分层

| 权限码 | 类型 | 覆盖范围 | 审批要求 | 审计 | 证据 |
|---|---|---|---|---|---|
| **SECRET.METADATA.READ** | 常规 | 列表/详情/状态 | 可常规授予 | ✅ audit_logs | **PARTIAL（需 P1 先落库）** |
| **SECRET.VALUE.READ** | 极高风险 | 明文解密 | **HIGH_RISK 四阶段强制** | ✅ 独立审计 + 记录 user_id / brand_id / secret_id / access_ip | **DOCUMENT_ONLY** |
| **SECRET.ROTATE** | 高风险 | 原地轮换 | **HIGH_RISK.APPROVE + HIGH_RISK.EXECUTE 分离** | ✅ 独立审计 | **DOCUMENT_ONLY** |
| **SECRET.REVOKE** | 高风险 | 紧急撤销 | **HIGH_RISK.APPROVE + HIGH_RISK.EXECUTE** | ✅ 独立审计 | **DOCUMENT_ONLY** |

#### 2.3.3 核心 API 设计

| API | 方法 | 权限 | 说明 |
|---|---|---|---|
| `GET /api/v1/secrets` | 列表 | SECRET.METADATA.READ | 返回元数据（不含密文） |
| `GET /api/v1/secrets/{id}` | 详情 | SECRET.METADATA.READ | 返回元数据 |
| `GET /api/v1/secrets/{id}/value` | 读明文 | **SECRET.VALUE.READ + HIGH_RISK.APPROVE** | 强制时间绑定（返回 15 分钟有效的一次性访问令牌） |
| `POST /api/v1/secrets/{id}/rotate` | 轮换 | SECRET.ROTATE + HIGH_RISK 四阶段 | 原子化旧值保存（encrypted_old）+ 新值设置 |
| `POST /api/v1/secrets/{id}/revoke` | 撤销 | SECRET.REVOKE + HIGH_RISK | 立即置 revoked + 审计 |
| `POST /api/v1/secrets/{id}/restore-from-env` | 导入 .env 中的密钥 | SECRET.ROTATE + HIGH_RISK | 迁移现有 .env 密钥到 secrets 表 |

#### 2.3.4 旧接口兼容策略

| 现有读取入口 | 改造方式 | 兼容期 | 证据 |
|---|---|---|---|
| `settings.jwt_secret` | config.py 改为从 secrets 表读取 + SECRET.VALUE.READ 检查 + 时间绑定令牌 | 双轨期（.env + DB）1 个月 | jwt.py 三处使用 |
| `settings.database_url` | 同上（但 JWT SECRET 优先级更高 —— 应用先启动、DB 后连） | 同上 | session.py |
| `settings.llm_api_key` | 同上 | 同上 | openai_compatible.py |
| `settings.embedding_api_key` | 同上 | 同上 | embedding |
| `settings.valid_api_keys` | 迁移到 secrets 表 category=api_key_static | 同上 | api_key_service.py |
| api_key_service.create_api_key() | 保持现状（已有哈希存储） | 无需改造 | api_key_service.py |

### 2.4 加密设计

| 项 | 方案 | 理由 |
|---|---|---|
| 主加密算法 | AES-256-GCM（带认证标签，防篡改） | 行业标准，内置完整性验证 |
| 主密钥来源 | **HashiCorp Vault / AWS KMS / Azure Key Vault**（外部 KMS） | 主密钥不能在 .env 或数据库明文存储 |
| 备份方案 | 若 KMS 不可用（本地开发），用 `FERNET`（AES-128-CBC + HMAC）+ .env 中的 `SECRET_ENCRYPTION_KEY` | 仅用于本地开发；生产必须接 KMS |
| 盐 | 每条记录生成唯一 IV（12 字节） + 主密钥派生 | 防止相同值密文相同 |

### 2.5 审计与撤销机制

| 项 | 设计 | 证据 |
|---|---|---|
| 审计钩子 | SecretRepository 所有写操作自动记录 audit_logs + 独立 `secret_access_logs` 表（明文读取专用） | audit_logs 现有可扩展 |
| SECRET.VALUE.READ 时间绑定 | 一次性访问令牌有效期 15 分钟；令牌内包含 user_id / brand_id / secret_id / issued_at / expires_at；过期后令牌即使被截获也无法解密 | 设计 |
| 撤销 | `secrets.status='REVOKED'` + Worker 定期清理已撤销的密钥引用 | api_keys.py 有 revoked_at 设计可复用 |
| 紧急撤销 | 撤销后**立即从 secrets 表返回 revoked**（应用层每次读取检查 status）；配合 Worker 重新加载（缓存秒级失效） | 同上 |

### 2.6 旧接口兼容策略（不破坏现有功能）

```
兼容期 1 个月：
  应用启动 → config.py 先读 .env 校验完整性 → 再读 secrets 表
  如果 secrets 表有记录 → 以 DB 为准（覆盖 .env）
  如果 secrets 表无记录 → 回退 .env 值（向后兼容）

迁移步骤：
  Step 1：先执行 "restore-from-env" 把现有 .env 密钥导入 secrets 表
  Step 2：强制 SECRET.VALUE.READ 检查
  Step 3：config.py 只从 secrets 表读取
  Step 4：.env 清空密钥值（仅保留开关标志）
```

### 2.7 P2 测试矩阵

| # | 测试项 | 类型 |
|---|---|---|
| T1 | AES-256-GCM 加密/解密正常 | unit |
| T2 | 同值不同密文（唯一 IV） | unit |
| T3 | 篡改密文 → 解密失败 | unit |
| T4 | SECRET.METADATA.READ vs SECRET.VALUE.READ 强制分层 | integration |
| T5 | SECRET.VALUE.READ 必须经过 HIGH_RISK 四阶段 | integration |
| T6 | SECRET.VALUE.READ 一次性令牌 15 分钟过期 | integration |
| T7 | 已撤销的 secret 无法读取明文 | integration |
| T8 | 轮换原子化（旧值保存 + 新值生效 + 中间无空窗） | integration |
| T9 | 审计钩子完整记录每次明文读取 | integration |
| T10 | .env 回退机制（secrets 表为空时） | regression |
| T11 | 现有 jwt.py / session.py / openai_compatible.py 改造后正常运行 | regression |
| T12 | traceback 中不泄露明文 | unit |
| T13 | audit_logs 对 query 参数脱敏扩展覆盖 secrets | unit |

### 2.8 P2 回滚策略

| 场景 | 回滚方式 |
|---|---|
| secrets 表有数据问题 | DROP TABLE 或 ALTER ... RENAME TO |
| 加密算法有问题 | 切换回兼容期 .env 优先 |
| 权限检查太严导致系统无法运行 | 紧急授予 SECRET.VALUE.READ 临时授权 |
| KMS 不可用导致无法读取 | 紧急切换 Fernet（.env 加密）或回退 .env 明文 |

---

## 3. P3：RLS 激活

### 3.1 全部适用数据表

| 分类 | 表数 | 具体 |
|---|---|---|
| TENANT_SCOPED | 35 | products / brand_facts / ai_test_runs / ai_test_results / citations / content_topics / content_assets / content_strategies / content_clusters / content_gaps / content_platform_versions / content_performance / authority_sources / source_checks / competitors / competitor_snapshots / growth_tasks / agent_runs / approval_requests / growth_diagnoses / growth_strategies / growth_plans / growth_plan_items / growth_retests / growth_health_scores / knowledge_documents / knowledge_chunks / website_audits / website_audit_pages / teams / user_org_members / user_brand_permissions / api_keys / brand_plan_quotas |
| FK_CHAIN | 3 | content_versions / task_logs / growth_plan_items |
| AUDIT_ONLY | 3 | ai_call_logs / cost_budgets / audit_logs |
| TENANT_ROOT | 2 | organizations / brands |
| **必须激活总计** | **43** |  |
| 不激活 | 6 | ai_platforms / plans / roles / permissions / role_permissions / (RBAC 中间表) |
| SYSTEM_INTERNAL | 1 | users（不激活 RLS，改应用层过滤） |

### 3.2 租户归属缺失表补齐方案

**不存在** — 所有业务表都已有 NOT NULL brand_id。4 张 FK_CHAIN 表无直接 brand_id，但可通过 JOIN 父表实现隔离。

**可选优化**（非必需）：为 FK_CHAIN 表迁移加冗余 brand_id 列

```sql
-- 示例：content_versions 加冗余 brand_id
ALTER TABLE content_versions ADD COLUMN brand_id UUID;
UPDATE content_versions cv SET brand_id = (SELECT a.brand_id FROM content_assets a WHERE a.id = cv.asset_id);
ALTER TABLE content_versions ALTER COLUMN brand_id SET NOT NULL;
CREATE INDEX idx_content_versions_brand_id ON content_versions (brand_id);
```

### 3.3 RLS Policy 设计

#### 3.3.1 前置条件：PostgreSQL 函数

```sql
-- Step 1: 创建应用辅助函数
CREATE OR REPLACE FUNCTION current_app_user_id() RETURNS UUID AS $$
BEGIN
    RETURN NULLIF(current_setting('app.user_id', true), '')::UUID;
EXCEPTION WHEN OTHERS THEN RETURN NULL;
END;
$$ LANGUAGE plpgsql STABLE SECURITY DEFINER;

CREATE OR REPLACE FUNCTION current_app_role_code() RETURNS TEXT AS $$
BEGIN
    RETURN NULLIF(current_setting('app.role_code', true), '');
END;
$$ LANGUAGE plpgsql STABLE SECURITY DEFINER;

CREATE OR REPLACE FUNCTION current_app_accessible_brands() RETURNS UUID[] AS $$
BEGIN
    RETURN string_to_array(NULLIF(current_setting('app.accessible_brands', true), ''), ',')::UUID[];
EXCEPTION WHEN OTHERS THEN RETURN ARRAY[]::UUID[];
END;
$$ LANGUAGE plpgsql STABLE SECURITY DEFINER;
```

#### 3.3.2 通用 Policy 模式

```sql
-- Step 2: 应用层 SET LOCAL（每个事务开始前执行）
SET ROLE bage_app;  -- 切换到无 BYPASSRLS 的应用身份
SET LOCAL app.user_id = 'xxx';
SET LOCAL app.role_code = 'brand_manager';
SET LOCAL app.accessible_brands = '{brand_uuid_1, brand_uuid_2}';

-- Step 3: RLS Policy
CREATE POLICY tenant_isolation ON products
  FOR ALL
  USING (brand_id = ANY(current_app_accessible_brands()))
  WITH CHECK (brand_id = ANY(current_app_accessible_brands()));
ALTER TABLE products ENABLE ROW LEVEL SECURITY;

-- FK_CHAIN 表示例（content_versions）
CREATE POLICY tenant_isolation ON content_versions
  FOR ALL
  USING (asset_id IN (SELECT id FROM content_assets WHERE brand_id = ANY(current_app_accessible_brands())))
  WITH CHECK (asset_id IN (SELECT id FROM content_assets WHERE brand_id = ANY(current_app_accessible_brands())));
ALTER TABLE content_versions ENABLE ROW LEVEL SECURITY;

-- 审计日志表（允许系统级行）
CREATE POLICY audit_isolation ON audit_logs
  FOR ALL
  USING (org_id IN (SELECT org_id FROM user_org_members WHERE user_id = current_app_user_id())
         OR org_id IS NULL)  -- 允许系统级行
  WITH CHECK (org_id IS NOT NULL OR auth_type = 'system');
ALTER TABLE audit_logs ENABLE ROW LEVEL SECURITY;
```

#### 3.3.3 FORCE RLS 适用范围

| 范围 | 启用 FORCE RLS？ | 原因 |
|---|---|---|
| 应用身份（bage_app） | ✅ 是 | 防止应用层 super_user 绕过 |
| 迁移身份（bage_owner） | ❌ 否 | 迁移需要全量权限执行 DDL |
| 审计身份（bage_audit） | ❌ 否 | 审计只读全表 |
| superuser（bage） | ❌ 不需要（隐式 BYPASSRLS） | 设计上不用于应用连接 |

**注意**：PostgreSQL FORCE ROW LEVEL SECURITY 对表所有者不生效。若表 owner 是应用身份，FORCE RLS 会被绕过。必须**将表 owner 设为迁移身份（bage_owner）**，应用身份（bage_app）仅通过 SELECT/INSERT/UPDATE/DELETE 权限访问。

### 3.4 应用、迁移、审计身份分离方案

```sql
-- === 迁移身份 ===
CREATE ROLE bage_owner NOSUPERUSER NOCREATEROLE NOCREATEDB LOGIN PASSWORD '...';
-- 此角色拥有所有表的所有权；在迁移时使用；**不用于应用运行**

-- === 应用身份 ===
CREATE ROLE bage_app NOSUPERUSER NOCREATEROLE NOCREATEDB LOGIN PASSWORD '...';
GRANT CONNECT ON DATABASE bage TO bage_app;
GRANT USAGE ON SCHEMA public TO bage_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO bage_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO bage_app;
ALTER DEFAULT PRIVILEGES FOR ROLE bage_owner IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO bage_app;
ALTER DEFAULT PRIVILEGES FOR ROLE bage_owner IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO bage_app;
-- bage_app **无 BYPASSRLS**（NOSUPERUSER 默认不带 BYPASSRLS）

-- === 审计身份 ===
CREATE ROLE bage_audit NOSUPERUSER NOCREATEROLE NOCREATEDB LOGIN PASSWORD '...';
GRANT CONNECT ON DATABASE bage TO bage_audit;
GRANT USAGE ON SCHEMA public TO bage_audit;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO bage_audit;
-- bage_audit **不启用 RLS 策略**（只读全表审计）
-- 或者如果要审计也隔离：在 audit_logs_policy 里对 bage_audit 加特殊条件
```

### 3.5 连接池事务上下文方案

| 层 | 改造 | 证据 |
|---|---|---|
| `db/session.py` | `get_db()` yield 前：SET ROLE + SET LOCAL；finally 块：rollback（确保事务结束 SET LOCAL 失效） | 现有 try/finally 模式可复用 |
| `workers/main.py` | 任务执行前：SET ROLE + SET LOCAL（从任务参数携带的 brand_id） | queue.py 需改 |
| `config.py` | database_url 切换到应用身份（bage_app）；迁移脚本切换到迁移身份（bage_owner） | 需 .env 加 DB_APP_URL / DB_MIGRATION_URL |
| **SET LOCAL 重置** | **每个事务结束后自动失效**（PostgreSQL 行为）；不需要显式重置 | PostgreSQL 文档 |

### 3.6 Worker 上下文方案

```python
# queue.py 任务入队（携带完整上下文）
async def run_growth_agent(ctx: dict, run_id: str):
    brand = db.get(AgentRun, run_id)
    return arq.enqueue_job("run_growth_agent_worker", {
        "run_id": str(run_id),
        "brand_id": str(brand.brand_id),
        "user_id": str(ctx["user_id"]),
        "org_id": str(ctx["org_id"]),
        "role_code": ctx["role_code"],
        "is_super_admin": ctx["is_super_admin"],
        "is_system_task": False,
    })

# workers/main.py 任务执行（恢复上下文 + RLS）
async def run_growth_agent_worker(ctx, run_id, brand_id, user_id, org_id, role_code, is_super_admin, is_system_task):
    with SessionLocal() as db:
        db.execute(text("SET ROLE bage_app"))
        db.execute(text(f"SET LOCAL app.user_id = '{user_id}'"))
        db.execute(text(f"SET LOCAL app.role_code = '{role_code}'"))
        db.execute(text(f"SET LOCAL app.accessible_brands = '{{{brand_id}}}'"))
        # 业务逻辑（RLS 自动隔离）
        db.commit()  # commit 后 SET LOCAL 仍然在本事务内有效（如果后面还有查询...）
        # 注意：每个新事务都要重新 SET LOCAL！
```

### 3.7 跨租户攻击测试矩阵

| # | 测试场景 | 预期结果 |
|---|---|---|
| X1 | user_a 查询 product WHERE brand_id = user_b_brand | **返回空** |
| X2 | user_a 试图 INSERT product (brand_id = user_b_brand) | **INSERT 被 RLS WITH CHECK 拒绝** |
| X3 | user_a UPDATE product SET brand_id = user_b_brand | **被 WITH CHECK 拒绝** |
| X4 | user_a DELETE 他人 product | **被 USING 拒绝** |
| X5 | super_admin（收敛后）无 SET LOCAL 时查询所有表 | **返回空**（收敛后无默认全权限） |
| X6 | 应用进程用 bage_app（无 BYPASSRLS）查询 | **RLS 正常生效** |
| X7 | 应用进程意外升级到 superuser（bage）查询 | **所有表可见**（superuser 天然 BYPASSRLS） —— 必须在 config.py 启动校验拦截 |
| X8 | 连接池连接复用（跨请求残留 app.accessible_brands） | **无风险**：SET LOCAL 是事务级，不是连接级；rollback 后自动清空 |
| X9 | Worker 任务参数 ID 篡改（伪造其他 brand document_id） | **RLS 自动隔离**（Worker 入队时会验证 document.brand_id ∈ 调用者 accessible_brands） |
| X10 | FK_CHAIN 表（content_versions）跨租户 JOIN | **RLS 子查询 USING 检查** |

### 3.8 灰度策略

| 阶段 | 动作 | 范围 | 验证 | 回滚 |
|---|---|---|---|---|
| **灰度 0** | 生产身份分离（bage_owner / bage_app / bage_audit） + DEFAULT PRIVILEGES | 仅创建角色；不改应用配置 | 验证角色权限正确 | 删角色 |
| **灰度 1** | 应用进程切换到 bage_app 连接 | config.py → DB_APP_URL | 所有 API 正常 + 审计日志记录 SET ROLE 正确 | 切回原 DB_URL |
| **灰度 2** | 单表 RLS：brand_plan_quotas（结构最简单） | 1 张表 | X1-X10 全套攻击测试 | DROP POLICY + ALTER TABLE DISABLE RLS |
| **灰度 3** | 业务核心表：products / brand_facts / content_topics | ~10 张表 | 同上 + 冒烟测试 | 同上 |
| **灰度 4** | 剩余业务表 + FK_CHAIN | 全部 43 张表 | 同上 | 同上 |
| **灰度 5** | FORCE RLS 对所有应用身份生效 | ALTER TABLE ... FORCE ROW LEVEL SECURITY | 应用身份无 BYPASSRLS 完全生效 | 去掉 FORCE |

### 3.9 回滚方案

| 场景 | 回滚方式 |
|---|---|
| 身份分离后应用无法连接 | 临时 GRANT 回原超级用户权限；紧急排查 |
| 单表 RLS 导致权限异常 | DROP POLICY + ALTER TABLE DISABLE RLS（立即恢复旧行为） |
| 批量 RLS 导致大面积故障 | pg_restore 恢复 schema（迁移 0014 回滚）；紧急时切换应用身份回 bage（重新 BYPASSRLS） |
| SET LOCAL 实现错误 | Worker/HTTP 层回退到"不带 SET LOCAL 的旧逻辑"；RLS 仍然生效但隔离空（所以必须先修 SET LOCAL 才能激活 RLS） |

---

## 4. 三阶段实施顺序与依赖图（详细）

```
Phase 0（并行设计）：
  ┌─ P1: 16 岗位 + 38 权限 + Role 收敛设计 ─┐
  ├─ P2: Secret 模型 + 加密 + SECRET.* 权限设计 ─┤
  └─ P3: PostgreSQL 身份 + RLS Policy 设计 ──┘
         （三者可并行设计，因为都是数据模型和 DDL 定义，互不冲突）

Phase 1（串行实施）：
  P1.1: 新建 positions / position_assignments / position_role_mappings / high_risk_requests 表
  P1.2: 扩展 permissions 表（38 个新 code ON CONFLICT DO NOTHING）
  P1.3: 种子数据（16 岗位 + 38 权限，全部 POSITION_DEFINED + NOT_GRANTED）
  P1.4: Role 收敛 — super_admin 为空权限集；org_admin 不含 SECRET.* DB.* HIGH_RISK.*
  P1.5: Resolver 改造 — super_admin 临时授权令牌
  P1.6: No Self-Approval + SoD 自动检测
  ↓ （P1 全部完成后）
  P2.1: 新建 secrets 表 + AES-256-GCM + KMS 集成
  P2.2: Secret Repository/Service/API
  P2.3: 旧 config 属性改造为从 secrets 表读取
  P2.4: SECRET.VALUE.READ 强制 HIGH_RISK 四阶段审批
  P2.5: 审计钩子 + 时间绑定 + 一次性令牌
  ↓ （P2 全部完成后）
  P3.0: PostgreSQL 身份分离 — 创建 bage_owner / bage_app / bage_audit（NOSUPERUSER NOCREATEROLE）
  P3.1: DEFAULT PRIVILEGES + ALTER TABLE OWNER TO bage_owner
  P3.2: 生产 SET ROLE + SET LOCAL app.tenant_id 实现
  P3.3: Alembic 0014 — ENABLE ROW LEVEL SECURITY + CREATE POLICY（灰度 1-5）
  P3.4: Worker SET LOCAL 实现
  P3.5: FORCE RLS 对所有应用身份生效
  P3.6: 跨租户攻击测试 X1-X10 全套通过
```

### 4.1 哪些工作可以并行

| 可并行组 | 原因 |
|---|---|
| P1.1 新表 DDL + P1.2 扩展 permissions + P1.3 种子数据 | 都是 DDL/种子，互不冲突 |
| P2.1 secrets 表 DDL + P2.2 Secret Service + P2.3 config 改造 | 但 config 改造必须等 secrets 表存在后 |
| P3.0 身份创建 + P3.1 DEFAULT PRIVILEGES | 但 DEFAULT PRIVILEGES 依赖 owner 角色存在 |
| **P1（全阶段）与 P2（设计阶段）与 P3（设计阶段）** | 设计可并行，实施必须串行 |

### 4.2 必须串行的关键路径

```
P1.4 Role 收敛  →  P2.4 SECRET.VALUE.READ HIGH_RISK 审批  →  P3.0 身份分离  →  P3.3 RLS Policy
（super_admin 不再全能 才能单独控制 SECRET.VALUE.READ）  （身份必须先有才能 SET ROLE）  （SET ROLE 依赖 bage_app 存在）
```

---

## 5. 工作量估算（基于真实代码证据，无编造）

| 阶段 | 工作项 | 范围 | 估算复杂度 | 证据依据 |
|---|---|---|---|---|
| **P1** | 新表 DDL（positions + position_assignments + ... + high_risk_requests + sod_conflicts） | 4 张新表 | 中 | 参考 rbac.py 现有表结构 |
| | Permissions 扩展（38 新 code） | 1 次 ON CONFLICT DO NOTHING | 低 | 0012 迁移已有类似幂等写法 |
| | 种子数据 | 16 + 38 = 54 条 INSERT | 低 | 同上 |
| | super_admin Role 收敛 | Resolver 改造 + role_permissions 清理 + 紧急授权表 | 中 | resolver.py:68-77 |
| | No Self-Approval + SoD 检测 | Service 层统一钩子 | 低 | Depends(dependencies.py) 可复用 |
| **P2** | Secret ORM + AES-256-GCM + KMS 集成 | 新建加密层 | 中 | api_key_service.py 可参考 |
| | Secret Repository/Service/API | CRUD + 强制分层 | 中 | 现有 API 路由可参考 |
| | config.py 改造（双轨兼容） | 6 个属性 | 低 | config.py 属性集中在 L44-83 |
| | SECRET.VALUE.READ HIGH_RISK 审批 | 四阶段 | 高 | 依赖 P1 HIGH_RISK.* 权限码已落库 |
| | 审计钩子 + 一次性令牌 | 独立表 + 15 分钟有效期 | 低 | audit_logs 中间件可扩展 |
| **P3** | PostgreSQL 身份分离（bage_owner/app/audit） | CREATE ROLE + DEFAULT PRIVILEGES | 中 | E2E 01_create_roles.sh 可直接复用 |
| | SET ROLE + SET LOCAL 实现 | db/session.py + workers/main.py | 中 | 现有 Sessionmaker 改造 |
| | 43 张表 ENABLE ROW LEVEL SECURITY + CREATE POLICY | Alembic 0014+ | 高 | 43 张表 × Policy 设计 × 灰度 5 阶段 |
| | 跨租户攻击测试 X1-X10 | 全套自动化 | 中 | pytest + asyncpg 或 psycopg2 test connection |
| | FORCE RLS 生效 | ALTER TABLE | 低 | — |

---

*证据索引：同阶段 BASELINE_INVENTORY / SECRET_ACCESS_AUDIT / TENANT_RLS_AUDIT / IDENTITY_CONTEXT_AUDIT*
