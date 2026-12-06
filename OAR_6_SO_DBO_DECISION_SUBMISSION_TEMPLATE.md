# OAR-6 SO / DBO 决策提交模板 — 迁移身份、对象 Owner、DEFAULT PRIVILEGES 与扩展权限

> 使用说明：本模板由 **DBO 负责人填写技术方案、SO 负责人作正式决定**。请复制为受控副本后填写，勿修改原始请求文件。所有未填写项保持 `PENDING`，**不得自行填入 PASS / ACCEPTED / APPROVED**。本模板不含任何凭据；EV-EXT-07 在线核验须先取得独立只读授权，未授权前保持 UNKNOWN / NOT_PROVIDED，本阶段不连库、不执行 SQL。

## 一、状态分类说明（强制区分 CURRENT_FACT / TARGET_DESIGN）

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
- 不得将 E2E 环境身份分离、未来 Owner 策略或拟议权限方案写成当前生产事实；
- 不得掩盖或改写"目前生产 Alembic 与 Application 共用 `bage`（超管）"这一 CURRENT_FACT；
- 不得假设 `ALTER DEFAULT PRIVILEGES` 由某个管理账号执行一次就自动覆盖所有其他角色未来创建的对象；
- 不得根据 E2E 注释推断生产 pgvector 的 trusted 状态；
- 不得仅依据角色名称判断最小权限是否实现（须检查直接/间接成员、INHERIT、SET ROLE）。

---

## 二、五类身份矩阵（当前 vs 目标，DBO 主填）

### 2.1 身份基本信息

| 身份 | 当前账号标识（脱敏） | 当前是否存在（CURRENT_FACT） | 当前职责（CURRENT_FACT） | 当前权限边界（CURRENT_FACT） | 目标账号设计（TARGET_DESIGN） | 目标权限边界（TARGET_DESIGN） | 证据编号 |
|---|---|---|---|---|---|---|---|
| Bootstrap / DBA | PENDING（如 bage 或超管脱敏标识） | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING |
| Migration | PENDING（当前与 Application 共用 bage？） | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING |
| Application | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING |
| Worker | PENDING（如独立填账号；共享填"共享 Application"） | PENDING | PENDING | PENDING | PENDING | PENDING | PENDING |
| Audit（`bage_ro_audit`） | NOT_CREATED | NOT_CREATED | 严格只读 | 仅 SELECT | `bage_ro_audit` | 仅 SELECT，禁止写 | PENDING |

### 2.2 角色成员与继承检查（强制，不得跳过）

> 不得仅依据角色名称判断最小权限；必须检查直接成员、间接成员、INHERIT 标记、SET ROLE 权限、PUBLIC 权限。

| 检查项 | Bootstrap | Migration | Application | Worker | Audit（`bage_ro_audit`） |
|---|---|---|---|---|---|
| 直接角色成员关系（`pg_auth_members`） | PENDING | PENDING | PENDING | PENDING | PENDING（尚未创建） |
| 间接角色成员关系（继承链） | PENDING | PENDING | PENDING | PENDING | PENDING |
| `INHERIT` 标记（可直接获得父角色权限） | PENDING | PENDING | PENDING | PENDING | PENDING |
| `SET ROLE` 权限 | PENDING | PENDING | PENDING | PENDING | PENDING |
| Audit 是否可能继承写权限 | — | PENDING | PENDING | PENDING | PENDING（目标：绝不能） |
| Audit 是否加入高权限角色成员关系 | — | PENDING | PENDING | PENDING | PENDING（目标：禁止） |
| PUBLIC 是否获得不必要默认权限 | PENDING | PENDING | PENDING | PENDING | PENDING |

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

## 三、对象 Owner（CURRENT_FACT vs TARGET_DESIGN）

### 3.1 Owner 分配原则

| 对象类型 | CURRENT_FACT（当前生产 Owner） | TARGET_DESIGN（目标 Owner） | 对象创建身份（谁执行 CREATE） | 创建身份是否即 Owner | 所有权交接责任与流程 |
|---|---|---|---|---|---|
| 表 | PENDING | PENDING | PENDING | 是 / 否（如不同须说明交接） | PENDING（ALTER ... OWNER 由谁、审批、验证） |
| 序列 | PENDING | PENDING | PENDING | 是 / 否 | PENDING |
| 视图 | PENDING | PENDING | PENDING | 是 / 否 | PENDING |
| 函数 | PENDING | PENDING | PENDING | 是 / 否 | PENDING |
| 未来迁移新增对象（表/序列/视图/函数） | —（尚未创建） | PENDING | PENDING（关键：谁执行 CREATE） | 是 / 否 | PENDING |

