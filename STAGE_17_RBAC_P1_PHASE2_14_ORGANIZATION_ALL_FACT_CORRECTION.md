# Stage 17 / RBAC P1 / Phase 2.14 — ORGANIZATION_ALL 事实纠正清单

| 项目 | 值 |
|---|---|
| **Git HEAD (PREVIOUS_HEAD)** | `bba76ed7b8d9943100b54a83efa0ef31fcdba397` |
| **Git HEAD (AUDIT_HEAD)** | `bba76ed7b8d9943100b54a83efa0ef31fcdba397` |
| **REMOTE_MASTER_HEAD** | `bba76ed`（本地一致） |
| **SOURCE_INVESTIGATION_BASELINE** | `3196152`（auth 模块最后变更后无修改） |
| **LOCAL_WORKTREE_STATUS** | 本轮只新建治理文档 + 修复 generate_pairs.py |
| **ORGANIZATION_ALL_SECURITY_STATUS** | `NOT_PROVEN`（固定最终状态，纠正后保持不变） |
| **文档版本** | Phase 2.14 / v1 |
| **纠正目标** | Phase 2.13 ORGANIZATION_ALL_SOURCE_SECURITY_AUDIT.md L111-125 源码事实错误 |

---

## 一、纠正声明

本文档纠正 Phase 2.13 `STAGE_17_RBAC_P1_PHASE2_13_ORGANIZATION_ALL_SOURCE_SECURITY_AUDIT.md` 第 111-125 行存在的源码事实描述错误。错误内容是将 Service 层签名简化版本误当作完整签名，遗漏了 `created_by` 参数。

**重要**：事实纠正不改变 ORGANIZATION_ALL_SECURITY_STATUS（仍为 NOT_PROVEN）。Service 层虽然接收 created_by 参数，但确实缺少 AuthContext 和逐品牌权限校验——这一核心判断不变。

---

## 二、Phase 2.13 声称 vs 实际源码（逐行对比）

### 2.1 Phase 2.13 错误文本（L111-125 原文）

```
### 缺陷 2：Service 层无创建者权限校验

def create_api_key(
    role_code: str,
    org_id: UUID,
    brand_scope_mode: Literal["restricted", "organization_all"],
    scoped_brand_ids: list[UUID] | None = None,
    permission_codes: list[str] | None = None,
    ...
) -> ApiKey:
# 注意：没有 creator 参数！Service 层不知道创建者是谁
# 所有创建者权限校验必须在 api_keys.py（路由层）完成
```

**Phase 2.13 声称**：`Service 层无创建者参数`、`没有 creator 参数`

### 2.2 实际源码（api_key_service.py L47-59 完整签名）

```python
# 实际文件：backend/app/auth/api_key_service.py
# 行号：L47-59

def create_api_key(
    db,
    *,
    name: str,
    org_id: uuid.UUID,
    created_by: uuid.UUID | None,    # ← Phase 2.13 漏掉了这个参数！
    role_code: str = "viewer",
    scoped_brand_ids: list[uuid.UUID] | None = None,
    permission_codes: list[str] | None = None,
    expires_at: datetime | None = None,
    description: str = "",
    brand_scope_mode: str = "restricted",
) -> tuple[ApiKey, str]:
```

**实际事实**：Service 层**有** `created_by: uuid.UUID | None` 参数（位于 L52）

### 2.3 路由层传递证据（api_keys.py L119）

```python
# 实际文件：backend/app/routers/api_keys.py
# 行号：L115-126（关键行 L119）

record, plaintext = create_api_key(
    db,
    name=body.name,
    org_id=body.org_id,
    created_by=ctx.user_id,           # ← 路由层正确传递了 created_by
    role_code=body.role_code,
    scoped_brand_ids=body.scoped_brand_ids,
    brand_scope_mode=body.brand_scope_mode,
    permission_codes=body.permission_codes,
    expires_at=body.expires_at,
    description=body.description,
)
```

