# STAGE 17 / T4 / P3 / Phase 3D.3B.7 — PostgreSQL 只读审计账号负责人决策表与实施准入门禁设计报告

> 阶段性质：**只读决策设计 + 负责人决策材料整理 + 授权实施准入门禁设计**。不是数据库授权实施，不是账号创建，不是生产变更，不是 E2E。
> 目标账号 `bage_ro_audit`：**尚未创建、授权尚未批准**。本报告不包含任何已批准的可执行授权 SQL，不替任何外部负责人回答外部事实。
> 证据标记：**FACT**（前序报告/仓库已证实，附来源）/ **INFERENCE**（由 FACT 推导的设计判断）/ **UNKNOWN**（仓库无法证实，须外部确认）。
> 决策状态字段未填写者一律保持 **PENDING**；本报告不伪造任何负责人/运维意见或批准。
> 设计依据：本任务书第二节"系统负责人已确定的技术原则"（不可擅改基线）+ Phase 3D.3B.6 报告 OAR-1~OAR-7。

---

## 1. 执行范围与安全声明

### 1.1 本阶段实际执行的工作（FACT）

- 只读复核 Git 基线与工作区；
- 将 3D.3B.6 的 OAR-1~OAR-7 转化为结构化决策条目（决策问题、必需证据、责任角色、默认安全决策、可接受批准条件、不批准处理、是否阻断实施、后续准入条件）；
- 设计 7 态决策状态机、Gate 1/2/3 三道实施准入门禁、后续阶段边界、负责人决策记录模板；
- 仅新增本报告 1 个文件。

### 1.2 禁止事项遵守声明（FACT）

本阶段**未执行**：创建/修改/删除任何角色；`GRANT`/`REVOKE`/`ALTER ROLE`/`DROP ROLE`；任何 DDL/DML；连接任何数据库或在线目录查询；修改 `.env`/Compose/CI/应用代码/迁移；启停服务；真实 E2E；读取或输出真实 Secret；访问云控制台/KMS/Secrets Manager；任何 Git 写操作（add/commit/push/reset/checkout/clean/restore/stash）。

### 1.3 不可擅改的设计基线（FACT，引自任务书第二节）

- 账号定位：独立只读审计账号，不承担应用读写、迁移、修复、审计写回、Worker、对象创建、权限管理。
- 权限边界：默认仅经批准的 SELECT；禁止 INSERT/UPDATE/DELETE/TRUNCATE/CREATE/REFERENCES/TRIGGER、数据库/Schema 所有权、角色管理、超级用户、高权限角色成员；`default_transaction_read_only=on` 不得作为唯一安全边界。
- 冻结分类恒等：**A=40 / A-PENDING=5 / B=4 / C=1（合计 50）**；B 列级：users 8/10（排除 hashed_password、email）、api_keys 15/17（排除 key_hash、key_prefix）、ai_platforms 9/10（排除 adapter_key）、audit_logs 18/19（排除 query）、alembic_version 不授权。
- 安全原则：不做全库 `REVOKE ALL ... FROM PUBLIC`；不做 `GRANT SELECT ON ALL TABLES`；不用超级用户跑普通审计查询；不把历史未验证数据认定为已脱敏；不把仓库未发现的生产地址认定为不存在；不把环境变量注入认定为完整 Secret 管理。

---

## 2. Git 基线及工作区保护（只读，FACT）

| 检查项 | 基线要求 | 本阶段实测 | 结论 |
|---|---|---|---|
| branch | `master` | `master` | 一致 |
| HEAD | `45b773ba0f0733ca12df2576ddf35191796b83b6` | `45b773ba0f0733ca12df2576ddf35191796b83b6` | 一致 |
| staged | 空 | `git diff --cached --name-only` 无输出 | 一致 |
| tracked modified | 历史 23 项保留 | 计数 **23**（未触碰） | 一致 |
| 3B.6 报告 | 原位保留 | `STAGE_17_..._3B_6_..._REPORT.md` 仍为 untracked，原文未改 | 一致 |
| 本阶段新增 | 仅 1 个 3B.7 报告 | 本文件，untracked | 一致 |

