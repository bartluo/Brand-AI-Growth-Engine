# STAGE_17_T4_P3_PRODUCTION_READINESS_P0A2_SYSTEM_IDENTITY_DESIGN.md (REVISED)

**阶段**：P0-A.2 System Identity 可信身份架构设计 — 修订版
**日期**：2026-12-05
**约束**：纯设计文档，不实施；不生成真实密钥/Secret/凭证
**修订**：C2 非对称签名 / C3 scope 默认拒绝 / C3 凭证结构完整 / C4 operation 绑定 / C5 nonce+重试 / D 审计链 / E NOT_AUTHORIZED

---

## 一、C1：用户任务与系统任务分离原则

### 1.1 两条独立授权路径

```
USER TASK PATH (source="user"):
  enqueue_*  → 必须有 AuthContext → ctx.is_authenticated ✅ → ctx.can_access_brand(brand_id) ✅
  Worker     → _validate_job_params → SessionLocal() → ResolvedUser.load() 反查 → can_access_brand() 重新判定

SYSTEM TASK PATH (source="system" — 必须引入可信身份凭证):
  SystemIdentityIssuer → 签发 SignedSystemTaskCredential（Ed25519 签名）
  enqueue_*  → 接收凭证（不只是 source="system" 字符串）→ 验签 → scope 检查
  Worker     → 独立验签（只持有公钥，不信任签发者）→ 实体归属 → scope → 执行 pipeline
```

### 1.2 用户 vs 系统任务关键差异

| 维度 | 用户任务 (source="user") | 系统任务（设计后） |
|---|---|---|
| 身份绑定 | 真实用户 ResolvedUser | 可信系统身份（SystemIdentityIssuer 签发） |
| 入队授权 | ctx.is_authenticated + can_access_brand | 凭证签名 + scope 匹配 |
| Worker 授权 | ResolvedUser.load() 反查 + can_access_brand | 凭证独立验证 + scope + DB 实体归属 |
| 撤销处理 | 用户权限撤销 → fail-closed（Worker 重新 load） | 凭证撤销/过期 → fail-closed |
| 实体归属变化 | Worker 重新读 DB + 比较 brand_id | Worker 重新读 DB + entity.brand_id ∈ scope → fail |
| 审计 | user_id + 日志 | system_identity_id + 完整 20 点审计链 |

---

## 二、C2：可信身份方案 — Ed25519 非对称签名（REVISED）

### 2.1 推荐方案

**Ed25519 非对称签名 + Worker 独立验签**（原 HMAC-SHA256 对称方案废弃）

### 2.2 安全边界

| 组件 | 持有密钥 | 能做什么 | 不能做什么 |
|---|---|---|---|
| **SystemIdentityIssuer**（受控签发） | 私钥（Ed25519 private key） | 签发 SignedSystemTaskCredential | 不得让 Router/业务模块 import |
| **Worker 进程** | 公钥（Ed25519 public key） | 独立验证凭证签名 | 无法签发任何凭证 |
| **Router / 业务模块** | **不得持有任何密钥** | 只能传递已签发凭证 | 无法伪造签名 |

### 2.3 密钥存储

| 维度 | 建议 |
|---|---|
| 签发私钥 | env `SYSTEM_IDENTITY_PRIVATE_KEY_PEM`（仅 SystemIdentityIssuer 可读） |
| Worker 公钥 | env `SYSTEM_IDENTITY_PUBLIC_KEY_PEM`（进程内可读） |
| key_id | 凭证内字段，支持密钥轮换 |
| 轮换协议 | Worker 持有多把公钥（active + pending）→ 无停机轮换 |

### 2.4 签发权限边界（诚实声明残余风险）

| 边界 | 说明 |
|---|---|
| Python 无法阻止同进程 import | 语言级限制。缓解：签发函数内部需要 DB 级 issuer 注册 + 权限检查 |
| env var 可被进程内任意代码读取 | **残余风险**。缓解：短期凭证（5 min）+ nonce 防重放 + 暂停/撤销 + 轮换。根治：密钥管理服务 |
| 推荐缓解 | HashiCorp Vault / AWS KMS 提供私钥；或签发放到独立进程 |

### 2.5 三种密钥架构比较（R3 补充 — 关键）

