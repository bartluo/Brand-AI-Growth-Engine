# OAR-5 OPS / DBO 证据提交模板 — Secret 管理与凭据控制

> 使用说明：本模板由 **OPS 负责人与 DBO 负责人分别填写**（SO 最终书面批准）。请复制为受控副本后填写，勿修改原始请求文件。所有未填写项保持 `PENDING`，**不得自行填入 PASS / ACCEPTED / APPROVED**。严禁填写真实密码、Secret 值、Token、私钥、连接串或真实 `.env` 内容；只允许脱敏元数据。

## 一、状态分类说明（强制区分 CURRENT_FACT / TARGET_DESIGN）

请在下方所有表格中使用以下状态，**不得混合当前生产事实与目标设计**：

| 状态 | 含义 |
|---|---|
| CURRENT_FACT | 当前生产环境已存在、经证据证实的事实 |
| TARGET_DESIGN | 拟议中的目标设计，尚未实施 |
| INFERENCE | 基于现有事实的合理推导，但未独立证实（须标注依据） |
| UNKNOWN | 证据不足，无法确认 |
| NOT_APPLICABLE | 该核验点对当前环境不适用（须附理由） |
| NOT_CREATED | 该账号 / 凭据 / 对象尚未创建 |
| NOT_IN_PRODUCTION | 已创建但未进入生产 |

**禁止行为**
- 不得将 E2E 环境身份分离、未来 Owner 策略、拟议权限方案写成当前生产事实；
- 不得将"目前由 `bage` 运行 Alembic"的事实掩盖或改写；
- 不得把 `.env` 文件和 `chmod 600` 描述成完整的集中式 Secret 管理体系；
- 不得将尚未创建的 `bage_ro_audit` 标记为"已投入生产"或"凭据已独立"；
- 账号名称不同 ≠ 凭据独立；角色职责不同 ≠ 权限真正隔离；凭据独立 ≠ 权限隔离。

## 二、五类身份矩阵（当前 vs 目标，DBO 主填）

| 身份 | 当前账号标识（脱敏） | 当前是否存在（CURRENT_FACT） | 当前职责（CURRENT_FACT） | 当前权限边界（CURRENT_FACT） | 当前凭据是否独立（CURRENT_FACT + NOT_CREATED/NOT_IN_PRODUCTION） | 目标账号设计（TARGET_DESIGN） | 目标凭据要求（TARGET_DESIGN） | 证据编号 |
|---|---|---|---|---|---|---|---|---|
| Bootstrap / DBA | PENDING（如 bage 或其他超管脱敏标识） | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING |
| Migration | PENDING（当前与 Application 共用 bage？） | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING |
| Application | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING |
| Worker | PENDING（如独立则填；如与 Application 共用填"共享"） | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING |
| Audit（`bage_ro_audit`） | NOT_CREATED | NOT_CREATED | 严格只读 | 仅 SELECT，禁止写 | NOT_CREATED | `bage_ro_audit` | 独立密码，不复用任何其他身份 | PENDING |

**子项元信息（身份矩阵独立追溯）**

| # | 字段 | 内容 |
|---|---|---|
| 1 | 证据来源系统（仓库 / 生产只读目录核验 / IaC / 工单） | PENDING |
| 2 | 来源责任人 | PENDING |
| 3 | 生成日期 | PENDING |
| 4 | 版本 / 记录编号 | PENDING |
| 5 | 脱敏情况 | PENDING |
| 6 | 受控存放位置 | PENDING |
| 7 | 真实性核验方法 | PENDING |
| 8 | 实际核验日期 | PENDING |

---

## 三、EV-EXT-04 Secret 存储、访问控制与审计（OPS 主责，DBO 复核）

### FACT / INFERENCE / UNKNOWN / N/A 分类

| 字段 | 内容 |
|---|---|
| CURRENT_FACT（当前生产已有的 Secret 管理方式） | PENDING |
| TARGET_DESIGN（拟议的目标 Secret 管理体系） | PENDING |
| INFERENCE | PENDING |
| UNKNOWN | PENDING |
| N/A 及理由 | PENDING |

### 核验点（逐项填 CURRENT_FACT + TARGET_DESIGN）

| # | 核验点 | CURRENT_FACT（当前生产事实） | TARGET_DESIGN（目标） | 证据标识 |
|---|---|---|---|---|
| 1 | 实际 Secret 存储方式（无集中系统须明确写"仅本地 .env 文件"） | PENDING | PENDING | PENDING |
| 2 | 存储位置和环境边界 | PENDING | PENDING | PENDING |
| 3 | 静态加密及密钥管理（不含密钥值） | PENDING | PENDING | PENDING |
| 4 | 备份和恢复机制 | PENDING | PENDING | PENDING |
| 5 | 创建 / 读取 / 修改 / 轮换 / 撤销权限分别授予哪些角色 | PENDING | PENDING | PENDING |
| 6 | 是否遵循最小权限 | PENDING | PENDING | PENDING |
| 7 | 管理员与使用者是否职责分离 | PENDING | PENDING | PENDING |
| 8 | Secret 读取审计是否开启 | PENDING | PENDING | PENDING |
| 9 | 审计留存期限 | PENDING | PENDING | PENDING |
| 10 | 查询责任人（谁来查审计） | PENDING | PENDING | PENDING |
| 11 | 能否按使用者 / 账号 / 环境独立撤销（独立撤销能力） | PENDING | PENDING | PENDING |
| 12 | 紧急撤销 / 泄露应急响应流程 | PENDING | PENDING | PENDING |

**子项元信息（EV-EXT-04，独立追溯）**

