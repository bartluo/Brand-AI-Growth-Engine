# Stage 17 / RBAC P1 / Phase 2.5 — Business Decision Register (v6)

**修订前 HEAD**：`01057a3c41c9425301528a38289b60d5a742c75a`
**源码调查基线**：`3196152`
**修订日期**：2026-12-06
**唯一权威编号源**：RBAC-D1~D8（8 项）+ APIKEY-D1/D2/D4/D7/D9/D10（6 项）= **共 14 项**
**强制安全不变量（不进入本 Register）**：见 §零
**废弃编号**：APIKEY-D3/D5/D6/D8（不存在）

---

## 零、强制安全不变量（不交由业务决策）

| # | 不变量 | 强制执行 |
|---|---|---|
| I-1 | API Key 的有效权限不得超过创建者在目标组织、目标品牌和授权委托范围内有权授予的权限 | ✅ create_key 逐品牌校验 V-1~V-4 |
| I-2 | organization_all Key 在 RBAC-D1 未决前 fail-closed | ✅ 禁止创建（raise 403）|
| I-3 | JWT 请求时必须按目标品牌检查权限 | ✅ require_permission + require_role 双通道修复 |

---

## 一、RBAC-D* 系列（8 项）

| 编号 | 问题 | 选项 | 影响范围 | 关联源码 | 状态 | 前置 |
|---|---|---|---|---|---|---|
| **RBAC-D1** | org_admin 是否天然继承组织下全部品牌权限？| A) 是 B) 否 | 所有 org_admin 用户品牌级操作 | resolver.py L79~95 | **UNKNOWN** | — |
| **RBAC-D2** | TeamMember 角色是否自动传递到 team 下全部品牌？| A) 是 B) 否 | 所有 TeamMember 授权路径 | resolver.py L96~109 | **UNKNOWN** | — |
| **RBAC-D3** | 同一品牌 UBP vs TeamMember 冲突时角色优先级？| A) 取最高 B) UBP 优先 C) 拒绝冲突 | 混合授权路径 | resolver._set_brand_role() | **UNKNOWN** | — |
| **RBAC-D4** | Team 是否允许跨组织关联品牌？| A) 不允许 B) 允许 | Team 组织边界 | Team.org_id | **UNKNOWN** | — |
| **RBAC-D5** | 多组织用户默认 org 选择规则？| A) 全局最高角色 org B) 登录时选 C) 请求头指定 | middleware.py L81 next(iter) bug | middleware.py L81 | **UNKNOWN** | 独立 bug |
| **RBAC-D6** | **api_key.manage 权限作用域**？| A) SYSTEM（super_admin 独占）B) ORGANIZATION（org_admin 管组织内 Key）C) BRAND（brand_manager 管品牌 Key）| api_keys.py 路由修复方向 | api_keys.py L85~149 | **UNKNOWN（核心）**| — |
| **RBAC-D7** | **权限码三层最终分类**？| 见 PERMISSION_SCOPE_INVENTORY §二 | 全部权限码 | RolePermission 表 | **UNKNOWN（核心）**| — |
| **RBAC-D8** | **无 brand_id 的品牌级请求 fail-closed？**| A) 拒绝（推荐）B) 默认品牌 C) 推断 | JWT + API Key 通用 | dependencies.py | **UNKNOWN** | — |

## 二、APIKEY-D* 系列（6 项）

