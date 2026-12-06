# P0A2_R8_R2_FINAL_GOVERNANCE_MATRIX.md

**阶段**：P0-A.2-R8-R2 四份治理文件缺陷定点修订 + 重新交叉审计
**日期**：2026-12-06
**性质**：**唯一权威状态矩阵**（FC + DG + EV-EXT + BIZ + SEC + DB + Threat + 授权语义 + 依赖链）
**Git 基线**：HEAD = 45b773ba0f0733ca12df2576ddf35191796b83b6（master 分支，184 项工作树保护）
**Go 模块状态**：go.mod / go.sum / *.go **NOT_PRESENT**（项目为 Python 技术栈）
**R8→R8-R1→R8-R2 修订**：R1-01~R1-13（治理设计修订，已在 R8-R1 完成）+ R2-01~R2-11（缺陷定点修复）
**R7 / R8 / R8-R1 原始文件**：全部保留，不覆盖

---

## §零 R1-01～R1-13 统一编号映射表（四份文件共用）

| R1 编号 | 修订主题 | 核心变更 | 原始缺陷来源 | 涉及章节 |
|---|---|---|---|---|
| R1-01 | Gate 命名空间分离 | GATE-0~6（授权门禁）+ REVIEW-CHECK-0~4（文档审查）两套命名空间 | 原始 R8 混用 Gate-0~4 表示审查和授权 | §七 + Final Report §九 |
| R1-02 | A 层允许项精确化为 4 项 | Matrix §七 A 层精确列出 4 项 LIMITED 授权，修正 Final Report 原"6 项"错误 | Final Report 与 Matrix 计数不一致 | §七 |
| R1-03 | A 层 vs C 层迁移授权边界 | A 层完全禁止 Alembic 操作，C-(a)/(b)/(c) 三层独立授权 | 原边界模糊，A 层批准不自动授予 C 层权限 | §七 + §五.3 |
| R1-04 | EV-EXT-07 SQL 三查询补全 | pg_extension + pg_available_extensions + pg_available_extension_versions | 原仅用 pg_extension，缺 trusted/superuser 字段 | §三 |
| R1-05 | EV-EXT-07 A/B 两证据维度 | A 生产扩展核验 + B bootstrap superuser 路径，B 不能替代 A | 原单一维度可能误导 | §三 |
| R1-06 | Threat Model 风险评级引原始行号 | TH-04/06/07/08/10/15 均引 STAGE_17...THREAT_MODEL.md L60~L185 | 原仅引 R6 Worker E2E，非原始 Threat Model | §四 |
| R1-07 | DG 统计口径 | 按 DG 编号统计 = 15 项；DG-01-PHASE-3 NOT_STARTED 不单独计入 | 4+7+2+1+1+1=16 相加 vs 声称 15 | §二 |
| R1-08 | FC-15 三层独立授权/执行/验收 | (a)脚本设计 / (b)dev执行 / (c)生产执行，每层独立授权 | 原未明确三层分离 | §五.3 |
| R1-09 | DG-01 E 层独立授权条件 | PHASE-1 关闭 + PHASE-2 关闭 + E 层独立书面授权 | 原 E 层条件不完整 | §二 |
| R1-10 | P0_A3_LIMITED vs FULL 状态拆分 | P0_A3_LIMITED_NOT_AUTHORIZED / P0_A3_FULL_NOT_AUTHORIZED | 原 P0_A3_NOT_AUTHORIZED 模糊两层 | §九 |
| R1-11 | 未关闭问题精确计数 | 23 = EX(8) + ISSUE(6) + 后续验证(9) | 原 R8 声称 22 但计数 23 | §八 + Final Report §四 |
| R1-12 | 禁止操作按原始任务书 §二 核实 | 14 项逐项核实，NOT_VERIFIED 标记 | 原 R8 自行扩展到 20 项 | Final Report §二 |
| R1-13 | 三份文件权威范围明确化 | Matrix=状态 / Changelog=修订 / Final=执行记录 | 原三份均声称"唯一可信来源" | 各文件末尾 |

**四份文件必须使用完全相同的此映射表。**

---

## §一 FC-1～FC-21 完整矩阵（含分类规则）

### 分类规则定义

| 分类 | 规则 | 含义 |
|---|---|---|
| **A. 满足** | 设计完整 + 无外部审批依赖 + 无 UNKNOWN | 可直接进入实施准备 |
| **B. 部分满足/设计缺口** | 有核心设计方向 + 具体技术细节需补充 + 无外部审批/业务决策依赖 | 需补充技术设计文档（CONDITIONAL 阻塞）|
| **C. 未满足/未授权** | 需外部审批 (SO/DBA/DBO/OPS) OR 需业务决策 OR 无设计 | 外部阻塞 |

### FC 完整矩阵

