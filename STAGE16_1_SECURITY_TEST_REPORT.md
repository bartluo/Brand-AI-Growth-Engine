# 阶段 16.1：安全测试报告

> 验收日期：2026-11-29

## 1. 测试范围

| 维度 | 覆盖 |
|---|---|
| 自动化回归 | pytest 全量 169 项 |
| 阶段 16.1 专项 | 6 个新测试文件、33 项 |
| 多租户隔离攻击 | 16 场景（strict 模式 HTTP 重放） |
| API Key 攻击 | 13 项专项 + S15/S16 隔离场景 |
| RBAC 矩阵 | 6 角色 / 45 权限 / 133 映射一致性 |
| 端点权限扫描 | 134/134 业务端点显式守卫 |
| 前端 | tsc --noEmit 0 错误 + next build 成功 |

## 2. 自动化回归结果

```text
pytest tests/ -q
169 passed, 1 warning in 20.18s
```

新增测试文件：
- `test_stage16_1_startup_policy.py`（6 项，L1）
- `test_stage16_1_endpoint_permissions.py`（5 项，L2 + 6 角色矩阵）
- `test_stage16_1_api_key_security.py`（13 项，L3 攻击）
- `test_stage16_1_audit_identity.py`（4 项，L4）
- `test_stage16_1_auth_unification.py`（3 项，L5 双轨）
- `test_stage16_1_brandout_scope.py`（2 项，L6）

## 3. 隔离攻击结果（RBAC_STRICT=true）

```text
隔离攻击结果: 16/16 场景符合预期
S01 匿名访问 victim 品牌          401  MATCH
S02 匿名+伪造APIKey               401  MATCH
S03 B经path访问A品牌              403  MATCH
S04 B经query访问A品牌             403  MATCH
S05 B经body访问A品牌              403  MATCH
S06 A访问自己品牌(合法)            200  MATCH
S07 B访问自己品牌(合法)            200  MATCH
S08 B创建事实到A品牌              403  MATCH
S09 B改A品牌事实(path)            403  MATCH
S10 B访问A竞品(scope)             403  MATCH
S11 B看A增长任务                  403  MATCH
S12 B看A内容主题                  403  MATCH
S13 B看A产品                     403  MATCH
S14 B看A网站审计                 403  MATCH
S15 有效APIKey访问授权品牌         200  MATCH
S16 有效APIKey越权品牌            403  MATCH（收敛：APIKey 不跨品牌）
```

## 4. API Key 攻击结果（13 项）

明文哈希/单次返回、super_admin 禁止、跨组织授权拒绝、作用域 200/越权 403、跨组织 403、吊销失效、过期失效、静态 Key 收敛、权限交集无提权、列表不泄明文、伪造 401、删除失效、全列无明文泄漏 —— **全部 PASS**。

## 5. RBAC 矩阵一致性

```text
roles: 6  permissions: 45  role_permissions: 133
super_admin    -> 0 条映射（隐式全权）
org_admin      -> 45
brand_manager  -> 38
content_editor -> 21
analyst        -> 16
viewer         -> 13
```

一致性断言：全部角色映射的权限码均存在于 permissions 表；每个角色均含 `brand.view` 基础读权限；端点引用的权限码 100% 存在于 DB。

## 6. 端点权限覆盖

```text
业务端点总数(需保护): 134
已挂载显式守卫:       134
覆盖率: 134/134 = 100.0%
守卫分布: permission 125 / authenticated 6 / role 3
公开白名单: 5（register/login/refresh、health/ready）
```

## 7. 前端验证

```text
npx tsc --noEmit    → 0 错误
npm run build       → 成功（20 个页面路由 + Middleware）
```

## 8. 测试中发现并修复的真实缺陷

1. **无效 API Key 导致 500**：`AuthMiddleware` 在 Key 认证失败时 `ctx=None`，`request.state.user_id = str(ctx.user_id)` 抛 `AttributeError`。修复：回退匿名 AuthContext。该缺陷由新专项测试 `test_fake_key_not_authenticated` 捕获。
