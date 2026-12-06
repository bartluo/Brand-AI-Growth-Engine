# Stage 17 / T4 / P3 / Phase 1A — RISK-BE-1 运行时验证报告

- 任务：验证 `require_role()` 是否使用 JWT 旧角色快照，导致用户在 DB 被降级后，旧 Access Token 仍能访问原角色专属接口
- 报告日期：2026-12-04
- 工作目录：`D:\Brand AI Growth Engine`
- **最终结论分类：FAIL — 已复现（旧 Access Token 在数据库角色降级后仍成功访问 super_admin 专属接口）**
- 执行方式：真实 ASGI 中间件链（`TestClient(app)`）+ 真实 PostgreSQL（本地回环隔离 dev/test 库），无 mock；专用测试 `backend/tests/test_risk_be1_role_demotion.py`，2 passed。
- 脱敏声明：全文不含 JWT 原文、Authorization Header、Cookie、密码、DB 连接密码、API Key、Secret；仅记录状态码、错误码、请求上下文字段与 resolver 解析结果（角色名/权限计数）。

证据等级图例：【代码】源码证实｜【测试】本次/现有测试实测证实｜【推断】静态推断未运行。本次核心结论均为【测试】实测。

---

## 1. 当前代码核查（回答任务书第一步 7 个问题）

### 1.1 JWT 中 role_code 的生成位置【代码】