| FC | 定义 | 当前状态 | 分类 | 阻塞等级 | 关闭条件 / 依赖 | 证据来源 |
|---|---|---|---|---|---|---|
| FC-1 | Ed25519 非对称签名 | ✅ 设计完整 | **A 满足** | — | — | SYS_ID_DESIGN L120~L145 |
| FC-2 | 凭证字段和签名规范 | ✅ 设计完整 | **A 满足** | — | RFC 8785 + 21 canonical_fields | FINAL_DESIGN_REVIEW_R6 |
| FC-3 | Scope 默认拒绝 | ✅ 设计完整 | **A 满足** | — | ScopeGrant None → fail-closed | SYS_ID_DESIGN L80~L95 |
| FC-4 | Operation 三交集 | ✅ 设计完整 | **A 满足** | — | cred_ops ∩ requested ∩ worker_ops | SYS_ID_DESIGN L100~L115 |
| FC-5 | 8 状态状态机 | ✅ 设计完整 | **A 满足** | — | 完整转换表 | SYS_ID_DESIGN L200~L240 |
| FC-6 | Nonce + 重放防护 | ⚠️ Nonce recovery Redis gap | **B 设计缺口** | CONDITIONAL | DG-04 Redis 丢失恢复方案 | SYS_ID_DESIGN L150~L165（缺口：持久化策略）|
| FC-7 | Fencing token | ⚠️ Fencing 下游 Pipeline 接口 gap | **B 设计缺口** | HARD | DG-07 下游接口设计 | SYS_ID_DESIGN L170~L185（核心 fencing_version 有设计，下游接口缺）|
| FC-8 | 密钥架构 | ❌ 待 SO 批准 B 或 C | **C 未授权** | HARD | SO 正式批准密钥架构方案 | R6_SECURITY_STATUS P0-A.3 |
| FC-9 | 审计模型 | ⚠️ 审计 DB 模型 gap | **C 未满足** | CONDITIONAL | DG-10 + DB 审计表授权 | SYS_ID_DESIGN L250~L265（核心概念有，DB 表结构缺）|
| FC-10 | DESIGN_GAP 清单完整 | ✅ 15 项完整 | **A 满足** | — | — | R6_AUTH_STATUS_MATRIX |
| FC-11 | Pipeline 业务幂等 | ❌ UNKNOWN | **C 未满足** | HARD | DG-01-PHASE-1→2→3（三阶段全部关闭）| R6_PIPELINE_AUDIT §四 |
| FC-12 | 原子领取事务细节 | ⚠️ Isolation level / locks gap | **B 设计缺口** | HARD | DG-02 claim SQL 技术细节 | SYS_ID_DESIGN L300~L320（核心概念有，SQL 细节缺）|
| FC-13 | 五类任务业务需求 | ❌ UNKNOWN | **C 未满足** | HARD | D-KNOWLEDGE~GROWTH 业务签署 | R6_BIZ_REQUIREMENTS §三 |
| FC-14 | 密钥方案审批 | ❌ 待 SO 批准 | **C 未授权** | HARD | SO 密钥方案 B 或 C 正式批准 | R6_SECURITY_STATUS P0-A.3 |
| FC-15 | DB 迁移授权 | ❌ 三层均未获独立授权 | **C 未授权** | HARD | 三层独立授权（§五.3 详细定义）| R6_SECURITY_STATUS P0-A.3 |
| FC-16 | Canonical Serialization | ✅ RFC 8785 完整 | **A 满足** | — | — | FINAL_DESIGN_REVIEW_R6 |
| FC-17 | ScopeGrant 结构化 | ✅ model + fail-closed 完整 | **A 满足** | — | — | SYS_ID_DESIGN L80~L95 |
| FC-18 | fencing_version 单调递增 | ✅ 设计完整 | **A 满足** | CONDITIONAL | claim SQL 细节 | SYS_ID_DESIGN L170~L185 |
| FC-19 | Pipeline 下游 fencing 接口 | ❌ DESIGN_GAP | **C 未满足** | HARD | DG-07 + BIZ-03 业务决策 | R6_DESIGN_GAP_MATRIX L40~L55 |
| FC-20 | 密钥生命周期 | ❌ 依赖 SO 批准 | **C 未授权** | CONDITIONAL | DG-15 + SO 密钥生命周期审批 | R6_DESIGN_GAP_MATRIX L60~L70 |
| FC-21 | Redis ↔ DB Outbox | ❌ 方向 gap | **B 设计缺口** | CONDITIONAL | DG-03（ISSUE-05 Outbox 方向确定）| R6_DESIGN_GAP_MATRIX L75~L85 |

### FC 统计（R2-02 校正后）

| 分类 | 数量 | FC 编号 |
|---|---|---|
| A. 满足 | **9** | FC-1, FC-2, FC-3, FC-4, FC-5, FC-10, FC-16, FC-17, FC-18 |
| B. 部分满足/设计缺口 | **4** | FC-6, FC-7, FC-12, FC-21 |
| C. 未满足/未授权 | **8** | FC-8, FC-9, FC-11, FC-13, FC-14, FC-15, FC-19, FC-20 |
| **合计** | **21** | 全部覆盖 |

---

## §二 DG-01～DG-15 完整矩阵

### DG-01 三阶段拆分（R1-09 校正）