### 3.2 回答问题（不得跳过）

- **未来对象究竟由哪个身份创建？** — （PENDING，必须填 Migration / Application / Bootstrap）
- **对象创建者是否就是对象 Owner？** — 是 / 否（PENDING）
- **如果两者不同，如何控制权限和所有权交接？** — （PENDING，须给出审批和 `ALTER ... OWNER` 执行 / 验证流程）

---

## 四、DEFAULT PRIVILEGES — 创建者与默认权限适用范围矩阵（关键！）

> **错误假设警告**：`ALTER DEFAULT PRIVILEGES` 由某个管理账号执行一次，**不会自动覆盖所有其他角色未来创建的对象**。它只影响"指定角色创建的对象"（FOR ROLE xxx）或"当前会话角色创建的对象"（无 FOR ROLE 时）。必须基于 PostgreSQL 实际语义设计。

### 4.1 创建者与适用范围矩阵

| 谁实际创建未来对象 | 默认权限设置者（谁执行 `ALTER DEFAULT PRIVILEGES`） | FOR ROLE 指定（哪类创建者生效） | 适用范围（Schema 级？全局？） | Schema 级覆盖检查（不同 Schema 有不同设置？） |
|---|---|---|---|---|
| PENDING（如 Migration） | PENDING | PENDING | PENDING | PENDING |

### 4.2 各类对象默认权限设计

| 对象类型 | CURRENT_FACT（当前生产） | TARGET_DESIGN（目标设计，精确到授予谁/哪些动作） | 证据标识 |
|---|---|---|---|
| 未来表默认权限（Migration 创建） | PENDING | PENDING | PENDING |
| 未来序列（USAGE / SELECT 范围） | PENDING | PENDING | PENDING |
| 未来视图权限 | PENDING | PENDING | PENDING |
| 未来函数权限（EXECUTE + 搜索路径） | PENDING | PENDING | PENDING |
| PUBLIC 默认权限 | PENDING（默认 EXECUTE on 函数 / USAGE on public schema 是否需 REVOKE） | PENDING | PENDING |
| Audit 最小权限（SELECT on 授权表 + USAGE on 序列） | PENDING | PENDING | PENDING |

### 4.3 迁移后权限验证

| 核验项 | 责任人 | 时机 | 证据标识 |
|---|---|---|---|
| 每次迁移后验证新对象 Owner 正确 | PENDING | PENDING（如 Alembic 之后立即验证） | PENDING |
| 验证新对象的默认权限已正确生效 | PENDING | PENDING | PENDING |
| 验证 Audit 仅获预期最小权限 | PENDING | PENDING | PENDING |
| 验证 Audit 未继承高权限写能力 | PENDING | PENDING | PENDING |

---

## 五、EV-EXT-07 PostgreSQL 扩展核验（独立授权项，CURRENT_FACT vs TARGET_DESIGN）

### 5.1 PostgreSQL trusted 属性语义（修正：`pg_available_extensions` 不直接提供 trusted 字段）

| 核验方式 | 说明 |
|---|---|
| ❌ 错误 | `SELECT trusted FROM pg_available_extensions`（该视图无 trusted 列） |
| ✅ 正确 | `SELECT extname, version, trusted FROM pg_available_extension_versions WHERE extname IN ('uuid-ossp', 'vector')` |
| ✅ 正确（已安装环境） | 扩展 control 文件（`pg_extension_directory` / `pg_extension` 相关路径，内容含 `trusted = true/false`） |

### 5.2 两扩展核验

| 核验项 | uuid-ossp（PostgreSQL 官方 contrib） | vector / pgvector（非官方） |
|---|---|---|
| CURRENT_FACT：官方文档已知状态 | PostgreSQL 16 官方文档为 **trusted** | 非官方 contrib，官方 trusted 清单不含它 |
| TARGET_DESIGN：需在线核验的实例状态 | 实际版本 / trusted / Owner / 安装 / 升级责任 | 实际版本 / trusted / Owner / 安装 / 升级责任 |
| 实际可用版本（`pg_available_extension_versions`） | PENDING（待核验） | PENDING（待核验） |
| 当前安装版本（`pg_extension`） | PENDING（待核验） | PENDING（待核验） |
| trusted 属性证据（`pg_available_extension_versions.trusted` 或 control 文件） | PENDING（官方已证，实例仍核验） | PENDING（不得凭 E2E 注释推断） |
| 是否已经安装 | PENDING | PENDING |
| 扩展对象 Owner | PENDING | PENDING |
| 安装权限责任（DBA / 可授予 Migration 账号） | PENDING | PENDING |
| `ALTER EXTENSION UPDATE` 权限责任 | PENDING | PENDING |
| 核验来源和日期 | PENDING | PENDING |

