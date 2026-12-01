# 阶段16.1.1 API Key 作用域修复报告（STAGE16_1_1_API_KEY_SCOPE_REMEDIATION）

> 日期：2026-11-29

## 1. 根因

`_build_context_from_record` 将空 `scoped_brand_ids` 解释为"组织内全部品牌"，违反最小权限。实测空范围 Key 访问组织内任意品牌返回 200。

## 2. 新授权规则（已实现）

| brand_scope_mode | scoped_brand_ids | 访问行为 |
|---|---|---|
| restricted（默认） | [] / NULL | **拒绝所有品牌**（403） |
| restricted | [A] | 仅 A |
| restricted | [A, B] | 仅 A、B |
| organization_all | 必须为空 | 组织内全部品牌（显式授权） |
| 任意 | 跨组织品牌 | 拒绝（创建时校验归属） |
| 任意 | 不存在的品牌 | 拒绝（校验失败） |

## 3. 实现

- 模型：`ApiKey.brand_scope_mode`（String(20)，default restricted）
- 迁移 0013：加列 + 历史数据回填 restricted（安全收敛方向）
- 服务层：`create_api_key` 校验 mode 合法、organization_all 不得带 scoped；`_build_context_from_record` 按 mode 解析
- 路由层：organization_all 仅 super_admin 或目标组织 org_admin 可创建；其他角色 403

## 4. 实测验证（strict 模式）

| 场景 | 结果 |
|---|---|
| 空范围 restricted Key 访问品牌 | **403**（修复前 200） |
| 单品牌授权访问该品牌 | 200 |
| 单品牌授权访问未授权品牌 | 403 |
| 跨组织品牌 | 403 |
| organization_all 访问组织内品牌 | 200 |
| organization_all 访问组织外品牌 | 403 |
| 非 org_admin 创建 organization_all | 403 |
| 撤销后访问 | 401 |

## 5. 历史数据迁移策略

- 已有 Key：`brand_scope_mode` 一律回填 `restricted`。
- 原空列表 Key（曾=组织全量）→ 现 restricted+空 → **拒绝**。方向为安全收敛，不静默扩大；如需组织级全量须由管理员显式重建为 organization_all。
- 显式列表 Key：行为不变。

## 6. 审计

- organization_all 创建由 `api_key.manage` 权限门控 + org_admin/super_admin 身份双重校验。
- 创建/撤销写入审计（auth_type=api_key、api_key_id、org_id）。