| 阶段 | 内容 | 当前状态 | 关闭条件 | 依赖 | 阻塞 |
|---|---|---|---|---|---|
| PHASE-1 | 业务决策确认：P-IDEM-01~08 | BUSINESS_CONFIRMATION_REQUIRED | 8 项业务决策签署 | BIZ-01 | HARD |
| PHASE-2 | 技术设计审批 | DESIGN_REQUIRED | 技术设计文档 + 架构师审批 | PHASE-1 | HARD |
| PHASE-3 | 代码实施 + 测试验收 | NOT_STARTED | 实施完成 + 单元/集成/E2E | PHASE-1 + PHASE-2 | HARD |

**E 层授权条件（R1-09）**：必须同时满足 PHASE-1 关闭 + PHASE-2 关闭 + **E 层独立书面实施授权**。E 层授权 ≠ PHASE-3 已完成。DG-01 总状态在 PHASE-3 完成前不得标记 CLOSED。

### DG-02 依赖五层次（R2-04 校正）

不得笼统写成 DG-02 无前置依赖。必须拆分：

| 依赖层次 | 含义 | 状态 | 证据来源 |
|---|---|---|---|
| (1) 设计启动依赖 | EV-EXT-06A identity policy 存在 | EV-EXT-06A = NOT_AUTHORIZED | R8-R1 Matrix §三 |
| (2) 设计完成依赖 | DB-01 + DB-02 + DB-03 + DB-04 扩展可用性事实 | 全部 NOT_AUTHORIZED | §五.3 |
| (3) DDL 评审依赖 | DG-14 DDL 规范文档完成 | NOT_STARTED | §二 DG-14 |
| (4) 真实账号创建依赖 | DB-05a → DB-05b → DB-05c 三层迁移授权链 | 全部 NOT_AUTHORIZED | §五.3 + §七 C 层 |
| (5) 实际执行依赖 | DB-05c 完整签署（DBA + DBO + Project Lead + 备份 + 回滚 + 窗口 + 实例确认） | NOT_AUTHORIZED | §五.3 DB-05c |

**EV-EXT-06A "无依赖"精确定义**（R2-04 + R1-13）：**仅指策略签署不依赖真实迁移账号创建流程**，不是"没有任何设计依赖"。仍然需要 SO+DBO 签署正式批准。

### DG-03～DG-15 统计（R1-07 校正后，按 DG 编号统计）

| DG | 内容 | 当前状态 | 依赖 | 阻塞 |
|---|---|---|---|---|
| DG-03 | Redis ↔ DB Outbox 方向 | DESIGN_REQUIRED | FC-21 | CONDITIONAL |
| DG-04 | Nonce recovery 设计 | DESIGN_REQUIRED | FC-6 | CONDITIONAL |
| DG-05 | Token 格式设计 | NOT_STARTED | FC-1 | CONDITIONAL |
| DG-06 | 非对称签名验证链 | NOT_STARTED | FC-8 | HARD |
| DG-07 | Fencing token 下游接口 | NOT_STARTED | FC-7, FC-19 | HARD |
| DG-08 | 撤销链 | NOT_STARTED | FC-3 | CONDITIONAL |
| DG-09 | 审计模型 | NOT_STARTED | FC-9 | CONDITIONAL |
| DG-10 | Audit DB 模型 | NOT_STARTED | FC-9, DB 授权 | HARD |
| DG-11 | 密钥架构 | NOT_STARTED | FC-8, FC-14 | HARD |
| DG-12 | Migration 设计 | NOT_STARTED | FC-15, EV-EXT-06A | HARD |
| DG-13 | Claim SQL 原子领取 | NOT_STARTED | FC-12 | HARD |
| DG-14 | DDL 规范 | NOT_STARTED | FC-15, DG-02 | HARD |
| DG-15 | 密钥生命周期技术设计 | NOT_STARTED | FC-20 | CONDITIONAL |

**DG 统计（R2-02）**：DG-01~DG-15 = 15 个独立编号。DG-01-PHASE-3 = NOT_STARTED（子状态，不单独计入 DG 编号）。DG-01 的 3 个阶段是子状态而非独立 DG 项。

---

## §三 EV-EXT-01～EV-EXT-07 完整矩阵（R1-04 + R1-05 + R2-13 校正）

| ID | 内容 | 当前状态 | 阻塞等级 | 依赖 | 证据来源 |
|---|---|---|---|---|---|
| EV-EXT-01 | 实例库存清单 | ❌ NOT_PROVIDED | HARD | OPS 提供 | R6_EVIDENCE_STATUS |
| EV-EXT-02 | 网络拓扑 | ❌ NOT_PROVIDED | HARD | OPS 提供 | R6_EVIDENCE_STATUS |
| EV-EXT-03 | 配置覆盖链 | ❌ NOT_PROVIDED | HARD | OPS 提供 | R6_EVIDENCE_STATUS |
| EV-EXT-04 | Secret 存储现状 | ❌ NOT_PROVIDED | HARD | OPS + DBO | R6_EVIDENCE_STATUS |
| EV-EXT-05 | 密码轮换现状 | ❌ NOT_PROVIDED | HARD | OPS + DBO | R6_EVIDENCE_STATUS |
| EV-EXT-06A | Identity separation policy（POLICY）| ❌ NOT_AUTHORIZED | HARD | SO + DBO 签署 | Phase 3D 外部证据报告 |
| EV-EXT-06B | 真实账号创建（IMPLEMENTATION）| ❌ NOT_STARTED | HARD | DB-01 + DB-03 + DB-04 + EV-EXT-06A | Phase 3D 外部证据报告 |
| EV-EXT-07 | PostgreSQL 扩展事实 | ❌ NOT_VERIFIED | CONDITIONAL | A + B 两证据维度 | R1-04 SQL 草案 |