| 编号 | 问题 | 选项 | 影响范围 | 关联源码/漏洞 | 状态 |
|---|---|---|---|---|---|
| **APIKEY-D1** | 创建者降级后 Key 权限是否跟随收缩？| A) 是（需 creator_role_snapshot）B) 否（Key 独立实体）| 长期 API Key 安全 | api_key_service.py L127~137 | **UNKNOWN** |
| **APIKEY-D2** | 是否允许 role_code=super_admin 的 System API Key？| A) 需要 B) 不需要（CI/CD 用专用机制）| api_key_service.py L68~69 | api_key_service.py L68~69 | **UNKNOWN** |
| **APIKEY-D4** | **空白 permission_codes 语义**？| A) None 和 [] 都取角色全部权限（当前）B) []=空权限 C) []=默认基线 | API Key 权限 | api_key_service.py L95 + L122 | **UNKNOWN**（不是安全漏洞）|
| **APIKEY-D7（重定义）**| **是否允许独立的"委托授权"机制**（创建者签署委托书 + Key 带委托审计记录）？| A) 不允许（严格逐品牌校验）B) 允许但需独立审计机制 | 强制基础校验已执行（I-1），此项讨论委托场景 | api_keys.py | **UNKNOWN** |
| **APIKEY-D9** | organization_all API Key 无 brand_id 请求？| A) fail-closed B) 仅组织级操作 C) 允许 | API Key 全局作用域 | api_key_service.py L113~116 | **UNKNOWN** |
| **APIKEY-D10** | 创建者删除后 Key 行为？| A) 自动 revoke B) 保留 created_by=null（当前）C) 保留不变 | ApiKey FK SET NULL | models/api_key.py | **UNKNOWN** |

## 三、关联矩阵

| 决策 | 关联决策 | 关联漏洞 | 关联测试 | 关联源码 |
|---|---|---|---|---|
| RBAC-D7 | RBAC-D1, RBAC-D6, RBAC-D8 | KP-1/KP-2 | T1~T11 | resolver.py |
| RBAC-D6 | APIKEY-D7, RBAC-D7 | KP-5 | T6, TAK-1 | api_keys.py |
| RBAC-D1 | RBAC-D7 | KP-1 | T3, T8 | resolver.py |
| RBAC-D8 | APIKEY-D9 | KP-2 | T4, TAK-6 | dependencies.py |
| APIKEY-D7 | RBAC-D6 | —（基础校验 I-1 已强制执行）| — | api_keys.py L87~128 |
| APIKEY-D4 | — | 语义模糊（非漏洞）| TAK-3, TAK-4 | api_key_service.py L95, L122 |
| APIKEY-D1 | APIKEY-D10 | — | TAK-8, TAK-9 | ApiKey FK SET NULL |

---

## 四、阻塞链（必须先明确）

```
RBAC-D7 三层权限分类（所有决策的前提）
  ├─ RBAC-D6 api_key.manage 作用域明确
  │     └─ APIKEY-D7 create_key 创建者权限校验（V-1/V-2/V-3 漏洞修复条件）
  ├─ RBAC-D1 org_admin 继承规则
  └─ RBAC-D8 无 brand_id fail-closed（JWT+API Key 通用安全）
```

---

## 五、独立安全修复（不属于业务决策范畴）

| 漏洞 | 源码 | 修复 | 是否需要业务决策 |
|---|---|---|---|
| **V-1** create_key 未调用 _resolve_requester_org | api_keys.py L87~128 vs L154 | 加调用 | **否（标准安全实践）** |
| **V-2** create_key 无创建者权限校验 | api_keys.py L87~128 | 加校验（角色+品牌）| **否（安全底线）** |
| **V-3** permission_codes 不校验创建者是否拥有 | api_keys.py L107~112 | 加创建者权限交集校验 | **否（标准安全）** |
| SF-2 空白 permission_codes 语义模糊 | api_key_service.py L95+L122 | 文档明确 | **是（APIKEY-D4）** |

**原则**：创建者权限校验 V-1/V-2/V-3 是**明确的安全底线缺陷**（viewer 理论上可创建 brand_manager Key 并授权给任意品牌），应**在业务决策之外优先修复**，除非产品明确表示允许该行为。

---

**状态**：14 项全部 BUSINESS_DECISION_REQUIRED + V-1/V-2/V-3 安全底线缺陷建议优先独立修复（不需业务决策）
