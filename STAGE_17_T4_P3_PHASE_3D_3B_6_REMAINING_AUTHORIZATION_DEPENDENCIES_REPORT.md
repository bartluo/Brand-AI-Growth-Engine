# STAGE 17 / T4 / P3 / Phase 3D.3B.6 — PostgreSQL 只读审计账号剩余授权依赖项专项调查与证据闭环报告

> 阶段性质：**只读调查 + 静态证据核对 + 依赖项分类 + 授权实施前决策材料准备**。本阶段不是数据库授权实施，不是账号创建，不是 E2E，不是生产配置修改。
> 目标账号 `bage_ro_audit` **尚未获准创建**，本报告不包含任何已批准的可执行授权 SQL。
> 证据标记：**FACT**（文件/配置/命令直接证据，标注路径+行号）/ **INFERENCE**（由 FACT 推导）/ **UNKNOWN**（仓库无证据，需外部确认）。
> 依赖分类：**CONFIRMED**（证据确认）/ **CONDITIONAL**（有证据但有条件）/ **UNKNOWN**（缺证据）/ **EXCLUDED**（明确禁止纳入授权）/ **OWNER ACTION REQUIRED**（必须由负责人/运维确认）。
> 访问/核对日期：**2026-12-05（Asia/Shanghai）**。

---

## 1. 执行范围与安全声明

### 1.1 本阶段实际执行的工作（FACT）

- 只读查看 ORM 模型、Alembic 迁移、业务路由/服务/schema、审计中间件、Docker Compose（基础与生产）、部署脚本、备份/恢复脚本、CI 工作流、`.env.example`、`alembic.ini`、`Dockerfile`、`DEPLOYMENT.md`；
- 对 7 项遗留依赖逐项取证并分类；
- 仅新增本报告文件，未修改任何历史报告、代码、配置、迁移。

### 1.2 禁止事项遵守声明（FACT）

本阶段**未执行**以下任何操作：

- 未创建/修改/删除任何 PostgreSQL 用户或角色；未执行 `GRANT`/`REVOKE`/`ALTER ROLE`/`DROP ROLE`；
- 未执行任何 DDL/DML；未对任何数据库执行写入探测；未连接任何数据库（含生产库）；
- 未修改 ACL、默认权限、RLS、对象所有权；未修改 `.env`、生产配置、Docker Compose、CI；
- 未修改应用生产代码与迁移文件；未启停任何服务/容器；未执行真实 E2E；
- 未使用、输出或复制任何真实密码/API Key/Token/连接字符串（本报告只出现变量名与占位符）；
- 未访问云控制台、KMS、Secrets Manager 等外部系统；
- 未执行任何 Git 写操作（add/commit/push/reset/checkout/clean/restore/stash 等）。

### 1.3 证据纪律

每条关键结论给出文件路径、行号/对象名、字段/片段、FACT/INFERENCE/UNKNOWN、证据强度与限制。凡仓库无法证实者一律标 UNKNOWN，不使用"应该/通常/按经验"等表述，不将 UNKNOWN 伪装为 PASS。

---

## 2. Git 基线与工作区保护记录（只读，FACT）

| 检查项 | 基线要求 | 本阶段实测 | 结论 |
|---|---|---|---|
| 当前 branch | `master` | `master` | 一致 |
| 当前 HEAD | `45b773ba0f0733ca12df2576ddf35191796b83b6` | `45b773ba0f0733ca12df2576ddf35191796b83b6` | 一致 |
| staged | 空 | `git diff --cached --name-only` 无输出 | 一致 |
| tracked working tree 修改 | 历史 23 项保留 | tracked-modified 计数 **23**（与历史一致，未触碰） | 一致 |
| untracked | 历史文件保留 | 各 `STAGE_17_...3B.x...md` 报告全部原位保留 | 一致 |
| 历史报告 | 不覆盖/不删除/不重写 | 本阶段仅新增 1 个 3B.6 报告 | 一致 |

工作区保护：未覆盖、删除、移动、清理或重写任何历史文件；本阶段新增文件仅本报告 1 个。

---

## 3. 七项依赖逐项调查结果 — 总览

| # | 依赖项 | 最终分类 | 一句话结论 |
|---|---|---|---|
| A | 5 张 A-PENDING 表授权边界 | **CONDITIONAL（维持 A-PENDING，不转 A）** | 各表均存在 JSONB/Text 高敏或不可静态穷尽字段，无法在仓库内证明列级安全边界 |
| B | `users.email` PII 边界 | **EXCLUDED（默认不授权）+ OWNER ACTION REQUIRED** | 属直接 PII，存在 super_admin 明文读取，无脱敏方案；无批准不得入列 |
| C | `audit_logs.query` 敏感风险 | **EXCLUDED（继续排除）+ OWNER ACTION REQUIRED（数据治理）** | 有脱敏代码且当前为单写入路径，但非全参数名覆盖，历史行脱敏状态 UNKNOWN |
| D | 生产 PG 外部主机清单 | **CONDITIONAL + OWNER ACTION REQUIRED** | 仓库仅能证明 Docker 内部名/localhost；外部入口、灾备、隧道均无仓库证据 |
| E | KMS/Secrets Manager | **UNKNOWN + OWNER ACTION REQUIRED** | 仓库无任何 KMS/Secrets Manager 集成，仅环境变量注入；轮换机制无证据 |
| F | 迁移账号/对象所有权/默认权限 | **CONDITIONAL + UNKNOWN（未来 owner）+ OWNER ACTION REQUIRED** | 迁移与应用共用 `bage` 超级用户；无独立迁移账号、无默认权限设计 |
| G | 逐表 INSERT 必要性 | **CONFIRMED（不授任何写权限）** | `bage_ro_audit` 代码零引用，无任何业务写需求；坚持纯只读 |

