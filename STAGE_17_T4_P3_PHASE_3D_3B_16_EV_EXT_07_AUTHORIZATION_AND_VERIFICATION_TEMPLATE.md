# Stage 17 / T4 / P3 / Phase 3D.3B.16 — EV-EXT-07 独立授权与验证记录模板

| 项 | 值 |
|---|---|
| 模板用途 | EV-EXT-07 PostgreSQL 扩展在线只读审计的独立授权、执行、验证全流程记录 |
| 当前实际状态 | **NOT_REQUESTED** |
| 本文件性质 | 记录模板；**不是授权批准书、不是执行记录、不是 Gate 1 通过证明** |
| 禁止 | 未取得独立授权前不得连接生产数据库、不得执行 SQL、不得查询扩展目录 |

---

## 1. 四阶段状态机（严格顺序，不可逆跳）

| 阶段 | 状态枚举 | 说明 |
|---|---|---|
| 1 | `NOT_REQUESTED`（**当前**） | DBO 尚未提交在线审计申请 |
| 2 | `AUTHORIZATION_PENDING` | DBO 已提交申请，等待**独立于罗聪的授权人**批准 |
| 3 | `AUTHORIZED_NOT_EXECUTED` | 独立授权人已批准，尚未执行 |
| 4 | `VERIFIED` | 执行完成，**独立验证人**已验证结果 |

> **自我授权硬约束**：罗聪（DBO 申请人）不得同时是独立授权人；罗聪（SO 角色）批准自己作为 DBO 的申请 ≠ 独立授权；罗明（监督）不得将"负责监督"自动解释为获得数据库操作权限。

---

## 2. 授权记录（每个阶段逐步填写，未确定项 PENDING）

### 2.1 阶段 1：NOT_REQUESTED

| 字段 | 值 | 说明 |
|---|---|---|
| EV 编号 | EV-EXT-07 | — |
| 审计目标 | PostgreSQL 扩展（`uuid-ossp`、`vector/pgvector`）实际版本、trusted 属性、Owner | — |
| 申请状态 | **NOT_REQUESTED** | 当前实际状态 |
| 申请人 | NOT_ASSIGNED（预期：DBO 罗聪，但尚未提交） | — |
| 申请日期 | PENDING | — |
| 申请范围 | PENDING（须明确目标实例、数据库、只读账号、允许查询的系统目录及字段、有效期） | — |
| 独立授权人 | **NOT_ASSIGNED**（须独立于罗聪；SO 罗聪批准自己 ≠ 独立授权） | — |
| 独立验证人 | **NOT_ASSIGNED**（须独立于申请人和执行人） | — |
| 监督人 | **罗明**（独立复核负责人，任命已接受） | 只监督，不获得操作权限 |
| 组织制度更高层级审批要求 | **UNKNOWN**（待确认是否需要 DBA/CISO/信息安全委员会审批） | — |

### 2.2 阶段 2：AUTHORIZATION_PENDING（申请提交后填写）

| 字段 | 值 |
|---|---|
| 申请人 | 罗聪（DBO） |
| 申请日期 | PENDING |
| 授权范围 | PENDING（目标实例 / 数据库 / 只读账号 / 查询范围 / 有效期） |
| 授权人 | **NOT_ASSIGNED**（独立授权人未指定前，本阶段无法进入） |
| 授权状态 | AUTHORIZATION_PENDING |

### 2.3 阶段 3：AUTHORIZED_NOT_EXECUTED（授权批准后填写）

| 字段 | 值 |
|---|---|
| 授权人 | 独立授权人 |
| 授权日期 | PENDING |
| 授权依据 | PENDING（组织制度条目 / 正式审批编号） |
| 执行人 | 罗聪（DBO） |
| 执行状态 | AUTHORIZED_NOT_EXECUTED |
| 独立验证人 | NOT_ASSIGNED |

### 2.4 阶段 4：VERIFIED（执行+验证完成后填写）

