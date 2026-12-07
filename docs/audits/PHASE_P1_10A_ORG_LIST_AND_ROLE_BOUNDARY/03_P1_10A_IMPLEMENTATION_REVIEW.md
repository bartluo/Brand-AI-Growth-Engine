# 03 · P1-10A 实施审查

**授权基线：** `f46d689e046c17b953b4abdc10589218c7ab52d3`
**代码提交：** `2cdb4deb0ffb0fa04082009593d630d3b5d6c31c`
**提交信息：** `fix(security): close org list and brand role escalation`

---

## 1. 修改文件清单

| 文件 | 类型 | 变更 |
|---|---|---|
| `backend/app/routers/rbac.py` | 业务修复 | 组织列表 fail-closed；品牌/团队级拒绝 `org_admin` |
| `backend/tests/test_p1_10a_org_list_and_role_boundary.py` | 新增测试 | T1-T15 |

变更统计：2 files changed, 455 insertions(+), 3 deletions(-)；其中 `rbac.py` 为 +24/-3。

## 2. 逐处审查

### 2.1 `_validate_non_org_role`（L74-L88）

- 先执行原有 `_validate_tenant_role`，保留 `super_admin` 拒绝（403）、未知角色（400）、角色不存在（400）语义。
- 仅新增 `org_admin` 在品牌/团队级授权的拒绝（422）。
- 不改变 `brand_manager` / `content_editor` / `analyst` / `viewer` 的写入行为。

### 2.2 `list_orgs`（L132-L144）

- L135-L137：非 super_admin 且 `ctx.org_id is None` → 403，判断在数据库查询之前。
- L139-L141：非 super_admin 必然附加 `Organization.id == ctx.org_id`。
- L142：查询与排序逻辑未改变。
- super_admin 分支不进入拒绝与过滤，保持全量。

### 2.3 `add_team_member`（L289）

- 由 `_validate_tenant_role` 改为 `_validate_non_org_role(db, role_code, "团队")`。
- 理由：`TeamMember` 同样不创建 `UserOrgMember`，授予 `org_admin` 会造成相同的 `org.view + org_id=None` 组合；这是决策 1 要求排查的“其他后端入口”。
- 未影响组织级成员管理（`POST /organizations/{org_id}/members` 仍允许 `org_admin`）。
- 现有测试未依赖团队级 `org_admin` 授权；全量回归通过。

### 2.4 `grant_brand_access`（L343）

- 由 `_validate_tenant_role` 改为 `_validate_non_org_role(db, body.role_code, "品牌")`。
- 校验位置在用户查询之后、`UserBrandPermission` 查询与写入之前；拒绝时无写入。
- P1-07 的 body/path 一致性与 `assert_brand_access` 逻辑保持不变。

## 3. 范围合规

| 约束 | 结论 |
|---|---|
| 未修改 `auth/context.py`、`middleware.py`、`resolver.py`、`dependencies.py`、`resource_guard.py` | 符合 |
| 未修改 API Key / Worker / Agent 工具 | 符合 |
| 未修改数据库模型 / Alembic migration | 符合 |
| 未修改前端 | 符合 |
| 未修改其他历史阶段测试 | 符合 |
| 未修改 P1-10 前置审计报告 | 符合 |
| 未删除历史品牌成员授权数据 | 符合（仅只读盘点） |
| 未启动 P1-10B/C/D/E/F/G 或 RLS | 符合 |

## 4. 语义保持

- `super_admin` 全量组织列表：T10 通过。
- 正常 `org_admin` 仅本组织：T8/T9 通过。
- 组织级成员管理（含授予 `org_admin`）：T4/T5 通过。
- 品牌角色授权（`brand_manager`）：T3 通过。
- P0-02 `super_admin` 写入拒绝：历史回归通过。
- strict 认证边界：T11-T15 通过；配置与启动策略未改动。

## 5. 提交前检查

| 检查 | 结果 |
|---|---|
| `git diff --check` | 无空白错误（仅 Git LF→CRLF 提示） |
| `git status --short` | 仅 `rbac.py` 修改 + 新增专项测试 |
| `git diff --stat` | `rbac.py` +24/-3；新增测试文件 |
| 意外业务改动 | 未发现 |
| 临时文件 / 探针脚本 / 密钥 | 未进入提交（探针脚本在系统临时目录并已删除） |

## 6. 残余观察（不在本阶段修复）

- 历史 `brands.org_id IS NULL` 记录（本地 140 条）与 U10 相关，需 P1-10E 单独治理。
- 团队级/品牌级历史 `org_admin` 记录不再产生组织枚举；历史数据本身未清理，符合本阶段授权边界。