**实际事实**：路由层将 `ctx.user_id` 正确传递给 Service 层的 `created_by` 参数

### 2.4 纠正差异汇总

| Phase 2.13 声称 | 实际源码事实 | 影响 |
|---|---|---|
| `Service 层无创建者参数` | Service 层有 `created_by: uuid.UUID \| None` 参数（api_key_service.py L52） | 事实错误，必须纠正 |
| `没有 creator 参数` | `created_by` 参数存在，命名略不同（created_by ≠ creator） | 事实错误，参数命名差异被当作缺失 |
| `Service 层不知道创建者是谁` | Service 层知道创建者 UUID（但不知道 AuthContext 完整信息） | 部分正确但表达不准确 |

---

## 三、五层事实准确表述（纠正后的版本）

Service 层的创建者处理可以分解为 5 个独立层面。Phase 2.13 的错误在于混淆了层 1 和层 2-5：

| 层级 | 事实 | 证据位置 | 是否存在 |
|---|---|---|---|
| **层 1：创建者 ID 参数** | Service 函数签名包含 `created_by: uuid.UUID \| None` | api_key_service.py L52 | ✅ **存在**（Phase 2.13 错误地声称不存在） |
| **层 2：创建者 AuthContext** | Service 层不接收完整的 AuthContext 对象（is_super_admin, 品牌权限集合等） | api_key_service.py 签名仅含 created_by UUID | ❌ 不存在 |
| **层 3：创建者逐品牌权限集合** | Service 层不接收或查询创建者在各品牌的权限集合 | create_api_key 函数体内无 brand role 查询 | ❌ 不存在 |
| **层 4：创建者权限包含验证** | Service 层不验证"请求的 permission_codes 是否包含于创建者实际拥有的权限" | api_key_service.py 无相关校验逻辑 | ❌ 不存在 |
| **层 5：organization_all 独立验证** | Service 层不验证"创建者是否有权授予 organization_all scope" | 仅在 docstring L66 说明由路由层校验 | ❌ 不存在（路由层负责） |

### 正确的总结表述（取代 Phase 2.13 L127）

> **纠正后表述**：Service 层**接收**创建者 UUID（`created_by` 参数），但**没有**完整的创建者 AuthContext、**没有**逐品牌权限集合、**没有**创建者权限包含验证。路由层（api_keys.py L115-126）在调用 Service 前完成了 V-1/V-2/V-3 三项安全校验，但 Service 层缺少防御性校验——这与 Phase 2.13 的核心缺陷判断方向一致，只是具体描述有误。

---

## 四、super_admin 与 org_admin 分支分别审查

### 4.1 super_admin 分支（SOURCE_FACT）

| 检查项 | 事实 | 证据 |
|---|---|---|
| 路由层是否传递 created_by | ✅ 是（`ctx.user_id`） | api_keys.py L119 |
| Service 层是否接收 created_by | ✅ 是（`uuid.UUID \| None`） | api_key_service.py L52 |
| Service 层是否识别 super_admin | ❌ 否（created_by 只是 UUID，无角色信息） | Service 签名无 is_super_admin |
| Service 层是否允许 super_admin 授予 org_all | ❌ Service 不检查，依赖路由层 | docstring L66 说明 |
| organization_all 不变量是否被 Service 保证 | ❌ 否 | 校验在路由层 |

**super_admin 分支纠正后结论**：路由层正确传递了 created_by，但 Service 层无法区分 super_admin 和普通用户的创建请求——organization_all 不变量（I-2）的 fail-closed 保护**依赖路由层而不是 Service 层**，这是一个架构级的防御深度问题。

### 4.2 org_admin 分支（SOURCE_FACT）

| 检查项 | 事实 | 证据 |
|---|---|---|
| 路由层是否传递 created_by | ✅ 是 | api_keys.py L119 |
| Service 层是否接收 created_by | ✅ 是 | api_key_service.py L52 |
| Service 层是否校验 org_admin 继承 | ❌ 否（D1 未决） | 依赖 RBAC-D1 签署 |
| Service 层是否校验逐品牌权限 | ❌ 否 | 依赖路由层 |
| organization_all 不变量是否阻塞 org_admin | ⚠️ NOT_PROVEN | I-2 fail-closed 状态 |

