# OAR-6 SO / DBO 正式决策通知 — 迁移身份、对象所有权、DEFAULT PRIVILEGES 与扩展权限

| 项 | 值 |
|---|---|
| 通知编号 | REQ-OAR6 |
| 阶段来源 | Stage 17 / T4 / P3 / Phase 3D.3B.10（前序 3D.3B.9） |
| 提交对象 | **SO（系统负责人）+ DBO（数据库负责人）** |
| 关联 OAR | OAR-6 数据库身份分离 / 对象所有权 / 默认权限 / 扩展安装权限 |
| 关联证据 | EV-EXT-06、EV-EXT-07 |
| 关联决策 | DEC-OAR6 |
| 关联门禁 | Gate 1（当前 **BLOCKED**） |
| 当前 OAR 状态 | EVIDENCE_REQUIRED |
| 基线 | branch `master` / HEAD `45b773ba0f0733ca12df2576ddf35191796b83b6` |
| 通知日期 | 2026-12-05 |

> 仓库现状（3B.9 FACT）：生产迁移与应用共用超级用户 `bage`，无独立迁移账号；生产无 `CREATE ROLE / ALTER ... OWNER / ALTER DEFAULT PRIVILEGES`；E2E 设施已有 bootstrap/owner/app 三身份 + DEFAULT PRIVILEGES 参考实现（**仅限测试，非生产决策、非已实施**）。本通知要求 SO/DBO 作出正式生产决策，**Trae 不得自行决定生产账号设计**。

---

## C1. 数据库身份分离决策（对应 EV-EXT-06）

### 五类身份的责任定义（请据此分配实际账号策略）

| 身份 | 责任 |
|---|---|
| Bootstrap / DBA | 数据库初始化、角色/扩展管理等高权限操作 |
| Migration | 执行 Alembic 迁移（DDL） |
| Application | 执行业务应用数据库操作（DML） |
| Worker | 执行异步任务（如使用独立数据库身份） |
| Audit | 只读审计（即目标 `bage_ro_audit`） |

### 须 SO / DBO 明确决定的问题

| # | 决策问题 | 决定（PENDING 待签） |
|---|---|---|
| 1 | 是否继续由 `bage` 运行 Alembic？ | PENDING |
| 2 | 是否建立独立 Migration 身份？若建立，给出账号设计与权限边界 | PENDING |
| 3 | Bootstrap / DBA 身份由谁（角色）管理？ | PENDING |
| 4 | Application 身份是否保持独立？最小权限边界？ | PENDING |
| 5 | Worker 是否需要独立数据库身份？ | PENDING |
| 6 | Audit（`bage_ro_audit`）是否严格只读？ | PENDING |
| 7 | Audit 是否禁止加入任何高权限角色成员关系（不得并入 `bage` 角色继承）？ | PENDING |

强制约束（不可由决策突破）：`bage_ro_audit` 不承担迁移职责，不得并入 `bage` 的高权限角色成员关系。

---

## C2. 对象所有权（对应 EV-EXT-06）

| 对象类型 | Owner（待决定） | 责任边界说明 |
|---|---|---|
| 表（table） | PENDING | PENDING |
| 序列（sequence） | PENDING | PENDING |
| 视图（view） | PENDING | PENDING |
| 函数（function） | PENDING | PENDING |
| 未来迁移新增对象 | PENDING | PENDING |
| 对象所有权交接机制（`ALTER ... OWNER` 由谁、在何流程执行） | PENDING | PENDING |

---

## C3. DEFAULT PRIVILEGES（对应 EV-EXT-06）

| # | 问题 | 决定（PENDING 待签） |
|---|---|---|
| 1 | 谁负责执行 `ALTER DEFAULT PRIVILEGES`（角色） | PENDING |
| 2 | 按 Migration 身份还是对象 Owner 设置？ | PENDING |
| 3 | 未来新增表的默认权限（授予谁、哪些动作） | PENDING |
| 4 | 未来新增序列的默认权限（USAGE/SELECT 范围） | PENDING |
| 5 | 未来视图与函数的权限管理方式 | PENDING |
| 6 | 如何避免 Audit 身份继承不必要权限（防越权继承的控制措施） | PENDING |
| 7 | 迁移后如何保证 Audit 仅获得预期最小权限（核验责任与时机） | PENDING |