历史未提交修改与各 `STAGE_17_...3B.x...md` 报告全部原样保留；未覆盖、删除、移动、清理任何历史文件。

---

## 3. OAR-1 ~ OAR-7 决策总表

> 责任角色缩写：**SO**=系统负责人（System Owner）；**DBO**=数据库负责人（DBA/DB Owner）；**OPS**=运维负责人；**DO**=数据负责人（Data Owner，负责数据分类/PII 判定）。
> "阻断生产实施"列：指该 OAR 未决时是否阻止 `bage_ro_audit` 在**生产数据库**落地。

| OAR | 决策问题（摘要） | 责任角色 | 默认安全决策 | 是否阻断生产实施 | 当前状态 |
|---|---|---|---|---|---|
| OAR-1 | 5 张 A-PENDING 表逐列/JSONB 内容如何分类，可否列级放开 | DO + DBO，SO 批准 | 五表**维持 A-PENDING**，不进最终授权范围 | 否（不阻断其他独立合规项，但五表不得授权） | NOT_STARTED |
| OAR-2 | 审计账号是否需读 `users.email` 原文 | DO + SO | **排除 email**，用 id/user_id 替代 | 否（维持排除即可继续） | NOT_STARTED |
| OAR-3 | `audit_logs.query` 历史脱敏核查/机制增强/是否永久排除 | DBO + DO，SO 批准 | **继续排除 query** | 否（不影响 audit_logs 其余 18 列） | NOT_STARTED |
| OAR-4 | 生产/只读副本/灾备 DB 入口、网络接入、安全组、变量覆盖 | OPS（SO 知情） | 入口清单未确认前，**禁止用于任何生产库** | **是（Gate 1 硬阻断）** | NOT_STARTED |
| OAR-5 | 密码存放/权限/生成/轮换/撤销/审计 | OPS + DBO，SO 批准 | 独立密码、不复用 `bage`；无可验证机制则列为实施风险并等待 | **是（Gate 1 硬阻断）** | NOT_STARTED |
| OAR-6 | 迁移身份、CREATE EXTENSION 特权、对象 owner、DEFAULT PRIVILEGES 职责 | SO + DBO | 策略明确前**不执行最终授权**；审计账号不得并入 `bage` 成员 | **是（Gate 1 硬阻断）** | NOT_STARTED |
| OAR-7 | 实施期在线目录只读核验方案（本阶段只设计、不连库） | DBO 执行，SO 批准方案 | 无独立核验方案与独立批准，不得进入 3D.3C/3D.3D | **是（Gate 3 硬阻断）** | NOT_STARTED（方案本报告第 6.3 节给出，执行待批准） |

---

## 4. 每个 OAR 的证据要求与默认决策

> 每条标注证据类型。所有"必须提供的证据"均为外部输入，Trae 不代答；未取得即保持 UNKNOWN/PENDING。

### 4.1 OAR-1：A-PENDING 五张表（agent_runs / approval_requests / task_logs / brands / ai_test_results）

- **决策问题**：① 是否允许对部分字段单独列级授权；② 是否整体继续排除；③ 是否做受控脱敏样本核查；④ 谁确认 JSONB/Text 数据分类。
- **已知 FACT（3B.6）**：五表均含无固定 schema 的 JSONB/自由 Text——`agent_runs.results/steps/error_detail/goal`、`approval_requests.payload/target_ref/reason/review_note`、`task_logs.detail/message`、`brands.contact/social_links/config`、`ai_test_results.analysis/answer_excerpt/raw_response_ref/query_text/reviewer_note`；静态无法穷尽列内敏感内容。
- **INFERENCE**：在未逐列确认 JSONB 内容范围前，整表 SELECT 与无条件列级放开均不可接受。
- **必须提供的外部证据**：① 每表逐列数据分类结论（含每个 JSONB 键的取值范围）；② 受控、脱敏的样本核查记录（不得提交真实敏感样本到报告）；③ 可追溯的数据负责人（DO）签署确认。
- **默认决策**：五表继续 A-PENDING，不纳入最终授权范围。
- **可接受批准条件**：逐表逐列确认 + JSONB 内容范围明确 + DO 可追溯签署；且**不得**因"当前未见敏感数据"推断"未来永远安全"。
- **不批准处理**：继续排除；不阻断其他已冻结且独立合规项的设计，但五表不得进入授权清单。
- **阻断性**：不阻断账号整体推进，但阻断这五表自身被授权。

