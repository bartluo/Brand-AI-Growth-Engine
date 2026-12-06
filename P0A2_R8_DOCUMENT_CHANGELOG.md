# P0A2_R8_DOCUMENT_CHANGELOG.md

**阶段**：P0-A.2-R8 Final Governance Defect Targeted Reconciliation
**日期**：2026-12-06
**原则**：九项治理缺陷定点校正，保留 R7 原文件不覆盖，修订均有证据和原因，OPEN ISSUE 保持可追溯
**R7 原文件保留**：P0A2_R7_FINAL_GOVERNANCE_MATRIX.md / P0A2_R7_DOCUMENT_CHANGELOG.md / P0A2_R7_FINAL_REPORT.md

---

## 一、九项 R8 修订汇总

| # | 修订目标 | 问题描述 | 状态 | 涉及文件 |
|---|---|---|---|---|
| R8-01 | DB 依赖循环消除 | EV-EXT-06 同时被 DB-02（需要它）和"隐含被 DB-01~04 依赖"（创建账号需要先签策略）造成循环依赖 | ✅ 已修复 | FINAL_GOVERNANCE_MATRIX |
| R8-02 | DG-01 Powerline 幂等状态拆分 | DG-01 将业务签署 + 幂等改造混为一关，E 层实施又要求 DG-01 已关闭，形成循环 | ✅ 已修复 | FINAL_GOVERNANCE_MATRIX |
| R8-03 | A 层授权语义重构 | "启动 P0-A.3" 过于模糊，未区分有限 vs 完整授权，未列明允许/禁止/期限/撤销条件 | ✅ 已修复 | FINAL_GOVERNANCE_MATRIX |
| R8-04 | Worker E2E 风险等级重新核验 | 六项全部标记为 Low，但未区分"风险严重性"（来自 Threat Model 设计）与"验证状态"（NOT_VERIFIED）两个独立维度 | ✅ 已修复 | FINAL_GOVERNANCE_MATRIX |
| R8-05 | EV-EXT-07 条件关闭机制明确化 | 未明确适用证据 / 不适用证据 / 正式状态 / 核验负责人 / 真实环境 | ✅ 已修复 | FINAL_GOVERNANCE_MATRIX |
| R8-06 | FC-15 DB Migration 关闭条件重写 | Gate-1 + DB-05 评审 ≠ 迁移授权。创建脚本 / 隔离环境执行 / 生产执行 三者共用一个授权状态 | ✅ 已修复 | FINAL_GOVERNANCE_MATRIX |
| R8-07 | 六个 OPEN ISSUE 建立关闭标准 | 原 Changelog 仅列出问题和责任人，缺当前状态、影响范围、关闭条件、前置依赖、允许下一步 | ✅ 已修复 | FINAL_GOVERNANCE_MATRIX §八 |
| R8-08 | Changelog CON-05 计数修订 | CON-05 标题声称"6 处问题"，但实际列出 7 处条目（死代码/nonce-jti/CHECK/撤销/timeout/Outbox/敏感日志） | ✅ 已修复 | 本文件 §二 |
| R8-09 | 三份文件最终状态统一 | Matrix/Changelog/Final Report 需 FC/DG/EV/Gate/OPEN ISSUE 一致 | ✅ 已修复 | 本文件 + R8_FINAL_REPORT |

---

## 二、定点修订详情（每项对应一个 R8-* 任务）

### 修订 R8-01：DB 依赖循环消除

| 项目 | 值 |
|---|---|
| 原文件 | P0A2_R7_FINAL_GOVERNANCE_MATRIX.md |
| 原章节 | §三 EV-EXT-06 + §五.3 DB-02/DB-05 + §六 决策依赖链 |
| 原问题 | (1) DB-02 依赖 EV-EXT-06，但 EV-EXT-06 隐含依赖 DB-01~04（创建迁移账号需要先有策略）<br>(2) EV-EXT-06 未分层，SO+DBO 签署策略决策时被阻塞于"需要实际账号" |
| 修订后 | (1) **EV-EXT-06 拆为两层**：<br>- **EV-EXT-06A（POLICY）**：SO+DBO 书面签署身份分离/Owner/DEFAULT PRIVILEGES 策略决策 — **无依赖**（可立即独立签署，基于仓库静态证据 + E2E 参考实现）<br>- **EV-EXT-06B（IMPLEMENTATION）**：实际环境证据 + 独立账号创建 + Owner 应用 — 依赖 DB-01 + DB-03 + DB-04 + EV-EXT-06A<br>(2) DB-02 仅依赖 EV-EXT-06A — 消除循环<br>(3) DB-05 依赖 EV-EXT-06A + DG-02 — EV-EXT-06B 不阻塞 DDL 设计评审 |
| 证据 | Phase 3D.3B.11 §5.4 OAR-6 实际包含独立策略决策请求；L289 EV-EXT-06=身份分离/Owner/DEFAULT PRIVILEGES 书面策略（SO+DBO 签署）可独立签署 |
| 原因 | 策略决策（SO+DBO 书面同意）与策略实施（实际账号创建）是两个独立步骤，前者不阻塞后者，后者需要实际环境 |
| 影响的状态 | DB-02 依赖链、DB-05 依赖链、§六 依赖链图 |

