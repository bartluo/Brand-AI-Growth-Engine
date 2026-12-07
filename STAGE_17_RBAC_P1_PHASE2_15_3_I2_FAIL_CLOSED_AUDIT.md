# Phase 2.15.3 — I2 Fail-Closed 审计（只读复核）

**审计日期**：2026-12-07
**审计方式**：只读代码复核，未修改业务源码，未执行后端业务测试
**固定结论**：`I2_FAIL_CLOSED_STATUS = NOT_ENFORCED`（延续 Phase 2.15.1/2.15.2）

---

## 1. I2 不变量定义

API Key 创建者请求分配 role_code + permission_codes 时，必须满足：

```
∀ b ∈ Brands(O)：P_key_effective(b) ⊆ P_creator_grantable(b)
```
即 Key 的有效权限不得超过创建者在目标组织、目标品牌、授权委托范围内有权授予的权限（Register §零 I-1 / I-2）。

## 2. 分层检查事实（本阶段只读复核）

### 2.1 路由层 [api_keys.py L85-113](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/api_keys.py#L85-L113)

| 检查项 | 状态 |
|---|---|
| `api_key.manage` 权限（L86） | 已实施 |
| organization_all 角色门 super_admin/org_admin（L92-93） | 已实施 |
| 跨组织归属校验（L95-96） | 已实施 |
| role_code 合法性（L100-104） | 已实施 |
| permission_codes 合法性（L106-112） | 已实施（仅校验「码是否合法存在」） |
| **创建者是否有权授予该 role_code** | 未实现 |
| **创建者是否拥有目标 permission_codes（可授予性交集）** | 未实现 |

### 2.2 Service 层 [api_key_service.py L66-125](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/api_key_service.py#L66-L125)

| 检查项 | 状态 |
|---|---|
| role_code ≠ super_admin（L68-69） | 已实施 |
| organization_all 形态合法性（L70-73） | 已实施 |
| scoped 品牌归属（L77-84） | 已实施 |
| Key 权限码 ∩ 角色权限（L120-125） | 已实施（约束 Key 自身，非创建者上限） |
| **creator AuthContext 注入** | 无该参数 |
| **creator.grantable 上限计算与交集校验** | 未实现 |

### 2.3 支撑文件事实
- `context.py`：AuthContext 数据类存在，但 create_key 链路未接收 creator 上下文做可授予性计算；
- `resolver.py`：权限解析能力存在，未被 create_key 用于 creator grantable 校验；
- `resource_guard.py` / `dependencies.py` / `middleware.py`：无补位的创建者可授予性 fail-closed 门。

## 3. Fail-Closed 判定

```
I2_FAIL_CLOSED_STATUS = NOT_ENFORCED
```

理由（与 2.15.2 一致，代码未变故结论不变）：
1. 缺失项不是显式 fail-open 分支，而是「静默不检查」——合法性校验通过即放行，未比对创建者授权上限；
2. 路由层已有基础门禁（api_key.manage + 角色 + 组织归属），并非完全无防护，故不标 FAIL_OPEN；
3. 但核心不变量（Key 权限 ⊆ 创建者可授予权限）无代码强制，理论提权路径未闭合；
4. 本阶段为治理脚本修复，授权边界禁止修改 backend，故不实施、仅复核。

## 4. 残留理论威胁（未做运行验证，仅源码推断）

| 场景 | 当前行为 | 潜在后果 |
|---|---|---|
| 低权限角色请求更高 role_code | role_code 合法即过路由门 | 可能创建超自身角色的 Key |
| 请求自身不拥有的 permission_codes | 码合法即过 | Key 权限超出创建者上限 |

## 5. 后续建议（不在本阶段授权范围）

1. Service 层 `create_api_key` 增加 creator AuthContext 入参；
2. 基于 Resolver 计算 creator 逐品牌 grantable_permissions 与 grantable_roles；
3. 校验 `role_code ∈ grantable_roles` 且 `permission_codes ⊆ grantable_permissions`；
4. 不满足即 fail-closed（403），并补后端业务测试（届时 BUSINESS_TEST_EXECUTED 才可置 YES）。

## 6. 边界声明

本审计是**静态源码事实复核**，未运行后端、未构造请求验证，因此 `BUSINESS_TEST_EXECUTED = NO` 维持；治理脚本 70/70 通过与本不变量是否强制无因果关系，不得据此宣布 I2 已 enforce。