### 4.2 OAR-2：`users.email`

- **决策问题**：是否存在审计账号读取邮箱原文的真实业务必要性。
- **已知 FACT（3B.6）**：`users.email` 非空唯一、用于认证/识别（rbac.py L33），当前用户接口对授权管理员返回明文，仓库无脱敏视图；存在非 PII 替代键 `users.id` 与 `audit_logs.user_id`。
- **INFERENCE**：审计身份关联可经 UUID 完成，不需邮箱原文。
- **必须提供的外部证据**：明确业务必要性说明 + 个人信息处理合法性依据 + DO 确认 + SO 书面批准（四者缺一不可）。
- **默认决策**：排除 `users.email`，优先 `users.id` / `audit_logs.user_id` / 其他非直接身份标识。
- **批准条件**：上述四项同时具备；优先脱敏/掩码而非明文。
- **不批准处理**：继续排除，users 维持 8/10。
- **阻断性**：否（维持排除即合规）。

### 4.3 OAR-3：`audit_logs.query`

- **决策问题**：① 是否做历史记录脱敏核查；② 是否增强 `_sanitize_query`；③ 是否加二次掩码/受控视图；④ 是否永久排除。
- **已知 FACT（3B.6）**：写入仅经审计中间件单路径（core/audit.py L66-69），脱敏为 8 个参数名黑名单（L25-43），非值识别；审计列表接口（routers/audit_logs.py L80）明文返回 query；历史行是否全部脱敏 = UNKNOWN。
- **必须区分（FACT/UNKNOWN）**：有脱敏代码=CONFIRMED；当前写入路径经过脱敏=CONDITIONAL（仅限 8 参数名、限当前仓库版本）；历史记录已脱敏=UNKNOWN。三者不得混为一谈。
- **必须提供的外部证据**：全写入路径追溯结论（含仓库外/直连 SQL 可能性）、脱敏规则审查记录、存量历史行风险评估、确保不向审计账号暴露敏感参数/PII/Token 的验证。
- **默认决策**：继续排除 `audit_logs.query`，维持 18/19。
- **批准条件**：全写入路径可追溯 + 脱敏覆盖经审查 + 历史风险已评估 + 无敏感暴露证据。
- **不批准处理**：继续排除，不影响 audit_logs 其余 18 列的独立设计。
- **阻断性**：否（维持排除即合规）；数据治理整改为独立跟进项。

### 4.4 OAR-4：生产数据库网络入口（OPS）

- **决策问题**：正式生产主机、只读副本、灾备库、内网接入、SSH 隧道/跳板机、端口转发、云安全组/白名单、连接入口是否可能被环境变量覆盖。
- **已知 FACT（3B.6）**：仓库仅能证明 Docker 内部名 `postgres:5432`、localhost 脚本、CI 临时库；DEPLOYMENT.md 称 5432 不对外；**仓库无任何外部域名/公网 IP/RDS/隧道/灾备证据 = UNKNOWN**。强制：搜不到≠不存在。
- **证据分层要求**：① 仓库证据（已穷尽）；② 部署环境证据（`.env` 实际 HOST 来源，只确认来源不取明文）；③ 云平台网络证据（安全组/白名单/副本/灾备）。
- **默认决策**：完整生产及灾备入口清单确认前，**不允许把新审计账号用于任何生产数据库**。
- **阻断性**：**是，Gate 1 硬阻断**。

### 4.5 OAR-5：Secret 管理（OPS + DBO）