| # | 字段 | 内容 |
|---|---|---|
| 1 | 证据来源系统 | PENDING |
| 2 | 来源责任人 | PENDING |
| 3 | 生成日期 | PENDING |
| 4 | 版本 / 记录编号 | PENDING |
| 5 | 脱敏情况 | PENDING |
| 6 | 受控存放位置 | PENDING |
| 7 | 真实性核验方法 | PENDING |
| 8 | 实际核验日期 | PENDING |

---

## 四、EV-EXT-05 凭据独立性与轮换（DBO 主责，OPS 协同）

### FACT / INFERENCE / UNKNOWN / N/A 分类

| 字段 | 内容 |
|---|---|
| CURRENT_FACT | PENDING |
| TARGET_DESIGN | PENDING |
| INFERENCE | PENDING |
| UNKNOWN | PENDING |
| N/A 及理由 | PENDING |

### 核验点

| # | 核验点 | CURRENT_FACT | TARGET_DESIGN | 证据标识 |
|---|---|---|---|---|
| 1 | Bootstrap 凭据是否独立 | PENDING | PENDING | PENDING |
| 2 | Migration 凭据是否独立 | PENDING | PENDING | PENDING |
| 3 | Application 凭据是否独立 | PENDING | PENDING | PENDING |
| 4 | Worker 凭据是否独立 | PENDING | PENDING | PENDING |
| 5 | Audit（`bage_ro_audit`）凭据是否独立（NOT_CREATED） | NOT_CREATED | PENDING | PENDING |
| 6 | 是否存在共享数据库密码（明确列共享的是哪些身份） | PENDING | 禁止共享 | PENDING |
| 7 | 凭据生成策略（机制说明，不含值） | PENDING | PENDING | PENDING |
| 8 | 轮换周期 | PENDING | PENDING | PENDING |
| 9 | 轮换触发条件 | PENDING | PENDING | PENDING |
| 10 | 轮换责任人 | PENDING | PENDING | PENDING |
| 11 | 轮换后连接验证流程 | PENDING | PENDING | PENDING |
| 12 | 旧凭据失效验证方式 | PENDING | PENDING | PENDING |
| 13 | 紧急撤销流程 | PENDING | PENDING | PENDING |
| 14 | 最近一次轮换 / 撤销流程的真实验证记录（无记录须 UNKNOWN） | PENDING / UNKNOWN | PENDING | PENDING |
| 15 | 是否禁止凭据进入 Git / 日志 / 工单 / 报告 | PENDING | 强制禁止 | PENDING |

**子项元信息（EV-EXT-05，独立追溯）**

| # | 字段 | 内容 |
|---|---|---|
| 1 | 证据来源系统 | PENDING |
| 2 | 来源责任人 | PENDING |
| 3 | 生成日期 | PENDING |
| 4 | 版本 / 记录编号 | PENDING |
| 5 | 脱敏情况 | PENDING |
| 6 | 受控存放位置 | PENDING |
| 7 | 真实性核验方法 | PENDING |
| 8 | 实际核验日期 | PENDING |

---

## 五、OPS / DBO 双方共同确认

| 强制项 | 确认（是/否 + 说明） |
|---|---|
| 不同身份不默认共享同一数据库密码 | PENDING |
| Audit 身份不获得不必要高权限 | PENDING |
| 不仅凭 `.env` + `chmod 600` 宣称完整集中式 Secret 管理 | PENDING |
| 不提交任何真实凭据 / 秘密 | PENDING |
| 无集中机制时如实报现状 / 风险 / 建议，不擅自引入新系统 | PENDING |

## 六、生产实施授权边界声明（强制阅读）

**DEC-OAR5 批准凭据治理方案，不等于批准以下任何动作。以下动作须各自独立走生产变更审批与 Runbook，当前阶段未授权：**

| 动作 | 是否因 DEC-OAR5 批准自动授权 |
|---|---|
| 创建 `bage_ro_audit` | 否 |
| 生成或分发生产密码 | 否 |
| 修改 PostgreSQL 角色 / 权限（GRANT/REVOKE/ALTER ROLE） | 否 |
| 修改应用或 Migration 连接配置（DATABASE_URL 等） | 否 |
| 生产凭据轮换或撤销 | 否 |
| 部署新的 Secret 管理系统 | 否 |

## 七、风险说明

PENDING（说明无受控存储 / 轮换 / 审计时的泄露与无法快速吊销风险、独立凭据缺失导致的横向移动风险等）

## 八、意见与签署

| 角色 | 意见 | 签署（角色/责任标识） | 日期 |
|---|---|---|---|
| OPS 意见（存储/访问/审计/轮换） | PENDING | PENDING | PENDING |
| DBO 意见（凭据独立/轮换/连接验证/身份分离） | PENDING | PENDING | PENDING |
| SO 书面批准（DEC-OAR5） | PENDING | PENDING | PENDING |

| 决策字段 | 内容 |
|---|---|
| 正式决定（PENDING / APPROVED / REJECTED；仅 SO 可填批准） | PENDING |
| 批准范围（账号 / 环境 / Secret 标识 / 持续控制条件） | PENDING |
| 复核周期 / 重新评估触发条件 | PENDING |
| 明确声明：本批准**不自动授权**第六节所列任何生产实施动作 | 已审阅（PENDING 须填 "已审阅"） |

> 提交后在唯一登记入口置 `RECEIVED`；审核通过才 `ACCEPTED`，RECEIVED 不等于 ACCEPTED。含真实秘密或脱敏不合格判 REJECTED 并按安全事件处理。
