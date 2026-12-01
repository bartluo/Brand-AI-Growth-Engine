# 阶段 16（RBAC 多租户安全）独立验收报告

| 项目 | 内容 |
|---|---|
| 验收日期 | 2026-11-27 |
| 验收对象 | Brand AI Growth Engine — M15 RBAC / 多租户隔离 / 安全加固 |
| 验收方式 | 真实运行（pytest + HTTP 攻击重放 + DB 核验 + AST 静态扫描），非代码走读推定 |
| 后端实例 | `127.0.0.1:8001`（宽松模式）、`127.0.0.1:8002`（`RBAC_STRICT=true`，同一数据库） |
| **最终结论** | **CONDITIONAL PASS（有条件通过）** |

---

## 一、结论摘要

核心多租户隔离机制在严格模式下经真实攻击重放验证有效（**15/15 场景符合预期**），全量自动化测试 **136/136 通过**，验收中发现的 3 个 P0/P1 缺陷已修复并复测通过。但存在 4 项必须在生产上线前闭环的加固缺口（默认宽松模式、端点级权限覆盖不足、审计用户关联缺失、API Key 隔离旁路），故评定为 **有条件通过**，而非无条件 PASS。

| 验收维度 | 结果 | 关键证据 |
|---|---|---|
| A. 角色 / 权限码体系 | ✅ PASS | DB 实测 6 角色 / 31 权限码 / 82 映射，层级递减合理 |
| B. 全量自动化测试 | ✅ PASS | `136 passed in 11.99s`，零失败 |
| C. 多租户隔离攻击（15 场景） | ✅ PASS | strict 实例 15/15 MATCH（401/403/200 全部符合预期） |
| D. API 端点权限保护扫描 | ⚠️ PARTIAL | 124 端点仅 9 个有端点级权限依赖，115 个仅靠中间件 |
| E. JWT / APIKey / 中间件 / 限流 / 审计 | ⚠️ PARTIAL | 认证/限流/安全头有效；审计 user_id 关联缺失 |

---

## 二、验收 A：角色与权限码体系 —— PASS

### A1. 数据库真实数据核验（`SessionLocal` 直查）

```
roles: 6
  ['analyst','brand_manager','content_editor','org_admin','super_admin','viewer']
permissions: 31
role_permissions 映射: 82
```

权限码按模块分布：

| 模块前缀 | 数量 | 模块前缀 | 数量 |
|---|---|---|---|
| brand | 5 | knowledge | 4 |
| content | 5 | growth | 4 |
| org | 3 | ai_test | 3 |
| team | 3 | report | 2 |
| cost | 1 | audit | 1 |

各角色权限映射数（层级递减，符合最小权限设计）：

| 角色 | 权限映射数 | 说明 |
|---|---|---|
| super_admin | **0** | 不走 role_permissions，靠 JWT `is_super_admin` 布尔旗标无条件放行（DB 实测 1 个超管用户） |
| org_admin | 31 | 全量权限 |
| brand_manager | 24 | |
| content_editor | 12 | |
| analyst | 9 | |
| viewer | 6 | 只读基线 |

### A2. 权限解析器（[resolver.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/resolver.py)）代码审查

- `ResolvedUser.load()` 四条品牌归属路径完整：① super_admin→全部品牌；② `UserOrgMember`(org_admin)→组织下品牌；③ `TeamMember`→团队下品牌；④ `UserBrandPermission`→直接绑定。
- 每次请求 `load()` 重新查库（`_loaded` 仅请求内缓存），用户被禁用 / 移出组织后，**下一次请求权限即时失效**，无陈旧会话风险。
- 角色优先级 `super_admin(6) > org_admin(5) > brand_manager(4) > content_editor(3) > analyst(2) > viewer(1)`，多路径取最高角色，逻辑正确。

---

## 三、验收 B：全量自动化测试 —— PASS

命令：`python -m pytest tests/ --tb=line`

```
136 passed, 1 warning in 11.99s   （退出码 0，零失败）
```

测试覆盖 21 个测试文件、136 个用例，关键模块：fact_api(2)、m12 系列 fact_granular/intent/platform(8+8+12=28)、
m13_growth(19)、m14_production(6)、provider_stability(29)，以及 analyzer / content / growth / ssrf / scoring 等。

