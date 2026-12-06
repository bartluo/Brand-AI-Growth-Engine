# Stage 17 / RBAC P1 / Phase 2.2 — Final Report

**文档提交 HEAD**：当前待提交（本修订前 HEAD=2885896）
**源码调查基线**：`319615241cb33f961905653af0ec831e7060aab1`
**本轮修订日期**：2026-12-06
**审计性质**：只读文档修订 + 源码证据核验 + API Key 专题深度审查
**前序**：Phase 1（跨品牌隔离调查）+ Phase 2（设计草案）+ Phase 2.1（六文档交叉一致性修订）

---

## 一、Git 基线确认

| 项 | 值 |
|---|---|
| **当前 HEAD（2.2 修订前）** | `2885896ab0ac3f1fc6a22c92c9d7ae8e335b9d26` |
| **父提交** | `5dbe791872a40df06ad5bf112cfea7cae12a219c` |
| **源码调查基线** | `3196152`（auth 模块最后一次源码变化的提交）|
| **3196152→2885896 源码变化** | **0 个 Python 文件变化**。7 次提交全是 Markdown 设计文档 |
| **工作树** | 6 份 Phase 2.2 修订文件待提交 |

---

## 二、本轮关键新发现

| # | 发现 | 之前状态 | 本轮定位 |
|---|---|---|---|
| **1** | **api_keys.py create_key 未调用 _resolve_requester_org** | Phase 1/2/2.1 未发现 | **CODE_PATH_CONFIRMED V-1 漏洞** |
| **2** | **api_keys.py create_key 无任何创建者权限校验** | Phase 2.1 只标记 UNKNOWN | **CODE_PATH_CONFIRMED V-2 漏洞**：viewer 理论上可创建 brand_manager Key |
| **3** | **permission_codes 白名单不校验创建者是否拥有这些权限** | Phase 2.1 未定位 | **CODE_PATH_CONFIRMED V-3 漏洞** |
| **4** | **空白 permission_codes 语义**（None 和 [] 都是角色全部权限）| Phase 2.1 未深入 | api_key_service.py L95+L122 的 `if []:` 是 falsy — **不是安全漏洞，是语义模糊** |
| **5** | **API Key 不存在 KP-1/KP-2 漏洞** | Phase 1 把 JWT 和 API Key 同等视为跨品牌漏洞 | **修正**：API Key 用交集（白名单∩角色权限）、严格 scoped_brand_ids、固定 role_code — **比 JWT 安全得多** |
| **6** | **JWT 和 API Key 必须分开进入 require_permission** | Phase 2 用 ResolvedUser(ctx.user_id) 不成立（API Key user_id=None）| **修正**：双路径 — JWT→Resolver；API Key→ApiKey 记录 |

---

## 三、JWT vs API Key 安全边界对比（完整）

| 维度 | JWT | API Key | 比较 | 源码 |
|---|---|---|---|---|
| user_id | ✅ 有（payload.sub）| ❌ None | 关键差异 | middleware.py:86 vs api_key_service.py:129 |
| permission_codes | **全品牌并集**（❌ 漏洞）| **白名单 ∩ 角色权限**（✅ 安全）| **API Key 更安全** | resolver.py L120~131 vs api_key_service.py L121~125 |
| brand_ids | 所有 membership 并集（❌ 漏洞）| scoped_brand_ids 严格受限（✅）| **API Key 更安全** | resolver.py L135~138 vs api_key_service.py L113~118 |
| role_code | 全局最高聚合（❌ 漏洞）| 固定单值（✅）| **API Key 更安全** | resolver.py L164~177 vs api_key_service.py L132 |
| is_super_admin | Resolver 判断 | 恒 False | **API Key 更安全** | api_key_service.py L135 |
| 创建者权限校验 | N/A（身份认证）| **❌ create_key 缺失** | 独立安全缺陷 | api_keys.py L87~128 vs L154 |
| 撤销即时 | ✅ 每次 Resolver 查库 | ✅ status+revoked_at 每次校验 | 都安全 | — |
| 跨组织隔离 | 可能（多 membership）| ✅ org_id FK 强制 | **API Key 更安全** | api_key_service.py L78~84 |
| RolePermission 联动 | N/A（每次查库）| ✅ 每次查 RolePermission | 一致 | api_key_service.py L121 |

---

## 四、修复策略（v3）

### 双路径 per-brand 权限检查

**JWT 路径修复**（require_permission 内）：
```python
if ctx.auth_type == "jwt":
    resolved = ResolvedUser(ctx.user_id)  # user_id 有值
    resolved.load()
    role = resolved.brand_roles.get(target_brand)
    if not role: raise 403
    per_brand_perms = _role_permissions(db, role)
    if not any(c in per_brand_perms for c in codes): raise 403
```

**API Key 路径修复**（require_permission 内）：
```python
if ctx.auth_type == "api_key":
    if not target_brand:
        raise 403  # fail-closed
    # API Key 的 permission_codes 已经是交集，brand_ids 严格受限
    # 直接检查即可（BrandAccessMiddleware 已拦截越权 brand_id）
    if not ctx.has_any_permission(codes): raise 403
```