- **决策问题**：密码实际存放位置、访问权限、生成方式、轮换责任人/流程、泄露后撤销替换流程、是否有审计记录。
- **已知 FACT（3B.6）**：仓库仅环境变量/`.env` 注入 + Compose fail-closed；全仓无 KMS/Secrets Manager/Vault/Docker Secret 集成，无轮换脚本；硬编码真实密码未发现。
- **UNKNOWN**：现网 Secret 实际存放、访问控制、轮换流程。
- **默认决策**：`bage_ro_audit` 必须用**独立密码，不得复用 `bage` 密码**；不得要求 Trae 读取真实 Secret；不得擅自引入新 KMS/Vault/Secret Manager。
- **风险处理**：若现网无可验证 Secret 机制，明确列为实施风险并保持 BLOCKED，等待负责人决定如何建立受控存储与轮换。
- **阻断性**：**是，Gate 1 硬阻断**。

### 4.6 OAR-6：迁移账号与对象所有权（SO + DBO）

- **决策问题**：① 是否仍由 `bage` 跑 Alembic；② 是否建独立迁移身份；③ `CREATE EXTENSION` 如何由受控高权限身份执行；④ 迁移/应用账号如何分离；⑤ 对象 owner 谁负责；⑥ `ALTER DEFAULT PRIVILEGES` 谁执行；⑦ 未来表/序列/视图/函数谁创建；⑧ 如何保证审计账号不因成员关系/所有权获额外权限。
- **已知 FACT（3B.6）**：env.py L13 迁移用应用 `database_url`，与应用同账号（默认超管 `bage`）；0001 L23-24 `CREATE EXTENSION` 需高权限；全仓无 GRANT/REVOKE/OWNER/DEFAULT PRIVILEGES 语句；未来对象 owner = UNKNOWN。
- **默认决策**：迁移身份与对象所有权策略明确前，**不执行最终授权**。
- **强制约束**：不得把迁移账号与只读审计账号合并；不得为方便把 `bage_ro_audit` 加入 `bage` 角色成员关系。
- **阻断性**：**是，Gate 1 硬阻断**。

### 4.7 OAR-7：实施期在线目录只读核验（DBO 执行 / SO 批准方案）

- **决策问题**：制定只读核验清单（本阶段只设计，不连库、不执行）。
- **核验目录范围（FACT，沿用 3B.4/3B.5 冻结查询）**：`pg_roles`、`pg_auth_members`、`pg_class`、`pg_namespace`、`pg_attribute`、`pg_default_acl`、`pg_shdepend`、`pg_database` 及必要 ACL 展开。
- **必须验证 11 项**：实际版本、实际库名、实际主机端口、目标账号不存在/已存在状态、对象真实 owner、角色成员关系、继承权限、表级与列级 ACL、默认 ACL、共享依赖、无不受控所有权/高权限继承。
- **版本纪律（FACT，3B.5 冻结结论）**：PG16 `pg_shdepend.deptype`=`o/a/r/t`（**无 i**）；PG17=`o/a/i/r/t`；两版均无 `p`；`m/R` 非 deptype；`r`=Policy 引用角色；`t`=依赖对象引用表空间，**不出现**在 `refclassid=pg_authid` 角色查询结果中。
- **默认决策**：无独立只读核验方案与独立批准，不得进入 3D.3C/3D.3D。
- **阻断性**：**是，Gate 3 硬阻断**。本报告第 6.3 节给出可审计的核验方案骨架，执行须另行批准。

---

## 5. 决策状态机

### 5.1 七个状态定义

| 状态 | 含义 |
|---|---|
| `NOT_STARTED` | 尚未开始证据收集与决策（当前全部 7 个 OAR 的初始态） |
| `EVIDENCE_REQUIRED` | 已提出证据清单，等待外部负责人/运维提供证据 |
| `OWNER_REVIEW` | 证据已齐，等待责任负责人审核与判断 |
| `APPROVED` | 负责人在决策记录中明确批准（含批准范围与条件） |
| `REJECTED` | 负责人明确拒绝（按"不批准处理"维持默认安全决策） |
| `BLOCKED` | 存在未解决安全阻塞项（如 Gate 1 任一 UNKNOWN），禁止向实施推进 |
| `READY_FOR_IMPLEMENTATION` | 该 OAR 满足全部实施准入条件（仅在所属 Gate 全部通过后可达） |

