# Stage 17 / RBAC P1 / Phase 2 — Final Report

**审查 HEAD**：`319615241cb33f961905653af0ec831e7060aab1`
**文档性质**：阶段审查总结（不修改任何仓库文件）
**前序**：RBAC P1 Phase 1 只读调查 + R8-R2 治理文档 + Post-Commit Round 1 审计

---

## 一、本轮完成内容

### 1.1 交付文档（6 份新文件）

| # | 文件 | 性质 |
|---|---|---|
| 1 | `STAGE_17_RBAC_P1_PHASE2_PERMISSION_SCOPE_INVENTORY.md` | 21 router 模块完整权限路由清单 + SYSTEM/ORG/BRAND 三层分类草案 |
| 2 | `STAGE_17_RBAC_P1_PHASE2_REMEDIATION_DESIGN.md` | 三修复方案详细比较 + 推荐方案二+三组合 |
| 3 | `STAGE_17_RBAC_P1_PHASE2_API_KEY_AUTHORIZATION_DESIGN.md` | API Key 权限模型专题 + 6 项业务决策 |
| 4 | `STAGE_17_RBAC_P1_PHASE2_TEST_DESIGN.md` | T1~T15 完整回归测试设计（未执行）|
| 5 | `STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md` | 10 项业务决策登记册 |
| 6 | 本文件 | 阶段审查总结 |

### 1.2 本轮边界遵守

| 约束 | 结果 |
|---|---|
| 未修改任何 Python/TS/SQL 文件 | ✅ |
| 未执行任何数据库写操作 | ✅ |
| 未执行 Alembic migration | ✅ |
| 未执行 Git add/commit/push | ✅ |
| 未覆盖既有文件 | ✅ |
| 未替业务负责人做出任何业务决策 | ✅（10 项全部标记 BUSINESS_DECISION_REQUIRED）|

---

## 二、跨品牌权限聚合问题是否仍存在？

**结论：是。静态代码分析确认漏洞存在，但尚未通过真实运行复现。**

| 证据 | 位置 | 行号 | 证据等级 |
|---|---|---|---|
| permission_codes 全品牌并集 | `backend/app/auth/resolver.py` | L120~131 | CODE_PATH_CONFIRMED |
| require_permission 无 brand_id 感知 | `backend/app/auth/dependencies.py` | L112~135 | CODE_PATH_CONFIRMED |
| require_role 无 brand_id 感知 | `backend/app/auth/dependencies.py` | L89~109 | CODE_PATH_CONFIRMED |
| AuthContext.role_code = 全局最高 | `backend/app/auth/middleware.py` | L89 | CODE_PATH_CONFIRMED |
| AuthContext 无 per-brand 权限映射 | `backend/app/auth/context.py` | L18~29 | CODE_PATH_CONFIRMED |

| 漏洞 | 复现状态 | 说明 |
|---|---|---|
| P1-1 permission_codes 并集 | **静态确认 / 运行时 INFERENCE** | 代码路径完整闭合，但本轮未执行真实请求复现 |
| P1-2 require_permission 不知道 brand_id | **静态确认** | 函数签名无 brand_id 参数，无内部 brand_id 解析逻辑 |
| P1-3 AuthContext 缺 per-brand 字段 | **静态确认** | dataclass 定义无 permissions_by_brand / roles_by_brand |
| P1-4 require_role 不知道 brand_id | **静态确认** | 同 P1-2 |
| P1-5 api_key.manage 无作用域 | **静态确认** | api_keys.py 路由无 brand_id 参数 + 无 org_id 路由参数 |

---

## 三、哪些路由存在风险？