### EV-EXT-07 SQL 查询设计（R1-04 校正，三查询）

**以下为查询设计草案，不是已执行事实。**

```sql
-- (A) 已安装扩展事实（生产数据库核验）
SELECT
    extname,
    extversion,
    extowner::regrole AS owner
FROM pg_extension
WHERE extname IN ('vector', 'uuid-ossp');

-- (B) 可用扩展版本和默认值
SELECT
    name,
    default_version,
    installed_version
FROM pg_available_extensions
WHERE name IN ('vector', 'uuid-ossp');

-- (C) 每个版本的 trusted / superuser 属性
SELECT
    name,
    version,
    superuser,
    trusted
FROM pg_available_extension_versions
WHERE name IN ('vector', 'uuid-ossp');
```

### EV-EXT-07 两证据维度（R1-05 校正）

| 维度 | 含义 | 状态 | 不可互代说明 |
|---|---|---|---|
| **A. 生产数据库扩展事实核验** | 真实生产 PostgreSQL 中 vector / uuid-ossp 扩展的安装、版本和 Owner | **NOT_VERIFIED** | 必须独立授权后执行查询 |
| **B. bootstrap superuser 迁移路径可行性** | 若生产 PostgreSQL 缺失 vector 扩展，superuser 授权创建扩展的可行性 | **NOT_VERIFIED** | B 只能证明"如果缺失怎么办"，不能替代 A 证明"实际存在" |

**B CANNOT substitute A。** 真实生产核验仍然需要独立授权。

### EV-EXT-06A / 06B 精确定义（R2-13 保留）

- **EV-EXT-06A（POLICY）**：SO+DBO 书面策略决定 — identity separation / Owner / DEFAULT PRIVILEGES。**无真实迁移账号创建依赖**（但仍需 SO+DBO 签署）。
- **EV-EXT-06B（IMPLEMENTATION）**：真实环境证据 + 独立账号创建。依赖 DB-01 + DB-03 + DB-04 + EV-EXT-06A。
- 此拆分消除了原循环依赖 DB-02 → EV-EXT-06 → DB-01~04。

---

## §四 Threat Model 六项风险完整证据（R2-05 校正，11 字段）

逐项引 **STAGE_17_T4_P3_PRODUCTION_READINESS_P0A2_THREAT_MODEL.md** 原始文件行号。

### TH-04：伪造 brand_id 执行其他品牌任务

| 字段 | 内容 |
|---|---|
| (1) 原始威胁场景 | 攻击者知道 entity_id，伪造其他 brand_id |
| (2) 原始文件路径和行号 | STAGE_17...THREAT_MODEL.md **L60~L69** |
| (3) 可能性 | Low（源码级防护存在） |
| (4) 影响 | Low（Worker 实体归属检查生效） |
| (5) 固有风险 | Low |
| (6) 已有控制措施 | Worker L277 `entity.brand_id != expected → fail` |
| (7) 残余风险 | Low |
| (8) Low 评级原始依据 | L68: "风险等级 \| Low（源码级防护存在）" |
| (9) 源码事实及路径 | queue.py L277 `entity.brand_id != expected → fail` |
| (10) 实际验证状态 | **NOT_VERIFIED** |
| (11) 未验证原因 | PostgreSQL 密码未知，GrowthRetest 表空，Worker 未真实执行 |

### TH-06：任务入队后实体归属发生变化

| 字段 | 内容 |
|---|---|
| (1) 原始威胁场景 | 实体入队后被迁移到其他 brand |
| (2) 原始文件路径和行号 | STAGE_17...THREAT_MODEL.md **L82~L91** |
| (3) 可能性 | Low（源码级防护存在） |
| (4) 影响 | Low（Worker 重新 SessionLocal() 读 entity） |
| (5) 固有风险 | Low |
| (6) 已有控制措施 | Worker 重新查询 entity → entity.brand_id != expected → fail |
| (7) 残余风险 | Low |
| (8) Low 评级原始依据 | L90: "风险等级 \| Low（源码防护存在）" |
| (9) 源码事实及路径 | queue.py L314/L352/L388/L424/L460 `db.get(Entity, entity_id)` → L277 比较 |
| (10) 实际验证状态 | **NOT_VERIFIED** |
| (11) 未验证原因 | PostgreSQL 密码未知，Worker 未真实执行 |

### TH-07：用户权限撤销后 Worker 继续执行（user 源）

