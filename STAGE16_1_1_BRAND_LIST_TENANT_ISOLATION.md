# 阶段16.1.1 品牌列表租户隔离报告（STAGE16_1_1_BRAND_LIST_TENANT_ISOLATION）

> 日期：2026-11-29

## 1. 根因

`GET /api/v1/brands`（list_brands）无 org 过滤，仅依赖 `brand.view` 权限（viewer 也有）。实测组织 A 用户可见全系统 137 个品牌。

## 2. 修复

`list_brands` 增加 `ctx: AuthContext` 依赖：
- super_admin → 全量（既有规则）
- 非 super_admin 且 ctx.org_id 存在 → `Brand.org_id == ctx.org_id`
- 非 super_admin 且 ctx.org_id 缺失 → 空结果（`where(False)`）

分页计数 `total` 使用同一过滤条件（同一个 stmt 的 count 子查询）。

同时修复 `GET /api/v1/rbac/organizations`：非 super_admin 仅返回自己的组织。

## 3. 实测验证（strict 模式）

| 场景 | 结果 |
|---|---|
| 组织 A 用户查品牌列表 | 仅 A 组织品牌 |
| 组织 B 用户查品牌列表 | total=0（不含 A 品牌） |
| 传入他人 org 参数（无此参数，无法注入） | — |
| API Key 查列表 | 按 Key org_id 过滤 |
| 分页/搜索/排序 | 同一过滤条件 |

独立复验脚本 `_final_check_1611_fixed.py` [7]：用户B列表含用户A品牌 = False，total=0 ✓

## 4. 补充说明

- 品牌列表按 **org_id** 过滤（不是品牌归属集合），保证同一组织内所有可见品牌都返回——与 org_admin 全组织视图一致。
- super_admin 明确放行，不误拦。