| 风险等级 | 数量 | 主要类型 |
|---|---|---|
| **HIGH**（~28 路由）| 有品牌写操作 + require_permission 用全局权限码 | content/assets PATCH/POST/DELETE, growth/tasks PATCH/POST, knowledge DELETE/PATCH, authority PATCH/POST, competitors/facts/products/questions PATCH/POST/DELETE, api_keys 全部 3 条 |
| **MEDIUM**（~35 路由）| 只读品牌路由但 require_permission 仍用全局权限码 | 所有 GET 列表、dashboard、commercial、resource_brand 只读 |
| **LOW**（~15 路由）| 公开 / 认证 / 系统级明确 | auth/public、health、rbac roles/permissions、dashboard 部分 |
| **OK**（~3 路由）| 明确的系统级守门 | audit_logs（require_role super_admin）、rbac /users（require_role super_admin）|
| **SCOPE_UNKNOWN**（3 路由）| api_keys 全部路由 | 无 brand_id 也无 org_id 路由参数，作用域未定义 |

---

## 四、哪些权限码属于哪一层？

### 已明确（静态代码）

| 层级 | 权限码 | 依据 |
|---|---|---|
| **SYSTEM** | super_admin.* | require_role("super_admin") 直接拦截 |
| **SYSTEM** | audit_log.view | audit_logs.py 全程 require_role("super_admin") |

### 明确属于 BRAND（语义上品牌范围）

| 权限码 | 路由证据 |
|---|---|
| content.view/edit/publish/strategy | /content/assets/{asset_id} 资源归属 |
| knowledge.view/edit/delete/upload | /knowledge/documents/{doc_id} |
| growth.view/run/edit/approve | /growth/tasks/{task_id} |
| ai_test.view/run | /ai-tests/runs/{run_id} |
| authority.view/edit | /authority-sources/{source_id} |
| competitor.view/edit | /competitors/{competitor_id} |
| fact.view/edit | /facts/{fact_id} |
| product.view/edit | /products/{product_id} |
| question.view/edit | /questions/{question_id} |
| website_audit.view/run | /website-audits/{audit_id} |
| report.view/export | commercial.py + dashboard.py |
| cost.view | commercial.py |
| brand.edit | /brands/{brand_id} path 参数 |
| brand.view | 同上 |

### 业务未决

| 权限码 | 层级 | 业务决策 |
|---|---|---|
| **api_key.manage** | **RBAC-D6** | SYSTEM vs ORGANIZATION vs BRAND |
| org.view/edit/manage_users | RBAC-D1 + RBAC-D5 | ORGANIZATION（确定），但 org_admin 是否继承品牌权限未决 |
| team.view/edit | RBAC-D2 | ORGANIZATION（确定），但 Team 角色是否传递到品牌未决 |
| brand.create | RBAC-D7 | ORGANIZATION（创建品牌是组织行为）|

---

## 五、三种修复方案技术合理性

| 维度 | 方案一（AuthContext 扩展）| 方案二（实时查询）| 方案三（三层分层）| 推荐 |
|---|---|---|---|---|
| 实施复杂度 | 中 | **最低** | 高 | ✅ 方案二 |
| DB 新增查询 | 零 | ~5~6 次/请求（可缓存）| 零 | 方案三 |
| Fail-closed 默认 | 可实现 | **天然实现** | 天然实现 | 方案二 |
| 向后兼容 | 中 | **最高** | 中 | ✅ 方案二 |
| 安全性 | 高 | 高 | **最高** | 方案三 |
| 业务决策依赖 | 中 | **最低** | 高 | ✅ 方案二 |
| 推荐组合 | | **方案二实施 + 方案三定义** | | ✅ **组合** |

**推荐**：方案二（技术实施）+ 方案三（业务定义）组合。方案二修复点最集中、风险最低，方案三的三层权限模型提供正确的业务语义。

---

## 六、API Key 如何纳入权限模型？

### 现状（已实现且安全）

