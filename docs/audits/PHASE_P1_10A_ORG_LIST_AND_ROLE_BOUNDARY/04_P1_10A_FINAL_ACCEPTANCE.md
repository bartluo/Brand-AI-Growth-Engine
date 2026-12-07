# 04 · P1-10A 最终验收

**授权基线：** `f46d689e046c17b953b4abdc10589218c7ab52d3`
**代码提交：** `2cdb4deb0ffb0fa04082009593d630d3b5d6c31c`
**代码提交 CI：** Run `47838178599`，`head_sha` = `2cdb4deb0ffb0fa04082009593d630d3b5d6c31c`，三 Job success
**报告提交：** 本次报告提交的 SHA 与 CI 由提交后的独立记录给出（不伪造自引用 SHA）

---

## 1. 完成条件核验

| # | 条件 | 结论 | 证据 |
|---|---|---|---|
| 1 | 品牌级 org_admin 授予已被拒绝 | **是** | `rbac.py` L74-L88、L343；T1/T2 → 422 |
| 2 | 无组织上下文不能访问任何组织列表数据 | **是** | `rbac.py` L135-L137；T6/T7 → 403，响应无组织字段 |
| 3 | 历史品牌级 org_admin 不能绕过组织列表保护 | **是** | T7：直接写入历史记录后仍 403 |
| 4 | 正常 org_admin 仍只能查看本组织 | **是** | T8/T9；历史回归 |
| 5 | super_admin 仍能查看全部组织 | **是** | T10 |
| 6 | 合法品牌角色授权无回归 | **是** | T3；P1-07 / P0 / Stage16 回归 193 passed |
| 7 | strict 匿名 query 回归全部通过 | **是** | T11-T15 全部 PASS；配置与启动策略未改 |
| 8 | 全量后端测试通过 | **是** | **401 passed, 0 failed, 0 error, 0 skipped, 38 warnings** |
| 9 | CI 三个 Job 全部成功 | **是** | Run `47838178599`：Backend / Migrations / Frontend 均 success |
| 10 | 审计报告证据完整 | **是** | 本目录 5 份报告 |

## 2. 修复前后对照

| 场景 | 修复前 | 修复后 |
|---|---|---|
| 同组织 brand_manager 授予品牌级 `org_admin` | 200，记录写入 | **422**，无写入 |
| 同组织 brand_manager 授予 `brand_manager` | 200 | **200（不变）** |
| 团队级授予 `org_admin` | 200 | **422**（同类边界） |
| 组织级成员管理授予 `org_admin` | 200 | **200（不变）** |
| super_admin 管理组织管理员 | 200 | **200（不变）** |
| 无组织用户 + 品牌级 `org_admin` 访问组织列表 | 200，全量组织 | **403** |
| 正常 org_admin 组织列表 | 仅本组织 | **仅本组织（不变）** |
| super_admin 组织列表 | 全量 | **全量（不变）** |
| strict 匿名 facts/knowledge/growth/content `brand_id` | 401 | **401（不变，新增回归）** |
| strict 已认证跨品牌 | 403 | **403（不变，新增回归）** |

## 3. 历史数据盘点结论

- 本地隔离库：`user_brand_permissions.role_code='org_admin'` 共 **0 条**，涉及用户 0、品牌 0，无组织成员关系的用户 0。
- `brands.org_id IS NULL` 共 **140 条**（既有数据，与 U10 相关；本阶段不清理）。
- 上述 org_admin 记录引用空组织品牌的数量：**0**。
- 即使保留历史记录，`list_orgs` fail-closed 已阻断枚举（T7 验证）。

## 4. 未解决 / 范围外事项

| 事项 | 状态 |
|---|---|
| U10 API Key 创建 Brand 无 org 归属 | 未修复（P1-10E） |
| U11 API Key 异步 Worker 拒绝 | 未修复（P1-10F） |
| U6 Agent 工具资源级断言 | 未修复（P1-10B） |
| U7 competitors API Key 纵深 | 未修复（P1-10C） |
| U8 fact-verify 功能决策 | 未修复（P1-10G） |
| U9 内部复测断言 | 未修复（P1-10D） |
| RLS | 未启动 |

本阶段不宣称上述任何事项已完成。

## 5. CI 证据（代码提交）

| 提交类型 | 完整 SHA | Run ID | head_sha | Backend Tests | Database Migrations | Frontend Checks |
|---|---|---|---|---|---|---|
| 代码提交 | `2cdb4deb0ffb0fa04082009593d630d3b5d6c31c` | `47838178599` | `2cdb4deb0ffb0fa04082009593d630d3b5d6c31c` | success | success | success |

`head_sha` 与代码提交 SHA 完全一致。

报告提交自身的 SHA 与 CI 结果不写入本文件以避免自引用伪造，由提交后的独立交付记录给出。

## 6. 验收结论

**P1-10A 完成：U4 已关闭。** 组织列表在空上下文下 fail-closed；品牌级与团队级授权不再能授予组织级 `org_admin`；历史品牌级 `org_admin` 记录无法继续枚举组织；正常组织管理员、super_admin、合法品牌角色与 strict 认证边界均保持正常。

本阶段只关闭 U4 并固化 U5 边界，不代表 U6-U11 或 RLS 完成。