| 字段 | 内容 |
|---|---|
| (1) 原始威胁场景 | 用户入队后被撤销 brand 权限 |
| (2) 原始文件路径和行号 | STAGE_17...THREAT_MODEL.md **L93~L102** |
| (3) 可能性 | Low（源码级防护存在） |
| (4) 影响 | Low（ResolvedUser.load() 重新反查） |
| (5) 固有风险 | Low |
| (6) 已有控制措施 | Worker ResolvedUser.load() → can_access_brand() → 撤销后 fail-closed |
| (7) 残余风险 | Low |
| (8) Low 评级原始依据 | L101: "风险等级 \| Low（源码防护存在）" |
| (9) 源码事实及路径 | queue.py L286-295 调用 resolver.py L57-141 (resolver.py L141 can_access_brand) |
| (10) 实际验证状态 | **NOT_VERIFIED** |
| (11) 未验证原因 | ResolvedUser.load() 单元测试存在，但 Worker 内真实 DB 调用未执行 |

### TH-08：用户被禁用后 Worker 继续执行（user 源）

| 字段 | 内容 |
|---|---|
| (1) 原始威胁场景 | user.status != "active" |
| (2) 原始文件路径和行号 | STAGE_17...THREAT_MODEL.md **L104~L113** |
| (3) 可能性 | Low（源码级防护存在） |
| (4) 影响 | Low（resolver.py 检查 user.status） |
| (5) 固有风险 | Low |
| (6) 已有控制措施 | resolver.py L63 `user.status != "active" → fail` |
| (7) 残余风险 | Low |
| (8) Low 评级原始依据 | L112: "风险等级 \| Low（源码防护存在）" |
| (9) 源码事实及路径 | resolver.py L62-65 |
| (10) 实际验证状态 | **NOT_VERIFIED** |
| (11) 未验证原因 | 源码级可证，Worker 内真实 DB 调用未执行 |

### TH-10：历史 Redis 旧格式任务绕过新授权逻辑

| 字段 | 内容 |
|---|---|
| (1) 原始威胁场景 | Redis 存在 P0-A 之前入队的旧格式（str entity_id）任务 |
| (2) 原始文件路径和行号 | STAGE_17...THREAT_MODEL.md **L126~L136** |
| (3) 可能性 | Low（源码级防护存在）|
| (4) 影响 | Low（fail-closed 处理） |
| (5) 固有风险 | Low |
| (6) 已有控制措施 | `_validate_job_params` L234 `isinstance(str) → PermissionError → fail-closed` |
| (7) 残余风险 | Low（但 Redis 旧格式任务存在性 UNKNOWN） |
| (8) Low 评级原始依据 | L135: "风险等级 \| Low（源码防护存在）" |
| (9) 源码事实及路径 | queue.py L234-241 |
| (10) 实际验证状态 | **NOT_VERIFIED** |
| (11) 未验证原因 | fail-closed 逻辑源码级清晰，但未在真实 arq 执行；Redis 旧格式任务存在性 UNKNOWN |

### TH-15：多个系统任务并发执行时授权范围混淆

| 字段 | 内容 |
|---|---|
| (1) 原始威胁场景 | 多个 system 源任务并发执行时授权范围混淆 |
| (2) 原始文件路径和行号 | STAGE_17...THREAT_MODEL.md **L177~L185** |
| (3) 可能性 | Low（arq 设计 + 源码隔离） |
| (4) 影响 | Low（Worker 每个任务独立处理） |
| (5) 固有风险 | Low |
| (6) 已有控制措施 | arq Worker 每个任务独立处理，无共享 Python 全局状态 |
| (7) 残余风险 | Low |
| (8) Low 评级原始依据 | L184: "风险等级 \| Low（源码防护存在 + arq 设计）" |
| (9) 源码事实及路径 | Worker 函数参数 ctx + job_params 每次独立传入（arq 设计） |
| (10) 实际验证状态 | **NOT_VERIFIED** |
| (11) 未验证原因 | arq 进程未启动，并发隔离未真实观察 |

**风险评级与验证状态分离**：Low 评级 = 原始 Threat Model 文档中的风险判断；NOT_VERIFIED = Worker E2E 未真实执行，两个维度独立。

---

## §五 决策链子矩阵

### §五.1 BIZ-01～BIZ-03

| BIZ | 内容 | 当前状态 | 阻塞等级 | 依赖 | 证据来源 |
|---|---|---|---|---|---|
| BIZ-01 | D-KNOWLEDGE / D-GRAPH / D-RETENTION / D-COMPETE / D-GROWTH 系统身份需求 | ❌ NOT_PROVIDED | HARD | 业务负责人签署 | R6_BIZ_REQUIREMENTS |
| BIZ-02 | 业务范围边界 | ❌ NOT_PROVIDED | HARD | 业务负责人签署 | R6_BIZ_REQUIREMENTS |
| BIZ-03 | Pipeline 下游 fencing 接口业务范围 | ❌ NOT_PROVIDED | HARD | BIZ-01 + 业务负责人 | R6_DESIGN_GAP_MATRIX |

