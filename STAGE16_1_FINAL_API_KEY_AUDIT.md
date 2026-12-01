# 阶段16.1 最终 API Key 审计（STAGE16_1_FINAL_API_KEY_AUDIT）

> 复核日期：2026-11-29

## 1. 认证逻辑（源码核查）

- 入口唯一：AuthMiddleware 读取 `X-API-Key` 或 query `api_key` → `authenticate_db_key() or authenticate_static_env_key()`（[middleware.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/middleware.py#L102-L110)）
- 旧 `APIKeyMiddleware`（security.py）已删除，无残留引用（全库 grep 仅剩 security_headers，是另一模块）
- JWT 与 API Key 归一为 AuthContext（L5 ✅）

## 2. 安全特性逐项

| 特性 | 实现 | 验证 |
|---|---|---|
| 绑定组织 | api_keys.org_id（FK organizations） | ✅ |
| 绑定品牌 | scoped_brand_ids JSONB | ✅（但见 P1 空范围） |
| 绑定权限码 | permission_codes ∩ 角色权限 | ✅ 无提权 |
| 有效期 | expires_at 校验 | ✅ 专项测试通过 |
| 撤销 | status=revoked + revoked_at | ⚠ **revoke 端点被中间件误拦（P0/P1）** |
| 轮换 | ❌ 无轮换端点（仅可创建新Key+撤销旧Key） | ⚠ P3 |
| 默认管理员权限 | 禁止 role_code=super_admin（路由+服务双层） | ✅ |
| 跨组织访问 | org_id 边界，scoped 校验品牌归属 org | ✅ 实测跨组织 403 |
| 修改请求参数访问未授权品牌 | BrandAccess 按 ctx.brand_ids 校验 | ✅ S16 实测 403 |
| 访问未授权管理接口 | 权限码 ∩ 端点依赖 | ✅ |
| 明文存储 | SHA-256 哈希 + key_prefix 展示 | ✅ 全列扫描无明文 |
| 静态 env Key | 默认收敛（无品牌/权限） | ✅ |

## 3. 空 scoped_brand_ids 语义（重点核查）

**发现 P1 缺陷**：`_build_context_from_record` 将空列表解释为"组织内全部品牌"：

```python
if record.scoped_brand_ids:
    brand_ids = {uuid.UUID(b) for b in record.scoped_brand_ids}
else:
    brand_ids = set(... where(Brand.org_id == record.org_id))  # 空→全量
```

**实测**：`scoped_brand_ids=[]` 创建的 Key 访问组织内任意品牌返回 200。

**判定**：违反最小权限原则。空数组不应扩大为全量授权；未显式授权的品牌必须拒绝。要求：空范围→拒绝访问；若需组织级全量，须用显式可审计机制（如专门标记）。

## 4. 旧 API_KEYS（.env 静态 Key）兼容机制

- 默认收敛：`authenticate_static_env_key` 返回无品牌无权限的 AuthContext → 品牌资源被拒。
- `env_api_key_full_access=true` 才恢复跨品牌全量，但生产 `validate_production()` 强制拒绝该配置。
- 生产 docker-compose.prod.yml 显式 `ENV_API_KEY_FULL_ACCESS=false`。
- **实测**：静态 Key（收敛模式）访问品牌 → 403。✅ 不绕过新授权体系。
- **遗留**：无明确废弃计划/时间表；静态 Key 无独立审计标识（无法区分是哪个静态 Key 调用）→ P3。

## 5. 攻击测试专项复跑（13 项，`test_stage16_1_api_key_security.py`）

全部 PASS：明文单次返回/哈希、super_admin 禁止、跨组织授权拒绝、作用域 200/越权 403、跨组织 403、撤销失效、过期失效、静态 Key 收敛、权限交集无提权、列表不泄明文、伪造 401、删除失效、全列无明文。

## 6. 风险汇总

| # | 等级 | 描述 |
|---|---|---|
| K1 | P0/P1 | revoke 端点被 BrandAccess 误拦（key_id 当品牌键），API Key 无法撤销 |
| K2 | P1 | 空 scoped_brand_ids 自动全量授权，最小权限失效 |
| K3 | P3 | 无 Key 轮换端点 |
| K4 | P3 | 静态 env Key 无废弃计划、无独立审计标识 |