### 5.2 合法状态转换

```
NOT_STARTED
   └─(发出证据请求)──────────────► EVIDENCE_REQUIRED
EVIDENCE_REQUIRED
   ├─(证据齐全)──────────────────► OWNER_REVIEW
   ├─(证据无法取得/关键项 UNKNOWN)► BLOCKED
   └─(负责人判定无需此授权=拒绝)──► REJECTED
OWNER_REVIEW
   ├─(明确批准，记录范围/条件)────► APPROVED
   ├─(明确拒绝)──────────────────► REJECTED
   └─(发现新阻塞)────────────────► BLOCKED
BLOCKED
   └─(阻塞解除且证据补齐)────────► EVIDENCE_REQUIRED（重新走审，不得直接 APPROVED）
APPROVED
   ├─(所属 Gate 全部 APPROVED/满足)► READY_FOR_IMPLEMENTATION
   └─(事后发现批准依据失效)──────► BLOCKED（暂停，复核）
REJECTED
   └─(出现新证据/业务变化)───────► EVIDENCE_REQUIRED（重新提请，不得自动翻案）
```

### 5.3 强制转换规则（INFERENCE，源自任务书第五节）

1. Trae **不得**把 UNKNOWN 自动转 APPROVED；UNKNOWN 只能停在 EVIDENCE_REQUIRED/BLOCKED。
2. 静态调查 PASS（如 3B.5/3B.6 的报告结论）**不等于**数据库授权 APPROVED。
3. 一个 OAR 被批准**不代表**其他 OAR 自动批准；7 项各自独立流转。
4. 任何授权范围扩大（含 A-PENDING 转 A、排除列重新纳入）必须**单独**走完整状态机并单独批准。
5. 数据库实际实施必须有**独立授权指令**；状态机到 READY 仅是前置，不是实施令。
6. 不允许仅凭一份阶段总结自动进入数据库实施。
7. 当前事实：7 个 OAR 全部为 `NOT_STARTED`；任何 READY_FOR_IMPLEMENTATION 此刻均不成立。

---

## 6. Gate 1 / Gate 2 / Gate 3 实施准入门禁

> 三门禁**相互独立、顺序生效、全部通过**后，才允许向 SO 申请独立的数据库授权实施批准。任一门禁未过，生产实施保持 BLOCKED。

### 6.1 Gate 1：外部证据门禁（环境可落地性）

| 校验项 | 对应 OAR | 通过判据 | 当前 |
|---|---|---|---|
| 生产/灾备 DB 入口清单 | OAR-4 | OPS 提供分层证据（仓库/部署/云网络），无 UNKNOWN 入口 | 未通过 |
| Secret 存放与轮换 | OAR-5 | 独立密码方案 + 受控存储 + 轮换/撤销职责明确 | 未通过 |
| 迁移身份与所有权策略 | OAR-6 | SO+DBO 书面策略，含 EXTENSION 特权与 DEFAULT PRIVILEGES 职责 | 未通过 |

**规则**：任意一项仍 UNKNOWN → 生产环境实施 **BLOCKED**。本门禁解决"在哪个库、用什么凭据、由谁负责对象"的环境前提。

### 6.2 Gate 2：数据授权门禁（授权范围正确性）

| 校验项 | 对应 OAR | 通过判据 | 当前 |
|---|---|---|---|
| A-PENDING 五表逐表决策 | OAR-1 | 每表有 DO/DBO 签署的逐列结论（批准则限定列，否则维持排除） | 未通过 |
| users.email | OAR-2 | 维持排除，或具备四项条件的单独书面批准 | 默认排除（待记录确认） |
| audit_logs.query | OAR-3 | 维持排除，或具备全路径/历史/暴露验证后的单独书面批准 | 默认排除（待记录确认） |
| A/B/C 清单最终冻结 | 全局 | 恒等 40/5/4/1 与 B 列边界复核一致，任何变更均有独立决策记录 | 冻结中（3B.6 差异=0） |