| 字段 | 值 |
|---|---|
| 执行人 | 罗聪（DBO） |
| 执行时间 | PENDING |
| 实际查询 SQL | PENDING（必须记录，受独立监督） |
| 查询结果编号 | PENDING |
| 证据受控存放位置 | PENDING |
| 验证人 | 独立验证人 |
| 验证时间 | PENDING |
| 验证结果 | PENDING |
| 监督人（罗明）复核状态 | PENDING |
| 当前状态 | VERIFIED |

---

## 3. EV-EXT-07 核查内容清单（执行时逐项记录）

| # | 核查项 | 查询方式（只读） | 目标 | 当前证据 |
|---|---|---|---|---|
| 1 | `uuid-ossp` 实际可用版本 | `pg_available_extension_versions WHERE name='uuid-ossp'` | 版本号 + **trusted** 标记（PG16 官方 trusted 已确认，但需在线核实） | NOT_PROVIDED |
| 2 | `uuid-ossp` 是否已安装 | `pg_extension WHERE extname='uuid-ossp'` | 安装状态 + Owner | NOT_PROVIDED |
| 3 | `uuid-ossp` Owner | 上条结果 | 扩展对象 Owner | NOT_PROVIDED |
| 4 | `vector/pgvector` 实际可用版本 | `pg_available_extension_versions WHERE name='vector'` | 版本号 + **trusted** 标记 | NOT_PROVIDED |
| 5 | `vector/pgvector` 是否已安装 | `pg_extension WHERE extname='vector'` | 安装状态 + Owner | NOT_PROVIDED |
| 6 | `vector/pgvector` Owner | 上条结果 | 扩展对象 Owner | NOT_PROVIDED |
| 7 | 安装责任身份 | 须由 DBO 独立核验 | 谁执行安装 / 是否需要超级用户 | NOT_PROVIDED |
| 8 | ALTER EXTENSION UPDATE 权限责任 | 同上 | 谁执行升级 | NOT_PROVIDED |

> **已知 PG 官方事实**（来自仓库已有证据，非在线 FACT）：
> - PostgreSQL 16：`uuid-ossp` 是官方 contrib 扩展，**trusted 属性已由官方文档确认**，非超级用户在拥有当前数据库 CREATE 权限时可以安装；
> - `pg_available_extensions` 无 trusted 列；trusted 须查 `pg_available_extension_versions.trusted` 或扩展 control 文件；
> - `vector/pgvector` 非官方 contrib，其 trusted 标记/版本/owner **不得**仅凭 E2E 注释推断，须在线核实。

---

## 4. 异议与整改记录（实际发生时填写）

| # | 异议/整改项 | 提出人 | 日期 | 整改要求 | 整改证据 | 罗明复核 | 结果 |
|---|---|---|---|---|---|---|---|
| 模板 | 罗明在监督中发现的问题 | 罗明 | PENDING | PENDING | PENDING | PENDING | — |

---

## 5. 角色分离硬约束（不得突破）

| 规则 | 约束 |
|---|---|
| 申请人 ≠ 独立授权人 | 罗聪（DBO）提交申请后，不得由罗聪（SO）或罗聪（其他身份）批准 |
| 授权人 ≠ 执行人 | 独立授权人批准后，罗聪（DBO）执行；执行人不得批准自己的执行 |
| 执行人 ≠ 独立验证人 | 罗聪（DBO）执行后，独立验证人验证；执行人不得验证自己的结果 |
| 监督人（罗明）≠ 执行人 | 罗明负责监督全流程，但**不得获得数据库操作权限** |
| 组织制度保留 | 如果现有组织制度要求更高层级审批，须登记为**待确认**，不得擅自假设罗明任命替代公司正式授权 |

---

## 6. 当前状态（真实登记，未变化）

| 项 | 状态 |
|---|---|
| EV-EXT-07 授权 | **NOT_REQUESTED**（阶段 1） |
| 独立授权人 | **NOT_ASSIGNED** |
| 独立验证人 | **NOT_ASSIGNED** |
| 监督人 | 罗明（任命已接受） |
| 执行 | NOT_STARTED |
| 验证 | NOT_STARTED |
| Gate 1 | **BLOCKED** |