**org_admin 分支纠正后结论**：RBAC-D1（org_admin 继承规则）签署前，无法确定 org_admin 是否有权创建 organization_all Key。Service 层虽然有 created_by 参数，但不足以完成这项判断——仍需路由层补充 org_admin 继承查询。

---

## 五、纠正对原结论的影响

### 5.1 不变的结论

| 原结论 | 纠正后是否仍成立 | 说明 |
|---|---|---|
| ORGANIZATION_ALL_SECURITY_STATUS = NOT_PROVEN | ✅ 保持 | 核心判断未变 |
| Service 层缺少防御性校验 | ✅ 保持 | 只是参数描述有误 |
| 需要逐品牌权限验证 | ✅ 保持 | 层 3 和层 4 确实不存在 |
| V-1/V-2/V-3 校验在路由层 | ✅ 保持 | 这是正确的事实 |

### 5.2 被纠正的描述

| 原描述（错误） | 纠正后描述（正确） |
|---|---|
| "Service 层无创建者参数" | "Service 层有 `created_by: uuid.UUID \| None` 参数，但无完整 AuthContext" |
| "没有 creator 参数" | "有 created_by 参数，命名差异被误认为缺失" |
| "Service 层不知道创建者是谁" | "Service 层知道创建者 UUID，但不知道创建者的角色和权限集合" |

### 5.3 I2_FAIL_CLOSED_STATUS 保持不变

| 项目 | 值 | 说明 |
|---|---|---|
| I2_FAIL_CLOSED_STATUS | NOT_ENFORCED | Service 层不独立校验 org_all，仍依赖路由层 + D1 未决 |
| 纠正后是否改变 | 否 | 架构级问题（Service 层缺少 AuthContext）未因参数描述纠正而解决 |

---

## 六、分类声明（严格区分）

| 类别 | 内容 |
|---|---|
| **SOURCE_FACT** | api_keys.py L119 `created_by=ctx.user_id`；api_key_service.py L47-59 完整签名含 `created_by: uuid.UUID \| None`；Service 层无 AuthContext/逐品牌权限/权限包含验证 |
| **DERIVED_RESULT** | 五层事实分解、super_admin/org_admin 分支审查结论、对原结论的影响评估 |
| **BUSINESS_DECISION_PENDING** | RBAC-D1 未决对 org_admin 分支的阻塞效应（但这是已登记的 D7 前置问题，非新发现） |

---

## 七、执行声明

| 声明项 | 值 |
|---|---|
| 源码变更数量 | 0 |
| backend/ Python 源码修改 | 否 |
| auth 模块变更 | 否（SOURCE_INVESTIGATION_BASELINE = 3196152 后无修改） |
| 历史文档删除 | 否（保留 Phase 2.13 全部文档） |
| 测试执行状态 | NOT_RUN |
| 业务签署执行 | 不执行 |
| Git 提交/推送 | 不自动推送 |

---

## 八、引用源码定位

| 源码文件 | 行号 | 内容摘要 | SHA |
|---|---|---|---|
| `backend/app/routers/api_keys.py` | L119 | `created_by=ctx.user_id` 传递 | bba76ed7b8d9943100b54a83efa0ef31fcdba397 |
| `backend/app/auth/api_key_service.py` | L47-59 | `create_api_key` 完整签名含 `created_by: uuid.UUID \| None` | bba76ed7b8d9943100b54a83efa0ef31fcdba397 |
| `backend/app/auth/api_key_service.py` | L66 | docstring 说明 org_all 由路由层校验 | 同上 |
| auth 模块最后变更 | 基线 | SOURCE_INVESTIGATION_BASELINE = 3196152 | 3196152 |