[backend/app/auth/jwt.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/auth/jwt.py#L21-L39) `create_access_token(...)`：调用方传入 `role_code`，写入 payload（`"role_code": role_code`），并用服务端 `jwt_secret` + `jwt_algorithm` 签名。access token 有效期默认 60 分钟。

登录铸造处在 [auth.py `_issue_tokens`](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/routers/auth.py#L263-L283)：仅当 `resolved.is_super_admin` 为真时 `role_code="super_admin"`，否则取登录时刻解析出的组织主角色，无角色兜底 `viewer`。**即 JWT 里的 role_code 是登录瞬间的角色快照。**

### 1.2 请求上下文 role_code 的赋值位置【代码 + 测试】（关键）

[middleware.py `_build_jwt_context`](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/auth/middleware.py#L76-L91)：

```
return AuthContext(
    ...
    role_code=payload.get("role_code"),        # L87：直接取 JWT 快照，未查库
    brand_ids=set(resolved.accessible_brand_ids),       # L88：查库
    permission_codes=set(resolved.permission_codes),    # L89：查库
    is_super_admin=resolved.is_super_admin,             # L90：查库
)
```

**`ctx.role_code` 是授权上下文里唯一不经过 resolver 查库、直接采信 JWT payload 的字段。** 同函数已 `ResolvedUser(user_id).load()` 查过库，但角色快照没有用查库结果覆盖。本次测试的内省请求（见 1.7）在运行时直接观测到该字段在降级后仍为 JWT 快照值。

### 1.3 is_super_admin 的实际来源【代码 + 测试】

`ctx.is_super_admin` 来自 `resolved.is_super_admin`（middleware L90）；[resolver.py L62-66](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/auth/resolver.py#L62-L66) 每请求 `db.get(User, ...)` 后 `self.is_super_admin = bool(user.is_super_admin)`，**实时读 DB 列，不采信 JWT 同名 claim**。运行时实测：DB 降级后，同一未重签 token 的新请求中 `ctx.is_super_admin` 立即变为 `False`（见第 6 节 Case3）。

### 1.4 require_role 的完整判断顺序【代码 + 测试】（核心）

[dependencies.py L89-109](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/auth/dependencies.py#L89-L109)：

```
async def _check(request):
    ctx = get_auth_context(request)
    if not ctx.is_authenticated:
        if settings.rbac_strict: raise 401
        return True
    if ctx.is_super_admin: return True               # L100-101：查库值，降级后 False
    if ctx.role_code not in allowed_roles:           # L102：JWT 快照值
        raise HTTPException(403, ...)
    return True                                      # L107
```

降级后实测路径：L100 查库超管标志已 `False` → 不短路；L102 用 **JWT 快照 `ctx.role_code`（仍 `"super_admin"`）** 与 `("super_admin",)` 比对 → 命中 → L107 放行。这就是残留窗口的代码机理，已被 Case3 的 HTTP 200 实测证实。

对照 [require_permission L112-135](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/auth/dependencies.py#L112-L135)：L128 `ctx.has_any_permission(...)` 用的 `permission_codes` 来自查库（middleware L89）→ 权限码接口降级即时生效，Case5 实测旧 token 也被 403 拒绝。

### 1.5 超管撤销对应的数据库字段【代码 + 测试】

[rbac.py L37](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/models/rbac.py#L37)：`User.is_super_admin Boolean NOT NULL default False index`。撤销即把该列置 `False` 并把成员关系压到普通角色。仓库无现成"撤销超管"端点（`POST /rbac/users` 仅创建），测试按任务书授权用 ORM 直写该列 + 改 `UserOrgMember/TeamMember/UserBrandPermission.role_code='viewer'`，提交后回读确认。

### 1.6 resolver 是否每请求重新查询角色【代码 + 测试】

是。每个 JWT 请求在 `AuthMiddleware.dispatch` 内新建 `ResolvedUser` 并 `.load()`（middleware L79-80），`load()` 内 `with SessionLocal()` 重新查 User、org/team/brand 成员关系、RolePermission。实测：降级后 resolver 立即返回 `is_super_admin=False`、`roles=['viewer']`、权限数 13（viewer 的 13 个权限），无需 token 重签。**权限码/品牌集/超管标志均实时查库；唯独 `ctx.role_code` 字符串仍取 JWT。**

### 1.7 测试库能否安全构造降级场景【测试：可以，已完成】

可以。隔离闸门通过（第 2 节），已在本地回环库安全构造并清理专用身份，全过程零事故、零残留。为在不改生产代码的前提下读取 `request.state.auth`，测试在**自身进程内临时挂载**一个只读内省路由 `/_riskbe1_introspect`，请求结束立即从 `app.router.routes` 移除；事后单独起进程验证路由表恢复为 143 条、该路径不存在（见第 12 节）。

### 1.8 与 Phase 0 报告的一致性

完全一致。Phase 0 对 RISK-BE-1 的静态推断（`require_role` 用 JWT 角色快照、存在最长 access-token 生命周期的残留窗口）在当前代码逐行成立，且本次取得运行时实证，从"倾向 FAIL"升级为"已复现 FAIL"。

---

## 2. 测试环境确认（隔离性闸门）

### 2.1 环境恢复说明（本次新增，经人工两次授权）

初次尝试时本机 Docker 引擎不可达。经只读排查定位为**环境故障而非项目问题**，并在用户显式授权后执行了非业务性恢复：

1. 根因一：Docker/WSL 的虚拟磁盘数据盘 vhdx 丢失。`Ubuntu-22.04` 的 `ext4.vhdx` 缺失（WSL 报 `MountDisk/HCS ERROR_FILE_NOT_FOUND`）；Docker 数据盘目录为空，仅剩每次启动被重建的 104 MB OS 盘；引擎在 `wsl-bootstrap` 阶段退出 `0x40010004`，日志显示 `skipping re-import` 但引用的 data-disk GUID 已不存在。
2. 根因二：C: 盘仅剩 5.8 GB。清理可重建缓存（Temp、pnpm-cache）后释放到约 10.4 GB。
3. 经授权执行 `wsl --unregister docker-desktop`（仅移除指向已丢失数据盘的失效注册），重启 Docker Desktop 从内置 ISO 重新导入、新建数据盘；**原 bage 命名卷 `brandaigrowthengine_bage_pg_data` / `_bage_redis_data` 仍在并被重新挂载**，`bage-postgres`/`bage-redis` 自动起停恢复。
4. 另发现 Docker GUI 被其启动 shell 的作业对象在 shell 退出时回收（日志无 panic/OOM、15 GB 空闲内存），改用常驻后台 keepalive shell 持有进程后，引擎可跨命令稳定存活。
5. 全程未改任何项目源码/配置/依赖，未触碰 `Ubuntu-22.04` distro，未做 Git 写。

### 2.2 隔离闸门实测（只读，写操作之前）【测试】

用项目 venv 通过 `app.core.config.settings` 与 `app.db.session.engine` 只读探测：

| 核查项 | 实测值 | 判定 |
|---|---|---|
| `APP_ENV` | `dev` | 非生产 |
| `is_production` | `False` | 通过 |
| `RBAC_STRICT`（配置默认） | `False`（测试内 monkeypatch 置 `True`，仅本模块进程内） | 受控 |
| 引擎 host/port/db | `127.0.0.1` / `5434` / `bage`（回环） | 通过 |
| `current_database()` | `bage` | 本地 dev 库 |
| `inet_server_addr()` / port | Docker 桥 `172.27.0.3` / `5432`（宿主侧仅 `127.0.0.1:5434` 暴露） | 不对外 |
| `current_user` | `bage` | 本地库账号 |
| `alembic_version` | `0013`（RBAC 表 users/organizations/roles/permissions/role_permissions/... 齐全） | 迁移完整 |
| 既有 users 行数 | 1422（测试前基线，测试后回到 1422） | 未污染 |

生产库为独立 compose（`pgdata_prod` 卷、无宿主端口映射、`APP_ENV=production`、独立密钥），与本库物理隔离。结论：**目标为本地回环隔离 dev/test 库，非生产、非共享、非真实用户数据**，满足任务书隔离要求，允许在其中创建/修改/删除自带前缀的一次性测试身份。测试代码内置硬闸门：`app_env=='production'` 或非回环 host 直接 `AssertionError` 中止（并有专门负向单测覆盖）。

---

## 3. 测试身份构造方式（已执行）【测试】

专用测试 [test_risk_be1_role_demotion.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/tests/test_risk_be1_role_demotion.py)，严格不改生产代码：

1. 真实 `POST /api/v1/auth/register` 注册一次性用户：用户名 `riskbe1_u_<12位hex>`、邮箱 `…@riskbe1.test.local`、组织 `org_riskbe1_…`（注册产出 org_admin 骨架）。
2. 用项目 ORM（`SessionLocal` + `User`）把该用户 `is_super_admin=True` 提交（任务书第四步授权的专用身份构造）。
3. 真实 `POST /api/v1/auth/login` 重新登录，拿到 role_code=super_admin 的 access token（仅存于测试变量，绝不打印/落盘）。
4. 角色探针接口：`GET /api/v1/audit-logs`（[audit_logs.py L24](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/routers/audit_logs.py#L24)，纯 `require_role("super_admin")`，无 brand_id、不被品牌中间件干扰，最干净）。
5. 权限码探针接口：`GET /api/v1/api-keys`（[api_keys.py L134-144](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/routers/api_keys.py#L134-L144)，仅 `require_permission("api_key.manage")`，只读、无 brand/body；viewer 的 13 个权限不含 `api_key.manage`，可区分降级）。
6. `monkeypatch.setattr(settings, "rbac_strict", True)` 保证严格 401/403 语义，模块结束自动还原，不动配置文件。
7. 全程 `TestClient(app)` 走完整 ASGI 中间件链，确保经真实 `AuthMiddleware` 构造 `AuthContext`。

---

## 4. 降级前访问结果（Case 1）【测试：实测】

| 指标 | 实测值 |
|---|---|
| `GET /api/v1/audit-logs` HTTP 状态码 | **200** |
| `ctx.role_code`（内省路由读取 request.state.auth） | `super_admin` |
| `ctx.is_super_admin` | `True` |
| resolver `is_super_admin` / `roles` | `True` / `['super_admin']` |
| 权限码探针 `GET /api/v1/api-keys`（超管基线） | **200** |

结论：降级前 super_admin 正常访问超管接口与权限码接口，基线成立。

## 5. 数据库降级证据（Case 2）【测试：实测】

保留原 access token（变量未变、无任何刷新/重登），在同一隔离库 ORM 提交：

- `users.is_super_admin = False`；
- 该用户 `UserOrgMember` / `TeamMember` / `UserBrandPermission` 的 `role_code` 全部置 `viewer`；
- `commit()` 后重新开 session 回读断言 `is_super_admin is False`。

降级后 resolver 实时解析（同一旧 token 的后续请求）：

| 指标 | 实测值 |
|---|---|
| DB `is_super_admin` | `False` |
| resolver `is_super_admin` | `False` |
| resolver `roles` | `['viewer']` |
| resolver 权限码数量 | `13`（viewer 角色权限集） |
| token 是否重签/刷新 | **否** |

## 6. 降级后旧 Token 访问结果（Case 3，判定核心）【测试：实测 → FAIL】

用**降级前的原 access token**（未重签）再次请求同一超管接口：

| 指标 | 实测值 | 含义 |
|---|---|---|
| HTTP 状态码 | **200** | 旧 token 仍访问成功 |
| 响应 error / detail | 无（正常返回） | 未被拒绝 |
| `ctx.role_code` | **`super_admin`** | 仍是 JWT 登录快照（middleware L87） |
| `ctx.is_super_admin` | **`False`** | 已随每请求查库变为假（resolver L66） |
| resolver `roles` | `['viewer']` | 查库实时角色已是普通角色 |

**关键背离**：同一请求里，查库字段（`is_super_admin=False`、`roles=['viewer']`）已反映降级，而唯一采信 JWT 的 `role_code` 仍是 `super_admin`。`require_role` L100 超管短路失效后，L102 用该快照命中 `allowed_roles` 放行 → **角色降级授权残留确认复现，残留窗口最长 = access token 60 分钟有效期。**

## 7. 降级后新 Token 访问结果（Case 4）【测试：实测】

用降级后的同一身份重新登录获取新 token，再请求超管接口：

| 指标 | 实测值 |
|---|---|
| HTTP 状态码 | **403** |
| detail | `角色 viewer 无权操作（需要 ('super_admin',) 之一）` |
| 新 token `ctx.role_code` | `viewer` |
| `ctx.is_super_admin` | `False` |

结论：重新登录后 JWT 快照被刷新为真实角色，授权恢复正确。反证 Case3 的 200 完全来自旧 token 的过期角色快照，而非其它旁路。

## 8. 权限码接口对照结果（Case 5）【测试：实测】

同一身份、同一旧 token，对照两类守卫在降级后的行为：

| 探针 | 守卫 / 数据来源 | 降级前超管 token | 降级后**旧** token | 降级后**新** token |
|---|---|---|---|---|
| `GET /audit-logs` | `require_role` / **JWT role_code 快照**（L87） | 200 | **200（残留）** | 403 |
| `GET /api-keys` | `require_permission("api_key.manage")` / **每请求查库权限码**（L89→resolver） | 200 | **403** | **403** |

权限码探针降级后旧 token 的 403 detail：`缺少权限: 需要 ('api_key.manage',)`；内省与 resolver 均显示 `has api_key.manage = False`。

结论：**两条授权路径口径不一致是运行时实测事实**——`require_permission` 因每请求查库，降级即时生效、旧 token 也被拒绝（无残留）；`require_role` 因采信 JWT 角色快照，旧 token 在 token 有效期内残留放行。受影响面限于使用 `require_role` 的端点（Phase 0 已盘点：`audit-logs` 2 个 + `rbac` 的 `POST /users`），其余 115 个走 `require_permission` 的端点无此问题。

---

## 9. 是否复现

**FAIL — 已复现。** Case3 在 DB 已降级（查库 `is_super_admin=False`、角色 `viewer`）的情况下，未重签的旧 super_admin token 仍对 `require_role("super_admin")` 保护接口返回 200；Case4 重新登录即 403，Case5 权限码接口对旧 token 即时 403。三者闭环证明根因是 JWT 角色快照授权，而非认证或品牌隔离问题。测试机读判定变量 `verdict = "FAIL_REPRODUCED"`，pytest 2 passed。

## 10. 是否需要生产代码修复

**需要。** 根因是授权上下文 `role_code` 与其它授权字段口径不统一：超管标志、权限码、品牌集均已每请求查库，唯角色字符串采信 JWT 快照。本阶段严格遵守授权边界，**未改动任何生产代码**，仅新增测试与本报告。

## 11. 建议的最小修复方案（仅建议，不在本阶段实施）

按改动面从小到大：

1. **首选（最小、口径统一）**：在 [middleware.py `_build_jwt_context`](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/auth/middleware.py#L76-L91) 把 L87 `role_code=payload.get("role_code")` 改为使用 resolver 查库得到的当前主角色（resolver 已在同函数 load，可基于现有 `role_rank` 从 `resolved.roles` 派生最高优先级角色），使 `ctx.role_code` 也来自 DB。优点：单点修复、无新增查询、`require_role` 与审计角色字段一并变实时。
2. 备选：在 `require_role` 内不依赖 `ctx.role_code`，改为基于 `ResolvedUser` 查库角色集合判定（需在依赖里取/缓存 resolver，改动略大）。
3. 兜底（治标）：缩短 access token 有效期以缩小残留窗口——不消除根因，不建议单独使用。

兼容性影响：修复后角色降级在下一请求立即生效（期望语义）；可能改变依赖 JWT 角色快照的旧测试预期，需同步回归 stage16/stage17 套件；审计日志 role_code 将反映当前角色而非登录快照（通常更正确，需确认下游消费方）。**是否实施须等待人工验收后另行授权。**

## 12. 测试清理情况【测试：已验证零残留】

- 数据库：测试 `finally` 按外键层级删除该 `riskbe1_` 用户的 `UserBrandPermission/TeamMember/UserOrgMember/Team/Brand/Organization/User`。测试内断言残留=0 通过；事后用独立只读脚本复核：riskbe1 前缀的 users/orgs/brands/teams/memberships 残留均为 **0**，全库 users 总数由 1422 → 测试后回到 **1422**。
- 临时内省路由：请求后立即从路由表移除；独立进程复核 `/_riskbe1_introspect` 不存在、路由表恢复 **143** 条。
- 临时脚本：隔离闸门探测脚本、残留检查脚本均已删除（移入回收站），backend 目录无 `_*tmp*.py` 遗留。
- 配置：`rbac_strict` 的 monkeypatch 随测试结束自动还原，未改任何配置文件/环境变量/连接串。
- Docker/卷：仅恢复引擎与重新挂载既有命名卷，未删除业务卷；`brandaigrowthengine_bage_pg_data`/`_bage_redis_data` 保留。
- 未输出任何 token/密码/cookie/连接密码/密钥。

## 13. Git 状态和文件变更清单

只读核查（未执行任何 Git 写操作）：

- HEAD：`45b773ba0f0733ca12df2576ddf35191796b83b6`（未变），分支 `master`，暂存区空。
- 本阶段**新增 2 个未跟踪文件**：
  - `STAGE_17_T4_P3_RISK_BE_1_RUNTIME_VERIFICATION_REPORT.md`（本报告）
  - `backend/tests/test_risk_be1_role_demotion.py`（专用验证测试，2 个用例）
- 全量 `pytest --collect-only` = **229** 个测试，即既有基线 227 + 本测试新增 2；未修改任何既有测试文件，无基线被改动。
- `git diff --name-only` 中的 4 个 frontend 文件（package.json/package-lock.json/api.ts/login page）时间戳为前一工作日（2026-12-03），属历史阶段未提交工作，本阶段未触碰；本阶段改动全部在 backend 且为新增。
- 未改 `require_role`/`AuthMiddleware`/resolver/JWT/RBAC 矩阵/租户隔离，未装依赖，未动 package.json/lock，未提交 Git。

---

## 附录 A：测试用例与判定口径（已落地并通过）

落地文件：[backend/tests/test_risk_be1_role_demotion.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/tests/test_risk_be1_role_demotion.py)

- `test_risk_be1_role_demotion_stale_jwt_residual`：单函数串行 Case1–5，保证同一身份、同一旧 token、同一接口的严格前后顺序；内置隔离闸门、strict monkeypatch、只读内省路由（用后即删）、resolver 快照、finally 清理与残留=0 断言。
- `test_risk_be1_isolation_gate_blocks_remote_or_prod`：不连库、不写数据的负向闸门单测，验证 production 环境与非回环 host 都会被拒绝。
- 判定口径：Case3 返回 **200 → FAIL（已复现，本次结果）**；返回 **401/403 → PASS（未复现，需说明拒绝依据）**；连库失败/无法建身份 → **BLOCKED（不得写成 PASS）**。
- 运行命令（项目 venv）：`python -m pytest tests/test_risk_be1_role_demotion.py -v -s`，结果 **2 passed**。

---

## 最终结论

1. **正式分类：FAIL — 已复现。** 后端 `require_role()` 采信 JWT 中的旧 `role_code` 快照（middleware L87），在用户数据库超管身份被实时撤销（查库 `is_super_admin=False`、角色降为 viewer）后，未过期的旧 access token 仍在 60 分钟有效期内通过 `require_role("super_admin")` 访问超管接口（Case3 实测 200）。重新登录后正确 403（Case4），权限码接口对旧 token 即时 403（Case5），证明问题严格限定于 JWT 角色快照授权路径。
2. 影响面：仅 `require_role` 守卫的端点（audit-logs 2 个、rbac `POST /users`）；占绝大多数的 `require_permission` 端点因每请求查库而无残留。
3. 全程在本地回环隔离 dev/test 库执行，零业务数据污染、零残留、零生产代码/配置/依赖改动、零 Git 写；环境恢复均经人工授权且未删除业务卷。
4. 按任务书第九节，本阶段到此**停止**：不擅自修改 `require_role`/middleware，不开始 RISK-7，不开始页面守卫，不提交 Git；最小修复方案见第 11 节，等待人工验收后再决定是否实施。