### §五.2 SEC-01～SEC-03

| SEC | 内容 | 当前状态 | 阻塞等级 | 依赖 | 证据来源 |
|---|---|---|---|---|---|
| SEC-01 | Ed25519 密钥方案 B 或 C 安全批准 | ❌ NOT_PROVIDED | HARD | SO 批准 | R6_SECURITY_STATUS P0-A.3 |
| SEC-02 | 密钥存储安全方案 | ❌ NOT_PROVIDED | HARD | SO + DBO | R6_SECURITY_STATUS |
| SEC-03 | 密钥轮换安全方案 | ❌ NOT_PROVIDED | HARD | SO + DBO | R6_SECURITY_STATUS |

### §五.3 DB-01～DB-06 + DB-05a/b/c（R1-03 + R1-08 三层独立）

| DB | 内容 | 当前状态 | 阻塞等级 | 依赖 | 证据来源 |
|---|---|---|---|---|---|
| DB-01 | PostgreSQL 实例存在性 | ❌ NOT_AUTHORIZED | HARD | EV-EXT-01 | R8-R1 §三 |
| DB-02 | 扩展可用性（vector + uuid-ossp） | ❌ NOT_AUTHORIZED | HARD | EV-EXT-07-A | R8-R1 §三 |
| DB-03 | Owner 可授权新账号 | ❌ NOT_AUTHORIZED | HARD | EV-EXT-06A | R8-R1 §三 |
| DB-04 | DEFAULT PRIVILEGES 可配置 | ❌ NOT_AUTHORIZED | HARD | EV-EXT-06A | R8-R1 §三 |
| DB-05a | **(a) Alembic 脚本设计授权** | ❌ NOT_AUTHORIZED | HARD | DBA + 架构师 + EV-EXT-06A + DG-02 + DG-14 | FC-15 三层 |
| DB-05b | **(b) dev/staging 隔离环境执行授权** | ❌ NOT_AUTHORIZED | HARD | DBA + DevOps + DB-06 + DB-05a | FC-15 三层 |
| DB-05c | **(c) 生产环境执行授权** | ❌ NOT_AUTHORIZED | HARD | **7 项独立签署**（见下） + DB-05b 验收通过 | FC-15 三层 |
| DB-06 | dev/staging 隔离环境可用性 | ❌ NOT_AUTHORIZED | HARD | DBA + DevOps | — |

#### DB-05c 七项独立签署（R2-07 校正）

| 签署条件 | 内容 | 状态 |
|---|---|---|
| ① 隔离环境迁移验证通过 | DB-05b 执行结果 | ❌ NOT_STARTED |
| ② 回滚验证通过 | 迁移脚本回滚测试 | ❌ NOT_STARTED |
| ③ 生产目标实例确认 | DBA 确认目标 PostgreSQL | ❌ NOT_AUTHORIZED |
| ④ 备份与恢复演练 | 生产备份验证 + 恢复演练 | ❌ NOT_AUTHORIZED |
| ⑤ DDL 审查 | DBA + 架构师 DDL review | ❌ NOT_AUTHORIZED |
| ⑥ 生产执行窗口 | DBA 确认维护窗口 | ❌ NOT_AUTHORIZED |
| ⑦ 正式签署 | DBA + DBO + Project Lead | ❌ NOT_AUTHORIZED |

**FC-15 三层授权/执行/验收分离（R2-07 详细定义）**：

| 层 | 授权状态 | 实际执行状态 | 执行结果 | 验收状态 | 证据位置 |
|---|---|---|---|---|---|
| C-(a) 脚本设计 | ❌ NOT_AUTHORIZED | ❌ NOT_STARTED | — | — | DB-05a 授权文件 |
| C-(b) dev 执行 | ❌ NOT_AUTHORIZED | ❌ NOT_STARTED | — | — | DB-05b 执行日志 |
| C-(c) 生产执行 | ❌ NOT_AUTHORIZED | ❌ NOT_STARTED | — | — | DB-05c 签署 + 执行日志 |

**关键约束**：C-(a) 授权 ≠ C-(b) 授权 ≠ C-(c) 授权。任何层级均不得自动继承其他层级授权。A 层完全不授予 Alembic migration 权限。

---

## §六 EX-01～EX-08 外部证据状态

| EX | 对应项 | 当前状态 | 阻塞等级 | 需要提供 | 责任人 |
|---|---|---|---|---|---|
| EX-01 | EV-EXT-01 实例清单 | ❌ NOT_PROVIDED | HARD | 生产 PostgreSQL 实例清单 | OPS |
| EX-02 | EV-EXT-02 网络拓扑 | ❌ NOT_PROVIDED | HARD | 生产网络拓扑图 | OPS |
| EX-03 | EV-EXT-03 配置覆盖链 | ❌ NOT_PROVIDED | HARD | 生产配置覆盖链 | OPS |
| EX-04 | EV-EXT-04 Secret 存储 | ❌ NOT_PROVIDED | HARD | 生产 Secret 存储现状 | OPS + DBO |
| EX-05 | EV-EXT-05 密码轮换 | ❌ NOT_PROVIDED | HARD | 生产密码轮换现状 | OPS + DBO |
| EX-06 | EV-EXT-06A Identity policy | ❌ NOT_PROVIDED | HARD | Identity separation 正式批准 | SO + DBO |
| EX-07 | SEC-01 Ed25519 安全批准 | ❌ NOT_PROVIDED | HARD | 密钥方案 B 或 C 安全批准 | SO |
| EX-08 | BIZ-01 业务需求 | ❌ NOT_PROVIDED | HARD | 五类任务 System Identity 需求 | 业务负责人 |