### 5.3 EV-EXT-07 独立只读授权状态五态（必须登记）

| 状态 | 含义 |
|---|---|
| NOT_REQUESTED | 尚未申请独立只读核验授权 |
| AUTHORIZATION_PENDING | 已申请，SO 尚未批准 |
| AUTHORIZED_NOT_EXECUTED | 已批准授权，尚未执行只读查询 |
| VERIFIED | 已按授权执行只读查询并保存证据（≠ 证据已 ACCEPTED） |
| ACCEPTED | 审核通过后（只在登记表标记） |

**授权细节登记（未授权前全 PENDING）**

| # | 字段 | 内容 |
|---|---|---|
| 1 | 独立授权编号 | PENDING（无授权则保持 NOT_REQUESTED） |
| 2 | 批准人 | PENDING |
| 3 | 批准日期 | PENDING |
| 4 | 目标实例 | PENDING |
| 5 | 目标数据库 | PENDING |
| 6 | 只读账号 | PENDING |
| 7 | 允许查询的系统目录及字段 | PENDING（须逐项列出，不得授权整库 SELECT *） |
| 8 | 授权有效期 | PENDING |
| 9 | 实际执行人 | PENDING |
| 10 | 实际执行日期 | PENDING |
| 11 | 查询记录编号 | PENDING |
| 12 | 证据受控存放位置 | PENDING |
| 13 | 当前状态（NOT_REQUESTED / AUTHORIZATION_PENDING / AUTHORIZED_NOT_EXECUTED / VERIFIED） | NOT_REQUESTED |

---

## 六、风险说明

PENDING（说明身份不分离的越权继承风险、Owner 悬空风险、`ALTER DEFAULT PRIVILEGES` 只覆盖部分创建者导致的权限缺口、扩展安装权限不清风险、PUBLIC 默认权限过宽风险）

---

## 七、SO 正式决定 vs 生产实施授权（强制区分，四层不等价）

| 层级 | 内容 | 状态 |
|---|---|---|
| L1 身份与权限治理技术方案批准 | SO 批准身份分离 / Owner / DAP 策略 / 扩展责任（DEC-OAR6） | PENDING（本模板产出后 SO 签署） |
| L2 EV-EXT-07 独立只读核验授权 | SO 批准连接生产库执行受控只读查询 | NOT_REQUESTED（独立申请） |
| L3 后续生产实施变更申请 | 提交账号创建 / GRANT / REVOKE / ALTER ROLE / DDL 等 Runbook | 未申请（独立生产变更流程） |
| L4 实际生产实施批准 | 生产变更审批委员会 / DBA 批准 Runbook 执行 | 未申请 |

**强制声明**：任何一层批准不自动触发下一层；L1 批准 ≠ L2 授权 ≠ L3 申请 ≠ L4 批准。

---

## 八、意见与正式决定

| 角色 | 意见 | 签署（角色/责任标识） | 日期 |
|---|---|---|---|
| DBO 技术意见（身份/Owner/DAP/扩展） | PENDING | PENDING | PENDING |
| SO 正式决定（PENDING / APPROVED / REJECTED） | PENDING | PENDING | PENDING |

| 决策字段 | 内容 |
|---|---|
| Migration 身份方案（最终） | PENDING |
| Owner 策略（最终） | PENDING |
| DEFAULT PRIVILEGES 策略（最终） | PENDING |
| 扩展安装及升级责任（最终） | PENDING |
| 正式决定 | PENDING |
| 批准范围（账号 / 对象 / 动作 / 环境） | PENDING |
| 批准环境 | PENDING |
| 附加条件 / 持续控制条件 | PENDING |
| 复核周期 / 重新评估触发条件 | PENDING |
| 明确声明：本批准（L1）**不自动授权** L2 独立只读核验 / L3 生产变更申请 / L4 实施 | 已审阅（PENDING 须填 "已审阅"） |

> 提交后在唯一登记入口置 `RECEIVED`；审核通过才 `ACCEPTED`。SO 批准身份分离方案 ≠ 批准连接生产库执行查询；EV-EXT-07 未授权核验前 OAR-6 不得转 APPROVED。
