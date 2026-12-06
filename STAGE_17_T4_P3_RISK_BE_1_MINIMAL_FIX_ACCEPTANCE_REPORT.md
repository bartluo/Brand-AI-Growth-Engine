# Stage 17 / T4 / P3 / Phase 1B — RISK-BE-1 最小修复与回归验收报告

- 任务：修复 `AuthContext.role_code` 采信 JWT 登录角色快照导致的"降级后旧 Access Token 授权残留"，使角色降级在下一次请求立即生效。
- 报告日期：2026-12-04
- 工作目录：`D:\Brand AI Growth Engine`
- 上游依据：Phase 1A《STAGE_17_T4_P3_RISK_BE_1_RUNTIME_VERIFICATION_REPORT.md》结论 **FAIL — 已复现**（旧 token 降级后访问 `require_role("super_admin")` 接口返回 200）。
- **最终结论：PASS — 旧 Token 降级残留已消除，全部必要测试通过，无严重回归。**
- 边界遵守：未改 JWT 签名算法/Secret/有效期、未改 RBAC 权限矩阵、未改租户隔离、未改认证入口、未改前端、未装依赖、未改 Docker 卷/迁移、未做任何 Git 写操作；历史未提交工作原样保留。
- 脱敏声明：全文不含 JWT 原文、Authorization Header、Cookie、密码、连接密码、API Key、Secret。

证据等级图例：【代码】源码证实｜【测试】本次真实运行时实测｜【核查】只读比对。核心安全结论均为【测试】。

---

## 1. 修复前根因

Phase 1A 已用真实 ASGI 中间件链 + 真实回环 PostgreSQL 复现：