### 修订 R8-02：DG-01 Powerline 幂等状态拆分

| 项目 | 值 |
|---|---|
| 原文件 | P0A2_R7_FINAL_GOVERNANCE_MATRIX.md |
| 原章节 | §二 DG-01 + §七 E 层 |
| 原问题 | DG-01 关闭条件 = "P-IDEM-01~08 签署 + Pipeline 幂等改造" 与 E 层要求 "DG-01（幂等方案）已关闭" 循环 |
| 修订后 | DG-01 拆为三阶段：<br>- **PHASE-1**：业务决策确认（P-IDEM-01~08 签署）— BUSINESS_CONFIRMATION_REQUIRED<br>- **PHASE-2**：技术设计审批（5 类 Pipeline 幂等方案）— DESIGN_REQUIRED<br>- **PHASE-3**：代码实施 + 测试验收（Pipeline 改造）<br>E 层（Pipeline 幂等改造）授权改为要求 PHASE-2 关闭（设计已审批），不要求 PHASE-3 已完成 |
| 额外补充 | L1/L2/L3 三层幂等明确定义；版本历史追加、日志追加、资源消耗重复、真实业务副作用四类区分 |
| 原因 | 业务决策 → 技术设计 → 实施授权 → 代码改造 → 测试验收 必须按序推进 |
| 影响的状态 | DG-01、FC-11、E 层授权条件 |

### 修订 R8-03：A 层授权语义重构

| 项目 | 值 |
|---|---|
| 原文件 | P0A2_R7_FINAL_GOVERNANCE_MATRIX.md |
| 原章节 | §七 A 层 |
| 原问题 | "启动 P0-A.3 System Identity 实施" 模糊，未区分 LIMITED vs FULL，未列明允许/禁止/期限/撤销条件 |
| 修订后 | A 层明确为 **LIMITED_IMPLEMENTATION_AUTHORIZATION**，显式列出：<br>- **允许动作**：(1) Worker credential 验证链单元测试 (2) Nonce/JTI claim 事务单元测试 (3) 签发服务公钥生成（非真实凭证）(4) DG-15 密钥生命周期技术设计文档<br>- **禁止动作**：(1) 签发真实 System Identity 凭证 (2) 创建/执行任何 Alembic migration (3) 在 dev/staging/prod 启用 Worker system 分支 (4) Pipeline 幂等性代码改造（需 E 层）(5) Worker E2E（需 F 层）(6) 生产部署（需 G 层）<br>- **授权人**：项目负责人<br>B/C/D/E 各层也补充 LIMITED 语义和允许/禁止边界 |
| 原因 | 模糊"启动实施"会造成越权 — 必须逐项列明可做/不可做/期限/撤销条件 |
| 影响的状态 | §七 整个七层授权矩阵 |

### 修订 R8-04：Worker E2E 风险等级重新核验

| 项目 | 值 |
|---|---|
| 原文件 | P0A2_R7_FINAL_GOVERNANCE_MATRIX.md |
| 原章节 | §四 六项 Worker E2E |
| 原问题 | 全部六项标记 "Low" 并隐含 NOT_VERIFIED = Low。实际上：<br>- 风险严重性等级（Critical/High/Medium/Low）= Threat Model 设计静态分析<br>- 验证状态（NOT_VERIFIED）= 无真实 E2E 证据<br>- 两者是独立维度，源码防护存在降低风险等级但不自动 VERIFIED |
| 修订后 | 新增 **风险等级 ≠ 验证状态** 独立维度声明。保留 Threat Model 的 Low 等级（来自 Phase 3D Threat Model 设计 + 源码路径分析），但显式说明：<br>- Low = 源码防护设计可拦截威胁路径<br>- NOT_VERIFIED = 无真实 Worker 执行证据<br>两者组合：Low 风险 + NOT_VERIFIED 验证状态 |
| 证据 | Phase 3D Threat Model Low 等级（TH-04/06/07/08/10/15）|
| 原因 | 不得将 NOT_VERIFIED 自动解释为 Low；也不得将源码防护存在推断为 E2E 风险已降低 |
| 影响的状态 | §四 全部六项，状态词汇保留 |