---

## 4. 任务 A：A-PENDING 五张表逐表结论

### 4.0 取证来源（FACT）

- ORM 模型：[growth.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/growth.py)（`AgentRun`/`ApprovalRequest`/`TaskLog`）、[brand.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/brand.py)（`Brand`）、[ai_test.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/ai_test.py)（`AITestResult`）。
- 迁移定义：[0006_m10_growth_agent.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/alembic/versions/0006_m10_growth_agent.py)（agent_runs/approval_requests/task_logs）、[0001_initial_m01_m03.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/alembic/versions/0001_initial_m01_m03.py)（brands，L26-47）、`ai_test_results` 见 ai_test 迁移链。
- 序列化 schema：[schemas/growth.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/schemas/growth.py)、[schemas/ai_test.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/schemas/ai_test.py)。
- 写入/读取代码：[orchestrator.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/growth/orchestrator.py)、[executor.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/growth/executor.py)、[routers/ai_tests.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/ai_tests.py)、[routers/brands.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/brands.py)。

### 4.1 逐表矩阵

| 表 | 敏感/高风险字段（FACT，模型+迁移） | 业务用途（FACT） | 代码证据（路径+行） | 建议范围 | 最终分类 |
|---|---|---|---|---|---|
| `agent_runs` | `goal` Text（用户/Agent 目标原文）、`steps` JSONB、`results` JSONB（含 `steps_detail` 工具原始结果、`goal`）、`error_detail` Text（异常原文，截断 500） | 主控 Agent 一次编排运行 | growth.py `AgentRun`；orchestrator.py L87-89 写 `results`、L99 写 `error_detail=str(exc)[:500]`；schema RunOut L19-32 全字段序列化 | 不整表授权；JSONB/Text 内容无法静态穷尽，可能含客户站点抓取内容/模型输出 | **维持 A-PENDING（CONDITIONAL）** |
| `approval_requests` | `target_ref` JSONB、`payload` JSONB（待审批的外部影响操作参数）、`reason` Text（审批理由原文）、`review_note` Text | 人工审批外部影响类操作 | growth.py `ApprovalRequest`；schema ApprovalOut L70-83 含 `payload`/`target_ref`/`reason`/`review_note` 全量序列化 | 不整表授权；`payload` 为不透明 JSONB，可能含客户业务参数，无法列级裁剪证明安全 | **维持 A-PENDING（CONDITIONAL）** |
| `task_logs` | `message` Text（NOT NULL）、`detail` JSONB（NOT NULL 默认 dict）、`event` | 任务执行只追加日志 | growth.py `TaskLog`；executor.py L21、orchestrator.py L21/L29 `db.add(TaskLog(...))`；schema LogOut L86-95 全字段序列化 | 不整表授权；`detail` JSONB 与 `message` 为自由文本，内部执行日志可能含运行时上下文/异常数据 | **维持 A-PENDING（CONDITIONAL）** |
| `brands` | `contact` JSONB（默认 {}，潜在联系人/邮箱/电话）、`social_links` JSONB、`config` JSONB、`website_url` Text、`description`/`positioning`/`target_users` Text | 品牌主数据，被多表外键引用（RESTRICT） | brand.py L29-30 `contact`/`social_links`；0001 L41-44；schemas/brand.py L20-21/L40-41 直接暴露 `contact`/`social_links`；routers/brands.py L30-53 读写 | 不整表授权；`contact` 为无 schema 约束 JSONB，无法静态证明不含个人联系方式（PII 风险） | **维持 A-PENDING（CONDITIONAL）** |
| `ai_test_results` | `query_text` Text（测试问题原文）、`answer_excerpt` Text、`raw_response_ref`（模型原始响应**引用**）、`analysis` JSONB、`token_usage` JSONB、`reviewer_note` Text | AI 可见性测试结果与人工复核 | ai_test.py `AITestResult`；schemas/ai_test.py ResultOut L73-99 含 `query_text`/`analysis`/`answer_excerpt`/`raw_response_ref`/`reviewer_note`；routers/ai_tests.py L170-189 写入、L192-206 复核写 | 不整表授权；含模型原始响应引用与问题原文，属客户业务数据/提示词类内容 | **维持 A-PENDING（CONDITIONAL）** |

### 4.2 任务 A 结论（INFERENCE，基于上述 FACT）