| 维度 | A. 同进程 Python 签发 | B. 独立签发服务 | C. KMS/HSM 私钥签名 |
|---|---|---|---|
| **私钥存放** | 环境变量（进程内 env var） | 签发服务专用进程 | 外部密钥管理服务（Vault / AWS KMS） |
| **谁能读私钥** | 进程内所有 Python 代码（无隔离） | 仅签发服务进程 | 只有 KMS API 密钥持有者 |
| **Router/业务模块能直接签发** | **是**（残余风险） | **否**（只能调签发服务 API） | **否** |
| **Worker 验证签名** | Ed25519 公钥 | Ed25519 公钥 | Ed25519 公钥（KMS 可导出） |
| **密钥轮换** | 手动 env var + 重新部署 | 签发服务内轮换 + Worker 公钥版本化 | KMS 原生轮换（自动） |
| **密钥撤销** | 手动 | 签发服务内撤销 | KMS 原生禁用版本 |
| **签发服务被攻陷影响** | 进程内全部 | 签发服务进程；Worker 不受影响 | 需 KMS 高权限；密钥在外部 |
| **审计责任** | 只能日志 | 签发服务审计 + Worker 审计（完整） | KMS 审计 + Worker 审计 |
| **残余风险** | **高** | **低** | **极低** |
| **部署复杂度** | 最低 | 中（需要额外服务） | 高（需要云服务集成） |
| **当前推荐** | **过渡方案** | 中期目标 | 长期目标 |

**诚实推荐**：当前先以 A（同进程）为过渡，承认残余风险并通过多防线缓解（短期凭证 + nonce + 撤销 + 轮换 + scope + issuer 注册 DB 级检查）。中期迁移到 B（独立签发服务）。长期迁移到 C（KMS/HSM）。

**严禁声称 Python 模块边界 = 安全隔离边界**。

### 2.6 R6 密钥信任边界最终裁决（R6-07 补充 — 关键）

| 架构 | **最终裁决** | 说明 |
|---|---|---|
| **A. 同进程 Python 签发** | **仅隔离开发实验方案**，不得作为生产过渡 | 原因：同进程业务代码能访问 env var 私钥；Python 模块边界不是安全边界；DB issuer 检查不能阻止已取得私钥的代码签名；短期凭证、nonce、轮换不能替代密钥隔离 |
| **B. 独立签发服务** | **生产目标（中期）** | 独立进程 + API 身份认证 + 签发授权 + 服务失陷影响范围可控（Worker 只持公钥） |
| **C. KMS/HSM 私钥签名** | **生产目标（长期）** | 私钥不可导出 + 签名 API 权限 + 原生轮换/撤销 |

**生产目标尚未审批，保持 NOT_AUTHORIZED。** Worker 只持有验证公钥，Router/业务模块不得持有签发私钥。

---

## 三、C3：SignedSystemTaskCredential 完整结构（REVISED — 20 字段）

```python
@dataclass
class SignedSystemTaskCredential:
    """Ed25519 签名的系统任务授权凭证（REVISED v2）。
    
    签名算法白名单：Ed25519（唯一允许）
    规范化：所有字段按固定顺序 → canonical JSON → Ed25519 签名
    时间边界：±30s 时钟偏差容忍
    Scope 默认拒绝：None/[] → 一律拒绝
    """
    # 凭证唯一标识
    jti: str
    # 签发者
    issuer: str
    issuer_identity_version: int
    # 授权策略 + 密钥版本
    authorization_version: str
    key_id: str
    # 时间边界
    issued_at: datetime
    not_before: datetime
    expires_at: datetime
    # 防重放
    nonce: str
    # 凭证范围
    task_type: str
    entity_type: str
    entity_id: str
    # Scope（缺失或空 → 拒绝）
    operation_scope: list[str]
    organization_scope: list[str] | None  # None 或 [] → 拒绝；"all_orgs" 是显式独立授权
    brand_scope: list[str]                # 必须非空
    # Worker 验证辅助
    expected_entity_brand_id: str | None  # 签发时已知 entity.brand_id
    # ARQ 任务绑定（防跨任务复用）
    arq_job_id: str | None
    correlation_id: str
    request_id: str
    # 接收方和 Schema 版本（R4 补充）
    audience: str                          # 凭证目标消费者，如 "worker.arq"，必须与 Worker 验证时配置一致
    schema_version: int                    # 凭证结构版本号，当前 = 1，未来字段变更时递增
    # 签名
    signature: str  # base64(Ed25519_sign(canonical_payload))
```

### 3.1 Scope 默认拒绝三条铁律

1. **缺失 scope → 拒绝**
2. **空 scope（None 或 []）→ 拒绝**
3. **显式全量授权必须是独立审批类型**（"all_orgs"/"all_brands"/"all_operations" 不是默认值）

