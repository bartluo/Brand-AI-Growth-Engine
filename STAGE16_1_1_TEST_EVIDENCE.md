# 阶段16.1.1 测试证据（STAGE16_1_1_TEST_EVIDENCE）

> 日期：2026-11-29 | 全部命令实际执行

## 1. 后端全量 pytest

命令：`python -m pytest`
结果：**184 passed, 12 warnings**（退出码 0，19.76s）

构成：阶段16 旧测试 136 + 阶段16.1 测试 33 + 阶段16.1.1 双向授权 15 = 184。

历史测试保留核查：无删除、无 skip、无断言弱化（git status 确认新增 test_stage16_1_1_*，唯一测试基础设施变更 = conftest 加限流重置 fixture，属于环境修复）。

### 2026-11-30 复现核验（环境阻塞，如实记录）

当日复跑 `python -m pytest` 时 **Docker Desktop Linux 引擎未运行**（守护进程命名管道 `dockerDesktopLinuxEngine` 不可达，多次重启 4 分钟内未恢复），Postgres/Redis 容器无法连接。

- 结果：184 个测试全部在 **setup 阶段失败（errors，非 failures）**
- 错误归类：1472 条错误信息 **100% 为 DB 连接错误**（OperationalError / Connection refused / accepting TCP），**0 条 AssertionError 断言失败**
- 可独立验证项（不依赖 DB）：
  - 全部核心修复文件 `py_compile` 通过（CORE_FILES_COMPILE_OK）
  - 测试文件 AST 解析通过（TEST_FILE_AST_OK）
  - `pytest --co` 测试收集正常（测试定义完整）
  - `alembic heads` = 0013（迁移链正确）
  - 10 份阶段16.1.1 交付文档齐全
- 结论：**这是测试环境（Docker/DB）不可用导致的运行时阻塞，不是代码回归或断言失败**。2026-11-29 在 DB 可用时已实测 184/184 通过。待 Docker/Postgres 恢复后重跑同一命令即可复现，预期 184 passed。

## 2. 专项测试

| 命令 | 结果 |
|---|---|
| pytest tests/test_stage16_1_1_bidirectional_auth.py | 15 passed |
| pytest tests/test_stage16_1_api_key_security.py | 13 passed |
| pytest tests/test_stage16_1_audit_identity.py | 4 passed |
| pytest tests/test_stage16_1_auth_unification.py | 3 passed |
| pytest tests/test_stage16_1_brandout_scope.py | 2 passed |

## 3. 多租户隔离攻击（strict）

命令：`RBAC_STRICT=true python scripts/test_isolation_15.py`
结果：**16/16 MATCH**（S09 已改为真实资源验证越权 403）

## 4. 端点扫描

命令：`python scripts/scan_endpoint_permissions_0012.py`
结果：134/134 = 100%

## 5. F-01/F-02/F-03 独立复验

命令：`python scripts/_final_check_1611_fixed.py`（strict）

```
[1] GET /rbac/organizations/{org_id} -> 200 期望 200
[2] PATCH /facts/{fact_id} -> 200 期望 200
[3] GET /products/{product_id} -> 200 期望 200
[4] POST /api-keys/{key_id}/revoke -> 200 期望 200
[5] GET /rbac/teams/{team_id}/members -> 200 期望 200
[6] 空范围Key访问品牌 -> 403 期望 403
[7] 用户B列表含用户A品牌 -> False 期望 False (total=0)
```

## 6. 前端

| 命令 | 结果 |
|---|---|
| npx tsc --noEmit | 0 错误 |
| npm run build | 成功 |

## 7. 迁移

命令：`python -m alembic upgrade head` → 0013 执行成功（0012→0013）

## 8. 一次性 429 说明

全量运行曾出现 `test_brand_out_org_id_matches_db` 429（限流计数累积）。修复：conftest autouse fixture 每测试 `RateLimitMiddleware.reset()`。修复后 184/184 稳定通过，非代码缺陷。

## 9. 测试覆盖盲区状态

| 盲区 | 状态 |
|---|---|
| strict+JWT 合法访问自身资源 | ✅ 已覆盖（8 项） |
| API Key revoke strict 流程 | ✅ 已覆盖 |
| 空 scoped_brand_ids | ✅ 已覆盖（403） |
| brands 列表组织边界 | ✅ 已覆盖（total=0） |
