# 06 · P1-10 执行决策报告

**任务编号：** `PHASE-P1-10-PRE-AUDIT-AND-RISK-REVALIDATION-001`
**授权基线：** `3f352166cfd04bcebdc434cfc1c84dfd3cdc3709`
**本轮性质：** 只读安全复核、风险重验证、修复范围设计
**报告提交：** 本次报告提交的 SHA 与 CI 由提交后的独立记录给出（不伪造自引用 SHA）

---

## 1. U4-U11 当前风险状态

| 编号 | 风险 | 状态 | 一句话结论 |
|---|---|---|---|
| U4 | 组织列表空上下文全量返回 | **CONFIRMED** | 生产可达：无组织用户 + 品牌级 `org_admin` 实测返回 4185 个组织；匿名分支生产不可达 |
| U5 | 宽松模式匿名访问品牌 query 接口 | **UNREACHABLE_IN_PRODUCTION** | 实测非 strict 200 / strict 401；生产强制 strict |
| U6 | Agent 工具按 ID 查库缺品牌校验 | **DEFENSE_IN_DEPTH** | 工具无内部断言，但无外部直调入口，品牌来自数据库实体 |
| U7 | competitors `_check_brand` 跳过 API Key | **DEFENSE_IN_DEPTH** | 中间件已实测 403；路由检查可补强 |
| U8 | `POST /content/m12/fact-verify` 桩接口 | **FUNCTIONAL_GAP** | 返回固定空结果，无读写、无外部调用，不是隔离漏洞 |
| U9 | `create_retest_for_task` 内部无品牌校验 | **NOT_REPRODUCIBLE** | 路由已由 P1-02 修复；内部使用真实 Task 品牌 |
| U10 | API Key 创建 Brand 无 org 归属 | **CONFIRMED** | 实测 201 且 `org_id=None`；数据归属缺陷，非跨租户读取 |
| U11 | API Key 异步任务被 Worker 拒绝 | **CONFIRMED** | 实测入队成功、Worker 因 `user_id=None` 拒绝；fail-closed，非越权 |

## 2. 风险计数

| 口径 | 数量 | 明细 |
|---|---|---|
| 当前真实安全漏洞 | **2** | U4、U10 |
| 仅防御纵深问题 | **2** | U6、U7 |
| 生产不可达问题 | **1** | U5 |
| 功能缺口 | **1** | U8 |
| 历史风险不可复现 | **1** | U9 |
| 运行期确认的可用性缺陷（非安全越权） | **1** | U11 |
| 仍需运行期验证 | **0** | 本轮已用本地探针验证关键路径 |

## 3. 建议拆分的修复阶段

| 阶段 | 内容 | 优先级 |
|---|---|---|
| P1-10A | U4 组织列表空上下文 + 品牌级 `org_admin` 治理；U5 strict 回归测试 | 高 |
| P1-10E | U10 API Key 创建品牌组织归属（建议禁止非 JWT 建品牌） | 高 |
| P1-10F | U11 API Key Worker 受信主体类型与端到端测试（保持 fail-closed） | 高 |
| P1-10B | U6 Agent 工具资源级品牌断言 | 中 |
| P1-10C | U7 competitors API Key 显式防御纵深 | 中 |
| P1-10G | U8 fact-verify 产品决策（501/下线/实现） | 中 |
| P1-10D | U9 内部复测可选归属断言 | 低 |

建议顺序：**A → E → F → B → C → G → D**。

## 4. 本轮实际修改文件清单

**仅新增报告文件（6 份），未修改任何业务源码或测试：**

- `docs/audits/PHASE_P1_10_PRE_AUDIT/01_P1_10_CURRENT_RISK_REVALIDATION.md`
- `docs/audits/PHASE_P1_10_PRE_AUDIT/02_P1_10_AUTHENTICATION_AND_AUTHORIZATION_FLOW.md`
- `docs/audits/PHASE_P1_10_PRE_AUDIT/03_P1_10_AGENT_AND_WORKER_TRUST_BOUNDARY.md`
- `docs/audits/PHASE_P1_10_PRE_AUDIT/04_P1_10_ATTACK_SURFACE_AND_TEST_GAPS.md`
- `docs/audits/PHASE_P1_10_PRE_AUDIT/05_P1_10_REMEDIATION_PHASE_PLAN.md`
- `docs/audits/PHASE_P1_10_PRE_AUDIT/06_P1_10_EXECUTIVE_DECISION_REPORT.md`

运行期探针脚本位于系统临时目录，未进入仓库，执行后已删除并清理数据。

## 5. 需要项目负责人决策的事项

1. **U4 品牌级 `org_admin`：** 是否允许品牌级授予组织管理员角色？
   - 若允许：`list_orgs` 必须对 `org_id=None` 显式返回空/403。
   - 若不允许：`grant_brand_access` 增加角色层级限制。
2. **U10 API Key 建品牌：** 是否保留 API Key 创建品牌能力？
   - 推荐：禁止（非 JWT 主体 403）。
   - 备选：继承 `ctx.org_id` 并限制铸造角色。
3. **U8 fact-verify：** 501、下线还是补全实现？
4. **U6/U7/U9：** 是否作为低风险纵深阶段排期。

## 6. 历史结论修正

- P1-05 将 U4 描述为“空上下文”问题；本轮确认它不仅是匿名宽松模式问题：**品牌级 `org_admin` 授权 + 无组织成员用户**在生产 strict 模式下同样可达全量组织枚举。
- P1-05 的 U7 在中间件统一认证后已不再是实际可利用漏洞，应降级为防御纵深。
- P1-05 的 U9 属于 P1-02 已修复范围，不应重复登记为未修复漏洞。
- U11 是可用性缺陷而非越权漏洞；修复不得以关闭 Worker fail-closed 为代价。

## 7. 其他观察（非本轮风险）

- `backend/app/models/api_key.py` L5 文档字符串称“空数组=该组织内全部品牌”，但 `api_key_service.py` L118-L124 对 `restricted` 模式空数组实际为拒绝所有品牌。属文档漂移，建议后续文档修正，不影响本轮结论。

## 8. 停点

本轮只提交审计报告。**未修复 U4-U11，未启动 RLS，未修改业务源码、测试、模型、迁移、AuthContext、中间件、RBAC、API Key、Worker、Agent 工具或前端。**

完成后立即停止，等待项目负责人独立审查与下一阶段授权。