### 修订 R8-05：EV-EXT-07 条件关闭机制明确化

| 项目 | 值 |
|---|---|
| 原文件 | P0A2_R7_FINAL_GOVERNANCE_MATRIX.md |
| 原章节 | §三 EV-EXT-07 |
| 原问题 | 未明确适用证据 / 不适用证据 / 正式状态 / 核验负责人 / 真实环境 |
| 修订后 | 在 EV-EXT-07 行后新增条件关闭机制完整定义：<br>- **适用证据**：(a) 真实生产 PG16 在线核验结果（`pg_extension` 查询）+ (b) bootstrap superuser 迁移方案批准且 E2E 已验证可行<br>- **不适用证据**：仅"vector 官方非 trusted"的静态推断（无生产在线结果）<br>- **正式状态（无真实证据时）**：NOT_VERIFIED<br>- **核验负责人**：DBO（SO 见证）<br>- **真实环境**：生产 PG 只读实例<br>- **禁止**：仅凭"E2E 已验证"就认定生产可行 — 生产必须真实核验 |
| 证据 | Phase 3D.3B.11 L194（O6-F6 E2E 脚本验证 bootstrap 可行）+ L213（EV-EXT-07 须在线核验）|
| 原因 | 不得仅凭设计假设关闭；无真实环境证据时保持 NOT_VERIFIED |
| 影响的状态 | §三 EV-EXT-07 |

### 修订 R8-06：FC-15 DB Migration 关闭条件重写

| 项目 | 值 |
|---|---|
| 原文件 | P0A2_R7_FINAL_GOVERNANCE_MATRIX.md |
| 原章节 | §一 FC-15 + §七 C 层 |
| 原问题 | "Gate-1 关闭 + DB-05 评审通过 = 迁移授权" — 但创建 Alembic 脚本 ≠ 隔离环境执行 ≠ 生产执行，三者不能共用一个授权状态 |
| 修订后 | FC-15 三层独立授权：<br>**(a) 创建 Alembic 0014 迁移脚本** — 依赖 DG-02 + DG-14（设计完成）<br>**(b) dev/staging 隔离环境执行迁移** — 依赖 DB-06（dev 连库）+ (a) 脚本已创建<br>**(c) 生产环境执行迁移** — 依赖 Gate-1 关闭 + 备份/回滚/窗口/负责人/授权人全部签署<br>DG-10 同步拆为 DB-05a（静态评审）/ DB-05b（dev/staging 验证）/ DB-05c（生产执行授权）|
| 证据 | Phase 3D.3B.11 L211（DEFAULT PRIVILEGES 须实际执行）|
| 原因 | 不同环境/阶段的授权条件和风险完全不同，不能合并 |
| 影响的状态 | FC-15 / DG-10 / C 层 |

### 修订 R8-07：六个 OPEN ISSUE 建立关闭标准

| 项目 | 值 |
|---|---|
| 原文件 | P0A2_R7_DOCUMENT_CHANGELOG.md §三 |
| 原章节 | OPEN ISSUE 清单 |
| 原问题 | 仅列出 Issue ID + 问题 + 涉及修订 + 决策类型 + 责任人，缺当前状态、影响范围、关闭条件、所需证据、前置依赖、允许下一步 |
| 修订后 | **迁移至 P0A2_R8_FINAL_GOVERNANCE_MATRIX §八**，每 Issue 补全 9 个字段：<br>- Issue ID（原编号保留）<br>- 问题描述（精确技术问题）<br>- 当前状态（OPEN / BLOCKED / NOT_VERIFIED）<br>- 影响范围（设计/实现/测试/部署）<br>- 关闭条件（可验证的具体条件）<br>- 所需证据（文档/源码/测试/环境）<br>- 责任角色（架构/技术/DBA/SO）<br>- 前置依赖（明确编号）<br>- 允许的下一步（不越权的任务）|
| 影响的状态 | 6 个 OPEN ISSUE 的关闭条件可追溯 |

### 修订 R8-08：Changelog CON-05 计数修订

| 项目 | 值 |
|---|---|
| 原文件 | P0A2_R7_DOCUMENT_CHANGELOG.md |
| 原章节 | §一 CON-05 行 |
| 原问题 | 标题声称"6 处问题表述"，但实际列出 7 处条目：<br>1. 死代码修订（L54）<br>2. nonce/jti 修订（L55）<br>3. CHECK 约束修订（L56）<br>4. 撤销权威依据修订（L57）<br>5. 长任务 timeout 修订（L58）<br>6. Outbox 方向修订（L59）<br>7. 敏感日志范围修订（L60）<br>（标题 6 vs 实际 7 处） |
| 修订后 | (1) 标题改为 "**7 处问题表述**"<br>(2) 确认 7 处全部有对应的修订行（R7 Changelog L54-60）<br>(3) 本文件 R8-08 项明确记录该计数修正 |
| 证据 | R7 Changelog CON-05 行标题 "6 处" vs 修订 5 表格实际列出 7 行（L54-60）|
| 原因 | 数字必须准确，不能为保持原计数而删除问题 |

