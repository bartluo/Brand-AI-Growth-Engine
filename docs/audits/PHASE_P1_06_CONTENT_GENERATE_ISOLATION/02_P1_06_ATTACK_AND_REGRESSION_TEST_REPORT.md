# 02 · P1-06 攻击与回归测试报告

**测试文件：** `backend/tests/test_p1_06_content_generate_isolation.py`（新增 8 项）
**历史证据测试：** `backend/tests/security_audit/test_p1_05_attack_surface.py`（R1 两项已翻转为修复后回归断言）
**环境：** 本地回环隔离 PostgreSQL（`127.0.0.1:5434`）、`APP_ENV=dev`、身份前缀 `p1a6`
**隔离闸门：** `APP_ENV=production` 与 `is_production=True` 直接失败；结束物理清理

---

## 1. 修复前行为（P1-05 证据，修复基线 `cdc6152`/`58f8ff1`）

P1-05 报告中 R1 的真实复现结果（同一隔离库、真实 API）：

| 身份 | 请求 | 修复前结果 |
|---|---|---|
| 品牌 A JWT（`content.edit`） | `{"topic_id": "<品牌 B topic>"}` | HTTP **500**（入队阶段 `PermissionError`），但 `ContentAsset(brand=B)` 0→1，`ContentTopic.status` 变为 `generating` |
| 仅授权品牌 A 的 API Key | 同上 | HTTP **500**，同样产生 B 品牌 `ContentAsset` 写入 |

结论：修复前**仅靠 HTTP 状态码判断会误判为“失败”**，必须验证数据库副作用。

---

## 2. 修复后专项用例

### T1 · JWT 跨品牌攻击

| 项 | 内容 |
|---|---|
| 测试 | `test_t1_jwt_cross_brand_topic_denied_without_side_effects`（L213） |
| 攻击者 | 品牌 A 的 JWT org_admin（与 B 不同组织） |
| 受害品牌 | B（`p1a6 t1-v`）及其 `ContentTopic` |
| 请求 | `POST /api/v1/content/assets/generate`，body `{"topic_id": "<B topic>"}` |
| 修复后状态码 | **403**，`X-RBAC-Error: RBAC_BRAND_ACCESS_DENIED` |
| 数据库副作用 | B 品牌 `ContentAsset` 数量不变（0）；该 topic 的 `ContentAsset` 数量 0；`ContentTopic.status` 保持 `planned`；入队 spy 调用 0 次 |

### T2 · API Key 跨品牌攻击

| 项 | 内容 |
|---|---|
| 测试 | `test_t2_api_key_cross_brand_topic_denied_without_side_effects`（L237） |
| 攻击者 | 仅授权品牌 A 的 DB API Key（`org_admin` 角色，scope=[A]） |
| 受害品牌 | B 及其 topic |
| 修复后状态码 | **403** |
| 数据库副作用 | `ContentAsset` 不变；`ContentTopic.status` 保持 `planned`；入队 0 次 |

### T3 · 同品牌合法生成（JWT）

| 项 | 内容 |
|---|---|
| 测试 | `test_t3_jwt_same_brand_generate_succeeds`（L259） |
| 身份 | 品牌 A 的 JWT org_admin |
| 修复后状态码 | **202**（保持原有成功状态码） |
| 副作用 | `ContentAsset.brand_id == topic.brand_id`、`status=draft`；`ContentTopic.status=generating`；入队 1 次且 `brand_id` 正确 |

### T3b · 同品牌合法生成（API Key）

| 项 | 内容 |
|---|---|
| 测试 | `test_t3b_api_key_same_brand_generate_succeeds`（L282） |
| 身份 | 授权品牌 A 的 API Key |
| 修复后状态码 | **202** |
| 副作用 | 资产归属 A、选题状态更新、入队 1 次（证明 API Key 合法路径不被误伤） |

### T4 · 合法 super_admin 跨品牌

| 项 | 内容 |
|---|---|
| 测试 | `test_t4_super_admin_cross_brand_generate_allowed`（L300） |
| 身份 | 注册用户 + 数据库 `users.is_super_admin=True`（真实平台身份） |
| 请求 | 品牌 B 的 topic |
| 修复后状态码 | **202**，资产写入 B，选题状态 `generating`，入队 1 次 |
| 兼容性 | 保持既有 super_admin 跨品牌语义 |

### T4b · 伪造角色不得提权

| 项 | 内容 |
|---|---|
| 测试 | `test_t4b_role_code_spoof_without_flag_denied`（L317） |
| 身份 | 租户 `UserOrgMember.role_code` 被写成 `super_admin`，但 `users.is_super_admin=False` |
| 修复后状态码 | **403**；无资产写入；入队 0 次 |
| 目的 | 确认 P0 的“租户级 super_admin 伪造 fail-closed”未被削弱 |

### T5 · 不存在的 topic

| 项 | 内容 |
|---|---|
| 测试 | `test_t5_missing_topic_returns_404_without_side_effects`（L346） |
| 修复后状态码 | **404**（保持既有语义） |
| 副作用 | 无资产写入、无入队 |

### T6 · 已有未完成资产冲突

| 项 | 内容 |
|---|---|
| 测试 | `test_t6_existing_asset_conflict_without_side_effects`（L364） |
| 前置 | 同品牌 topic 已存在 `status=draft` 资产 |
| 修复后状态码 | **409**（保持 `ConflictError` 语义） |
| 副作用 | 资产数量仍为 1（未新增）；`ContentTopic.status` 保持 `planned`；入队 0 次 |

---

## 3. P1-05 历史攻击用例翻转（同风险回归）

| 测试 | 原断言（修复前证据） | 现断言（P1-06 后） |
|---|---|---|
| `test_content_generate_cross_brand_topic_creates_asset_jwt`（L257） | 非 403、B 品牌资产 +1、选题 generating | **403** + 资产不变 + 选题 `planned` |
| `test_content_generate_cross_brand_topic_creates_asset_api_key`（L284） | 非 403、B 品牌资产 +1 | **403** + 资产不变 |

说明：这两项与 R1 直接对应，不是无关历史测试；断言由“记录越权成功”收紧为“拒绝且无副作用”，
未删除用例、未新增 skip、未放宽断言。

---

## 4. 执行命令与实际结果

| 命令 | 结果 |
|---|---|
| `python -m pytest tests/test_p1_06_content_generate_isolation.py -q` | **8 passed** |
| `python -m pytest tests/test_p1_06_content_generate_isolation.py tests/security_audit/test_p1_05_attack_surface.py tests/test_p0_security_closure.py tests/test_p1_tenant_isolation.py tests/test_p1_04_content_strategy_isolation.py tests/test_stage16_1_api_key_security.py -q` | 退出码 **0**（组合回归全部通过） |
| `python -m pytest` | **341 passed**（基线 333 + 新增 8） |
| `python -m pytest --collect-only` | **341 collected，0 error** |

补充：`tests/test_content_quality.py`、`tests/test_content_status.py` 等内容工厂既有测试包含在
全量套件中，未出现回归。
