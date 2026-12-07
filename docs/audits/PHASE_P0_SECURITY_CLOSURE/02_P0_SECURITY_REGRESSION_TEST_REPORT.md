# P0 安全回归测试报告

**任务编号：** PHASE-P0-SECURITY-CLOSURE-001
**测试文件：** [backend/tests/test_p0_security_closure.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/tests/test_p0_security_closure.py)
**测试用例数：** 24
**执行环境：** 本地隔离库（`127.0.0.1:5434/bage`，`APP_ENV=dev`，非 production）、真实 FastAPI 应用与中间件链、真实 PostgreSQL、真实 Redis（`127.0.0.1:6380`）
**执行日期：** 2026-12-07

---

## 一、测试设计原则

1. **先攻击复现，再修复**：先用真实 HTTP 请求复现四个漏洞，确认测试为红；修复后同一测试转为绿。
2. **真实链路**：使用 `TestClient(app)` + 真实 JWT 注册/登录 + 真实中间件 + 真实数据库，不使用伪造 `request.state` 绕过中间件（仅 `require_role` 单元测试直接构造上下文）。
3. **隔离与清理**：模块级 `env` fixture（L79-L120）登记全部虚拟用户/组织/品牌/文档/API Key/上传文件，测试结束按外键顺序物理删除；所有用户名/组织名/品牌 slug 均带 `p0sec` 前缀。
4. **生产保护**：`_assert_isolated_test_db()`（L57-L64）强制校验非 production 且数据库 host 为 loopback，否则拒绝执行。
5. **不弱化断言**：未跳过、未删除任何断言，未使用“永远为真”的断言。

### 测试命令

```powershell
# P0 单独运行
cd backend
..\.venv\Scripts\python.exe -m pytest tests/test_p0_security_closure.py -q -p no:warnings

# 全量运行
..\.venv\Scripts\python.exe -m pytest -q -p no:warnings --junitxml=pytest-report.xml
```

---

## 二、修复前攻击复现结果（红）

修复前执行 `pytest tests/test_p0_security_closure.py -q`，实际失败项（真实输出摘要）：

| 用例 | 实际结果 | 说明 |
|---|---|---|
| `test_p0_01_register_existing_org_name_rejected` | FAILED，HTTP 200 | 已有组织名注册成功，返回 token |
| `test_p0_01_register_existing_org_slug_rejected` | FAILED，HTTP 200 | 通过 org_slug 加入已有组织 |
| `test_p0_01_register_slug_case_space_variant_rejected` | FAILED，HTTP 200 | 大小写/空格变体绕过 |
| `test_p0_02_org_admin_cannot_grant_super_admin_to_self` | FAILED，HTTP 200 | 返回 `role_code: super_admin` |
| `test_p0_02_org_admin_cannot_grant_super_admin_to_other` | FAILED，HTTP 200 | 同上 |
| `test_p0_02_team_member_cannot_write_super_admin` | FAILED，HTTP 200 | 团队接口无角色校验 |
| `test_p0_02_brand_member_cannot_write_super_admin` | FAILED，HTTP 200 | 品牌接口可写 super_admin |
| `test_p0_02_require_role_rejects_role_string_only_context` | FAILED，DID NOT RAISE | role_code 字符串即可通过 |
| `test_p0_02_legacy_illegal_tenant_super_admin_fails_closed` | FAILED | resolver.roles 含 `super_admin` |
| `test_p0_03_usage_same_brand_ok_cross_brand_denied` | FAILED，跨品牌 HTTP 200 | 返回品牌 B 配额 |
| `test_p0_03_ai_costs_cross_brand_denied` | FAILED，跨品牌 HTTP 200 | 返回品牌 B 成本 |
| `test_p0_03_api_key_cross_brand_denied` | FAILED，HTTP 200 | API Key 跨品牌读取成功 |
| `test_p0_04_upload_cross_brand_denied_no_side_effects` | FAILED | 越权上传实际触发 Worker 入队 |
| `test_p0_04_api_key_cross_brand_upload_denied` | FAILED | API Key 跨品牌上传触发入队 |

结论：四个 P0 漏洞均可通过真实请求复现，测试具备攻击有效性。

---

## 三、修复后回归结果（绿）

### 3.1 P0 单文件运行

```text
........................                                                 [100%]
24 passed
```

### 3.2 全量运行

```text
.................................................                        [100%]
265 passed in 49.77s
JUnit: tests=265 failures=0 errors=0 skipped=0
```

### 3.3 一致性