> 参考（非决策）：E2E 的 `01_create_roles.sh` 已演示 `ALTER DEFAULT PRIVILEGES FOR ROLE owner IN SCHEMA public GRANT ... TO app` 模式，仅可作为生产方案设计参考。

---

## C4. PostgreSQL 扩展权限（对应 EV-EXT-06 策略 + EV-EXT-07 在线证据）

### 已核对的官方/仓库事实（FACT，3B.9 第 6 节）

- **uuid-ossp**：PostgreSQL 16 官方文档明确为 **trusted** 扩展；非超级用户在拥有当前数据库 `CREATE` 权限时即可安装。但本项目实例的实际版本、安装状态、对象 Owner 仍须在线核验。
- **vector / pgvector**：非 PostgreSQL 官方 contrib 模块，官方 trusted 清单不含它；**不得仅凭 E2E 脚本注释认定生产实例的 trusted 状态**。

### 须分别提供的证据与决策

| 项 | uuid-ossp | vector / pgvector |
|---|---|---|
| 实际扩展版本 | PENDING（待 EV-EXT-07） | PENDING（待 EV-EXT-07） |
| control 文件或 `pg_available_extensions` 的 trusted 证据 | PENDING | PENDING |
| 扩展对象 Owner 核验 | PENDING | PENDING |
| 安装权限责任（DBA 还是可授予迁移账号） | PENDING | PENDING |
| 升级（`ALTER EXTENSION UPDATE`）权限责任 | PENDING | PENDING |

纪律约束：

- 不得笼统声称"所有扩展都需要超级用户"（uuid-ossp 已被官方文档证伪）。
- 也不得把"vector 必须超管"当作已在线证实的 FACT；以实例可信证据为准。
- **EV-EXT-07 的在线证据必须等待独立只读核验授权**；本阶段不连接数据库、不执行任何 SQL。

---

## C5. SO / DBO 决策签署区

> 无真实签署的内容一律 `PENDING`；Trae 不得代填意见、签名或日期。

| 字段 | 内容 |
|---|---|
| DBO 技术意见（身份/Owner/默认权限/扩展的技术可行性） | PENDING |
| SO 决策意见 | PENDING |
| Migration 身份方案（最终） | PENDING |
| Owner 策略（最终） | PENDING |
| DEFAULT PRIVILEGES 策略（最终） | PENDING |
| 扩展安装及升级责任（最终） | PENDING |
| 最终决定（PENDING / APPROVED / REJECTED） | PENDING |
| 批准范围（精确到账号/对象/动作/环境） | PENDING |
| 批准环境 | PENDING |
| 附加条件 / 持续控制条件 | PENDING |
| 复核周期 / 重新评估触发条件 | PENDING |
| 签署人（角色/责任标识） | PENDING |
| 签署日期 | PENDING |
| 证据状态（NOT_PROVIDED / RECEIVED / UNDER_REVIEW / ACCEPTED / REJECTED） | NOT_PROVIDED |

---

## 审核标准

- 八项验收条件（身份分离 / Bootstrap 责任 / Owner 策略 / DEFAULT PRIVILEGES 职责 / 未来对象策略 / vector 证据 / uuid-ossp 证据 / SO+DBO 书面决策）全部满足，方可申请 OAR-6 进入 OWNER_REVIEW。
- EV-EXT-07 在线证据未取得独立只读核验授权前，扩展相关项保持 UNKNOWN，OAR-6 不得转 APPROVED。
- 任一关键项 UNKNOWN，OAR-6 保持 EVIDENCE_REQUIRED / BLOCKED，Gate 1 不通过。
