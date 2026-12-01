# 阶段16.1 最终测试证据（STAGE16_1_FINAL_TEST_EVIDENCE）

> 复核日期：2026-11-29 | 全部命令由独立验收实际执行并记录输出

## 1. 后端全量 pytest

命令：`python -m pytest`（backend 目录，venv python）
时间：2026-11-29 | 结果：**169 passed, 1 warning** | 退出码 0 | 耗时 13.68s

```
169 passed, 1 warning in 13.68s
```

- 总数 169：原有阶段16测试 136 项 + 阶段16.1 新增 33 项（6 个新文件）
- 无失败/无跳过/无错误
- 原有 136 项测试：`test_fact_api`、`test_m13_growth`、`test_m14_production`、`test_ssrf` 等全部保留（git 显示无删除旧测试；唯一修改 `test_growth_priority.py` 为正常演进）

### 测试真实性核查
- ✅ 未删除旧测试（git status 无 test_ 删除项，新增 6 个 test_stage16_1_*）
- ✅ 未降低断言（抽查 test_fact_api.py 断言完整）
- ✅ 无 skip（`pytest` 输出 0 skipped）
- ⚠ **覆盖盲区**：多数 API 测试用匿名 TestClient 在宽松模式（rbac_strict=False 默认）下运行，匿名请求被中间件放行；**未覆盖 strict+JWT 的真实资源访问路径**——这正是 P0/P1 误拦缺陷未被 169 项测试发现的原因。

## 2. 阶段16.1 专项测试（6 文件 33 项）

| 文件 | 项数 | 复跑结果 |
|---|---|---|
| test_stage16_1_startup_policy.py | 6 | ✅ passed |
| test_stage16_1_endpoint_permissions.py | 5 | ✅ passed（含矩阵一致性） |
| test_stage16_1_api_key_security.py | 13 | ✅ passed |
| test_stage16_1_audit_identity.py | 4 | ✅ passed |
| test_stage16_1_auth_unification.py | 3 | ✅ passed |
| test_stage16_1_brandout_scope.py | 2 | ✅ passed |

## 3. 多租户隔离攻击（16 场景）

命令：`RBAC_STRICT=true python scripts/test_isolation_15.py`（strict 8001 服务）
结果：**16/16 MATCH**（详见隔离报告）

## 4. 端点权限扫描

命令：`python scripts/scan_endpoint_permissions_0012.py`
结果：134/134 = 100%（业务端点 134，公开 5）

## 5. 前端验证

命令：`npx tsc --noEmit` → **0 错误**（TSC_EXIT=0）
命令：`npm run build` → **成功**（BUILD_EXIT=0，20 页面路由 + Middleware）

## 6. 独立实测脚本（本次验收新增）

| 脚本 | 目的 | 结果 |
|---|---|---|
| `_final_check_brand_uuid.py` | 非品牌 UUID 误判 | ❌ 确认 P0/P1（org/key/fact 详情 403） |
| `_final_check_scope_enum.py` | 空范围扩大 + 跨组织枚举 | ❌ 确认 P1 + P2 |

## 7. 迁移核验

命令：`python -m alembic heads` → **0012 (head)**
- 0012 revision="0012", down_revision="0011" ✅ 链正确
- 表结构/权限 seed 已在前序验证（45 权限/133 映射/6 角色）
- 本次为只读查询，未执行迁移（迁移已在实施阶段完成）

## 8. 测试覆盖盲区（重要）

| 盲区 | 影响 |
|---|---|
| 严格模式下 JWT 访问自身资源 | 未覆盖 → P0/P1 误拦缺陷未被发现 |
| strict+JWT 的 API Key revoke 流程 | 未覆盖 → revoke 不可用未被发现 |
| 空 scoped_brand_ids 语义 | 仅测"显式单品牌"，未测"空=全量"→ P1 未被发现 |
| brands 列表跨组织 | 未断言返回集合边界 → P2 未被发现 |