1. 五张表的共同特征是都含至少一个**无固定 schema 的 JSONB 或自由 Text 字段**，其实际取值由运行时写入，静态阅读模型与迁移**无法穷尽**列内可能出现的敏感内容；
2. 规则明确"不允许仅凭字段名称推断安全""不允许因未发现调用就认定无敏感信息""不允许整表无差别授权"。据此，**本阶段不将任何一张 A-PENDING 表转为 A，也不给出整表 SELECT**；
3. 限制：本结论基于仓库静态证据，未读取任何数据行；JSONB 内是否实际出现 PII/凭据，需在获授权后以受控、脱敏的样本核查或由数据负责人书面确认，属 OWNER ACTION。
4. 五表均**未发现**专门存储密码/密钥/Token 的列（区别于 `users.hashed_password`、`api_keys.key_hash`），但 `error_detail`/`detail`/`payload`/`config` 等自由字段不排除运行时带入敏感片段，故不能据此降为 A。

---

## 5. 任务 B：`users.email` 数据边界

### 5.1 代码引用证据（FACT）

- 模型：[rbac.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/rbac.py) L33 `email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)` —— 非空、唯一、有索引。
- 全仓 `email` 引用（Grep，backend，*.py）命中：模型定义、auth 注册/登录、用户管理路由、用户 schema 等位置；属登录/识别/用户管理链路字段。
- 用户读取接口：[routers/rbac.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/rbac.py) 用户列表/详情对 super_admin 等返回用户对象，包含 `email` 明文字段（与 `hashed_password` 不同，`email` 当前未在序列化层排除）。
- 注册/登录：[routers/auth.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/auth.py) 以 email 作为账户标识之一参与认证流程。

### 5.2 是否属直接个人身份信息（FACT/INFERENCE）

- **FACT**：`email` 非空唯一且用于认证/用户识别，符合直接个人身份信息（PII）特征。
- **INFERENCE**：审计账号的核心目的是核查权限/ACL/审计轨迹，关联用户可通过 `users.id`（UUID）或 `audit_logs.user_id`（String UUID）完成，**不依赖邮箱原文**。

### 5.3 替代字段/脱敏方案（FACT + UNKNOWN）

- **FACT（存在替代键）**：`users.id`（UUID 主键，rbac.py L31）与 `audit_logs.user_id`（billing.py `AuditLog`，JWT 用户 UUID 字符串）可做无 PII 的身份关联。
- **UNKNOWN（无现成脱敏）**：仓库内**未发现**对 `email` 的掩码函数、脱敏视图或专门的脱敏读取接口；当前用户接口对授权管理员返回明文。是否新建掩码列/视图属数据治理，不在本阶段实施。

### 5.4 任务 B 结论与默认建议

- 分类：**EXCLUDED（默认不进入授权列清单）+ OWNER ACTION REQUIRED**。
- 默认建议：维持 Phase 3D.3B.5 冻结口径——`users` 允许 8/10 列，继续排除 `hashed_password` 与 `email`。
- 仅当出现**明确书面业务必要性 + 系统负责人批准**时，才重新评估 email 读取；优先采用脱敏/掩码而非明文。**不得以审计方便为由扩大个人信息读取范围。**
- 限制：本结论未连接数据库，未统计 email 实际分布；是否存在报表/导出在仓库外读取 email，需运维/负责人确认（OWNER ACTION）。

---

## 6. 任务 C：`audit_logs.query` 敏感数据风险

### 6.1 写入位置（FACT）

- 唯一应用内写入点：审计中间件 [core/audit.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/core/audit.py)。
  - L66-69 `db.add(AuditLog(..., query=_sanitize_query(str(request.url.query)), ...))`；
  - 中间件按每请求一条写入（`AuditMiddleware.dispatch`，L51 起），健康检查等前缀跳过（L49 `SKIP_PREFIXES`）。
- Grep `AuditLog(` / `.query =` / `audit_logs` 全 app 目录：应用代码内对该字段的写入仅命中中间件这一路径（FACT，限于当前仓库版本）。

### 6.2 脱敏机制及其覆盖（FACT，逐字核对）

- 脱敏函数 `_sanitize_query`（audit.py L31-43）：按 `&` 拆分 query，对参数名小写匹配敏感集合后将值替换为 `***`。
- 敏感参数名集合 `_SENSITIVE_PARAMS`（L25-28）**恰好 8 个**：
  `password`、`token`、`access_token`、`refresh_token`、`api_key`、`secret`、`jwt`、`authorization`。
- 机制本质：**基于参数名的黑名单匹配**，不是基于值的识别。

### 6.3 必须区分的三个层次（结论）

| 层次 | 状态 | 证据/说明 |
|---|---|---|
| ① 代码中存在脱敏逻辑 | **CONFIRMED（FACT）** | audit.py L25-43 确有 `_sanitize_query` 与 8 参数黑名单 |
| ② 所有写入路径均经过脱敏 | **CONDITIONAL（FACT+限制）** | 当前仓库应用代码仅中间件一个写入点且经过脱敏；但仅对 8 个参数名生效，**其他名称的敏感参数不会被掩码**；且无法排除仓库外/直连 SQL/历史版本写入 |
| ③ 历史记录已经脱敏 | **UNKNOWN** | 静态仓库无法证明存量行内容；黑名单机制本身不能保证历史上所有行都安全（早期参数名/未覆盖名称/直连写入） |