### 独立安全修复（创建者权限校验）

**SF-1（必须独立修复，不需业务决策）**：
```python
# api_keys.py create_key L87~128 加：
_resolve_requester_org(ctx, body.org_id)  # 像 revoke_key 一样调用

# 加创建者在目标角色上的权限检查
creator_role = ResolvedUser(ctx.user_id).load().primary_role()
if role_rank(body.role_code) > role_rank(creator_role):
    raise HTTPException(403, "API Key 角色不得高于创建者自身")
```

---

## 五、六文件交叉一致性检查结果

| 维度 | 结果 | 证据 |
|---|---|---|
| Git HEAD 引用统一 | ✅ 6 份文件明确区分：提交 HEAD=2885896 / 源码基线=3196152 | 每份文件头部 |
| 业务决策编号统一 | ✅ RBAC-D1~D8 + APIKEY-D1~D10（共 14 项）| Business Decision Register |
| 漏洞定位统一 | ✅ KP-1~KP-5（JWT 跨品牌）+ V-1~V-3（API Key 创建）| Test Design + Final Report |
| API Key 安全边界一致 | ✅ 所有文件都明确 API Key **无 KP-1/KP-2 漏洞** | API Key Design + Test Design |
| 修复方案一致 | ✅ 双路径 per-brand + 独立创建者校验 | Remediation Design + Final Report |
| 测试覆盖 | ✅ T1~T15（JWT）+ TAK-1~TAK-15（API Key）= 26 项 | Test Design |

---

## 六、阻塞实施的前置条件

| 优先级 | 前置 | 负责方 | 状态 |
|---|---|---|---|
| 🔴 **必须先** | **RBAC-D7**: 三层权限分类 | 架构 + 产品 | **UNKNOWN** |
| 🔴 **必须先** | **RBAC-D6**: api_key.manage 作用域 | 架构 + 安全 + 产品 | **UNKNOWN** |
| 🔴 **必须先** | **RBAC-D1**: org_admin 继承规则 | 产品 + 安全 | **UNKNOWN** |
| 🔴 **必须先** | **APIKEY-D7**: create_key 创建者权限校验明确 | 安全 + 产品 | **UNKNOWN** |
| 🟡 建议 | RBAC-D8: 无 brand_id fail-closed | 产品 + 安全 | **UNKNOWN** |
| 🟡 建议 | SF-1/SF-2/SF-3（创建者权限校验代码修复）| 开发 | **待实施**（不需业务决策）|
| 🟡 建议 | 修复方案选定并签署 | 架构负责人 | **未签署** |
| 🟡 建议 | 正式书面修复授权 | 项目负责人 | **未签署** |

---

## 七、剩余设计缺陷

| # | 缺陷 | 严重度 | 说明 |
|---|---|---|---|
| D-1 | create_key 无创建者权限校验（V-1/V-2/V-3）| **P0** | CODE_CONFIRMED 漏洞，viewer 可创建高权限 Key |
| D-2 | permission_codes 白名单不校验创建者是否拥有（V-3）| **P0** | 同上 |
| D-3 | RBAC-D7 + D6 + D1 + APIKEY-D7 未签署 | **P0** | 阻塞所有修复方向 |
| D-4 | middleware.py L81 next(iter(org_roles)) org_id 不确定 | P1 | multi-org 用户 ctx.org_id 不稳定 |
| D-5 | api_keys.py 路由无 brand_id/org_id 作用域（RBAC-D6）| P1 | 待业务决策 |
| D-6 | 无真实运行复现验证 | P2 | 静态分析有信心，但修复后应做 T1~TAK-1 最小集 |

---

## 八、关键声明

> **文档修订完成 ≠ 漏洞已修复 ≠ 业务决策已签署 ≠ 实施授权已获得**
> **JWT 和 API Key 必须分开处理**（JWT→Resolver；API Key→ApiKey 记录），**不得强行共用 ResolvedUser**（API Key user_id=None）
> **API Key 比 JWT 安全得多**（交集 vs 并集；严格 scoped_brand_ids vs 全局并集；固定 role_code vs 全局最高）
> **创建者权限校验 V-1/V-2/V-3 是明确安全底线缺陷，不依赖业务决策**

---

## 九、停止声明

本轮完成六份 Phase 2.2 修订文档后立即停止。

- ❌ 代码修改（Python/TS/SQL/配置/测试）
- ❌ 数据库连接/迁移
- ❌ 测试写操作
- ❌ Git 写操作（6 份修订文件待用户授权提交）
- ❌ RBAC P1 实施
- ❌ API Key 创建者校验修复
- ❌ 业务决策签署

**等待项目负责人审查 + 14 项业务决策明确 + 正式书面修复授权。**

---

**最终状态**：DESIGN_REVIEW_COMPLETE / BUSINESS_DECISION_REQUIRED / NOT_READY_FOR_IMPLEMENTATION
**未签署决策**：**14 项全部 UNKNOWN**（RBAC-D1~D8 + APIKEY-D1~D10）
**独立安全缺陷**：**V-1/V-2/V-3**（create_key 创建者权限校验缺失 — 建议优先修复，不需业务决策）
