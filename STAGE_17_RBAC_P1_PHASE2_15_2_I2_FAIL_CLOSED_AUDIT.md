# Phase 2.15.2 — I2 Fail-Closed 审计

## 1. I2 定义

**I2 = 创建者权限校验（Creator Grantability）**

API Key 创建者请求分配 role_code + permission_codes 时，系统必须校验：
- 创建者的可授予权限集合 ⊇ 目标 permission_codes
- 创建者的角色优先级 ≥ 目标 role_code 的优先级

## 2. 当前实现状态

### 路由层
| 检查项 | 位置 | 结果 |
|---|---|---|
| api_key.manage 权限 | api_keys.py L86 | ✅ 已实施 |
| org_admin / super_admin（org_all） | api_keys.py L91-97 | ✅ 已实施 |
| org 归属 | api_keys.py L94-95 | ✅ 已实施 |
| role_code 合法性 | api_keys.py L100-104 | ✅ 已实施 |
| permission_codes 合法性 | api_keys.py L106-112 | ✅ 已实施 |
| **创建者能否授予 role_code** | — | ❌ 未实现 |
| **创建者能否授予 permission_codes** | — | ❌ 未实现 |

### Service 层
| 检查项 | 位置 | 结果 |
|---|---|---|
| role_code != super_admin | api_key_service.py L68-69 | ✅ 已实施 |
| organization_all 模式合法性 | api_key_service.py L70-73 | ✅ 已实施 |
| scoped 品牌归属 | api_key_service.py L77-84 | ✅ 已实施 |
| **创建者 AuthContext 注入** | — | ❌ 无 AuthContext 参数 |
| **创建者权限上限校验** | — | ❌ 未实现 |

### Key 生效层
| 检查项 | 位置 | 结果 |
|---|---|---|
| Key 权限码 ∩ 角色权限 | api_key_service.py L120-125 | ✅ 已实施（但非创建者权限） |

## 3. 风险分析

| 场景 | 当前行为 | 理论威胁 |
|---|---|---|
| brand_manager 创建 Key，role_code=org_admin | role_code="org_admin" 是合法角色 → 路由层通过 | brand_manager 没有 org_admin 权限 → 创建了超过自身权限的 Key |
| org_admin 创建 Key，permission_codes 包含 dashboard.view 以外全部权限 | permission_codes 校验合法性通过 | 取决于 org_admin 的 grantable 范围 |
| org_admin 创建 organization_all Key | 路由层校验 org_admin → 通过 | org_admin 本就应有 org 全量范围 → 风险较低 |

## 4. 安全不变量未强制

$$\forall b \in Brands(O): \; P_{\text{key\_effective}}(b) \subseteq P_{\text{creator\_grantable}}(b)$$

**当前缺失**：Service 层没有 creator 的 AuthContext → 无法计算 $P_{\text{creator\_grantable}}(b)$。

## 5. Fail-Closed 判定

```
I2_FAIL_CLOSED_STATUS = NOT_ENFORCED
```

原因：
- 缺失的校验项不是 fail-open（会静默放过恶意请求），而是"静默不检查"
- 路由层已有基础门禁（org_admin + api_key.manage）→ 不是完全无防护
- 但不变量未强制 → 理论上存在提权创建 Key 的可能

## 6. Phase 2.15.2 动作

本轮为治理脚本修复 + 测试 + 矩阵重新生成，**不修改业务源码**。I2 fail-closed 状态维持 Phase 2.15.1 结论。

## 7. 后续建议（不在本轮范围）

1. Service 层接收 creator 的 AuthContext 参数
2. 计算 creator.grantable_roles（基于 role_priority）
3. 计算 creator.grantable_permissions（基于 Resolver）
4. 校验 role_code ∈ grantable_roles
5. 校验 permission_codes ⊆ grantable_permissions
6. 失败 → fail-closed 拒绝
