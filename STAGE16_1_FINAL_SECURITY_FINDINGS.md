# 阶段16.1 最终安全发现（STAGE16_1_FINAL_SECURITY_FINDINGS）

> 复核日期：2026-11-29 | 全部基于实测证据

## P0/P1 级

### F-01 品牌隔离中间件将非品牌 UUID 误当品牌键（P0/P1）
- **模块**：L2 品牌隔离 / L5 统一认证中间件
- **文件**：`backend/app/auth/middleware.py`，`_extract_from_path`（L177-184）
- **代码位置**：`_UUID_RE.search(path)` 匹配路径第一个 UUID，不区分语义
- **描述**：任何以 UUID 结尾的资源路径（org_id/key_id/fact_id/product_id/question_id/run_id 等）都被提取为 brand_id，调用 `can_access_brand()` 校验
- **复现条件**：strict 模式 + JWT 登录用户访问自己的资源
- **实测证据**：
  - `GET /api/v1/rbac/organizations/{org_id}` → 403（应 200）
  - `GET /api/v1/facts/{fact_id}` → 403（应 200）
  - `POST /api/v1/api-keys/{key_id}/revoke` → 403（应 200，**API Key 撤销功能不可用**）
- **影响范围**：strict 模式下约 40+ 端点的合法访问被误拒；L3 核心交付（revoke）失效；org 管理功能不可用
- **修复建议**：`_extract_from_path` 应仅匹配 `brands/{uuid}` 模式或由路由声明 brand_id 参数位置；对 org_id/key_id 等资源 UUID 不套用品牌隔离（改用端点级归属校验）
- **阻断 16.1 关闭**：是

### F-02 空 scoped_brand_ids 自动扩大为组织内全部品牌（P1）
- **模块**：L3 API Key 作用域
- **文件**：`backend/app/auth/api_key_service.py`，`_build_context_from_record`（L99-105）
- **代码位置**：`if record.scoped_brand_ids: ... else: 组织内全部品牌`
- **描述**：空品牌范围被解释为"全部品牌"，违反最小权限
- **复现条件**：创建 Key 时不传 scoped_brand_ids（路由默认 `default_factory=list`）
- **实测证据**：空范围 Key 访问组织内 B1/B2 → 200（应 403）
- **影响范围**：创建的 Key 默认获得组织内全部品牌访问权
- **修复建议**：空列表 → 拒绝访问（brand_ids 空集）；组织级全量授权需显式机制
- **阻断 16.1 关闭**：是

## P2 级

### F-03 GET /api/v1/brands 跨组织枚举
- **模块**：L2
- **文件**：`backend/app/routers/brands.py`，`list_brands`（L21-34）
- **描述**：列表端点无 org_id 过滤，仅依赖 brand.view 权限（viewer 也有）
- **实测证据**：用户2 `GET /api/v1/brands` → total=137，含用户1组织的品牌
- **影响**：跨租户品牌元数据泄露（名称/slug/行业）
- **修复建议**：按 ctx.org_id 过滤（super_admin 除外）
- **阻断**：否（建议修复后关闭）

## P3 级

### F-04 rbac team/brand 成员管理缺少归属校验
- `rbac.py` add_team_member / grant_brand_access 仅校验 team/brand 存在，未校验请求者归属 → org_admin 可改任意组织成员
- 复现：需验证；源码显示缺 org 归属检查

### F-05 静态 env API_KEYS 无废弃计划、无独立审计标识
- 收敛模式下不绕过授权（实测 403），但无法在审计中区分具体静态 Key 调用

### F-06 API Key 无轮换端点
- 只能"创建新+撤销旧"，无标准轮换流程

### F-07 生产严格模式依赖 APP_ENV 正确设置
- `validate_production()` 仅在 app_env=production 时生效；若部署遗漏 APP_ENV，RBAC_STRICT 默认 False 且校验被跳过（docker-compose.prod.yml 已显式声明，人工部署需注意）

## 非发现项（已核验通过）
- 无明文密钥提交 git（.env.example 用占位值；API_KEYS 注释形式）
- JWT 默认密钥仅限 dev，生产校验拒绝
- CORS 生产禁止通配符和 localhost
- 审计 query 脱敏生效
- L1 启动保护逻辑存在且配置一致
- L4/L5/L6 核心实现正确

## 风险汇总表

| 编号 | 等级 | 模块 | 是否阻断关闭 |
|---|---|---|---|
| F-01 | P0/P1 | 品牌隔离中间件 | **是** |
| F-02 | P1 | API Key 空范围 | **是** |
| F-03 | P2 | brands 列表 | 否 |
| F-04 | P3 | rbac 成员管理 | 否 |
| F-05 | P3 | 静态 Key | 否 |
| F-06 | P3 | Key 轮换 | 否 |
| F-07 | P3 | 生产配置依赖 | 否 |