**规则**：未完成 → **不得生成最终授权 SQL**。本门禁确保"授哪些表/列"经过数据负责人判定，无静默扩权。

### 6.3 Gate 3：数据库安全门禁（在线核验与可回滚）

须具备独立的**只读**核验方案（方案骨架如下，执行在 3D.3C，须独立批准）：

1. 目标数据库与环境确认（版本/库名/主机端口，比对 OAR-4 清单）；
2. 角色权限基线：`pg_roles`（确认目标账号存在性/属性，无 superuser/createdb/createrole）；
3. 角色成员关系：`pg_auth_members`（PG16/17 与 PG15 分版查询，确认无高权限成员继承）；
4. 所有对象 owner：`pg_class.relowner`/`pg_namespace`（核实 owner 与 OAR-6 策略一致）；
5. 表级与列级 ACL：`pg_class.relacl` 与 `pg_attribute.attacl` 分别展开；
6. 默认 ACL：`pg_default_acl` 展开；
7. 共享依赖：`pg_shdepend`（PG16 预期 deptype 域 `{o,a,r}`，`t` 不适用、无 `i`/`p`/`m/R`）；
8. **写入拒绝测试设计**：以该账号尝试 INSERT/UPDATE/DELETE/CREATE 等，预期被权限拒绝（错误码 42501 等），须真正以特权拒绝为准；
9. 回滚依赖与回滚前置检查（沿用 3B.3 冻结的回滚矩阵与事务模板）。

**规则**：
- **不得**用事务只读状态（`default_transaction_read_only`）代替权限拒绝测试；
- **不得**把 SQL 执行成功等同于安全验证通过；
- 写入拒绝必须由 ACL 特权层面拒绝来证明，而非仅靠会话只读开关。

### 6.4 三门禁与状态机/阶段的映射

| 门禁 | 关联 OAR | 全过可达状态 | 放行的下一阶段 |
|---|---|---|---|
| Gate 1 | OAR-4/5/6 | 三项 READY | 允许进入 3D.3C 的环境前提成立 |
| Gate 2 | OAR-1/2/3 + 冻结清单 | 范围相关 READY | 允许起草（非执行）授权 SQL |
| Gate 3 | OAR-7 | 核验方案 APPROVED | 3D.3C 只读在线核验 |
| 三门全过 + SO 独立实施令 | 全部 | 整体 READY_FOR_IMPLEMENTATION | 3D.3D 实施 |

---

## 7. 后续阶段边界（独立阶段，禁止越界）

| 阶段 | 性质 | 启动条件 | 明确禁止/边界 |
|---|---|---|---|
| **3D.3B.7（本阶段）** | 决策表/状态机/门禁设计 | 已启动 | 不创建账号、不授权、不写库、不连库 |
| **3D.3B.8** | 负责人/运维外部证据收集与决策记录 | 本报告交付后 | 外部证据无法取得则维持 BLOCKED，**不得绕过**；Trae 不代答外部事实 |
| **3D.3C** | 实施前**只读**在线核验 | Gate 1 通过 + **独立批准** | 仅 SELECT 目录查询；不创建账号、不授权、不写库 |
| **3D.3D** | 账号与最小权限授权**实施** | 三门全过 + SO **另行明确批准** | 3D.3C 的只读核验批准**不得**解释为 3D.3D 的写入授权 |
| **3D.3E** | 授权后真实权限验证/写入拒绝/审计查询/回滚演练 | 隔离环境 + 安全批准 | 无隔离环境与批准不得开展 |

关键隔离原则：每个阶段都需要独立的进入批准；前一阶段的完成或 PASS 不自动授予下一阶段任何写权限。

---

## 8. 负责人决策记录模板

> 每个 OAR 独立一份。未填写字段保持 **PENDING**，不得留空冒充已决，不得伪造负责人意见，不得把技术建议写成业务负责人已批准。