---

## §七 GATE-0～GATE-6 + A～G 七层授权矩阵（R1-01 + R1-03 + R2-03 + R2-08 校正）

### GATE 命名空间精确定义（R2-08）

| 命名 | 用途 | 语义 |
|---|---|---|
| **GATE-0～GATE-6** | **授权门禁** | 唯一用于 A～G 七层授权门禁 |
| **REVIEW-CHECK-0～REVIEW-CHECK-4** | **文档审查检查点** | 唯一用于 R8-R2 文档质量审查 |

**REVIEW-CHECK PASS ≠ GATE 授权 PASS。** 文档审查通过不代表任何授权门禁关闭。

### A～G 七层授权

| 层 | 授权类型 | 对应 Gate | 批准人 | 允许操作 | 明确禁止 | 当前状态 |
|---|---|---|---|---|---|---|
| **A** | LIMITED_IMPLEMENTATION | **GATE-0** | Project Lead | **精确 4 项**：(1) Worker credential 验证链单元测试 (2) Nonce/JTI claim 事务单元测试 (3) 签发服务公钥生成（非真实凭证）(4) DG-15 密钥生命周期技术设计文档 | 全部 Alembic migration 操作（create/modify/execute）| ❌ NOT_AUTHORIZED（GATE-0 关闭需授权条件满足后 Project Lead 正式批准，文档审查通过不触发授权）|
| **B** | LIMITED（密钥模块） | **GATE-3** | SO + Tech Lead | Ed25519 密钥模块开发 | 签发真实 System Identity 凭证 | ❌ NOT_AUTHORIZED |
| **C-(a)** | LIMITED（脚本设计） | **GATE-4** | DBA | Alembic 脚本设计 | 任何 DB 执行 | ❌ NOT_AUTHORIZED |
| **C-(b)** | LIMITED（隔离环境执行） | **GATE-4** | DBA + DevOps | dev/staging isolation 执行 | 生产执行 | ❌ NOT_AUTHORIZED |
| **C-(c)** | **FULL（生产执行）** | **GATE-4** | DBA + DBO + Project Lead | 生产 PostgreSQL 迁移执行 | — | ❌ NOT_AUTHORIZED |
| **D** | LIMITED（Worker credential） | **GATE-4** | Tech Lead | Worker credential 实施 | 签发生产凭证 | ❌ NOT_AUTHORIZED |
| **E** | LIMITED（Pipeline 幂等） | **GATE-2** | Tech + Business Lead | Pipeline 幂等实施 | — | ❌ NOT_AUTHORIZED（需同时满足 PHASE-1 关闭 + PHASE-2 关闭 + E 层独立书面授权）|
| **F** | LIMITED（Worker E2E） | **GATE-5** | QA + SO | Worker E2E 测试 | 生产执行 | ❌ NOT_AUTHORIZED |
| **G** | **FULL_IMPLEMENTATION_AUTHORIZATION** | **GATE-6** | Project Lead + SO + DBO | 全栈生产部署 | — | ❌ NOT_AUTHORIZED |

### GATE-0～GATE-6 状态

| Gate | 授权条件 | 当前状态 |
|---|---|---|
| GATE-0 | P0-A.3 A 层 LIMITED 实施授权 | ❌ NOT_CLOSED |
| GATE-1 | EV-EXT-01~06A 全部关闭 + EV-EXT-07-A 生产查询 | ❌ BLOCKED（EV-EXT-01~06A 全部未提供）|
| GATE-2 | BIZ-01 签署 + DG-01-PHASE-1 关闭 | ❌ BLOCKED（BIZ-01 未提供）|
| GATE-3 | SEC-01 SO 密钥方案批准 | ❌ BLOCKED（SEC-01 未提供）|
| GATE-4 | FC-15 + DB-01~06 + 三层独立授权 | ❌ BLOCKED（全部 NOT_AUTHORIZED）|
| GATE-5 | Worker E2E 测试授权 | ❌ BLOCKED（需 A/B/C/D/E/GATE-0~4 大部分关闭）|
| GATE-6 | FULL_IMPLEMENTATION_AUTHORIZATION | ❌ BLOCKED（全栈门禁未关闭）|

---

## §八 OPEN ISSUE-01～OPEN ISSUE-06（R1-11 保留）