### 3.2 Worker 端实体归属二次验证

```python
db_entity = db.get(Model, entity_id)
if db_entity is None: raise PermissionError("entity_not_found")
if db_entity.brand_id not in credential.brand_scope: raise PermissionError("entity_brand_not_in_scope")
# 验证 org 归属（brand.org_id 关联查询）
if credential.organization_scope != "all_orgs":
    if db_entity.brand.org_id not in credential.organization_scope: raise PermissionError("entity_org_not_in_scope")
```

### 3.3 签名验证流程

```
签发（持有私钥）:
  canonical_fields = ["jti","issuer","issuer_identity_version","authorization_version","key_id",
                      "issued_at","not_before","expires_at","nonce","task_type","entity_type","entity_id",
                      "operation_scope","organization_scope","brand_scope",
                      "expected_entity_brand_id","arq_job_id","correlation_id","request_id"]
  payload = {k: getattr(cred, k) for k in canonical_fields}
  canonical_bytes = json.dumps(payload, sort_keys=True, separators=(',',':')).encode()
  signature = ed25519.private_key.sign(canonical_bytes)

Worker 验证（只持有公钥）:
  ed25519.public_key.verify(canonical_bytes, signature)  → 失败 → fail-closed
  now ∈ [not_before - 30s, expires_at] → 超时 → fail-closed
  organization_scope 为 None/空 → fail-closed
  brand_scope 为空 → fail-closed
  operation_scope 为空 → fail-closed
  未知字段 → fail-closed
```

### 3.5 R6 Canonical Serialization 严格规范（R6-02 补充 — 关键）

选定 **RFC 8785 JCS（JSON Canonicalization Scheme）** 作为唯一序列化规范。

| 维度 | 规范 |
|---|---|
| 唯一序列化规范 | **RFC 8785 JCS**（不是 `sort_keys=True` 就够） |
| 字符串编码 | UTF-8 |
| 字段排序 | 字典键按 UTF-16 码点升序（JCS §3.2.3） |
| 数字表示 | JCS §3.2.2 — 整数无小数点；浮点使用最短十进制表示 |
| datetime 统一 | ISO 8601 UTC（`Z` 结尾），精度到秒；毫秒可选但必须 UTC |
| 空值表达 | JSON `null`（Python `None`）|
| Unicode 处理 | JCS §3.2.4 — UTF-8 编码，不做 \u 转义（除非必要） |
| 重复 JSON 键 | JCS §3.2.1 — **最后一个值胜出**（但 canonical_fields 固定顺序，不应有重复） |
| 未知字段 | **拒绝** — Worker 验签前严格检查 canonical_fields 包含且仅包含预期字段 |
| 时间边界 | ±30s 时钟偏差容忍（校验 `not_before - 30s <= now <= expires_at + 30s`） |
| 最大有效期 | 签发时上限 30 min（可配置），超过上限签发函数拒绝 |

**签名字段数**：21 个（全部 canonical_fields 除 signature）。**signature 字段不参与自身签名**，放置在载荷最后。

### 3.6 R6 任务 ID 重新设计（R6-04 补充 — 关键）

**三个 ID 必须严格区分**：

| ID | 类型 | 生成时机 | 稳定性 | 用途 |
|---|---|---|---|---|
| **logical_task_id** | UUID | 凭证签发时（jti） | **稳定不变**（唯一标识一个逻辑任务） | DB system_task_audit_logs 主键 + 幂等检查 |
| **arq_job_id** | UUID | arq enqueue_job 时返回 | **UNKNOWN 是否稳定**（取决于 arq 0.26.1 重试语义） | Redis 投递标识 + arq Worker 内使用 |
| **attempt_id** | 整数（fencing_version） | Worker 每次领取时 DB 原子递增 | 每次领取生成新值 | fencing token（单调版本，不是 UUID） |

**arq 0.26.1 重试语义 → UNKNOWN**：同一逻辑任务重试时 arq_job_id 是否改变，需查 arq 0.26.x 文档或源码。**不得假设 arq_job_id 稳定**。

**设计决策**：凭证必须绑定 **logical_task_id（jti）**，不绑定 arq_job_id（可选字段，用于辅助关联，但不是幂等依据）。DB 唯一约束在 logical_task_id（jti）上。

### 3.7 R6 Fencing Token 重新设计（R6-05 补充 — 关键）

**否决 UUID fencing token** — UUID 不能天然表达先后顺序，无法保证"新版本胜旧版本"语义。

