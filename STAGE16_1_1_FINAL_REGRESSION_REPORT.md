# 阶段 16.1.1 最终新鲜回归报告（STAGE16_1_1_FINAL_REGRESSION_REPORT）

> 任务：Stage 16.1.1 — Final Fresh Regression
> 本次新鲜实测时间窗：2026-11-30 09:47 — 10:02（Asia/Shanghai，+08:00）
> 范围约束：仅测试与证据更新，不开发新功能、不改权限策略、不改测试绕过环境、不关闭 RBAC_STRICT、不用 mock 替代真实 DB 集成测试、不进入阶段 17。
> 最终结论：**PASS**（依据见第 8 节）

---

## 0. 证据来源标注约定

本报告对每条证据标注来源类别：

- **【新鲜实测】**：2026-11-30 在 Docker/WSL2/PostgreSQL/Redis 恢复后，本次会话真实执行所得。
- **【历史实测】**：2026-11-29 阶段 16.1.1 验收时真实执行所得（基线，引用而非新跑）。
- **【静态检查】**：不依赖运行时业务数据，通过代码/配置/AST/路由扫描得到。
- **【未执行】**：本次有意不做的事项（含安全边界，如生产库迁移实验）。
- **【环境阻塞】**：2026-11-30 早些时候 Docker 不可用导致的阻塞记录（本次已解除，仅存档）。

---

## 1. 环境检查（全部【新鲜实测】）

检查时间：2026-11-30 09:47:57 +08:00（容器复校 09:5x，仍 healthy）。

| 检查项 | 命令 | 实测结果 |
|---|---|---|
| Docker 引擎 | `docker version` | Server 29.5.3，OS/Arch=linux，WSL2 Linux Engine 可达 |
| Postgres 容器 | `docker ps` | `bage-postgres` Up healthy，`127.0.0.1:5434->5432` |
| Redis 容器 | `docker ps` | `bage-redis` Up healthy，`127.0.0.1:6380->6379` |
| PG 可连接 | `docker exec bage-postgres pg_isready -U bage` | `/var/run/postgresql:5432 - accepting connections` |
| PG 身份/库名 | `psql ... select current_database(),current_user` | `current_database()=bage`，`current_user=bage` |
| Redis 可连接 | `docker exec bage-redis redis-cli ping` | `PONG` |
| 非生产确认 | `.env` | `APP_ENV=dev`，`POSTGRES_HOST=127.0.0.1`、`POSTGRES_PORT=5434`、`REDIS_URL=redis://127.0.0.1:6380` → 本地 dev 库，非生产 |

结论：关键依赖（Docker/PG/Redis）全部可用，且连接目标为本地 dev 数据库，可安全执行真实 DB 集成测试。无任一关键依赖缺失，**不触发 BLOCKED 条件**。

### 环境阻塞存档（【环境阻塞】，已解除）