### 6.4 残余风险（INFERENCE）

1. 黑名单只认参数名：任何未列入 8 个名称但携带敏感值的参数（如自定义 `key`、`pwd`、业务侧 PII 查询词、客户信息搜索关键词）会以**明文**进入 `query`；
2. `query` 记录的是完整 URL query string，可能包含搜索关键词、用户输入、业务参数（任务书所列风险项），这些不在密码类黑名单内；
3. 审计读取接口 [routers/audit_logs.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/audit_logs.py) L80 在 super_admin 列表接口中**直接返回 `r.query` 原文**，无二次掩码。

### 6.5 任务 C 结论

- 风险等级：**中-高（CONDITIONAL，证据不足以确认安全）**。
- 分类：**EXCLUDED（继续排除 `audit_logs.query`，维持 18/19 列）+ OWNER ACTION REQUIRED（独立数据治理整改）**。
- 治理建议（仅建议，不在本阶段实施）：将参数名黑名单升级为更全面清单并补充值模式识别；对存量行做一次脱敏核查；评估对 `query` 增加二次掩码或独立受控视图。
- 在没有充分证据证明"全写入路径 + 全历史行"均已脱敏前，**不得授权该列**。
- 限制：未连接数据库，未抽样历史行；仓库外写入路径无法静态排除。

---

## 7. 任务 D：生产 PostgreSQL 外部主机清单

### 7.1 仓库内全部连接入口取证（FACT，仅记变量名/来源，不含真实值）