- `AuthContext` 中 `is_super_admin`、`permission_codes`、`brand_ids` 均由 `ResolvedUser` 每请求查库得到，唯独 `role_code` 直接取 JWT payload 的登录快照。
- 修复前 [middleware.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/auth/middleware.py) `_build_jwt_context()` 中为 `role_code=payload.get("role_code")`。
- 用户 DB 超管被撤销、角色降为 viewer 后，查库字段已反映降级（`is_super_admin=False`、resolver `roles=['viewer']`），但 [require_role](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/auth/dependencies.py#L89-L109) 的超管短路（L100）失效后，L102 仍用 JWT 快照 `role_code="super_admin"` 命中 `allowed_roles` 放行。
- 残留窗口最长 = access token 有效期（60 分钟）。受影响面仅 `require_role` 端点（audit-logs 2 个 + rbac `POST /users`）；115 个 `require_permission` 端点因查库本就无此问题。

## 2. 实际采用的修复方式

单点修复，授权上下文角色改为"每请求查库的权威主角色"，与同上下文其它授权字段口径统一：

1. 在 [resolver.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/auth/resolver.py) 的 `ResolvedUser` 上新增 `primary_role()`，复用 `load()` 已查库的 `self.roles`，**不新增任何数据库查询**。
2. [middleware.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/auth/middleware.py) `_build_jwt_context()` 将 `role_code` 由 `payload.get("role_code")` 改为 `resolved.primary_role()`。
3. 同一请求内向后兼容的 `request.state.current_user["role_code"]` 改为与 `AuthContext.role_code` 同源（`ctx.role_code`），消除并行的陈旧快照面。

满足任务书第二步全部约束：

| 约束 | 落实情况 |
|---|---|
| 不再以 JWT 旧 role_code 作为授权依据 | 是，中间件不再读 `payload["role_code"]` 赋权 |
| 不增加重复 DB 查询 | 是，`primary_role()` 复用本次请求已 `load()` 的 `roles`，无新查询 |
| 不改 JWT 认证与签名验证 | 是，`jwt.py`、签名校验逻辑零改动 |
| 不改权限码/品牌解析 | 是，`permission_codes`/`brand_ids` 赋值行未动 |
| 超管语义保持 | 是，超管 `roles=["super_admin"]`（rank 6 最高），`primary_role()` 仍返回 `super_admin`，且 `is_super_admin` 短路不变 |
| 降级后旧 token 下一次请求用 DB 当前角色 | 是，实测 Case3 由 200 变 403（见第 5 节） |
| 不就高臆造主角色 | 是，采用权威 `ROLE_PRIORITY` 确定性取最高，规则唯一可复现 |
| 角色缺失/未知/空集 fail-closed，不回退 JWT 快照 | 是，仅采信 `role_rank>0` 的已知角色，否则返回 `None`，绝不读 JWT |

## 3. 修改文件与代码位置

仅 2 个生产文件、2 个测试文件，无其它生产改动。

### 3.1 生产文件（2）

- [backend/app/auth/resolver.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/auth/resolver.py)（`git diff --stat`：+15 行）
  - 新增 `ResolvedUser.primary_role() -> str | None`：`self.load()` 后过滤 `role_rank(code) > 0` 的已知角色，空则 `None`，否则 `max(..., key=role_rank)`。
- [backend/app/auth/middleware.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/auth/middleware.py)（+8/-2 行，含注释）
  - `_build_jwt_context()`：`role_code=resolved.primary_role()`（替换 `payload.get("role_code")`）。
  - `AuthMiddleware.dispatch` 内 `current_user` dict：`"role_code": ctx.role_code`（替换 `payload.get("role_code")`）。

### 3.2 测试文件（1 改 + 1 新增）

- 改：[backend/tests/test_risk_be1_role_demotion.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/tests/test_risk_be1_role_demotion.py)（Phase 1A 验证测试翻转为修复后回归，见第 10 节）。
- 新增：[backend/tests/test_risk_be1_primary_role_fix.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/tests/test_risk_be1_primary_role_fix.py)（12 用例，覆盖 B/C/D/E）。
  - 收尾阶段修复了该文件自身的一处**测试夹具清理缺陷**（非生产代码问题）：初版 `_cleanup` 仅经 `UserOrgMember` 反查 org，而 fail-closed 用例在测试体内删光成员关系，导致 teardown 漏删 org 与注册默认 Team，产生孤儿数据。已改为按 org 名称前缀 `org_riskbe1_%` 独立发现、并集成员反查，且零残留断言由"仅查 User"强化为 users/orgs/teams/brands 四类对象全 0。详见第 10.1 节。

### 3.3 明确未修改（任务书第八节举证）

前端代码、依赖文件（package*.json、requirements）、Docker 配置与数据卷、生产环境配置、JWT Secret、数据库迁移（alembic）、RBAC 权限矩阵（角色/权限/角色-权限种子）、租户隔离实现（`BrandAccessMiddleware`、`resource_guard`）—— 全部零改动。`git diff --stat` 中 tracked 改动仅 `middleware.py`、`resolver.py` 两个后端文件属于本阶段；其余 4 个 frontend 文件为历史阶段未提交工作，本阶段未触碰。

## 4. 角色解析规则（只读核查结论，非按变量名臆断）

【代码】基于 [resolver.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/auth/resolver.py) 实际实现：

1. **权威优先级 `ROLE_PRIORITY`**：`viewer=1 < analyst=2 < content_editor=3 < brand_manager=4 < org_admin=5 < super_admin=6`；`role_rank(code)` 查表，**未知角色返回 0**。专项测试断言该序列严格单调递增且无并列。
2. **角色聚合来源**：`load()` 合并三条路径——组织成员 `UserOrgMember.role_code`、团队成员 `TeamMember.role_code`、直接品牌授权 `UserBrandPermission.role_code`，去重进入 `self.roles`。
3. **超管规则**：`User.is_super_admin=True` 时短路，`roles=["super_admin"]` 且授予全部权限；用户不存在或非 active 时 `roles=[]`、权限为空。
4. **唯一主角色确定方式**：`primary_role()` 在已知角色（rank>0）中取 rank 最大者。多角色聚合时结果确定、可复现，不随机、不就高臆造；该"取最高"与登录签发 `_issue_tokens` 既有主角色选择语义一致（正常稳定用户登录快照本就是其最高角色），故对正常用户无行为变化。
5. **fail-closed**：未知角色 rank=0 被过滤；若全部角色未知或角色集为空，返回 `None`。`require_role` 中 `None not in allowed_roles` → 403，不会继承任何 JWT 高权限快照。

## 5. 旧 Token 降级前后对比（Case A，核心回归）【测试】

同一真实链路（`TestClient(app)` + 真实回环 PG）、同一未重签 token：

| 阶段 | 接口 | 修复前(Phase 1A) | 修复后(Phase 1B) |
|---|---|---|---|
| 降级前（DB 仍是超管） | `GET /api/v1/audit-logs` | 200 | **200**（基线保持） |
| DB 降级（is_super_admin=False，成员角色→viewer，不重登/不刷新） | — | resolver `roles=['viewer']`、权限 13 | 同左 |
| 降级后**旧 token** 再访问同接口 | 同接口 | **200（残留，FAIL）** | **403（已拒绝）** |
| 同请求 `ctx.role_code` | — | `super_admin`（JWT 快照） | **`viewer`（查库主角色）** |
| 同请求 `ctx.is_super_admin` | — | `False` | `False` |

机读 verdict 由 `FAIL_REPRODUCED` 变为 **`FIXED_STALE_TOKEN_DENIED`**。403 detail：`角色 viewer 无权操作（需要 ('super_admin',) 之一）`。这是本阶段最重要的回归断言，已固化在测试中。

## 6. 新 Token 验证（Case B）【测试】

降级后用同一身份重新登录获取新 token：

- `ctx.role_code == "viewer"`（专项测试精确断言）；
- 超管接口 `GET /api/v1/audit-logs` → **403**，detail 含 `super_admin`；
- viewer 正常权限能力未被误伤：权限码探针 `GET /api/v1/api-keys`（需 `api_key.manage`，viewer 无此码）返回 **403 且为"缺权限"语义**（`缺少权限: 需要 ('api_key.manage',)`），证明是权限判定而非认证失败，普通登录/认证链路正常。

## 7. 超管正常行为验证（Case C）【测试】

对仍具 DB 超管身份（`is_super_admin=True`）的用户：

- `GET /api/v1/audit-logs` → **200**；
- 内省 `ctx.role_code == "super_admin"`；
- 权限码探针 `GET /api/v1/api-keys` → **200**（超管短路全权限保持）。

结论：修复未削弱任何在任超管能力。

## 8. 普通角色回归结果（Case D）【测试】

参数化覆盖五类普通角色 `org_admin / brand_manager / content_editor / analyst / viewer`，每类：

1. `ResolvedUser.primary_role()` 与请求内省 `ctx.role_code` 都严格等于 DB 当前角色；
2. 访问 super_admin 专属接口均 **403**，detail 为 `角色 <该角色> 无权操作…`；
3. `resolved.is_super_admin is False`，无普通角色被误判为超管。

另含优先级单调性测试，确认 `ROLE_PRIORITY` 严格递增、无并列。完整后端套件（含既有 RBAC matrix、endpoint permissions、auth unification、CORS 鉴权等）241 项全绿，未出现正常用户被错误拒绝。

## 9. 异常角色 fail-closed 验证（Case E）【测试】

| 异常场景 | 构造 | 实测 |
|---|---|---|
| 伪造高角色 claim 的旧 token | 合法签名但 `role_code="super_admin"` claim，DB 实际 viewer | `ctx.role_code='viewer'`，超管接口 **403**，claim 被忽略 |
| role_code claim 与 DB 不符（缺失/低值） | claim `viewer`，DB 实际 analyst | 以 DB 为准 `ctx.role_code='analyst'`，超管接口 403 |
| 未知角色 | 成员角色改成 `ghost_unknown_role`（rank=0） | `primary_role() is None`；带 super_admin 快照 token 的 `ctx.role_code is None`，接口 403 |
| 空 roles | 删除全部成员关系 | `primary_role() is None` |
| 多角色聚合 | org=viewer + team=analyst + brand=brand_manager | 确定性取最高 `brand_manager`，超管接口 403 |

全部异常状态均不继承 JWT 高权限快照，满足 fail-closed。

## 10. Phase 1A 测试结果

[test_risk_be1_role_demotion.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/tests/test_risk_be1_role_demotion.py) 保留全部隔离闸门、`riskbe1_` 前缀身份、脱敏与 finally 零残留清理机制，仅把原先"固化 BUG 行为"的断言改写为修复后安全语义（任务书第三步允许且要求的调整）：

- Case3 断言由"旧 token 200、`ctx.role_code=='super_admin'`"翻转为"必须 401/403、`ctx.role_code != 'super_admin'`"；
- verdict 机读值改为 `FIXED_STALE_TOKEN_DENIED` / `STILL_VULNERABLE`，最终断言前者；
- Case4 强化为精确断言 `ctx.role_code == 'viewer'`；Case5 权限码对照（旧/新 token 均 403）保留。

旧断言为何不再正确：它把漏洞的错误行为（JWT 快照授权）当成预期；新断言保护的安全语义是"授权角色必须等于 DB 当前角色，降级即时生效"。**结果：2 passed**，隔离闸门负向用例仍在。

### 10.1 测试夹具孤儿数据泄漏的发现、修复与复核（据实记录，不掩饰）

收尾复核时发现初版新测试的清理逻辑存在缺陷，并已完整闭环：

1. **现象（独立复核，非测试自证）**：在回环隔离库按 `org_riskbe1_%` 前缀核查，发现 **6 个 0 成员孤儿 Organization，每个各被 1 个 Team 引用**（注册流程 `routers/auth.py` 会为新 org 自动创建名为"默认团队"的 Team + TeamMember），0 brand、0 user。
2. **机理（代码证实）**：`test_unknown_and_empty_roles_fail_closed` 为构造"空 roles"在测试体内删除了全部 `UserOrgMember`；初版 `_cleanup` 用 `select(UserOrgMember.org_id).where(user_id==uid)` 反查 org，成员行已空 → org 发现集为空 → 跳过 Team/Organization 删除分支。该文件历史运行 6 次，每次泄漏 1 org + 1 team，累积 6 组。测试之所以仍"通过"，是因为旧 fixture 的零残留断言只检查 User（用户行确为 0），未覆盖 org/team/brand。
3. **修复（仅测试代码）**：`_cleanup` 改为 org 发现 = 成员反查 **∪** `Organization.name LIKE 'org_riskbe1_%'` 前缀独立发现；team/brand 同步按 org 归属并集发现；按外键顺序（UserBrandPermission→TeamMember→UserOrgMember→Team→Brand→Organization→User）删除。新增 `_riskbe1_residuals()` 并把 fixture 收尾断言强化为 `{"users":0,"orgs":0,"teams":0,"brands":0}` 全等。
4. **存量清理（隔离库、先查后删）**：用一次性脚本（带 `app_env!=production`、`is_production=False`、回环 host 三重闸门；仅删名称前缀匹配且 UUID 命中复核清单的 org；删除前断言 0 成员、0 brand）清除 6 个孤儿 org 及其 6 个 team。脚本用后即删，未进入版本控制（`backend/scripts/_*` 命中 .gitignore）。过程中清单 1 个 UUID 有笔误，经只读核查脚本据实纠正后完成；无任何非 riskbe1 数据被触碰。
5. **复核（修复后重跑 + 独立查询双重确认）**：重跑两个 RISK-BE-1 测试文件 **14 passed**；测试结束后用独立只读脚本（非测试自身断言）查询，`residuals = {'users':0,'orgs':0,'teams':0,'brands':0}`；全量 pytest 后再次确认零残留。

教训与边界：该缺陷只影响测试数据清理，不影响生产修复的正确性与任何安全断言；生产代码在发现前后无改动。

## 11. 16 项租户隔离结果【测试】

启动临时 `RBAC_STRICT=true` 后端（127.0.0.1:8001，仅本机），运行 `backend/scripts/test_isolation_15.py`（内含 S01–S16 共 16 个攻击场景）：

```
隔离攻击结果: 16/16 场景符合预期
```

- 匿名/伪造 APIKey → 401 `RBAC_AUTH_REQUIRED`（S01/S02）；
- 跨品牌 path/query/body/写操作/资源归属 → 403 `RBAC_BRAND_ACCESS_DENIED`（S03–S05、S08–S14）；
- 合法自有品牌 → 200（S06/S07）；
- API Key 作用域收敛：授权品牌 200、越权品牌 403（S15/S16）。

结论：租户/品牌隔离逻辑零改动且全部通过，修复未引入跨租户回归。脚本产物 `_iso_attack_results.json` 命中 `.gitignore` 规则 `backend/scripts/_*`，不进入工作区清单；临时服务已停止。

## 12. 完整后端测试结果【测试】

- 命令：venv `python -m pytest -q`（真实 PostgreSQL，无 mock），cwd=`backend/` 并设 `PYTHONPATH`。
- JUnit 精确计数：**tests=241，failures=0，errors=0，skipped=0**（在修复 `_cleanup` 缺陷后完整重跑所得）。
- 数量勾稽：Phase 1A 后基线 229 + 本阶段新增 12 = 241；既有 229 项无一项被删除或弱化。两个 RISK-BE-1 文件单独重跑为 **14 passed**（12 新增 + 2 个 Phase 1A 翻转用例）。
- 零残留：fixture 收尾断言已强化为 users/orgs/teams/brands 四类全等 0；全量跑完后另以独立只读查询复核，四类 riskbe1 对象均为 0（见 10.1）。
- 静态检查：项目未配置 ruff/mypy/flake8 且本阶段禁止安装依赖，采用 `python -m py_compile` 对 4 个改动文件（2 生产 + 2 测试）编译，**全部通过**；`git diff --check` 退出码 0（仅 CRLF→LF 提示，无尾随空白/冲突标记）。

## 13. 审计日志兼容性检查【代码 + 测试】

- 落库点 [core/audit.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/core/audit.py) L82 `role_code=ctx.role_code`：修复后记录的是**请求时刻 DB 当前角色**而非登录快照，审计准确性提升（降级后的操作不会再被记成旧高权限角色）。
- 列约束：[billing.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/models/billing.py#L101) `AuditLog.role_code: Mapped[str | None]` **可空**，故 fail-closed 的 `None` 落库不违反 NOT NULL。
- 现有审计身份测试 `test_stage16_1_audit_identity.py` 对正常注册用户（org_admin）断言 `role_code is not None`，修复后仍为非空，**测试通过**。
- 多组织/多角色展示：`ctx.role_code` 现为按权威优先级确定的最高主角色，确定性强；`require_role` 全仓生产调用方仅 3 处（audit-logs 列表/导出、rbac `POST /users`），均为角色判定，新口径更严格且正确。`current_user["role_code"]` 经全仓检索无鉴权消费方，同步改源仅消除陈旧数据面，无行为回归。
- 三态区分（任务书第六节）：授权上下文当前角色 = `ctx.role_code`（查库）；JWT 登录快照 = token payload 内 `role_code`（修复后不再用于授权，仅载荷保留）；用户当前 DB 角色 = resolver 聚合结果。授权只采信第一/第三项，不为兼容快照重新引入残留。

## 14. Git 前后状态

| 项 | 执行前 | 执行后 |
|---|---|---|
| 分支 | master | master（未变） |
| HEAD | `45b773ba0f0733ca12df2576ddf35191796b83b6` | 同一 commit（未变） |
| 暂存区 | 空 | 空（无 git add） |
| `git status --porcelain` 行数 | 38 | 41（净增 3：本阶段新增 2 测试文件 + 报告；`backend/scripts/` 为既有未跟踪目录） |
| tracked 改动 | 4 个 frontend（历史） | 4 个 frontend（历史，未碰）+ 本阶段 2 个 backend auth 文件 |

本阶段 tracked 生产改动仅 `backend/app/auth/middleware.py`、`backend/app/auth/resolver.py`；新增未跟踪文件为两个测试与本报告。全程未执行 add/commit/push/reset/checkout/clean/stash 等任何写操作，历史未提交工作（P0/P1、BUG-1、RISK-1、P2、Phase 0/1A 等）原样保留。非 Git 工作区审计：本目录是 Git 仓库，故可做上述只读 Git 状态核对；SHA 完整性另由测试前后行为与 diff 审查佐证，未改动任何无关文件。

## 15. 未解决问题和后续风险

1. **登录签发仍保留内联优先级映射**：`routers/auth.py _issue_tokens` 维护了一份与 `ROLE_PRIORITY` 重复的角色优先级表。当前两者对正常角色取值一致，不影响安全；但存在未来漂移风险，建议后续单独重构为复用 `role_rank`（非阻断，未在本最小修复范围内，避免扩大改动）。
2. **`current_user` 兼容 dict 的长期去留**：本次已使其与 `AuthContext` 同源，但该 dict 属向后兼容结构，建议后续评估收敛到统一 `AuthContext`。
3. **token 有效期未调整**：本修复使降级在下一请求立即生效，已不依赖短有效期；60 分钟 access token 策略保持不变（任务书禁止改有效期）。
4. **API Key 路径**：API Key 的角色来自其作用域记录而非 JWT，本就不经过 `payload["role_code"]`，S15/S16 已验证其作用域收敛正常，不在本次问题面内。
5. **测试夹具清理缺陷（已闭环，非阻断）**：初版新测试 `_cleanup` 的孤儿 org/team 泄漏已修复并强化断言，存量 6 组孤儿数据已在隔离库清除、复核零残留（详见 10.1）。后续可考虑把 riskbe1 前缀零残留断言推广为共享 fixture，统一两个 RISK-BE-1 测试文件的清理口径（Phase 1A 文件因只更新角色、不删成员行，未触发该缺陷，其 `_cleanup` 行为正确，本阶段未改动）。
6. 无阻断性遗留；所有任务书要求的验证均真实执行，无 BLOCKED 项、无 mock 冒充、未把未执行测试写成 PASS。

---

## 最终结论

**PASS — 所有必要测试通过，旧 Token 降级残留已消除。**

- 核心回归：DB 降级后，未重签的旧 super_admin token 对 `require_role("super_admin")` 接口由 200 变为 **403**，`ctx.role_code` 实时反映 DB 角色 `viewer`。
- 防回归：超管正常能力保留；五类普通角色、伪造/缺失/未知/空角色、多角色聚合均符合预期；完整后端 **241 passed / 0 fail / 0 error / 0 skip**；16/16 租户隔离场景通过；审计落库兼容且更准确。
- 改动最小：2 个生产文件（resolver 加 1 个纯推导方法、middleware 改角色来源），无新增 DB 查询、无 JWT/RBAC/租户/前端/依赖/Docker/迁移改动、无 Git 写。

本阶段到此停止：未提交 Git、未开始 RISK-7、未开始前端页面守卫、未扩大修复范围，等待人工验收与下一阶段授权。