2026-11-30 早些时候 Docker Desktop Linux 引擎命名管道 `dockerDesktopLinuxEngine` 不可达，当时全量 pytest 184 项全部在 setup 阶段 error（1472 条错误 100% 为 DB 连接错误，0 条 AssertionError），已记录于 [STAGE16_1_1_TEST_EVIDENCE.md](file:///d:/Brand%20AI%20Growth%20Engine/STAGE16_1_1_TEST_EVIDENCE.md)。本次环境恢复后，同一命令复跑成功（见第 2 节），该阻塞前提已不存在。

---

## 2. 全量回归 `python -m pytest`（【新鲜实测】）

执行目录：`d:\Brand AI Growth Engine\backend`
解释器：`D:\Brand AI Growth Engine\.venv\Scripts\python.exe`
命令：`python -m pytest`（另以 `--junitxml` 产出权威计数，以 `--tb=short -q` 保留完整日志）

| 指标 | 本次新鲜结果 | 2026-11-29 历史基线 |
|---|---|---|
| collected（用例总数） | **184** | 184 |
| passed | **184** | 184 |
| failed | **0** | 0 |
| error | **0** | 0 |
| skipped | **0** | 0（warnings 12 条，均为 SQLAlchemy/Starlette 弃用告警，非失败） |
| 耗时（junit 累计） | **28.988s** | 19.76s（机器负载差异，量级一致） |
| 进程退出码 | **0** | 0 |

- 完整日志：[backend/scripts/_final_pytest_full.log](file:///d:/Brand%20AI%20Growth%20Engine/backend/scripts/_final_pytest_full.log)
- 权威 JUnit：[backend/scripts/_final_junit.xml](file:///d:/Brand%20AI%20Growth%20Engine/backend/scripts/_final_junit.xml)（`<testsuite tests=184 failures=0 errors=0 skipped=0 time=28.988>`）
- **失败测试完整错误原因：无**（0 failed / 0 error，无失败可记录）。
- 12 条 warning 全部为第三方库弃用提示（`SADeprecationWarning` Query 直传、`anyio.abc.BlockingPortal` 弃用），不影响断言结果。

合规自检（对照任务硬性要求）：

- 未删除任何测试；未跳过任何测试（skipped=0）；未修改断言；未降低标准。
- 未关闭 RBAC_STRICT（专项 strict 证据见授权报告）。
- 未用 mock 替代真实 DB：全量用例经 TestClient 走真实 HTTP 路径并连接本地 PostgreSQL/Redis。

---

## 3. 历史测试完整性（【新鲜实测】+【静态检查】）

### 3.1 数量构成核对（与基线一致）

| 分组 | 文件/用例 | 用例数 |
|---|---|---|
| 历史测试（阶段 16 及以前） | test_fact_api、test_m12_*、test_m13_growth、test_m14_production、test_ssrf 等 | **136** |
| 阶段 16.1 新增 | startup_policy(6)、endpoint_permissions(5)、api_key_security(13)、audit_identity(4)、auth_unification(3)、brandout_scope(2) | **33** |
| 阶段 16.1.1 双向授权 | test_stage16_1_1_bidirectional_auth.py | **15** |
| 合计 | 28 个 `test_*.py` | **184** |

JUnit 分文件计数与上表完全吻合（136+33+15=184）。

### 3.2 无弱化/禁用核查

- `git status` 测试目录：**无任何被删除的测试文件**。新增阶段 16.1/16.1.1 测试均为未跟踪新文件（`??`），conftest.py 同为新增。
- 唯一被修改的已跟踪测试：[test_growth_priority.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/tests/test_growth_priority.py)，diff 仅 4 增 1 删，内容为 `test_all_twelve_tools_registered` → `test_all_seventeen_tools_registered`，断言集合从 12 个工具**加强**到 17 个（纳入 M13 新增 5 工具），属断言增强而非弱化。
- 全 tests 目录检索 `skip/xfail/skipif`：
  - [test_m13_growth.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/tests/test_m13_growth.py) 内 2 处为**数据驱动运行时条件 skip**（`pytest.skip("无 GrowthTask 可用")`），本次因数据满足未触发（JUnit skipped=0），不是禁用标记。
  - 其余命中为函数名含 "skip" 字样（`test_narrative_text_skipped`、`test_non_production_skips_validation`），非跳过标记。
  - **全仓 0 个 `xfail`、0 个标记级 `pytest.mark.skip/skipif`。**
- 唯一测试基础设施改动：[conftest.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/tests/conftest.py) 新增 autouse fixture，每测试前 `RateLimitMiddleware.reset()`，消除限流计数跨用例累积导致的偶发 429（环境修复，不改断言）。

---

## 4. 专项安全回归（摘要）

8 项专项的真实 HTTP 请求/响应/身份/资源归属/DB 前后状态，详见 [STAGE16_1_1_FINAL_AUTHORIZATION_EVIDENCE.md](file:///d:/Brand%20AI%20Growth%20Engine/STAGE16_1_1_FINAL_AUTHORIZATION_EVIDENCE.md)。本节给结论汇总（均【新鲜实测】）：

| # | 专项 | 新鲜结果 |
|---|---|---|
| 1 | F-01 资源路径识别 + 合法访问放行 | strict 下 org/fact/product/team/key 路径合法访问全 200，未被误拦 ✅ |
| 2 | F-01 跨组织资源访问拒绝 | path/query/body 三通道跨组织均 403（隔离 S03–S05）✅ |
| 3 | API Key revoke 合法撤销 + 跨组织拒绝 | 本组织 revoke=200；跨组织 revoke=403 且 `revoked_at` 不变 ✅ |
| 4 | F-02 空品牌范围默认拒绝 | restricted+空 scope Key 访问品牌=403 ✅ |
| 5 | F-02 organization_all 显式授权与边界 | 本组织品牌=200，跨组织品牌=403 ✅ |
| 6 | F-03 品牌列表组织隔离 | 用户 B 列表 `total=0`，不含用户 A 品牌 ✅ |
| 7 | F-04 Team/Brand 成员管理归属校验 | 跨组织加成员/建团队=403，DB 关系数不变 ✅ |
| 8 | 资源 ID 替换/越权无副作用 | 4 类 403 拒绝动作 DB 计数/状态前后一致，伪 UUID=404 不泄露存在性 ✅ |

实时 strict 服务（`RBAC_STRICT=true`，127.0.0.1:8001）多租户隔离攻击 **16/16 MATCH**。

---

## 5. 迁移与前端检查

### 5.1 Alembic（【新鲜实测】，只读）

| 检查 | 命令 | 结果 |
|---|---|---|
| 当前 head | `alembic heads` | `0013 (head)` 单头，无分叉 |
| DB 已应用版本 | `alembic current` | `0013 (head)`，与 head 一致 |
| 历史链 | `alembic history` | `<base>→0001→0002→…→0012→0013` 线性连续，0013 down_revision=0012 |

- **未在生产数据库执行任何迁移或回滚实验**（【未执行】，任务明确禁止）；本次仅 `heads/current/history` 只读查询，目标为本地 dev 库。
- 0013 迁移内容：API Key 新增 `brand_scope_mode` 列（可空→回填 `restricted`→NOT NULL server_default），与 F-02 修复对应。

### 5.2 前端（【新鲜实测】）

| 检查 | 命令（cwd=frontend） | 结果 |
|---|---|---|
| TypeScript 类型检查 | `npx tsc --noEmit` | 退出码 **0**，0 错误 |
| 生产构建 | `npm run build` | 退出码 **0**，路由/Chunk 正常产出，构建成功 |

---

## 6. 端点守卫静态覆盖（【静态检查】+ 路由实际导出【新鲜实测】）

- 扫描器 `scan_endpoint_permissions_0012.py`：业务端点 **134/134 = 100.0%** 已挂载显式认证/权限依赖，公开白名单 9 个。
- 路由导出 `export_endpoint_guard_matrix.py`：guarded=134、public=5（矩阵 total=139；扫描器另把 docs/openapi 等系统公开路径计入白名单口径，两者口径差异已在矩阵报告说明）。
- 守卫类型分布：permission=125、authenticated=6、role=3。
- 逐端点明细见 [STAGE16_1_1_FINAL_ENDPOINT_REGRESSION_MATRIX.md](file:///d:/Brand%20AI%20Growth%20Engine/STAGE16_1_1_FINAL_ENDPOINT_REGRESSION_MATRIX.md) 与 [backend/scripts/_endpoint_guard_matrix.json](file:///d:/Brand%20AI%20Growth%20Engine/backend/scripts/_endpoint_guard_matrix.json)。

---

## 7. 未执行 / 不阻断遗留事项

### 7.1 本次有意未执行（【未执行】）

- 生产数据库迁移/回滚实验：任务禁止，未做。
- 前端浏览器级登录态/403 UI 行为验证：本阶段核心为后端授权正确性，前端隐藏菜单不作为授权替代（沿用 2026-11-29 验收边界）。
- 未进入阶段 17、未开发新功能、未自行关闭阶段 16.1.1。

### 7.2 既有 P3 遗留（不阻断，本次回归未引入新增）

| 编号 | 等级 | 描述 | 本次状态 |
|---|---|---|---|
| R1 | P3 | 多 org 管理员（同一用户属多个 org）暂以 `ctx.org_id` 单值判定 | 未改动，仍存在 |
| R2 | P3 | 静态 env API_KEYS 无废弃计划/独立审计标识 | 未改动，仍存在 |
| R3 | P3 | API Key 无标准轮换端点 | 未改动，仍存在 |

P0=0、P1=0、P2=0。三项 P3 均为架构演进项，不影响本次 F-01～F-04 越权防护结论，按任务书属于"明确、可接受的非阻断事项"。

---

## 8. 最终结论

**PASS。**

判定依据：

1. 环境前置全部满足，且确认连接本地 dev 库非生产；早前 Docker 阻塞已解除。
2. 全量 `python -m pytest` 实测 **184 collected / 184 passed / 0 failed / 0 error / 0 skipped**，退出码 0，无失败原因需记录。
3. 历史 136 项与阶段 16.1（33）、16.1.1（15）新增测试全部保留且通过；无删除、无 skip/xfail、无断言弱化（唯一 tracked 测试改动为断言加强）。
4. 8 项专项安全回归全部符合预期，strict 实时隔离 16/16，且所有拒绝请求经 DB 前后状态比对确认无副作用。
5. Alembic head=current=0013、历史链线性；前端 tsc 0 错误、build 成功；端点守卫 134/134=100%。
6. 无 P0/P1/P2 缺陷；仅存 3 项既有 P3 非阻断遗留，未在本次回归中恶化。

本次结论为 PASS 而非 CONDITIONAL PASS：所有任务书规定的测试与专项证据均实际通过；P3 遗留为阶段 16.1.1 验收时即已记录的架构项，不构成本次回归的新增条件限制。

> 执行边界：本次仅做最终回归与证据更新。未进入阶段 17，未关闭阶段 16.1.1，等待项目负责人审阅本报告及配套两份证据文档。

---

## 9. 最终验收补证（2026-11-30 Gap Closure，追加，不改动上文 184/184 证据）

> 本节为 Stage 16.1.1 — Final Acceptance Gap Closure 的合并结论。上文第 1–8 节（含 **184/184 新鲜回归**、16/16 隔离、134/134 守卫、alembic=0013、前端 tsc/build）作为 2026-11-30 新鲜回归证据**原样保留，未篡改、未替换、未重跑**。本次补证不修改任何 RBAC 策略或业务代码、不新增功能、不进入阶段 17。

### 9.1 补证范围与方法

针对三个验收缺口，在 `RBAC_STRICT=true` 下用 TestClient 走真实 HTTP + 本地 dev PostgreSQL/Redis（无 mock），写类越权均带 DB 前后状态比对。证据脚本 [backend/scripts/_final_gap_closure.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/scripts/_final_gap_closure.py)，机读结果 [backend/scripts/_gap_closure_results.json](file:///d:/Brand%20AI%20Growth%20Engine/backend/scripts/_gap_closure_results.json)。

### 9.2 三缺口结论（合计 31 PASS / 2 NOT IMPLEMENTED / 0 FAIL）

| 缺口 | 明细报告 | PASS | NOT IMPLEMENTED | FAIL |
|---|---|---|---|---|
| F-04 Team/Brand 成员管理 | [STAGE16_1_1_FINAL_MEMBER_AUTHORIZATION_MATRIX.md](file:///d:/Brand%20AI%20Growth%20Engine/STAGE16_1_1_FINAL_MEMBER_AUTHORIZATION_MATRIX.md) | 14 | 1（G1.15 无独立 PATCH/PUT 角色端点，POST upsert 已覆盖） | 0 |
| F-01 五类非品牌 UUID 资源合法访问 | [STAGE16_1_1_FINAL_RESOURCE_POSITIVE_MATRIX.md](file:///d:/Brand%20AI%20Growth%20Engine/STAGE16_1_1_FINAL_RESOURCE_POSITIVE_MATRIX.md) | 9 | 0 | 0 |
| organization_all 授权主体 | [STAGE16_1_1_FINAL_ORGANIZATION_ALL_AUTHORIZATION.md](file:///d:/Brand%20AI%20Growth%20Engine/STAGE16_1_1_FINAL_ORGANIZATION_ALL_AUTHORIZATION.md) | 8 | 1（G3.8 无 Key 范围修改端点，按任务不新增） | 0 |

总报告：[STAGE16_1_1_FINAL_GAP_CLOSURE_REPORT.md](file:///d:/Brand%20AI%20Growth%20Engine/STAGE16_1_1_FINAL_GAP_CLOSURE_REPORT.md)。

### 9.3 关键事实

- **F-04**：4 个真实成员写端点（team add/delete、brand grant/revoke），本组织 org_admin 合法操作 200；跨组织 org_admin 替换 team_id/brand_id/user_id/org_id 的越权写全部 403 且 DB 计数前后相等（零副作用）；路径与 body brand_id 不一致以路径归属为准 → 403，无 body 绕过；未用组织成员或 Team 创建接口替代。
- **F-01**：Knowledge Document / Website Audit / Content Asset / AI Test Run / Competitor 五类资源对本组织真实 JWT 合法访问全 200（`resource_org==actor_org`），未被资源归属中间件误拦；跨组织对照全 403。Competitor 无 `GET /{id}`，按真实路由用列表验证。既有 Organization/Fact/Product/Team/API Key 合法访问证据保留不重跑。
- **organization_all**：super_admin（DB 标志，非 JWT 自报）与本组织 org_admin 可建（201）；viewer 与跨组织 org_admin 被拒（403）；restricted 空范围默认拒绝（422/403）；org_all Key 仅访问所属组织品牌（200）、跨组织品牌 403；越权 403 落审计（AuditLog，含 role/org/auth_type）。
- 补证中曾发现 G3.2 初测 201，定位为**测试身份构造问题**（注册同时写 org 成员与团队成员两条 org_admin，角色取并集），两层级均降级为 viewer 后正确得 403；产品角色并集与权限拦截符合设计，**非真实越权**。

### 9.4 合并后的最终建议

三个缺口全部通过、无新增安全问题；两项 NOT IMPLEMENTED 为任务书允许的非阻断"端点形态"缺口（能力已有等效覆盖），是否接受由负责人决定。结合本节补证与上文未改动的 184/184 新鲜回归、16/16 隔离证据，**建议阶段 16.1.1 最终判定 PASS**。本报告不自行关闭阶段，停止并等待项目负责人审阅。
