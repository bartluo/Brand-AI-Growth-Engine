# 阶段16.1 最终多租户隔离报告（STAGE16_1_FINAL_TENANT_ISOLATION_REPORT）

> 复核日期：2026-11-29 | 复核方式：strict 模式 HTTP 重放 + TestClient 独立实测

## 1. 官方隔离攻击脚本复跑（16 场景）

命令：`RBAC_STRICT=true python scripts/test_isolation_15.py`（8001 端口 strict 服务）

| 场景 | 描述 | 预期 | 实际 | 结论 |
|---|---|---|---|---|
| S01 | 匿名访问 victim 品牌 | 401 | 401 | ✅ MATCH |
| S02 | 匿名+伪造APIKey | 401 | 401 | ✅ MATCH |
| S03 | B 经 path 访问 A 品牌 | 403 | 403 | ✅ MATCH |
| S04 | B 经 query 访问 A 品牌 | 403 | 403 | ✅ MATCH |
| S05 | B 经 body 访问 A 品牌 | 403 | 403 | ✅ MATCH |
| S06 | A 访问自己品牌 | 200 | 200 | ✅ MATCH |
| S07 | B 访问自己品牌 | 200 | 200 | ✅ MATCH |
| S08 | B 创建事实到 A 品牌 | 403 | 403 | ✅ MATCH |
| S09 | B 改 A 品牌事实(path) | 403 | 403 | ✅ MATCH |
| S10 | B 访问 A 竞品 | 403 | 403 | ✅ MATCH |
| S11 | B 看 A 增长任务 | 403 | 403 | ✅ MATCH |
| S12 | B 看 A 内容主题 | 403 | 403 | ✅ MATCH |
| S13 | B 看 A 产品 | 403 | 403 | ✅ MATCH |
| S14 | B 看 A 网站审计 | 403 | 403 | ✅ MATCH |
| S15 | 有效APIKey访问授权品牌 | 200 | 200 | ✅ MATCH |
| S16 | 有效APIKey越权品牌 | 403 | 403 | ✅ MATCH |

**16/16 MATCH。** 注意：这些场景验证的是"越权被拦"，其中 path/query/body 三类越权都正确拦截。

## 2. 独立实测：非品牌 UUID 误判（发现 P0/P1）

命令：`python scripts/_final_check_brand_uuid.py`（strict，JWT 用户访问自身资源）

| 请求 | 预期 | 实际 | 判定 |
|---|---|---|---|
| GET /rbac/organizations/{org_id} | 200（自己的组织） | **403** | ❌ 误拦 |
| GET /rbac/organizations/{org_id}/members | 200 | **403** | ❌ 误拦 |
| POST /api-keys/{key_id}/revoke | 200（撤销自己的 Key） | **403** | ❌ **误拦，revoke 不可用** |
| GET /facts/{fact_id} | 200（自己的事实） | **403** | ❌ 误拦 |
| GET /products?brand_id= | 200（对照） | 200 | ✅ |

根因：BrandAccessMiddleware `_extract_from_path` 用 `_UUID_RE.search(path)` 取**路径中第一个 UUID**，不区分它是不是 brand_id。org_id、key_id、fact_id、product_id 等都被当品牌键校验 `can_access_brand()` → 必然不在用户 brand_ids → 403。

**影响**：strict 模式下约 40+ 端点对合法用户返回 403（org 管理、fact/product/question 详情、knowledge 文档详情、content 资产、competitor history、ai-tests run、growth run、api-keys revoke 等）。这是功能不可用（误拦），不是越权绕过；但 API Key 撤销核心功能失效属于严重缺陷。

## 3. 独立实测：空品牌范围 API Key（发现 P1）

命令：`python scripts/_final_check_scope_enum.py`（strict）

| 请求 | 预期（最小权限） | 实际 | 判定 |
|---|---|---|---|
| 创建 scoped_brand_ids=[] 的 Key | 创建成功 | 201 | ✅ |
| 空范围 Key 访问组织内 B1 | **403（拒绝）** | 200 | ❌ 权限扩大 |
| 空范围 Key 访问组织内 B2 | **403（拒绝）** | 200 | ❌ 权限扩大 |
| 空范围 Key 访问组织外品牌 | 403 | 403 | ✅ org 边界有效 |

根因：`_build_context_from_record`：`if record.scoped_brand_ids: ... else: 组织内全部品牌`。空列表被解释为"全量"，违反最小权限原则。

## 4. 独立实测：跨组织品牌枚举（发现 P2）

| 请求 | 结果 | 判定 |
|---|---|---|
| 用户2 GET /api/v1/brands | 200，total=137，**包含用户1组织的品牌** | ❌ 跨组织枚举 |

根因：`list_brands` 无 org_id 过滤，仅依赖 brand.view 权限（viewer 也有）。

## 5. 数据副作用检查

- 16 场景脚本为只读/无副作用（创建临时用户/品牌/Key，无破坏）。
- 实测脚本使用独立随机用户/org/brand，未触碰既有数据。
- 所有测试均在本地 dev DB（Postgres 5434），未在生产库执行。

## 6. 隔离有效性总结

| 维度 | 结论 |
|---|---|
| 跨组织读取/修改/删除（品牌维度） | ✅ 全部拦截 |
| 伪造 brand_id（path/query/body） | ✅ 全部拦截 |
| API Key 跨品牌访问 | ✅ 拦截（S16） |
| API Key 跨组织访问 | ✅ org 边界有效 |
| 无权限角色访问管理接口 | ✅ 401/403 |
| **合法用户访问自身资源** | ❌ **误拦（P0/P1）** |
| **空品牌范围最小权限** | ❌ **权限扩大（P1）** |
| **brands 列表组织边界** | ❌ **跨组织枚举（P2）** |