**重新设计：单调递增 fencing_version（整数）**

```sql
-- DB system_task_audit_logs 新增字段
fencing_version: INTEGER NOT NULL DEFAULT 0   -- 每个 logical_task_id 独立递增
```

**原子领取 + fencing version 递增**：
```sql
UPDATE system_task_audit_logs
SET execution_state='CLAIMED',
    fencing_version=fencing_version + 1,
    claimed_at=NOW(),
    lease_expires_at=NOW() + INTERVAL '5 min',
    worker_instance_id=?
WHERE logical_task_id=? AND execution_state='PENDING'
RETURNING fencing_version;  -- 返回最新版本号
-- affected_rows = 1 → 成功领取 + 获得 fencing_version=N
-- affected_rows = 0 → 已被其他 Worker 领取
```

**Pipeline 下游 fencing 传递**：
- Pipeline 每个关键写入点接收 `fencing_version` 参数
- 下游 DB 写入条件：`WHERE fencing_version <= :received_version AND task_logical_id = ?`
- 旧 Worker（持 fencing_version=N-1）恢复执行时 → DB 条件不满足 → **写入被拒绝**
- 外部 API 不支持 fencing → 依赖 Pipeline 幂等契约（业务模块责任，非 Worker 层覆盖）

### 3.8 R6 完整 8 状态转换表（R6-06 补充）

| 当前状态 | 目标状态 | 触发条件 | 执行主体 | DB 条件 | 租约 | Fencing | 失败处理 | 可重试 |
|---|---|---|---|---|---|---|---|---|
| PENDING | CLAIMED | Worker dequeue + DB UPDATE | Worker | execution_state=PENDING + logical_task_id UNIQUE | — | fencing_version+1 | DB 条件失败 → Worker 静默放弃 | 是（下次领取） |
| CLAIMED | EXECUTING | Pipeline 开始执行 | Worker | execution_state=CLAIMED + 租约未过期 | 租约 5min | fencing_version=N | Pipeline 异常 → 写入 FAILED | 是（重试） |
| CLAIMED | PENDING | 租约过期 | 新 Worker 或定时清理 | 租约 < NOW() | 过期 → 新 Worker 重领 | fencing_version 再次 +1 | 旧 Worker 被抢占 | 是 |
| EXECUTING | SUCCEEDED | Pipeline 完成 | Worker | execution_state=EXECUTING + fencing_version 匹配 | 租约内 | fencing_version=N | — | 否（终态） |
| EXECUTING | FAILED | Pipeline 异常 | Worker | execution_state=EXECUTING | 租约内 | fencing_version=N | 写入 FAILED | 是（若 max_tries 未耗尽） |
| EXECUTING | PENDING | 租约过期 | 新 Worker | 租约 < NOW() + fencing_version < 最新值 | 过期 | fencing_version 再次 +1 | 旧 Worker 被 fencing 阻止 | 是 |
| FAILED | RETRYABLE | max_tries 未耗尽 | Worker 或 arq | execution_state=FAILED + retry_count < max | — | 不变 | 重新入队 | 是 |
| FAILED | EXPIRED | max_tries 耗尽 | arq | retry_count >= max | — | — | 终态 | 否 |
| RETRYABLE | PENDING | 重新入队 | arq | execution_state=RETRYABLE | — | — | — | 是 |
| 任意 | CANCELLED | 身份暂停/撤销/scope 收窄/主动取消 | 控制面 API | 任何状态 + logical_task_id | — | fencing_version+1（抢占） | 已执行 SUCCEEDED 不变 | 否 |
| 任意 | EXPIRED | 凭证过期（PENDING/CLAIMED 时） | Worker 领取时检查 | expires_at < NOW() | — | — | fail-closed | 否 |

**终态**：SUCCEEDED / FAILED（max_tries 耗尽）/ CANCELLED / EXPIRED — 终态不得重新进入 PENDING。

### 3.9 R6 审计失败策略（R6-08 补充 — 关键）

区分 **安全关键审计** 和 **普通审计**：

| 审计类型 | 失败策略 | 事件 |
|---|---|---|
| **安全关键审计（fail-closed）** | DB 写入失败 → Worker 拒绝执行（fail-closed） | 凭证签发、验签结果、nonce 消费、任务领取（CLAIMED） |
| **重要审计（继续但告警）** | DB 写入失败 → logger.error + 告警，但继续执行 | Pipeline 执行开始/结束、拒绝原因、Scope 收窄触发 |
| **普通审计（继续）** | logger.error 后继续 | 定期续约、监控心跳 |

