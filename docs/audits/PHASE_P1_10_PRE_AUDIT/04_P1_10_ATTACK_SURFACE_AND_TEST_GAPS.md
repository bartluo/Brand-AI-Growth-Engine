# 04 · P1-10 攻击面与测试缺口

**授权基线：** `3f352166cfd04bcebdc434cfc1c84dfd3cdc3709`

---

## 1. 运行期探针（只读复核）

- 环境：本地回环 PostgreSQL；`APP_ENV=dev`；未触发真实外部业务动作。
- 方式：仓库外临时 Python 脚本 + 真实 `TestClient` + 真实数据库；结束清理，复核 `probe_orgs=0 / probe_users=0`。
- 未新增或修改任何测试文件。

| 探针 | 请求 | 结果 | 对应风险 |
|---|---|---|---|
| P4 | 无组织成员 JWT + 品牌级 `org_admin` → `GET /api/v1/rbac/organizations` | **200，返回 4185 个组织** | U4 |
| P5a | 匿名 → `GET /api/v1/facts?brand_id=<A>`（非 strict） | **200** | U5（开发可达） |
| P5b | 同上，进程内切 `rbac_strict=True` | **401** | U5（生产不可达） |
| P7 | API Key(作用域 A) → `GET /api/v1/competitors?brand_id=<B>` | **403**（中间件 `brand_access_denied type=api_key`） | U7 |
| P10 | `org_admin` API Key → `POST /api/v1/brands` | **201，`org_id=None`** | U10 |
| P11a | API Key → `POST /api/v1/knowledge/documents`（enqueue 打桩计数） | **202，入队 1 次** | U11 |
| P11b | 用该 Key 构建 job params 并调用 Worker 授权函数 | **PermissionError：用户触发任务缺少 user_id** | U11 |

> 探针中的 enqueue 打桩仅用于避免依赖真实 Redis，不替换任何授权判断。

## 2. 攻击面清单

| 风险 | 攻击者身份 | 前置条件 | 可控参数 | 副作用 | 状态 |
|---|---|---|---|---|---|
| U4 | 组织内 `brand_manager` + 无组织目标用户 | 品牌级可授予 `org_admin`（当前允许） | 无 | 跨组织元数据枚举 | CONFIRMED |
| U5 | 匿名 | `RBAC_STRICT=false` | `brand_id` | 跨品牌只读 | UNREACHABLE_IN_PRODUCTION |
| U6 | 内部调用方 | 未来开放工具直调/新计划 | `asset_id/task_id/diagnosis_id` | 跨品牌读/写（当前无入口） | DEFENSE_IN_DEPTH |
| U7 | API Key | 无（中间件已拦） | `brand_id` | 无 | DEFENSE_IN_DEPTH |
| U8 | 合法 `content.edit` 用户 | 无 | 无实际使用 | 无 | FUNCTIONAL_GAP |
| U9 | 外部调用者 | 无（P1-02 已修路由） | `task_id` | 无跨品牌写入 | NOT_REPRODUCIBLE |
| U10 | `org_admin` API Key | Key 含 `brand.create` | `name/slug` | 写入无组织品牌 | CONFIRMED |
| U11 | 合法 API Key | 具备业务权限 | 正常业务参数 | 异步任务不执行 | CONFIRMED（可用性） |

## 3. 现有测试覆盖

| 测试文件 | 覆盖内容 | 与本轮风险关系 |
|---|---|---|
| `backend/tests/test_p0_security_closure.py` | 中间件认证、品牌隔离、enqueue 品牌校验 | 间接覆盖 U5/U11 入队边界 |
| `backend/tests/test_p1_tenant_isolation.py` | P1-02 复测创建跨品牌、strict 隔离 | 证明 U9 外部路径已修复 |
| `backend/tests/test_p1_04_content_strategy_isolation.py` | `asset_id` 资源接口隔离；strict 模式 | 覆盖 U8 的真实接口，不覆盖桩接口 |
| `backend/tests/test_p1_05_attack_surface.py` | R1-R4 攻击面 | 未覆盖 U4-U11 |
| `backend/tests/test_p1_07_rbac_brand_membership_isolation.py` | 品牌成员授权/撤销隔离 | 未覆盖“品牌级 org_admin → 组织列表” |
| `backend/tests/test_p1_08_growth_approval_tenant_isolation.py` | 增长审批隔离 | 覆盖 approval/task 品牌一致 |
| `backend/tests/test_stage16_1_api_key_security.py` | API Key 作用域、strict | 未覆盖 competitors / 建品牌 / 异步 |
| `backend/tests/test_stage16_1_1_bidirectional_auth.py` | JWT/API Key 双向、知识文档（JWT） | 证明 API Key 异步无端到端覆盖 |
| `backend/tests/test_stage16_1_startup_policy.py` | 生产强制 strict | 证明 U5 生产不可达 |

## 4. 测试缺口与建议用例（本轮不新增测试代码）

| 编号 | 建议用例 | 断言 |
|---|---|---|
| T4-01 | 无组织用户持品牌级 `org_admin` → 组织列表 | 200 且仅空/403；不得返回其他组织 |
| T4-02 | `brand_manager` 在品牌级授予 `org_admin` | 按产品决策：422/403 或明确允许 |
| T4-03 | super_admin 组织列表 | 仍返回全量 |
| T5-01 | strict 匿名 `brand_id` 请求（facts/knowledge/growth/content） | 全部 401 |
| T5-02 | 已认证 JWT 跨品牌列表 | 403 |
| T6-01 | 直接 `call_tool("content_validate", {brand_id:A, asset_id:B})` | 失败，不返回 B 正文 |
| T6-02 | 直接 `call_tool("growth_strategies", {brand_id:A, diagnosis_id:B})` | 失败，不写 A 策略 |
| T6-03 | 同品牌工具调用 | 正常 |
| T7-01 | API Key 跨品牌 competitors GET/POST/compare | 403 |
| T7-02 | API Key 同品牌 competitors | 200/201 |
| T8-01 | 桩 `/fact-verify` 返回契约 | 与决策一致（501/下线/实现） |
| T9-01 | 跨品牌 `POST /retests/create` | 403（回归 P1-02） |
| T9-02 | 内部 `create_retest_for_task` 传其他品牌 Task | 若增加 ctx：拒绝 |
| T10-01 | API Key 创建 Brand | 403 或 `org_id` 正确继承 |
| T10-02 | JWT org_admin 创建 Brand | `org_id` 正确 |
| T10-03 | `brand_manager` 创建 `org_admin` API Key | 按决策拒绝 |
| T11-01 | API Key 知识上传 → Worker 执行 | 入队且执行成功 |
| T11-02 | API Key AgentRun / 内容生成 / 官网审计 / AI 测试 | 全部端到端成功 |
| T11-03 | Key 撤销/超出作用域后任务 | Worker fail-closed 拒绝 |

## 5. 测试环境规范（沿用）

- 仅本地回环 PostgreSQL；禁止 production。
- 独立前缀与独立数据；模块结束物理清理。
- 不触发真实外部账号或外部业务动作。
- 文件上传使用独立临时目录并清理。
- 不得通过放宽断言、跳过测试或修改配置获得通过。