| 连接入口 | 来源文件（路径+行） | 用途 | 是否生产 | 证据状态 |
|---|---|---|---|---|
| 主机名 `postgres`（Docker 内部服务名），端口 `5432` | [docker-compose.prod.yml](file:///d:/Brand%20AI%20Growth%20Engine/docker-compose.prod.yml) backend/worker `POSTGRES_HOST: postgres`、`POSTGRES_PORT: "5432"`；pg_backup `pg_dump -h postgres` | 生产容器间连接/备份 | 是（容器内） | CONFIRMED |
| `POSTGRES_HOST/PORT/USER/PASSWORD/DB` 环境变量 | [.env.example](file:///d:/Brand%20AI%20Growth%20Engine/.env.example)；[core/config.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/core/config.py) `database_url` 由这些变量拼装 | 应用/迁移连接配置 | 模板，实际值在 `.env`（未读） | CONFIRMED（变量名） |
| `postgres` 主机名（基础编排，本地开发） | [docker-compose.yml](file:///d:/Brand%20AI%20Growth%20Engine/docker-compose.yml) | 本地开发 | 否 | CONFIRMED |
| `localhost`/`127.0.0.1` + `5432`/`5434` | [scripts/backup_pg.sh](file:///d:/Brand%20AI%20Growth%20Engine/scripts/backup_pg.sh)、[scripts/restore_pg.sh](file:///d:/Brand%20AI%20Growth%20Engine/scripts/restore_pg.sh)、[deployment/backup.sh](file:///d:/Brand%20AI%20Growth%20Engine/deployment/backup.sh)、[deployment/migrate.sh](file:///d:/Brand%20AI%20Growth%20Engine/deployment/migrate.sh) | 本机备份/恢复/迁移 | 脚本默认本机 | CONFIRMED |
| CI 测试库（独立账号 `bage_ci`，临时库） | [.github/workflows/ci.yml](file:///d:/Brand%20AI%20Growth%20Engine/.github/workflows/ci.yml) services 段 | CI 自动化测试 | 否（一次性） | CONFIRMED |
| `E2E_DENY_DB_HOSTS` 等 E2E 防护变量 | Grep 命中于测试/E2E 配置 | E2E 禁止误连生产主机 | 防护性配置 | CONFIRMED |

### 7.2 仓库能证明与不能证明的范围

**仓库能证明（FACT）：**

- 生产编排中 PostgreSQL 以 Docker 服务名 `postgres` 在容器网络内被访问，`POSTGRES_PORT:5432` 仅容器内部使用；
- [DEPLOYMENT.md](file:///d:/Brand%20AI%20Growth%20Engine/DEPLOYMENT.md) L102-103、L150 明确"5432（容器内部）**不对外暴露**""云安全组只开放 80+443，5432/6379 不对外"；
- 仓库内**未出现**外部数据库域名、固定公网 IP、云 RDS 地址、SSH Tunnel、端口转发、备用/灾备库连接串（Grep `SSH/tunnel/5432/5434/DATABASE_URL/POSTGRES_HOST`，排除阶段报告后仅命中上述内部名/localhost/CI）。

**仓库不能证明（UNKNOWN）：**

- 宿主机/云平台层面是否另开了到 5432 的安全组、跳板机、SSH 隧道或端口转发；
- 是否存在仓库外配置的灾备/只读副本/备用数据库；
- 真实 `.env`（未读取、不应读取）中的 `POSTGRES_HOST` 是否在某部署环境被覆盖为外部地址；
- 云厂商控制台层面的数据库接入点与白名单。

### 7.3 任务 D 结论

- 分类：**CONDITIONAL（仓库内入口已穷尽为内部名/localhost/CI）+ OWNER ACTION REQUIRED（外部入口/灾备/隧道须运维书面确认）**。
- 强制声明：**禁止将"仓库搜索不到生产主机地址"解释为"生产主机不存在"**。仓库证据只覆盖代码与编排，不覆盖云控制台与运行时网络。
- 需运维提供的外部证据：实际生产/灾备数据库主机清单、接入方式（内网/隧道/白名单）、安全组规则、`.env` 中 HOST 变量的实际取值来源（只确认来源，不索取明文密码）。

---

## 8. 任务 E：KMS / Secrets Manager 调查

### 8.1 已存在的 Secret 管理机制（FACT）

- **环境变量注入是唯一机制**：生产 [docker-compose.prod.yml](file:///d:/Brand%20AI%20Growth%20Engine/docker-compose.prod.yml) backend/worker 使用 `env_file: .env`；PostgreSQL 用 `POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:?必须设置数据库密码}`（fail-closed，缺失即启动失败）。
- 模板：[.env.example](file:///d:/Brand%20AI%20Growth%20Engine/.env.example) 仅提供占位符与变量名，不含真实值。
- 配置加载：[core/config.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/core/config.py) 通过 pydantic settings 从环境读取。
- 备份脚本以环境变量传密码给 `pg_dump`，未在命令行明文写死（scripts/deployment 脚本）。

### 8.2 不存在的机制（FACT，Grep 全仓）

- 对 `kms / secretsmanager / secrets_manager / aws_ / vault / azure_key / gcp_secret / SecretManager`（大小写不敏感）全仓检索：**仅在历史阶段报告（STAGE_17*.md）中出现这些词，应用代码、部署配置、CI、Dockerfile 中无任何集成代码或引用**。
- 无 Docker Secret（`secrets:` 段）、无云 Secret Manager ARN/引用、无 KMS 加解密调用、无密码轮换脚本/定时任务。

### 8.3 密码来源、轮换、访问控制、硬编码

| 维度 | 结论 | 证据 |
|---|---|---|
| 密码来源 | 人工填入宿主机 `.env`，经环境变量注入 | compose `env_file`、`.env.example` |
| 轮换机制 | **UNKNOWN（仓库无轮换脚本/流程）** | 全仓无 rotate/轮换相关实现 |
| 访问控制 | 仅文件级（`.env` 不入库）+ compose fail-closed；无细粒度 Secret 权限 | compose `${...:?}` |
| 硬编码 | 应用/编排/脚本中**未发现**真实密码硬编码，仅占位符 | `.env.example`、脚本均用变量 |
| 密码入日志/异常风险 | 未发现显式打印密码；但 `agent_runs.error_detail`/`task_logs.detail` 等自由文本字段理论上可能记录异常上下文（见任务 A/C） | orchestrator.py L99 |

### 8.4 任务 E 结论

- 分类：**UNKNOWN（无可验证的 KMS/Secrets Manager 集成）+ OWNER ACTION REQUIRED**。
- 不得自行选择或引入新的密钥管理产品。
- 创建 `bage_ro_audit` 所需的**最低密钥管理条件**（建议，待负责人决策）：
  1. 该账号密码须与应用账号 `bage` 分离、独立生成，纳入受控 Secret 存储（至少保证 `.env` 权限与审计）；
  2. 明确密码轮换责任人与流程（当前完全缺失）；
  3. 密码不得进入 Git、日志、报告与异常信息；
  4. 由运维书面确认现网 Secret 实际存放位置与访问控制（仓库无法证明）。

---

## 9. 任务 F：迁移账号、对象所有权与默认权限

### 9.1 迁移执行方式与连接身份（FACT）

- Alembic 入口：[alembic/env.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/alembic/env.py) L13 使用 `settings.database_url` 建立连接——**与应用运行时同一个数据库账号**，无独立迁移账号配置。
- [alembic.ini](file:///d:/Brand%20AI%20Growth%20Engine/backend/alembic.ini) 中 `sqlalchemy.url` 留空/被 env 覆盖（未硬编码连接串）。
- 生产迁移执行：[DEPLOYMENT.md](file:///d:/Brand%20AI%20Growth%20Engine/DEPLOYMENT.md) L113 `docker compose ... run --rm backend alembic upgrade head`——在 **backend 容器内、以 backend 的环境身份（即 `POSTGRES_USER`，默认 `bage`）**执行。
- 初始化用户：[docker-compose.prod.yml](file:///d:/Brand%20AI%20Growth%20Engine/docker-compose.prod.yml) `POSTGRES_USER: ${POSTGRES_USER:-bage}`，该用户即镜像初始化的**数据库超级用户**。

### 9.2 迁移是否依赖高权限（FACT）

- [0001_initial_m01_m03.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/alembic/versions/0001_initial_m01_m03.py) L23-24：
  `op.execute("CREATE EXTENSION IF NOT EXISTS vector")`、`op.execute('CREATE EXTENSION IF NOT EXISTS "uuid-ossp"')`。
- **FACT/INFERENCE**：`CREATE EXTENSION` 通常要求超级用户或具有相应特权的角色，说明现有迁移流程事实上依赖 `bage` 高权限身份；这与"最小权限迁移账号"目标冲突。

### 9.3 对象所有权与默认权限（FACT + UNKNOWN）

- 全 backend 目录 Grep `ALTER DEFAULT PRIVILEGES / REASSIGN / OWNER TO / CREATE ROLE / GRANT / REVOKE`（*.py）：**无任何匹配**——迁移中没有所有权声明、没有默认权限配置、没有角色/授权语句。
- **FACT（当前 owner 推断，受限）**：表由迁移连接账号 `bage` 创建，PostgreSQL 默认对象 owner = 创建者，故当前对象 owner 应为 `bage`（INFERENCE，未连库核实 `pg_class.relowner`）。
- **UNKNOWN（未来 owner）**：任务书明确"不能仅凭当前表 owner 推断未来迁移对象 owner"。由于迁移身份恒为 `bage` 且无 `ALTER DEFAULT PRIVILEGES`/`REASSIGN` 设计，未来新对象 owner 仍将随执行身份而定；若日后引入独立迁移账号，owner 会变化，仓库无法预先证明。

### 9.4 对象类型矩阵

| 对象类型 | 当前所有者证据 | 未来创建者 | 默认权限执行者 | 未决事项 |
|---|---|---|---|---|
| 表（table） | 迁移以 `bage` 创建（env.py L13 + compose 默认 `bage`）；未连库核实 relowner（INFERENCE） | 迁移执行身份（当前 `bage`） | 仓库无 `ALTER DEFAULT PRIVILEGES`，**无执行者** | 未来若换迁移账号 owner 变更，UNKNOWN |
| 序列（sequence） | 随表由 `bage` 创建（同上，INFERENCE） | 迁移身份 | 无 | 同上；只读账号若仅 SELECT 通常不需序列权限 |
| 视图（view） | 现有迁移未见建视图（Grep 无 VIEW 授权语句）；如新增随迁移身份 | 迁移身份 | 无 | 是否会引入视图 UNKNOWN |
| 函数/扩展（function/extension） | 0001 创建 `vector`/`uuid-ossp` 扩展（L23-24），高权限操作 | 迁移身份（需超级用户） | 无 | 扩展特权与最小权限原则冲突 |
|  schema | 默认 `public`，未见自定义 schema 授权 | 迁移身份 | 无 | schema 级 `USAGE` 授权策略未定义 |

### 9.5 `bage_ro_audit` 是否可能经所有权/成员关系获得额外权限（INFERENCE + 待验）

- 仓库无任何角色成员授予（无 `GRANT ROLE`/`pg_auth_members` 写入），只要在实施时**不**将 `bage_ro_audit` 设为 `bage` 或其他高权限角色的成员、不授予其对象所有权，理论上不会经继承获得额外权限；
- 但实际角色成员关系与 owner 必须在实施阶段以 3B.4/3B.5 已冻结的 `pg_auth_members`、`pg_shdepend`（PG16 预期 deptype 域 `{o,a,r}`，`t` 不适用）查询在线核实——本阶段不连库，故标记为实施前置条件而非已确认事实。

### 9.6 任务 F 结论

- 分类：**CONDITIONAL（当前迁移身份=应用超管 `bage` 已证实）+ UNKNOWN（未来对象 owner/默认权限无设计）+ OWNER ACTION REQUIRED**。
- 不得擅自创建迁移专用账号、不得修改现有迁移流程。
- 需负责人决策：是否建立独立最小权限迁移账号（需先解决 `CREATE EXTENSION` 高权限依赖）、由谁执行 `ALTER DEFAULT PRIVILEGES` 以确保未来对象对 `bage_ro_audit` 的只读授权可预期。

---

## 10. 任务 G：逐表 INSERT 权限必要性

### 10.1 账号定位与代码事实（FACT）

- 定位：`bage_ro_audit` 是**只读审计账号**，不是应用/迁移/测试账号。
- 全仓 Grep `bage_ro_audit`（排除 STAGE_17 报告）：**零匹配**——应用、worker、迁移、脚本、CI 中没有任何代码以该账号连接或写库。
- 应用所有写操作（`db.add`/`db.commit`）均经 [db/session.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/db/session.py) 的应用会话（`bage` 身份），与审计账号无关。

### 10.2 写入需求核对表

| 写入需求 | 对应表 | 业务理由 | 是否必须由本账号写入 | 建议 |
|---|---|---|---|---|
| 审计标记/检查结果写回 | 无 | 仓库未发现将审计结果写回业务表的设计 | 否 | 不需要任何写权限 |
| 应用业务写入（growth/ai_test/brand 等） | 各业务表 | 由应用账号 `bage` 经 ORM 完成 | 否（与审计账号无关） | 保持应用账号职责，不混入审计账号 |
| 迁移/临时数据修复 | 任意 | 由迁移身份 `bage` 执行 | 否 | 若确有独立修复身份需求，另行设计最小权限账号 |
| 审计账号自身会话状态记录 | 无 | 只读查询不产生业务写入 | 否 | 不授写权限 |

### 10.3 任务 G 结论（CONFIRMED）

- **默认决策成立：不授予 `bage_ro_audit` 任何 INSERT/UPDATE DELETE/TRUNCATE/CREATE 或其他写权限，仅保留 SELECT（且按列级/表级最小范围）。**
- 若未来出现真实写需求：不得直接扩大本账号；应说明该需求不属于只读审计职责，并**独立设计另一个最小权限身份**，本账号边界保持不变。
- 辅助边界（不替代授权设计）：实施时可结合 `default_transaction_read_only=on`，但任务书明确**不得将其当作唯一安全边界**，根本约束仍应是不授予写特权。

---

## 11. 与 Phase 3D.3B.5 冻结清单的差异核对

### 11.1 冻结恒等式（FACT，本阶段未改变）

| 类别 | 数量 | 本阶段处置 |
|---|---|---|
| A | 40 张表 | 未新增、未扩大 |
| A-PENDING | 5 张表（agent_runs/approval_requests/task_logs/brands/ai_test_results） | **全部维持 A-PENDING，未转 A** |
| B | 4 张表（列级） | 列清单未变 |
| C | 1 张表（alembic_version，不授权） | 未变 |
| 合计 | 50 | 恒等关系保持 40+5+4+1=50 |

### 11.2 B 类列级授权复核（FACT，与冻结一致，未静默改列）

| 表 | 允许 | 排除列 | 本阶段结论 |
|---|---|---|---|
| `users` | 8/10 | `hashed_password`、`email` | 维持排除 email（任务 B：EXCLUDED） |
| `api_keys` | 15/17 | `key_hash`、`key_prefix` | 未变 |
| `ai_platforms` | 9/10 | `adapter_key` | 未变 |
| `audit_logs` | 18/19 | `query` | 维持排除 query（任务 C：EXCLUDED） |
| `alembic_version`（C） | 不授权 | — | 未变 |

### 11.3 纪律核对（FACT）

- 未静默改变任何已冻结列；未将 A-PENDING 转 A；未扩大授权；
- 未把 `default_transaction_read_only=on` 当唯一安全边界；
- 未执行全库 `REVOKE ALL ON DATABASE ... FROM PUBLIC`；未执行 `GRANT SELECT ON ALL TABLES`；
- 保留 3B.5 的 PG16/PG17 `pg_shdepend.deptype` 结论不动（PG16=`o/a/r/t` 无 `i`；PG17=`o/a/i/r/t`；无 `p`；`m/R` 非 deptype；`r`=Policy；`t`=依赖对象引用表空间，在 `refclassid=pg_authid` 角色查询中不适用）。
- 新证据与旧清单**无冲突**：本阶段发现的是 A-PENDING/排除列的**支撑性风险证据**，未发现要求扩大授权的反证。差异项数量：**0**。

---

## 12. FACT / INFERENCE / UNKNOWN 清单

### 12.1 FACT（文件/配置直接证据，择要）

1. 5 张 A-PENDING 表模型与迁移字段，含 JSONB/Text 自由字段（growth.py/brand.py/ai_test.py + 0001/0006）。
2. `users.email` 非空唯一、用于认证、当前接口对授权管理员返回明文（rbac.py L33；auth.py；routers/rbac.py）。
3. `audit_logs.query` 仅经中间件 `_sanitize_query` 写入，黑名单恰好 8 个参数名（audit.py L25-43、L66-69）；审计列表接口 L80 明文返回 query。
4. 生产连接仅 Docker 内部名 `postgres:5432`，5432 不对外（compose.prod；DEPLOYMENT.md L102-103/L150）；仓库无外部域名/IP/隧道/灾备。
5. Secret 仅环境变量/`.env` 注入，fail-closed；仓库无 KMS/Secrets Manager/Vault/Docker Secret 集成。
6. 迁移 env.py L13 用应用 `database_url`，与应用同账号；0001 L23-24 `CREATE EXTENSION` 需高权限；全仓无 GRANT/REVOKE/OWNER/DEFAULT PRIVILEGES 语句。
7. `bage_ro_audit` 在应用/脚本/CI 中零引用；CI 用独立 `bage_ci` 临时账号。

### 12.2 INFERENCE（由 FACT 推导）

1. 五表 JSONB/Text 无法静态穷尽敏感内容，故维持 A-PENDING。
2. 审计身份关联可用 `users.id`/`audit_logs.user_id` 完成，无需 email 原文。
3. 黑名单脱敏不能覆盖非清单参数名与历史行，query 列风险不可静态排除。
4. 当前对象 owner 应为创建者 `bage`（未连库，受限推断）。
5. 只要不授予角色成员/所有权，`bage_ro_audit` 不会经继承获权（须实施期在线核实）。

### 12.3 UNKNOWN（仓库无证据，禁止冒充 PASS）

1. 五表 JSONB 内是否实际含 PII/凭据（需受控脱敏样本核查或负责人书面确认）。
2. `audit_logs` 历史行是否全部脱敏；仓库外/直连 SQL 写入路径是否存在。
3. 云平台/宿主机层面的外部 DB 入口、安全组、SSH 隧道、灾备/只读副本。
4. 现网 Secret 实际存放位置、访问控制与轮换流程；`.env` 实际 HOST 取值来源。
5. 未来迁移对象 owner 与默认权限（迁移账号策略未定）。
6. 真实 `pg_class.relowner`/`pg_auth_members`/`pg_shdepend` 在线状态（本阶段不连库）。

---

## 13. OWNER ACTION REQUIRED 清单与下一阶段前置条件

### 13.1 必须由负责人/运维确认或决策的事项

| 编号 | 事项 | 对应任务 | 需要的外部证据/决策 |
|---|---|---|---|
| OAR-1 | 5 张 A-PENDING 表 JSONB/Text 实际敏感内容判定 | A | 受控脱敏样本核查结论或数据负责人书面分类；决定可否列级放开 |
| OAR-2 | `users.email` 是否确有明文读取业务必要 | B | 书面业务必要性 + 负责人批准；否则维持排除，优先脱敏方案 |
| OAR-3 | `audit_logs.query` 数据治理 | C | 存量行脱敏核查、脱敏机制增强方案、是否建受控视图 |
| OAR-4 | 生产/灾备数据库主机与网络入口 | D | 主机清单、接入方式、安全组/隧道/白名单（不索取明文密码） |
| OAR-5 | Secret 管理与轮换 | E | 现网 Secret 存放/访问控制/轮换责任人；`bage_ro_audit` 独立密码管理方案 |
| OAR-6 | 迁移账号与对象所有权策略 | F | 是否建独立最小权限迁移账号；如何解决 CREATE EXTENSION 特权；谁执行 ALTER DEFAULT PRIVILEGES |
| OAR-7 | 实施期在线目录核实授权 | F/G | 批准后以只读查询核实 relowner/pg_auth_members/pg_shdepend（PG16 域 o/a/r） |

### 13.2 进入下一阶段（授权实施准备）的前置条件

1. OAR-4/OAR-5 至少完成主机与 Secret 来源的书面确认（账号落地的环境前提）；
2. OAR-6 明确迁移身份与默认权限职责，避免未来对象 owner 漂移导致授权缺口；
3. OAR-1/OAR-2/OAR-3 给出每张 A-PENDING 表与两个排除列的书面放行/继续排除决定；
4. 全程维持纯只读账号边界（OAR/G 结论），实施时不授任何写特权、不设高权限角色成员；
5. 任何授权 SQL 须经负责人单独审批后方可生成与执行——本报告不预生成可执行授权 SQL。

---

## 14. 最终结论

### 14.1 七项依赖闭环情况

- 任务 A：**CONDITIONAL**——五表全部维持 A-PENDING，已给出逐表字段级风险证据，不转 A。
- 任务 B：**EXCLUDED + OWNER ACTION**——`users.email` 维持排除，无批准不得入授权列。
- 任务 C：**EXCLUDED + OWNER ACTION**——`audit_logs.query` 继续排除，脱敏仅覆盖 8 个参数名且历史状态 UNKNOWN。
- 任务 D：**CONDITIONAL + OWNER ACTION**——仓库内入口已穷尽（内部名/localhost/CI），外部入口须运维确认，搜不到≠不存在。
- 任务 E：**UNKNOWN + OWNER ACTION**——无 KMS/Secrets Manager 集成，仅环境变量，轮换机制缺失。
- 任务 F：**CONDITIONAL + UNKNOWN + OWNER ACTION**——迁移与应用共用超管 `bage`，无独立迁移账号/默认权限设计，未来 owner UNKNOWN。
- 任务 G：**CONFIRMED**——`bage_ro_audit` 零代码引用、无任何写需求，坚持纯只读，不授写权限。

### 14.2 验收等级

**PASS WITH FOLLOW-UP — 仓库内可证实的依赖项已全部取证并分类，生产主机（D）、Secret/KMS（E）、迁移账号与未来所有权（F）、以及 A/B/C 的数据内容判定须由外部负责人确认；所有 BLOCKED/UNKNOWN 项已如实列明，未将 UNKNOWN 伪装为 PASS。**

### 14.3 安全合规自检

- 未连接数据库、未执行 DDL/DML、未创建/修改角色、未执行 GRANT/REVOKE；
- 未修改配置/代码/迁移/`.env`/Compose/CI；未执行真实 E2E；未访问云/KMS；
- 未输出任何真实 Secret；未执行任何 Git 写操作；历史工作区与历史报告未被覆盖或清理；
- 授权范围未扩大，冻结恒等式 40/5/4/1 与 B 类列清单保持不变。

### 14.4 停止条件（本阶段到此停止）

完成本报告后立即停止，**不**创建 `bage_ro_audit`、**不**执行任何 GRANT/REVOKE、**不**生成宣称已批准的可执行授权 SQL、**不**进入 Phase 3D.3C、**不**执行真实 E2E、**不**自行批准生产或数据库变更。仅提交本调查报告与验收结论，等待系统负责人审核。