**安全关键审计必须 fail-closed**：nonce 消费、任务领取（CLAIMED 写入 DB 同时消费 nonce）、验签结果 — 这些如果审计写入失败，Worker 无法证明自己正确执行了授权，必须拒绝继续。

---

## 四、C4：operation_scope 绑定真实操作（REVISED）

### 4.1 task_type → Worker 函数固定映射

| task_type | Worker 函数 | Entity | 允许的 operation |
|---|---|---|---|
| "process_document" | process_document | KnowledgeDocument | ["upload", "reprocess", "batch_scan"] |
| "run_website_audit" | run_website_audit | WebsiteAudit | ["create", "retry", "scheduled"] |
| "run_ai_test_task" | run_ai_test_task | AITestRun | ["manual", "bulk"] |
| "generate_content_asset" | generate_content_asset | ContentAsset | **UNKNOWN** |
| "run_growth_agent" | run_growth_agent | AgentRun | **UNKNOWN** |

### 4.2 绑定原则

- operation_scope 必须与 Worker 端允许列表完全匹配
- 未知 task_type / 未知 operation → 一律 fail-closed
- 普通 enqueue 调用方不得自行扩大 operation_scope

### 4.3 Operation 三者交集执行规则（R4 补充 — 关键）

**严格区分三个操作集合**：

| 集合 | 定义 | 来源 |
|---|---|---|
| `credential.operation_scope` | 凭证授权的操作（签发时写入） | 签发者 |
| `requested_operation` | enqueue 时请求的实际操作 | Router / 调用方 |
| `worker_operation_policy[task_type]` | Worker 端该 task_type 允许的操作列表 | Worker 代码（固定映射） |

**执行规则**：三者必须全部匹配，交集非空 → 否则 fail-closed。

```python
# Worker 执行前最终检查
cred_ops = set(credential.operation_scope)
worker_ops = set(WORKER_OPERATION_POLICY[credential.task_type])
requested = credential.operation or requested_operation_from_enqueue

if requested not in cred_ops: raise PermissionError("operation_not_in_credential_scope")
if requested not in worker_ops: raise PermissionError("operation_not_in_worker_policy")
# 三者交集 = requested ∈ cred_ops ∩ worker_ops → 通过
```

**防止普通模块扩大 scope**：
- 凭证内的 operation_scope 是签发时由 SystemIdentityIssuer 写入的，Worker 独立验证
- Worker 端的 `worker_operation_policy` 是代码固定的，不可被调用方影响
- enqueue 时请求的操作必须显式传入（不能是隐含的）
- **三者交集确保没有任何一方能单独决定最终操作**

---

## 五、C4：任务类型授权 — 全部 UNKNOWN（REVISED）

五类任务的 system 身份需求**全部保持 UNKNOWN**。具体授权矩阵需要业务方确认，设计只提供框架：

| 任务类型 | 状态 |
|---|---|
| process_document | **UNKNOWN**（可能有后台批处理） |
| run_website_audit | **UNKNOWN**（可能有周度自动审计） |
| run_ai_test_task | **UNKNOWN**（可能有批量 test run） |
| generate_content_asset | **UNKNOWN** |
| run_growth_agent | **UNKNOWN** |

**设计中任何候选系统身份名称仅作为示例，不代表已授权。**

---

## 六、C5：nonce 与 ARQ 重试冲突解决（REVISED — 关键）

### 6.1 状态模型

| 场景 | nonce | Worker 判定 |
|---|---|---|
| 合法首次执行 | 未消费 | SETNX → 通过 ✅ |
| 同一 ARQ 任务重试 | 已消费 | SETNX FAIL → 检查 arq_job_id 匹配 → 合法重试 ✅ |
| 相同凭证被其他任务复用 | 已消费 | SETNX FAIL + arq_job_id 不匹配 → 重放拒绝 ❌ |
| Worker 获取 nonce 后崩溃 | 已消费 | arq 重试 → 同上（合法重试） |
| Pipeline 执行失败 | 已消费 | arq 重试 → 同上 |
| Redis 重启丢失 nonce 记录 | 丢失 | 同一 nonce 可被消费两次 → 增加 DB 持久化（见下） |
| 凭证过期 | — | expires_at < now → 拒绝 ❌ |
| 身份撤销 | — | DB status="suspended" → 拒绝 ❌ |

### 6.2 合法重试不会被误判为重放

**核心机制**：凭证绑定 `arq_job_id`。每次重试使用**同一凭证 + 同一 arq_job_id**。

