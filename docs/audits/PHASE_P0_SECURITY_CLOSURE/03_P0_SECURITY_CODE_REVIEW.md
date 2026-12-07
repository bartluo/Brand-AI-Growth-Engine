# P0 安全修复代码复核报告

**任务编号：** PHASE-P0-SECURITY-CLOSURE-001
**复核范围：** 提交 `8132c03b06fb63a6599e51604ecda0670764a8ff` 相对 `47d39446c6fd40c72453d0709804299eaffe1cd2` 的全部变更
**复核日期：** 2026-12-07

---

## 一、修改文件与关键函数

| 文件 | 关键函数 / 行号 | 变更目的 |
|---|---|---|
| [backend/app/routers/auth.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/auth.py) | `_org_slug` L45-L46；`register` L49-L109（冲突检查 L61-L69） | P0-01：公开注册只创建新组织 |
| [backend/app/routers/rbac.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/rbac.py) | `TENANT_ROLE_CODES` L53-L57；`_validate_tenant_role` L60-L70；`add_org_member` L184/L194；`add_team_member` L260/L268；`grant_brand_access` L304/L314；`create_user` L386-L387 | P0-02：租户角色写入 fail-closed |
| [backend/app/auth/resolver.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/resolver.py) | `TENANT_ROLE_CODES` L42；`load` 三处过滤 L91-L93 / L110-L112 / L126-L128；`primary_role` L177-L189 | P0-02：租户级 super_admin 不再被解析为平台身份 |
| [backend/app/auth/dependencies.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/dependencies.py) | `require_role` L89-L123（super_admin 分支 L104-L113） | P0-02：平台身份只认 `ctx.is_super_admin` |
| [backend/app/routers/commercial.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/commercial.py) | `_assert_brand_access` L18-L36；`_assert_brand_exists` L38-L41；`get_usage` L68-L73；`get_ai_costs` L78-L95 | P0-03：商业数据资源级品牌校验 |
| [backend/app/routers/knowledge.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/knowledge.py) | `_check_brand` L25-L41；`upload_document` L44-L107（授权 L54-L56、提交异常清理 L100-L106） | P0-04：multipart 上传品牌授权与文件一致性 |
| [backend/tests/test_p0_security_closure.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/tests/test_p0_security_closure.py) | 24 个测试用例 + 隔离闸门 + 清理 fixture | 攻击复现与回归 |
| [backend/tests/test_stage16_1_startup_policy.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/tests/test_stage16_1_startup_policy.py) | `_reset_env` L16-L28 | 测试环境隔离 |
| `backend/scripts/p0a1_*.py`、`p0a_security_fixes.py` | 由 `tests/` 迁移 | 诊断脚本不再被 pytest 收集 |
| [.github/workflows/ci.yml](file:///d:/Brand%20AI%20Growth%20Engine/.github/workflows/ci.yml) | pytest 步骤说明 L85-L89 | CI 说明与现状一致 |

---

## 二、权限调用链复核

### 2.1 JWT 请求

```text
AuthMiddleware.dispatch
  → decode_token(access)
  → _build_jwt_context
      → ResolvedUser.load
          → users.is_super_admin            （唯一平台身份来源）
          → user_org_members（仅 5 个租户角色）
          → team_members（仅 5 个租户角色）
          → user_brand_permissions（仅 5 个租户角色）
      → ctx.role_code = resolved.primary_role()
  → request.state.auth = ctx
  → BrandAccessMiddleware（path/query/JSON body 品牌）
  → 端点依赖：
      require_permission(...)  权限码
      require_role(...)        角色；super_admin 必须 ctx.is_super_admin
      资源级品牌校验：
        commercial._assert_brand_access
        knowledge._check_brand
```

### 2.2 API Key 请求

```text
AuthMiddleware.dispatch
  → authenticate_db_key / authenticate_static_env_key
      → AuthContext(auth_type="api_key", brand_ids=作用域, is_super_admin=False)
  → 端点依赖同上；API Key 的 brand_ids 参与 can_access_brand 判定
```

### 2.3 租户角色写入链

```text
POST /rbac/organizations/{org_id}/members  → require_permission("org.manage_users")
  → _assert_org_access(ctx, org_id)
  → _validate_tenant_role(db, role_code)   → 拒绝 super_admin / 未知角色
  → 写 user_org_members

POST /rbac/teams/members                   → require_permission("team.edit")
  → _assert_org_access(ctx, team.org_id)
  → _validate_tenant_role(db, role_code)
  → 写 team_members

POST /rbac/brands/{brand_id}/members       → require_permission("brand.manage_members")
  → _assert_org_access(ctx, brand.org_id)
  → _validate_tenant_role(db, role_code)
  → 写 user_brand_permissions
```

### 2.4 超级管理员创建链

```text
POST /rbac/users
  → require_role("super_admin") → 仅 ctx.is_super_admin=True 放行
  → UserCreate.is_super_admin 仅在此入口写入
```

---

## 三、潜在副作用与兼容性

| 项 | 评估 | 结论 |
|---|---|---|
| 公开注册行为变化 | 过去“同名组织 = 加入”，现在返回 409 | 预期的安全收口；新组织注册、登录、/auth/me 均保持可用（测试覆盖） |
| 历史租户级 `super_admin` 记录 | 解析时被忽略，用户失去该“角色”带来的品牌访问 | 符合 fail-closed 要求；未修改数据库数据 |
| 真实超级管理员 | `ctx.is_super_admin` 来自 users 表实时查询 | 能力不受影响；测试覆盖 `/audit-logs` 与 `POST /rbac/users` |
| 普通 org_admin / brand_manager / team 管理 | 五个租户角色仍可写入 | 原有测试（stage16.1.1、stage17 wave2）全部通过 |
| 匿名访问（dev 宽松模式） | `rbac_strict=false` 时保持历史兼容 | 与既有行为一致；生产强制 strict（`validate_production` 已要求） |
| usage / ai-costs 不存在品牌 | 普通用户 403（不泄露），super_admin 404 | 安全一致；`test_p0_03_nonexistent_brand_consistent` 覆盖 |
| knowledge 上传 | 授权提前到文件读取之前；提交失败删除文件 | 合法流程仍为 202 + pending + 入队；测试覆盖 |
| JWT 中的 `role_code` 快照 | 仍由 `_issue_tokens` 写入，但中间件每请求查库覆盖，不采信快照 | 既有 RISK-BE-1 修复保持不变，本阶段未回退 |
| CI 测试收集 | 4 个诊断脚本迁出 `tests/` | 收集从 `TypeError` 恢复为 265 用例 |

---

## 四、独立复核结论

1. **入口完整性**：全仓库 `role_code` 写入点已逐一检查。`rbac.py` 三个租户入口全部接入 `_validate_tenant_role`；`api_keys.py` 与 `api_key_service.py` 原本即拒绝 `super_admin`；`users.is_super_admin` 仅 `POST /rbac/users` 可写。
2. **解析完整性**：org / team / brand 三条路径均已过滤非法角色；`primary_role()` 有第二道防御；`can_access_brand` 仅使用 `accessible_brand_ids`，非法角色不会扩大品牌集合。
3. **判定完整性**：`require_role("super_admin")` 已改为检查 `ctx.is_super_admin`，不再因字符串角色放行；匿名与 401/403 语义保持。
4. **资源隔离**：commercial 两个接口在读取前完成品牌授权；knowledge 上传在文件操作前完成授权，越权无文件/无记录/无入队。
5. **测试可信度**：攻击测试在修复前真实失败、修复后全部通过；全量 265 通过；未跳过测试、未删除断言。

**复核结论：四项 P0 修复的入口、解析、判定、资源隔离与测试证据形成闭环，未发现遗漏的同类入口。**

### 遗留风险（不阻塞本阶段）

- JWT payload 中仍保留 `role_code` 快照字段（中间件不采信），属于历史兼容字段，未在本阶段删除。
- dev 宽松模式匿名的历史兼容语义仍存在；生产通过 `validate_production()` 强制 `RBAC_STRICT=true`。
- 数据库中可能仍存在历史非法租户级 `super_admin` 记录，本阶段按要求不清理，仅保证解析 fail-closed。
- P1 级别的其余隔离问题、RLS、完整 E2E、Worker 运行验证与部署演练不在本阶段范围。