> 验收期间曾出现 `test_fact_api` 2 例失败（401），根因与修复见第六节 P0-3，修复后全量恢复 136/136。

---

## 四、验收 C：多租户隔离攻击重放（15 场景）—— PASS

命令（strict 实例 + 真实 API Key）：

```
$env:BAGE_TEST_BASE="http://127.0.0.1:8002"
$env:BAGE_API_KEY="bage_***"
python scripts/test_isolation_15.py
```

结果（脚本：[test_isolation_15.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/scripts/test_isolation_15.py)，明细 JSON：`backend/scripts/_iso_attack_results.json`）：

```
隔离攻击结果: 15/15 场景符合预期
```

| # | 场景 | 期望 | 实际 | 判定 |
|---|---|---|---|---|
| S01 | 匿名访问 victim 品牌 | 401 | 401 `RBAC_AUTH_REQUIRED` | MATCH |
| S02 | 匿名 + 伪造 API Key | 401 | 401 `RBAC_AUTH_REQUIRED` | MATCH |
| S03 | 用户 B 经 **path** 访问 A 的品牌 | 403 | 403 `RBAC_BRAND_ACCESS_DENIED` | MATCH |
| S04 | B 经 **query** `brand_id=` 访问 A | 403 | 403 | MATCH |
| S05 | B 经 **JSON body** `brand_id` 访问 A | 403 | 403 | MATCH |
| S06 | A 访问自己品牌（合法） | 200 | 200 | MATCH |
| S07 | B 访问自己品牌（合法） | 200 | 200 | MATCH |
| S08 | B 向 A 品牌创建事实 | 403 | 403 | MATCH |
| S09 | B 改 A 品牌事实（path UUID） | 403 | 403 | MATCH |
| S10 | B 访问 A 竞品（query scope） | 403 | 403 | MATCH |
| S11 | B 看 A 增长任务 | 403 | 403 | MATCH |
| S12 | B 看 A 内容主题 | 403 | 403 | MATCH |
| S13 | B 看 A 产品 | 403 | 403 | MATCH |
| S14 | B 看 A 网站审计 | 403 | 403 | MATCH |
| S15 | 有效 API Key 匿名访问 | 200 | 200 | MATCH（**见遗留问题 L3**） |

关键确认：

- **三层 brand_id 提取全部生效**：path UUID（S03/S09）、query 参数（S04/S10–14）、JSON body（S05/S08）。
- **401 与 403 语义区分正确**：无凭证 → 401；有 JWT 但越权 → 403。
- S06/S07 在修复品牌归属缺陷前为 403 MISMATCH，修复后转 200 MATCH（见 P0-3）。

---

## 五、验收 D：API 端点权限保护扫描 —— PARTIAL

命令：`python scripts/audit_endpoints.py`（AST 静态扫描全部 router 端点的 FastAPI 依赖）

```
总端点数: 124
显式权限保护端点: 9
无端点级权限依赖端点: 115
```

### 有显式保护的 9 个端点

`auth /me`、`brands POST`、`competitors`（3 个，`_validate_brand_access`）、
`knowledge /search`、`rbac` 的 organizations/teams/brands members（3 个，`require_permission`/`require_role`）。

### 风险分析（115 个"裸"端点）

这 115 个端点本身不带 `require_permission` / `require_role` 依赖，在 strict 模式下分两类：

1. **带 brand_id 的端点**（facts / products / content / website_audits 等）：仍被 `BrandAccessMiddleware`
   品牌隔离兜底，跨租户访问会被 403 拦截 —— 隔离有效，但**缺少角色级动作控制**
   （例如 viewer 理论上可调用写操作，只要品牌归属命中）。
2. **不带 brand_id 的端点**（`dashboard/summary`、`growth/plan`、`content_strategy/*`、
   `rbac` 的 GET roles/permissions、`health/ai/*` 等）：`BrandAccessMiddleware` 因提取不到 brand_id 而
   **直接放行**，strict 模式下匿名也可到达路由。这是纵深防御缺口（见遗留问题 L2）。

> 注：`rbac.py` 中部分管理端点（GET organizations、GET roles/permissions、POST users 之外的成员查询）
> 也落在 115 个裸端点内，建议补齐 `require_permission`。