```python
if redis.SETNX("system:nonce:{nonce}", "1", EX=remaining_validity):
    pass  # 首次消费
else:
    recorded_job_id = redis.GET("system:nonce:{nonce}:job_id")
    if recorded_job_id == credential.arq_job_id:
        pass  # 合法重试 — 跳过 nonce 检查，但必须重新验证其他所有字段
    else:
        raise PermissionError("nonce_replay_detected")
```

### 6.3 Redis 不可用时的策略

- Worker 验证阶段 Redis 不可用 → **fail-closed**
- Redis 重启丢 nonce → 增加 **DB 持久化 system_task_audit_logs**（correlation_id + arq_job_id + execution_state 幂等检查）

### 6.4 任务状态原子性（REVISED — 补充完整状态机 + 原子领取 + fencing）

#### 6.4.1 完整 8 状态状态机（DESIGN — 设计后实施）

```
PENDING  ──claim────▶  CLAIMED  ──租约内开始执行──▶  EXECUTING
   │                        │                           │
   │                        │                           ├── 成功 ──▶ SUCCEEDED
   │                        │                           ├── 失败 ──▶ FAILED
   │                        │                           │         │
   │                        │                           │         └── max_tries未耗尽 ──▶ RETRYABLE
   │                        │                           └── 租约过期 ──▶ (被其他Worker重新领取)
   │                        │
   │                        └── 租约过期 ──▶ (回到 PENDING)
   │
   ├── 撤销/取消 ──▶ CANCELLED
   └── 凭证过期 ──▶ EXPIRED
```

| 状态 | 定义 | 持久化 |
|---|---|---|
| PENDING | 已入队，等待领取 | DB + Redis |
| CLAIMED | Worker 已领取，持有执行租约 | DB（fencing_token 写入） |
| EXECUTING | Pipeline 正在执行 | DB（租约续期） |
| SUCCEEDED | Pipeline 成功完成 | DB（终态，不转移） |
| FAILED | Pipeline 执行失败（幂等可重试） | DB |
| RETRYABLE | 已失败但 max_tries 未耗尽 | DB（下一次重试入队） |
| CANCELLED | 任务被主动取消/身份撤销/scope 收窄 | DB（终态） |
| EXPIRED | 凭证过期/租约未续期 | DB（终态） |

#### 6.4.2 原子任务领取（DESIGN_GAP — 需确认）

**问题**：两个 Worker 同时从 Redis arq 队列领取同一任务时，arq 本身的 `dequeue` 是原子的（Redis 单线程），但：
- Worker 领取后需要 DB 写入 CLAIMED 状态
- DB 写入与 Redis 领取之间存在竞态窗口

**设计方案**：

```
1. arq Worker 从 Redis dequeue（天然原子）
2. Worker 立即在 DB 中以事务方式：
   UPDATE system_task_audit_logs
   SET execution_state='CLAIMED', fencing_token=NEW_UUID, claimed_at=now, lease_expires_at=now+5min
   WHERE correlation_id=? AND execution_state='PENDING'
   → 影响行数 = 1 → 成功领取
   → 影响行数 = 0 → 已被其他 Worker 领取 → 本 Worker 静默放弃
3. 领取成功后 → Pipeline 执行
```

**Redis vs DB 权威来源**：
- **Redis arq 队列**：任务分发（天然原子 dequeue）
- **DB system_task_audit_logs**：权威执行状态（CLAIMED/SUCCEEDED 等）

**DESIGN_GAP**：当前设计未明确事务边界和锁机制细节，需 P0-A.3 实施时细化。

#### 6.4.3 Fencing Token（DESIGN — 设计后实施）

**问题**：Worker A 领取任务后崩溃，但 Pipeline 实际还在执行（或重试时 Pipeline 继续写入外部系统）。Worker B 重新领取同一任务并写入，可能导致重复副作用。

**设计方案**：

```
DB system_task_audit_logs 新增字段：
  - fencing_token: UUID（每次领取生成新 token）
  - lease_expires_at: datetime（执行租约）

Worker 领取时：
  UPDATE ... SET fencing_token=NEW, execution_state='CLAIMED' WHERE ... execution_state='PENDING'

Worker 执行 Pipeline 前：
  检查 DB 中 fencing_token 是否等于自己持有的
  → 不等于 → 被新 Worker 抢占 → 停止执行（安全退出）

Pipeline 内部每步写入外部系统前：
  （可选）传递 fencing_token 给下游，下游验证后才接受写入
  → 防止崩溃 Worker 的 Pipeline 片段继续产生副作用
```