- P0 单文件：24/24 通过。
- 全量套件：265/265 通过，其中 P0 24 个用例结果与单文件一致。
- 全量运行中不存在因测试顺序/环境变量污染导致的额外失败或错误。

---

## 四、逐项测试覆盖

### P0-01（L213-L290，5 个用例）

1. `test_p0_01_register_new_org_success`：新组织注册成功，`user_org_members` 与默认团队均为 `org_admin`。
2. `test_p0_01_register_existing_org_name_rejected`：已有组织名注册返回 409；断言不残留 User、组织成员数不变。
3. `test_p0_01_register_existing_org_slug_rejected`：不同 org_name + 既有 org_slug 返回 409；不残留 User；成员数不变。
4. `test_p0_01_register_slug_case_space_variant_rejected`：大小写 + 空格变体归一后仍被拒绝。
5. `test_p0_01_login_still_works`：注册后正常登录，`/auth/me` 返回正确用户。

### P0-02（L293-L464，10 个用例）

1. org_admin 给自己授予 `super_admin` → 400/403，角色仍为 `org_admin`。
2. org_admin 给他人授予 `super_admin` → 400/403，目标无组织成员记录。
3. 未知 role_code → 400。
4. 团队成员接口写入 `super_admin` → 400/403，库中无 `super_admin`。
5. 品牌成员接口写入 `super_admin` → 400/403，库中无 `super_admin`。
6. 真实 brand_manager 身份授予 `super_admin` → 400/403。
7. `require_role("super_admin")` 在 `role_code=super_admin`、`is_super_admin=False` 时 → 403。
8. 历史库写入 org/team/brand 三层 `super_admin` 记录：resolver `is_super_admin=False`、`roles` 不含 `super_admin`、目标品牌不在可访问集合；`/audit-logs` → 403；跨品牌 usage → 403。
9. 真实 `is_super_admin=True`：`/audit-logs` → 200；`POST /rbac/users`（含 `is_super_admin=true`）→ 200。
10. org_admin 正常添加 viewer 成员 → 200，角色写入成功。

### P0-03（L467-L552，5 个用例）

1. 品牌 A 用户访问 A → 200；访问 B → 403；品牌 B 用户访问 A → 403。
2. A 用户访问 A 的 ai-costs → 200；访问 B → 403。
3. API Key（scope=[A]）：A → 200；B usage → 403；B ai-costs → 403。
4. 真实 super_admin：跨品牌 usage / ai-costs → 200。
5. 不存在品牌：普通用户 → 403（不泄露存在性）；super_admin → 404。

### P0-04（L556-L645，4 个用例）

1. 品牌 A 用户上传到 A → 202；数据库文档 `status=pending`、`brand_id=A`；文件已落盘；入队函数被调用 1 次。
2. 品牌 A 用户上传到 B → 403；数据库文档数量不变；品牌 B 目录文件列表不变；入队函数若被调用则立即抛错（实际未调用）。
3. API Key（scope=[A]）上传到 B → 403；无数据库记录、无磁盘文件、无入队。
4. 真实 super_admin 上传到 B → 202。

---

## 五、测试基础设施修复

| 问题 | 处理 |
|---|---|
| `test_p0a1_v1_asgi.py` 在导入期执行 `client.get(None)` 导致 collection `TypeError` | 连同另外 3 个诊断脚本迁移至 `backend/scripts/`，不再被 pytest 收集 |
| `test_p0a1_v3_startup.py` 导入期 `reload(config)` 并改写环境变量 | 同上迁移，消除全局 config/env 污染 |
| `test_p0a1_v2_integration.py` / `test_p0a_security_fixes.py` 为 0 收集用例的脚本 | 同上迁移 |
| `test_stage16_1_startup_policy.py` 依赖本地 `.env` 弱数据库密码，导致环境相关失败 | 在 fixture 中显式设置强 `postgres_password`，与本地环境解耦（不放宽任何断言） |

验证：`pytest --collect-only` 输出 `265 tests collected in 0.77s`，无 error。

---

## 六、远程 CI 结果

- GitHub Actions run `47757614238`（HEAD `840dffee16f6ff5caf20b0a5a13633382fea6f1f`）：conclusion = `success`。
- Backend Tests (pytest)：success。
- Database Migrations (Alembic + pgvector)：success。
- Frontend Checks (tsc + Next build)：success。

## 七、未验证事项

- 完整前端 E2E：本阶段未修改前端，不涉及。
- 生产环境数据库未连接、未清理任何历史非法角色记录。
- Worker 运行期端到端链路、部署演练属于后续阶段。