---

## 六、验收 E：认证 / 中间件 / 限流 / 审计 / 安全头 —— PARTIAL

脚本：[verify_security_e.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/scripts/verify_security_e.py)

### E1. 中间件链顺序 —— PASS

[main.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/main.py#L63-L74) 注册顺序（Starlette 后 add 先执行），
请求方向外→内实测符合设计：

```
SecurityHeaders → CORS → RateLimit → Audit → BrandAccess → Auth → route
```

`AuthMiddleware` 最外层先注入 `current_user`，`BrandAccessMiddleware` 内层读取做隔离，顺序正确。

### E2. JWT 认证 —— PASS

| 攻击 | 实测响应 |
|---|---|
| 伪造乱码 token `Bearer not.a.valid.jwt` | `401 RBAC_AUTH_REQUIRED`，"JWT 无效: Invalid header padding" |
| 错误签名 token | `401 RBAC_AUTH_REQUIRED`，"Signature verification failed" |

[jwt.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/jwt.py) 基于 PyJWT 校验签名 + 过期 + `type` 区分 access/refresh，失败抛 `ValueError` 由中间件统一转 401。

### E3. API Key 认证 —— PASS（隔离旁路另记 L3）

- 伪造 `X-API-Key: bage_WRONG_KEY` → `401 RBAC_AUTH_REQUIRED`。
- 有效 API Key → 放行（S15 已验证）。
- [security.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/core/security.py) 用 `hmac.compare_digest` 恒定时间比较，防时序侧信道。
- 注意：`APIKeyMiddleware` 类已定义但**未在 main.py 注册**，当前 API Key 校验实际由 `AuthMiddleware`/`BrandAccessMiddleware` 内联完成（功能等价，存在两套实现的维护风险，见 L5）。

### E4. 限流 —— PASS

对无 brand_id 端点连续请求（默认 60 次/分钟/key）：

```
连续请求 61 次后首次 429: 第 61 次
429 响应头: x-ratelimit-limit=60, x-ratelimit-remaining=0, retry-after=34
```

滑动窗口在第 61 次精确触发，限流头齐全。Redis 不可用时降级为进程内存限流（单 worker 有效）。

### E5. 安全响应头 —— PASS

`/health` 实测 5 项安全头全部下发：

```
x-content-type-options: nosniff
x-frame-options: DENY
referrer-policy: strict-origin-when-cross-origin
permissions-policy: camera=(), microphone=(), geolocation=()
content-security-policy: default-src 'self'; ...
```

HSTS 仅在生产 HTTPS（非 localhost）下发，逻辑正确。

### E6. 审计日志 —— PARTIAL

`audit_logs` 表正常写入，实测 **937 条**，含 method/path/status_code/duration_ms/ip/user_agent。
但发现 **`user_id` 列全部为 NULL**：[audit.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/core/audit.py#L41)
读取 `request.state.user_id`，而 `AuthMiddleware` 只注入了 `request.state.current_user`，字段名不匹配，
导致审计无法关联到具体 JWT 用户（见遗留问题 L4）。

---

## 七、验收期间发现并修复的 P0/P1 缺陷

### P0-1：登录/注册/刷新 500（DetachedInstanceError）— 已修复并复测

- **根因**：[auth.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/auth.py) 中
  `_issue_tokens(user.id)` 在 `with SessionLocal()` 块外访问已 detached 的 ORM 实例属性，触发 `DetachedInstanceError` → 500。
- **修复**：register / login / refresh 三处均在会话块内提取 `user_id = user.id`，块外只用标量变量。
- **复测**：register 200 / login 200 / refresh 200（[verify_p0.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/scripts/verify_p0.py) 实测）。

### P0-2：业务异常被校验异常处理器吞掉并二次崩溃 — 已修复并复测

- **根因**：`AppError` 派生自 `RequestValidationError`，Starlette 按基类匹配到 validation handler，
  `exc.errors()` 的 `ctx` 含 bytes 导致 `json.dumps` 崩溃 → 重复注册用户本应 409 却返回 500。
- **修复**：[exceptions.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/core/exceptions.py)
  增加 `_jsonable()` 清洗不可序列化字段，并对 `AppError` 子类用 `isinstance` 分支保留原 code/message/status。
- **复测**：重复注册返回 `409 Conflict`（不再 500）。

### P0-3：创建品牌后创建者无法访问自己的品牌（403）— 已修复并复测

- **根因**：`create_brand` 原先不写 `brand.org_id` 也不写 `UserBrandPermission`，
  resolver 四条归属路径全部 miss → 中间件判越权 403。
- **修复**：[brands.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/brands.py#L35-L63)
  创建品牌时，已登录用户自动写入 `org_id`（取自 `org_roles`）+ 一条
  `UserBrandPermission(role_code='brand_manager')`；同时保留宽松模式匿名兼容（改用 `get_current_user`，
  匿名时不写归属、不阻断旧测试）。
- **复测**：
  - DB 直查确认 `brand.org_id=96723a6f...` 且 UBP 行 `(user, brand_manager)` 均落库；
  - S06/S07 由 403 MISMATCH 转为 200 MATCH；
  - 全量 pytest 恢复 136/136（修复中途曾因 `get_resolved_user` 强制登录导致 test_fact_api 401，已通过匿名兼容改法解决）。

### P1：test_m13 / test_m14 外键失败 — 已修复（前置条件）

- **根因**：Stage 16 数据清理 TRUNCATE 了 brands 表，测试硬编码的固定 UUID 品牌
  `9c17ffa4-2c4d-42b6-856b-0e4ccefefd48` 消失，触发外键违约。
- **修复**：新增 [conftest.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/tests/conftest.py)
  session 级 autouse fixture，幂等 seed 该品牌。m13(19)+m14(6) 共 25 例全部通过。

---

## 八、遗留问题清单（生产上线前必须闭环）

| 编号 | 严重度 | 问题 | 建议 |
|---|---|---|---|
| **L1** | 高 | [.env](file:///d:/Brand%20AI%20Growth%20Engine/.env) 未配置 `RBAC_STRICT`，默认 `false`，本地实例中间件跳过隔离 | 生产环境置 `RBAC_STRICT=true`（`validate_production()` 已强制校验，未开则拒绝启动，防线存在但需确保环境变量注入） |
| **L2** | 高 | 115/124 端点无端点级权限依赖；不带 brand_id 的端点在 strict 下仍匿名可达，且缺角色级动作控制（viewer 可命中写操作） | 为写操作补 `require_permission(...)`，为无 brand_id 的管理/仪表盘端点补认证与角色依赖，建立纵深防御 |
| **L3** | 中 | 有效 API Key 匿名访问**绕过品牌隔离**（S15 实测 200），属设计决定但风险高 | 文档明确 API Key 为服务间可信调用凭证；生产改为按 Key 绑定可访问品牌范围，而非全量放行 |
| **L4** | 中 | 审计日志 `user_id` 全为 NULL，无法追溯操作人 | `AuditMiddleware` 改读 `request.state.current_user["user_id"]`（或 AuthMiddleware 同时写 `state.user_id`） |
| **L5** | 低 | `APIKeyMiddleware` 已实现但未注册，与中间件内联 API Key 校验形成两套逻辑 | 统一到一处实现并注册，删除冗余，避免策略漂移 |
| **L6** | 低 | [BrandOut](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/schemas/brand.py#L45-L50) 未暴露 `org_id`/`team_id`，响应看不到品牌归属（DB 数据正确） | 若前端需展示归属，在 schema 补字段；纯后端隔离不受影响 |

---

## 九、最终判定

**CONDITIONAL PASS（有条件通过）**

- **通过依据**：严格模式下多租户隔离经 15 个真实攻击场景全部验证有效（401/403/200 语义正确，
  三层 brand_id 提取全覆盖）；RBAC 6 角色 / 31 权限码 / 82 映射数据完整且层级合理；
  136 个自动化测试全绿；JWT 签名校验、限流、安全头、审计落库均实测有效；验收发现的 3 个 P0 缺陷已修复复测。
- **条件**：上线生产前须闭环 L1（开启 strict）、L2（端点级权限纵深防御）、L4（审计用户关联），
  并对 L3（API Key 旁路）出具明确的风险接受或范围绑定方案。L5/L6 可纳入后续迭代。
- 在上述高严重度遗留项闭环前，**不建议**直接以当前默认配置暴露到生产环境。