**DESIGN_GAP**：Pipeline 幂等性不在本设计覆盖（见 6.4.4）。fencing token 保护 Worker 层，但 Pipeline 自身需要业务幂等。

#### 6.4.4 业务幂等性边界（严格区分）

| 幂等层级 | 定义 | 当前设计覆盖 |
|---|---|---|
| **授权幂等** | 同一凭证多次验证 → 结果一致（非幂等需求，必须 fail-closed） | ✅ 完整覆盖 |
| **任务领取幂等** | 同一任务只能被一个 Worker 领取 | ✅ arq dequeue 原子 + DB UPDATE 条件 |
| **Pipeline 业务操作幂等** | Pipeline 已产生外部副作用但尚未记录 SUCCEEDED 时，重试不会重复产生副作用 | ❌ **未覆盖** — 不在本设计范围，需各 Pipeline 模块自行设计 |

**诚实声明**：Pipeline 业务幂等性是**业务模块责任**，不是 Worker 授权层能解决的。如果 Pipeline 本身不幂等，即使有 fencing token + 状态机，重试仍可能产生重复副作用。

#### 6.4.5 故障策略汇总

| 故障 | 策略 | 设计状态 |
|---|---|---|
| Redis 丢失 nonce | DB persistent audit_logs + arq_job_id 幂等检查 | DESIGN_GAP（需 P0-A.3 细化） |
| Redis 不可用（Worker 验证时） | fail-closed | ✅ 已明确 |
| PostgreSQL 不可用 | fail-closed（无法 DB 验证 scope） | ✅ 默认拒绝 |
| 审计写入失败 | Worker 继续执行但记录 logger.error（审计不可阻塞业务） | DESIGN_GAP（需确认） |
| 任务状态不一致 | DB 事务 + 唯一 correlation_id | DESIGN_GAP |
| Worker 恢复（旧 Worker 崩溃后重启） | fencing token 检查 → 被抢占 → 停止 | ✅ 设计 |
| 重试耗尽（max_tries=3） | arq Worker 标记 FAILED + 审计 | ✅ arq 原生机制 |

---

## 七、D：完整审计链（REVISED — 20 事件点）

| # | 事件 | 记录位置 |
|---|---|---|
| A1 | 凭证签发（issuer, jti, nonce, scope, expires） | DB + 签发日志 |
| A2 | enqueue 入队申请 | DB |
| A3 | enqueue 入队授权（结果 + 拒绝原因） | DB |
| A4 | Worker 验证（验签结果, scope, issuer 状态） | DB |
| A5 | nonce 消费（首次 / 重试 / 重放拒绝） | Redis + DB |
| A6 | 执行开始（entity_id, entity_brand_id, source, worker_pid） | DB |
| A7 | 执行成功（pipeline 返回 + 耗时） | DB |
| A8 | 执行失败（异常类型 + 堆栈摘要） | DB |
| A9 | 重试（retry_count + 触发原因） | DB |
| A10 | 拒绝（scope / issuer status / nonce / 签名 / 过期） | DB |
| A11 | 身份暂停（issuer + status_from→to + 操作人） | DB system_identities |
| A12 | 凭证撤销（nonce/jti + reason） | DB system_identity_revocations |
| A13 | 密钥轮换（key_id_from→to） | 操作日志 |
| A14 | 任务取消 | DB |
| A15 | scope 收窄 | DB |
| A16 | entity 归属变化触发 reject | DB + logger |
| A17 | 凭证过期触发 reject | DB |
| A18 | Redis 不可用触发 fail | DB |
| A19 | nonce 重放检测 | DB + alert |
| A20 | 幂等检查跳过重复执行 | DB |

### 敏感字段清单（不得记录）

- 私钥、签发密钥、任何签名密钥
- 完整 Ed25519 signature（可记录前 16 字符 hash）
- JWT token、完整 API key
- PostgreSQL 密码、Redis 密码
- 完整 entity 业务数据

### 审计数据模型

| 模型 | 关键字段 |
|---|---|
| system_task_audit_logs | correlation_id, arq_job_id, issuer, source, task_type, entity_id, operation, outcome, rejection_reason, credential_jti, nonce, execution_state, retry_count, worker_pid, started_at, finished_at |
| system_identities | id, issuer, name, status(active/suspended/revoked), key_id |
| system_identity_permissions | identity_id, task_type, operation_scope(JSON), brand_scope(JSON), authorization_version |
| system_identity_revocations | identity_id, revoked_nonce_or_jti, reason |