| ISSUE | 描述 | 当前状态 | 分类 | 关闭条件 | 依赖 | 阻塞 |
|---|---|---|---|---|---|---|
| ISSUE-01 | Nonce key rotation 方案 | ❌ 未关闭 | DESIGN_GAP | 方案确定 + 批准 | FC-6 | CONDITIONAL |
| ISSUE-02 | Pipeline 状态机 DB 约束 | ❌ 未关闭 | DESIGN_GAP | SQL 方案 + 锁定策略 | FC-12 | HARD |
| ISSUE-03 | Claim lock 超时时幂等行为 | ❌ 未关闭 | DESIGN_GAP | 超时策略 + 重试上限 | FC-12 | HARD |
| ISSUE-04 | ScopeGrant revocation 链 | ❌ 未关闭 | DESIGN_GAP | 撤销通知 + 强制刷新 | FC-3 | CONDITIONAL |
| ISSUE-05 | Redis ↔ DB Outbox 方向 | ❌ 未关闭 | DESIGN_GAP | 方向确定 + 性能测试 | FC-21 | CONDITIONAL |
| ISSUE-06 | Worker 内 DB 连接超时处理 | ❌ 未关闭 | DESIGN_GAP | timeout + retry 策略 | SYS_ID_DESIGN | CONDITIONAL |

---

## §九 最终状态保护（R2-03 + R1-10 校正）

以下状态 **任何情况下不得因文档修订通过而改变**：

| 保护项 | 当前状态 | 改变条件 |
|---|---|---|
| SYSTEM_IDENTITY_NOT_ESTABLISHED | ✅ 保持 | GATE-6 FULL_IMPLEMENTATION_AUTHORIZATION 关闭 + 生产部署执行成功 |
| OAR_GATE_1_BLOCKED | ✅ 保持 | EV-EXT-01~06A 全部关闭 + EV-EXT-07-A 生产查询 |
| PRODUCTION_NOT_READY | ✅ 保持 | 全部 GATE 关闭 |
| **P0_A3_LIMITED_NOT_AUTHORIZED** | ✅ **保持** | GATE-0 授权条件全部满足（含 A 层 4 项范围确认）+ Project Lead **正式书面批准**。**文档审查通过（REVIEW-CHECK）不触发授权。** |
| **P0_A3_FULL_NOT_AUTHORIZED** | ✅ **保持** | GATE-6 FULL_IMPLEMENTATION_AUTHORIZATION 关闭 + 全栈门禁通过 |
| DESIGN_NOT_FROZEN | ✅ 保持 | 设计审查正式关闭 |
| TH-04 / TH-06 / TH-07 / TH-08 / TH-10 / TH-15 全部 NOT_VERIFIED | ✅ 保持 | Worker E2E 测试真实执行 + 全部通过 |
| FC-13 UNKNOWN | ✅ 保持 | D-KNOWLEDGE~GROWTH 业务签署 |
| FC-14 SECURITY_APPROVAL_REQUIRED | ✅ 保持 | SO 密钥方案 B 或 C 正式批准 |
| FC-15 DB_MIGRATION_AUTHORIZATION_NOT_GRANTED | ✅ 保持 | 三层独立授权全部获取 |

**LIMITED vs FULL 明确区分（R2-03）**：A 层 LIMITED 批准 ≠ G-FULL 授权 ≠ 生产部署授权。三层独立，不可互代。

---

## §十 未关闭问题完整清单（R2-09 校正，23 项口径 + 依赖映射）

### 原始分类口径

`23 = 后续跟踪记录数量，不代表 23 个互不重叠的独立缺陷。`

| 分类 | 数量 | 编号 | 说明 |
|---|---|---|---|
| EX 外部证据 | **8** | EX-01~EX-08 | OPS/SO/DBO/业务负责人需要提供 |
| ISSUE 设计问题 | **6** | ISSUE-01~ISSUE-06 | 技术设计缺口，可协助起草方案 |
| 后续验证/状态变更 | **9** | FC-13 / FC-14 / FC-15 + 6 项 TH Worker E2E | 部分依赖 EX 关闭后才能推进 |
| **合计** | **23** | | |

### 关键依赖映射（R2-09 新增）

| 项 | 依赖 EX | 依赖 ISSUE | 备注 |
|---|---|---|---|
| FC-13 | EX-08（BIZ-01）| — | 业务签署后才能关闭 |
| FC-14 | EX-07（SEC-01）| — | SO 批准密钥方案后才能关闭 |
| FC-15 | EX-06（EV-EXT-06A）+ EX-01~05 | ISSUE-02（claim SQL）| 三层授权均需先获得 EV-EXT 和 DB 证据 |
| TH-04/06/07/08/10/15 | FC-15-C(c) 生产 + Worker E2E | — | Worker E2E 需 Limited 授权后才能启动 |

---

**本文件为 P0-A.2-R8-R2 阶段唯一权威状态矩阵。**

修订记录见 `P0A2_R8_R2_DOCUMENT_CHANGELOG.md`，执行记录见 `P0A2_R8_R2_FINAL_REPORT.md`，交叉核验见 `P0A2_R8_R2_CROSS_DOCUMENT_AUDIT.md`。

三份文件权威域不重叠。原始 R7 / R8 / R8-R1 文件完整保留，不覆盖。