| 字段 | 值 | 安全评价 |
|---|---|---|
| org_id FK | ✅ 强制关联组织，隔离边界 | **正确** |
| scoped_brand_ids | ✅ 品牌作用域白名单 | **正确** |
| brand_scope_mode | restricted / organization_all | **正确** |
| permission_codes | ✅ 权限码白名单 | **正确** |
| role_code | 静态，服务层强制 ≠ super_admin | **正确** |
| key_hash | SHA-256，明文只创建时返回一次 | **正确** |
| revoke / expire | ✅ middleware 每次检查 | **正确** |

### 需要修复（同 JWT 漏洞）

| 问题 | 说明 |
|---|---|
| require_permission 不用 scoped_brand_ids 做 per-brand 检查 | 同 KP-2 |
| api_keys.py 路由无 brand_id → **fail-closed 默认应该拒绝品牌级权限** | RBAC-D8 |

### 需要业务决策

AK-D1（Key 跟随创建者降级）+ AK-D2（是否需要 System API Key）+ **RBAC-D6（api_key.manage 作用域）**

---

## 七、是否需要数据库结构变化？

**结论：不需要（RBAC P1 修复本身）。**

| 修复点 | 涉及的数据表 | 是否需要迁移 |
|---|---|---|
| Resolver.load() 聚合逻辑从并集改为 per-brand 分组 | RolePermission, Role, UserBrandPermission, TeamMember, UserOrgMember | **否**（只是查询结果的聚合方式变了）|
| require_permission 内部 brand_id 提取 + Resolver 实时查 | 同上 | **否** |
| AuthContext 扩展 per-brand 字段 | 无数据库表 | **否** |
| ApiKey 增加 creator_role_snapshot（AK-D1 选 A）| api_keys 表 | **需要 migration** — **但仅当业务决策 AK-D1 选 A 时** |

---

## 八、修复实施前还缺少哪些授权？

### 必须项（阻塞实施）

| # | 事项 | 负责方 | 当前状态 |
|---|---|---|---|
| 1 | **RBAC-D6**: api_key.manage 作用域明确 | 架构 + 安全 + 产品 | **UNKNOWN** |
| 2 | **RBAC-D7**: 权限码三层分类明确 | 架构 + 产品 | **UNKNOWN** |
| 3 | **RBAC-D1**: org_admin 继承规则 | 产品 + 安全 | **UNKNOWN** |
| 4 | **修复方案选定** | 架构 + 安全 | **建议：方案二 + 方案三组合** |
| 5 | **正式书面修复授权** | 项目负责人 | **NOT_GRANTED** |
| 6 | **RBAC P1 修复的 Test Database 准备** | 开发 + DBA | **NOT_STARTED** |

### 非必须但建议先明确

| # | 事项 | 影响 |
|---|---|---|
| RBAC-D2 | Team 角色传递规则 | 影响 TeamMember 场景的测试数据 |
| RBAC-D5 | 多 org 默认 org 选择 | 影响 middleware.py L81 的 bug 修复（dict 迭代顺序不确定）|
| RBAC-D8 | 无 brand_id fail-closed | 影响 body 中 brand_id 缺失时的默认行为 |

---

## 九、是否具备启动代码实施的条件？

**结论：NOT_READY_FOR_IMPLEMENTATION。**

| 条件 | 状态 | 说明 |
|---|---|---|
| RBAC-D1, RBAC-D6, RBAC-D7 业务决策 | ❌ 未完成 | **核心架构方向未确定** |
| 修复方案选定 | ❌ 未正式确认 | 技术上推荐方案二 + 方案三组合，但需架构师签字 |
| 正式书面修复授权 | ❌ 未获得 | 项目负责人签署 |
| 测试数据库准备 | ❌ 未开始 | 需 DBA 配合 |
| T1~T15 测试代码编写 | ❌ 未开始 | 本轮只设计，未实施 |
| 真实运行复现验证 | ❌ 未完成 | 静态分析有信心，但应先做一次真实运行确认漏洞存在 |
| 现有测试覆盖审计 | ✅ 已完成 | 0 个跨品牌隔离用例 |
| 路由权限清单 | ✅ 已完成 | 21 router 模块全部覆盖 |