---

## 八、E：实施计划 — NOT_AUTHORIZED

# **NOT_AUTHORIZED**

所有实施步骤**尚未获得授权**。任何代码修改、数据模型创建、密钥生成、凭证签发、系统身份注册、数据库迁移都**不得执行**。

### 改造范围（纯设计）

| 改造项 | 文件 | 状态 |
|---|---|---|
| system_identity_issuer.py（签发组件） | `app/auth/system_identity_issuer.py` | NOT_AUTHORIZED |
| system_identity_verifier.py（验签组件） | `app/auth/system_identity_verifier.py` | NOT_AUTHORIZED |
| 修改 5 个 enqueue 接口 | `app/worker/queue.py` | NOT_AUTHORIZED |
| 修改 Worker 授权链 | `app/worker/queue.py` | NOT_AUTHORIZED |
| 新增配置项 | `app/core/config.py` | NOT_AUTHORIZED |
| 新增 4 张 DB 表 | `app/models/system_identity.py` | NOT_AUTHORIZED |
| 新增迁移 | `alembic/versions/` | NOT_AUTHORIZED |
| 测试代码 | `tests/test_p0a2_system_identity.py` | NOT_AUTHORIZED |

### 7 项实施前置条件（全部未满足）

1. 业务方确认五类任务的 system 身份需求（全部 UNKNOWN）
2. 安全审批通过 Ed25519 非对称签名方案
3. 密钥管理方案确定（env var / Vault / KMS）
4. system_identities 注册审批流程建立
5. DB 迁移授权
6. 真实 PostgreSQL 密码恢复（Worker 端到端测试）
7. P0-A.3 实施阶段正式授权

---

## 九、残余风险

| # | 残余风险 | 缓解 |
|---|---|---|
| R1 | Python 无法阻止同进程 import 签发函数 | DB 级 issuer 注册 + 权限检查 |
| R2 | env var 密钥可被进程内任意代码读取 | 短期凭证 + nonce + 撤销 + 轮换；根治：密钥管理服务 |
| R3 | Pipeline 幂等性问题 | nonce 重试保护 Worker 授权层，但 pipeline 本身非幂等 |
| R4 | Redis 不可用时 fail-closed | Redis 成为认证基础设施 |
| R5 | 长任务在撤销前已启动 | 长任务取消机制不在本设计覆盖 |
| R6 | 业务需求全部 UNKNOWN | 需业务方确认五类任务的 system 身份需求 |

---

## 十、最终状态

# **SYSTEM_IDENTITY_NOT_ESTABLISHED**

本设计文档是**设计修订**，不是实施。

| 维度 | 状态 |
|---|---|
| 可信身份机制 | 设计已完成（Ed25519 + 凭证 + scope + nonce），但未实施 |
| 签名密钥 | NOT_CREATED |
| 系统身份 | NOT_REGISTERED |
| Worker system 验证 | NOT_IMPLEMENTED |
| DB 新表 | NOT_CREATED |
| DB 迁移 | NOT_RUN |
| 测试矩阵 | NOT_EXECUTED |
| OAR Gate 1 | BLOCKED |
| Production Readiness | NOT_READY |

修复实施需要下一阶段（P0-A.3）正式授权。

---

## 修订记录

| 修订项 | 原方案 | 修订后 | 原因 |
|---|---|---|---|
| C2 签名 | HMAC-SHA256 对称 | Ed25519 非对称（Worker 只持公钥） | 非对称签名让 Worker 独立验证 |
| C3 scope 默认 | None = 不限 | None/[] → 一律拒绝 | 最小权限原则 |
| C3 凭证结构 | 12 字段 | 20 字段（jti/key_id/not_before/arq_job_id/request_id） | 完整生命周期 + 防跨任务复用 |
| C4 operation | 未绑定 | 必须与 Worker 允许列表完全匹配 | 防止扩大 scope |
| C4 任务授权 | 3 有条件/2 禁止 | 全部 UNKNOWN | 业务未确认 |
| C5 nonce/重试 | 无清晰模型 | 7 场景矩阵 + arq_job_id 绑定 + DB 持久化 | 防止合法重试被误判 |
| D 审计 | 粗略 | 20 事件点 + 敏感字段清单 | 完整审计链 |
| E 实施 | 未显式标记 | 全部 NOT_AUTHORIZED + 7 前置条件 | 明确未执行 |

---

**REVISED 版本（设计修订完成）— 全文结束**
