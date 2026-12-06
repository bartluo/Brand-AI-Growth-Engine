# Stage 17 / RBAC P1 / Phase 2.9 — Test Authorization Review

**HEAD 基线**：b6e3bbd
**修订日期**：2026-12-06
**Phase 2.9 新增文件**

---

## 测试授权状态分类

| 状态 | 含义 | 本轮 |
|---|---|---|
| TEST_DESIGNED | 测试设计已存在 | ✅ 42 项 |
| TEST_AUTHORIZED | 测试执行授权已批准 | ❌ 0 项（未授权）|
| TEST_EXECUTED | 测试实际运行过 | ❌ 0 项（未运行）|
| TEST_PASSED | 测试执行后 PASS | ❌ N/A（未运行）|
| NOT_RUN | 未执行 | ✅ 全部 42 项 |

---

## 42 项测试覆盖映射（Phase 2.9 核实）

### V-1~V-4 + KP-1~KP-2 强制安全修复覆盖

| 修复 | 相关测试 | 覆盖？| 测试编号 |
|---|---|---|---|
| V-1 create_key org 归属 | TAK-2 创建者权限不能被 Key 提高 | ✅ | TAK-2 |
| V-2 品牌归属 + 创建者品牌授权 | TAK-1 创建者品牌授权检查 + TAK-5 scoped_brand_ids 越权 | ✅ | TAK-1, TAK-5 |
| V-3 角色上限 | TAK-2 + V4_REPROOF 显式子集检查 | ✅（设计覆盖；运行时验证需 TAK-2 执行）| TAK-2 |
| V-4 permission_codes 子集 | TAK-3 空 permission_codes + TAK-4 None vs [] + V4_REPROOF | ✅ | TAK-3, TAK-4 |
| KP-1 JWT per-brand | T1 Brand A manager/B → B viewer | ✅ | T1 |
| KP-2 require_permission per-brand | T4 无 brand_id fail-closed + T2 反向 | ✅ | T2, T4 |

### 空白 permission_codes 专项覆盖（Phase 2.9 V-4 Reproof 要求）

| 输入 | 设计测试 | Phase 2.9 V-4 Reproof 覆盖 |
|---|---|---|
| 省略 permission_codes | TAK-3 空 permission_codes | ✅ 覆盖（Key_perms = role_perms，显式子集检查）|
| permission_codes=None | TAK-4 None vs [] | ✅ 覆盖 |
| permission_codes=[] | TAK-4 None vs [] | ✅ 覆盖 |
| permission_codes=非空 | TAK-2 创建者权限不能提高 | ✅ 覆盖（显式子集校验）|
| role 不同的非嵌套角色 | TAK-2 + Phase 2.9 V4_REPROOF 显式子集 | ✅ 覆盖（独立于 RBAC-D7）|

### 其他关键场景

| 场景 | 测试编号 | 覆盖？|
|---|---|---|
| 多品牌 Key 权限隔离 | TAK-14 API Key 多品牌请求 | ✅ |
| organization_all（RBAC-D1 未决前 fail-closed）| TAK-6 org_all + TAK-10 | ✅ |
| JWT 与 API Key 同品牌授权差异 | TAK-13 | ✅ |
| 资源 ID 路由目标品牌检查 | TAK-5 + TAK-11 | ✅ |
| API Key 目标品牌不在 ctx.brand_ids | TAK-5 | ✅ |
| API Key 组织 ID 不匹配 | TAK-5 变种 | ⚠️ 设计覆盖（无专门编号但场景在 TAK-5 中）|
| require_role 双通道 | T7 | ✅ |
| 多组织用户隔离 | T3 + Phase 2.9 D5 方案 D | ✅ |
| Session 生命周期一致性 | 无专门测试 | ⚠️ 缺失（建议添加 TAK-28）|
| TOCTOU | 无专门测试 | ⚠️ 缺失（建议添加 TAK-29）|

---

## Phase 2.9 测试授权结论

| 维度 | 状态 |
|---|---|
| 测试设计完整性 | ✅ **基本完整**（42 项，覆盖 V-1~V-4 + KP-1~KP-2 + Scope + Resource Guard + 多组织）|
| 缺失场景 | ⚠️ Session 生命周期一致性 + TOCTOU 无专门测试 |
| V-4 Reproof 补充 | ✅ Phase 2.9 V4_REPROOF.md 已覆盖（显式子集检查独立于 RBAC-D7）|
| 测试执行授权 | ❌ **NOT_AUTHORIZED**（未签署）|
| 测试执行状态 | ❌ **全部 NOT_RUN** |

**建议**：在实施前新增 TAK-28（Session 一致性）和 TAK-29（TOCTOU）。42 项变为 44 项。

---

**— 文档结束 —**