---

## 十、与 P0-A.3 的关系

| 关系 | 说明 |
|---|---|
| RBAC P1 是 P0-A.3 的 **硬前置** | P0-A.3 实施需要真实的 Worker E2E + P0-A.3 LIMITED 授权；Worker E2E 和 P0-A.3 都假设 RBAC 已经正确隔离品牌权限 |
| RBAC P1 修复期间 **不阻塞** 设计冻结 | 当前治理文档冻结不影响 RBAC 修复（修复属于"设计后发现的安全漏洞"）|
| RBAC P1 修复必须在 GATE-6 关闭 **之前** | GATE-6 = G-FULL 生产部署授权；生产部署绝不能带着已知的权限隔离漏洞 |

---

## 十一、与 R8-R2 遗留问题的关系

本轮同时检查了 R8-R2 治理文档遗留问题（来自 Post-Commit Round 1 审计）：

| # | R8-R2 遗留问题 | 本轮状态 | 说明 |
|---|---|---|---|
| 1 | DG-02 / DG-14 循环依赖 | **未触及** | RBAC P1 修复是独立安全修复，不治理 P0-A.2 |
| 2 | FC-15 与 ISSUE-02 / DG-13 映射 | **未触及** | 同上 |
| 3 | 14 项禁止操作证据等级 | **未触及** | 同上 |
| 4 | 敏感凭据（verify_security_e.py API Key）| **仍存在** | 非本轮范围 |
| 5 | 测试硬编码密码 | **仍存在** | 非本轮范围 |

**RBAC P1 修复不自动解决 R8-R2 治理遗留问题。** 两者是独立工作流。

---

## 十二、最终状态

| 维度 | 状态 |
|---|---|
| 文档设计完成度 | ✅ **DESIGN_REVIEW_COMPLETE** |
| 业务决策完成度 | ❌ **BUSINESS_DECISION_REQUIRED**（10 项）|
| 实施准备度 | ❌ **NOT_READY_FOR_IMPLEMENTATION** |
| 测试完成度 | ❌ **NOT_RUN**（15 个用例全部未执行）|
| 漏洞修复 | ❌ **NOT_STARTED** |

---

## 十三、下一阶段建议

| 阶段 | 内容 | 负责方 | 前置 |
|---|---|---|---|
| **Phase 2.1** | 业务决策 RBAC-D1, D6, D7 必须明确 | 产品 + 安全 + 架构 | 立即启动 |
| **Phase 2.2** | 修复方案正式选定（架构师签字）| 架构负责人 | Phase 2.1 |
| **Phase 2.3** | 正式书面修复授权 | 项目负责人 | Phase 2.2 |
| **Phase 2.4** | 真实运行复现（T1~T2 最小集）| 开发 + DBA | Phase 2.3 |
| **Phase 3** | RBAC P1 实施 + T1~T15 测试全量 | 开发 + QA | Phase 2.4 |
| **Phase 4** | RBAC P1 修复验证 | 独立复核 | Phase 3 |

---

## 十四、停止声明

本轮完成六份只读设计文档后立即停止。

- ❌ 未启动 P0-A.3
- ❌ 未启动 RBAC P1 实施
- ❌ 未修改任何代码
- ❌ 未执行任何数据库操作
- ❌ 未提交 Git
- ❌ 未获得任何实施授权

**等待项目负责人审查 + 10 项业务决策明确 + 正式书面修复授权。**

---

**审计员**：Trae AI（独立只读安全调查 + 修复方案设计）
**日期**：2026-12-06
**HEAD**：`319615241cb33f961905653af0ec831e7060aab1`
**状态**：DESIGN_REVIEW_COMPLETE / BUSINESS_DECISION_REQUIRED / NOT_READY_FOR_IMPLEMENTATION