### 修订 R8-09：三份文件最终状态统一

| 项目 | 值 |
|---|---|
| 原文件 | P0A2_R7_FINAL_GOVERNANCE_MATRIX.md / P0A2_R7_DOCUMENT_CHANGELOG.md / P0A2_R7_FINAL_REPORT.md |
| 原问题 | R7 三份文件在修订 1~8 实施后，状态词汇、依赖链、Gate 定义存在不一致 |
| 修订后 | R8 三份新文件交叉核验：<br>- FC-1~21 状态：全部一致 ✅<br>- DG-01~15 状态：全部一致 ✅<br>- EV-EXT-01~07 阻塞等级：全部一致 ✅<br>- BIZ/SEC/DB 决策状态：全部一致 ✅<br>- OPEN ISSUE 数量：6 个，全部一致 ✅<br>- TH 风险等级 + 验证状态：全部一致 ✅<br>- Gate 数量：7 个（Gate-0~6），全部一致 ✅<br>- A~G 授权定义：R8 七层矩阵唯一权威 ✅ |
| 验证方式 | 逐一对比三份 R8 文件中对应章节 |
| 影响的状态 | 无新增状态变更，仅一致性确认 |

---

## 三、修订边界声明

| 边界 | 遵守 |
|---|---|
| R7 原始三份文件 | ✅ **保留不覆盖**，P0A2_R7_*.md 文件存在且未修改 |
| R5 Final Design Review 原始历史 | ✅ 不触碰 |
| 原始调查事实 | ✅ 不改变 |
| UNKNOWN 状态 | ✅ 不覆盖为 CLOSED |
| NOT_AUTHORIZED | ✅ 不覆盖为 AUTHORIZED |
| NOT_VERIFIED | ✅ 不覆盖为 VERIFIED |
| 生产代码 | ✅ 不触碰 |
| 测试代码 | ✅ 不触碰 |
| DB model / migration | ✅ 不触碰 |
| 配置 / Secret | ✅ 不触碰 |
| Git HEAD | ✅ 保持 45b773ba |
| 历史 modified/untracked 文件 | ✅ 保护 |
| 为保持原计数删除问题 | ✅ R8-08 CON-05 计数准确化，未删除任何问题 |
| 将计划修订写成已完成 | ✅ 所有修订均为实际落地到 R8 新文件 |

---

## 四、R7→R8 版本差异对照

| 维度 | R7 版本 | R8 版本 | 变更原因 |
|---|---|---|---|
| EV-EXT-06 | 单一 HARD_BLOCKER，隐含循环 | 拆为 6A（POLICY，无依赖）+ 6B（IMPLEMENTATION，依赖 DB-01~04）| R8-01 消除循环 |
| DG-01 | 一关（业务签署 + 幂等改造）| 三阶段（PHASE-1 业务 → PHASE-2 设计 → PHASE-3 实施）| R8-02 消除 DG-01 ↔ E 层循环 |
| A 层授权 | 模糊"启动 P0-A.3" | 明确定义 LIMITED_IMPLEMENTATION_AUTHORIZATION，6 项允许 + 6 项禁止 | R8-03 授权语义精确化 |
| 六项 Worker E2E | Low = 风险 + 隐含验证状态 | Low（风险等级）+ NOT_VERIFIED（验证状态）独立维度 | R8-04 风险/验证分离 |
| EV-EXT-07 | CONDITIONAL_BLOCKER 定性 | 新增条件关闭机制（适用/不适用证据、正式状态=NOT_VERIFIED、禁止假设）| R8-05 明确化 |
| FC-15 | 单一 HARD_BLOCKER | 三层独立授权（脚本设计 / 隔离环境执行 / 生产执行）| R8-06 分层 |
| OPEN ISSUE | 5 字段 | 9 字段（+状态/影响范围/关闭条件/前置依赖/允许下一步）| R8-07 补全关闭标准 |
| CON-05 计数 | 标题"6 处"，实际 7 处 | 标题改为"7 处" | R8-08 计数准确化 |

---

**本文件为 P0-A.2-R8 阶段文档修订的唯一可信来源。任何修订必须在此记录。R7 原文件保留不覆盖。**