```
决策编号：OAR-x-DEC-001
关联 OAR：OAR-x（名称）
决策问题：
证据来源：（仓库文件/部署环境/云平台，注明路径或外部单据编号）
  - FACT：
  - INFERENCE：
  - UNKNOWN：
风险说明：（含不决策/拒绝/批准各自的风险）
默认安全决策：（本报告第 4 节对应 OAR 的默认决策）
责任角色：SO / DBO / OPS / DO（勾选实际责任人）
负责人意见：PENDING（须本人填写，Trae 不得代填）
批准 / 拒绝：PENDING（APPROVED / REJECTED / PENDING）
批准范围：（仅当 APPROVED；精确到表/列/动作/环境，禁止笼统授权）
批准条件：（前置/持续合规条件）
不批准时的处理：（维持默认安全决策的具体动作）
决策日期：PENDING（YYYY-MM-DD）
后续复核条件：（触发重审的事件，如迁移身份变更/新字段/脱敏机制变化）
签署：PENDING
```

填写纪律：

1. 七份记录全部建立前，不得宣布任何 Gate 通过；
2. 任一批注为 PENDING 的 OAR，其 Gate 判据视为未满足；
3. 批准范围必须可落到具体表/列/动作，禁止"同意授权"式无范围批准；
4. 决策记录与本报告、3B.6 报告共同构成审计轨迹，不得覆盖历史报告。

---

## 9. 未解决事项与责任角色

| 编号 | 未解决事项 | 责任角色 | 所属门禁 | 未决后果 |
|---|---|---|---|---|
| OAR-1 | 五表 JSONB/Text 数据分类与逐列结论 | DO + DBO | Gate 2 | 五表维持 A-PENDING，不得授权 |
| OAR-2 | email 读取必要性判定 | DO + SO | Gate 2 | 默认排除 |
| OAR-3 | query 历史脱敏核查与治理 | DBO + DO | Gate 2 | 默认排除 query |
| OAR-4 | 生产/灾备入口与网络证据 | OPS | Gate 1 | 生产实施 BLOCKED |
| OAR-5 | Secret 受控存储/轮换/撤销 | OPS + DBO | Gate 1 | 生产实施 BLOCKED |
| OAR-6 | 迁移身份/owner/DEFAULT PRIVILEGES 策略 | SO + DBO | Gate 1 | 最终授权 BLOCKED |
| OAR-7 | 在线只读核验执行（方案已设计） | DBO | Gate 3 | 不得进入 3D.3C/3D.3D |

当前（FACT）：上述 7 项均无外部证据输入、无负责人签署，状态全部 `NOT_STARTED`；账号未创建、授权未批准、生产实施处于 BLOCKED。

---

## 10. 最终验收结论

### 10.1 验收等级

**PASS WITH FOLLOW-UP — 决策框架完整可审计：7 项 OAR 均已形成完整决策条目，7 态状态机与转换规则明确，Gate 1/2/3 可操作且相互独立，后续 3B.8/3C/3D/3E 阶段边界清楚，负责人决策记录模板齐备；但全部外部证据仍待提供，生产实施仍 BLOCKED、账号尚未创建、授权尚未批准。**

### 10.2 合规自检（FACT）

- 未替任何外部负责人回答外部事实，未伪造意见/批准；未将 UNKNOWN 转 APPROVED；
- 未在门禁未满足时宣布 READY_FOR_IMPLEMENTATION（当前无任何 OAR 达 READY）；
- 未发生数据库写操作、角色创建/修改、GRANT/REVOKE、生产配置变更；
- 未生成已批准的最终授权 SQL；未输出真实 Secret；未扩大授权清单（40/5/4/1 与 B 列边界不变）；
- 无代码/配置/依赖改动，无 Git 写操作；历史工作区与所有历史报告原样保留（tracked-modified 仍 23，3B.6 报告未改）。

### 10.3 停止条件（本阶段到此停止）

完成本报告后立即停止：**不**创建 `bage_ro_audit`；**不**执行 GRANT/REVOKE；**不**修改数据库或生产配置；**不**进入 Phase 3D.3C / 3D.3D；**不**执行真实 E2E；**不**自动生成并执行授权 SQL。仅提交本报告与验收结论，等待系统负责人审核，并由其在 Phase 3D.3B.8 组织外部证据收集与决策记录填写。
