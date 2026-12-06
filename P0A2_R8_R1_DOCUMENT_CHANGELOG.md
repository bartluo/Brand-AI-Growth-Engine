# P0A2_R8_R1_DOCUMENT_CHANGELOG.md

**阶段**：P0-A.2-R8-R1 Final Governance Document Defect Reconciliation
**日期**：2026-12-06
**修订目标**：R8 三份文件中 13 个治理缺陷定点校正
**R8 原始文件保留**：P0A2_R8_*.md 三份完整存在，不覆盖

---

## 一、R8→R8-R1 修订总览

| # | 原始缺陷 | 修订内容 | 证据 | 状态 | 影响文件 |
|---|---|---|---|---|---|
| R1-01 | Gate 命名混用 | **拆分两套命名**：GATE-0~6（授权门禁）+ REVIEW-CHECK-0~4（文档审查）| R8 FINAL_REPORT 同时用 "Gate-0~4" 和 "GATE-0~6" | ✅ 已修复 | Matrix §七 + Final Report Gate 验收 |
| R1-02 | A 层允许项数量矛盾 | **统一为 4 项**（Matrix §七权威口径）：(1) Worker credential 单元测试 (2) Nonce/JTI claim 单元测试 (3) 签发服务公钥生成（禁止真实凭证）(4) DG-15 密钥生命周期设计文档 | R8 Matrix §七 A 层列 4 项 vs R8 Final Report L57 "6 项允许 + 6 项禁止" | ✅ 已修复 | Matrix §七 + Final Report §二 R8-03 |
| R1-03 | A 层与 C 层迁移授权边界模糊 | **A 层明确禁止全部 Alembic 操作**（创建/修改/执行均禁止），只有 C-(a) 获批才授予脚本设计权限；C-(a) ≠ C-(b) ≠ C-(c) | R8 Matrix A 层禁止列表 "创建/执行任何 Alembic migration" 存在但 C 层允许迁移脚本设计 | ✅ 已修复 | Matrix §七 A + C 层 |
| R1-04 | EV-EXT-07 SQL 查询字段错误 | **更正为三个查询**：(A) pg_extension + extowner (B) pg_available_extensions + default_version (C) pg_available_extension_versions + trusted/superuser | R8 Matrix §三原查询仅覆盖 pg_extension，缺 available + trusted 属性 | ✅ 已修复 | Matrix §三 |
| R1-05 | EV-EXT-07 单一查询关闭 + B 替代 A | **拆为两个独立证据维度**：A（生产扩展事实核验）+ B（bootstrap superuser 路径可行性）。B 不能替代 A。 | R8 Matrix "适用证据 (a) 或 (b)" 暗示 (b) 可替代 (a) | ✅ 已修复 | Matrix §三 EV-EXT-07 维度 |
| R1-06 | TH 六项风险评级引用 R6 Worker E2E 而非原始 Threat Model | **逐项引用原始 Threat Model**（STAGE_17...THREAT_MODEL.md §二 L60~L185），每项标注：风险等级 + 原始依据 + 源码路径 + 证据位置行号 | R8 Matrix §四 仅引用 "R6_WORKER_E2E_ACCEPTANCE_PLAN" 而非原始 Threat Model | ✅ 已修复 | Matrix §四 完整核对 |
| R1-07 | DG 统计数字相加 4+7+2+1+1+1=16 但声称 15 | **明确统计口径**：按 DG 编号统计（DG-01~15 = 15 项），DG-01-PHASE-3 NOT_STARTED 是子状态不单独计入 | R8 Matrix §二 DG 状态统计表，DESIGN_REQUIRED=7 含 DG-01-PHASE-2 行，合并后总数 15 | ✅ 已修复 | Matrix §二 DG 统计 + Final Report |
| R1-08 | FC-15 三层授权依赖链不完整 | **补全三层依赖**：(a) DB-05a 依赖链 (b) DB-05b 依赖链 (c) DB-05c 依赖链（含 7 项独立签署）| R8 FC-15 依赖链 "EV-EXT-01~06A + DB-05" 模糊 | ✅ 已修复 | Matrix §五.3 + §五 FC-15 完整 |
| R1-09 | DG-01 E 层授权条件未明确 | **E 层必须同时满足**：(1) DG-01-PHASE-1 关闭（BIZ-02 签署）(2) DG-01-PHASE-2 关闭（技术设计审批）(3) E 层独立书面实施授权。PHASE-3 实施后 DG-01 才能标记 CLOSED | R8 E 层 "DG-01-PHASE-1 关闭 + DG-01-PHASE-2 关闭" 未明确 (3) 独立授权 | ✅ 已修复 | Matrix §七 E 层 + DG-01 |
| R1-10 | 最终状态保护 LIMITED vs FULL 合并 | **拆为两种未授权**：P0_A3_LIMITED_NOT_AUTHORIZED / P0_A3_FULL_NOT_AUTHORIZED | R8 FINAL_REPORT L149 仅 "P0_A3_NOT_AUTHORIZED" | ✅ 已修复 | Matrix §九 + Final Report §五 |
| R1-11 | Final Report "22 项未关闭" 列出 FC-13/14/15 三项但声明 2 个 | **重新计数**：EX-01~08 共 8 + ISSUE-01~06 共 6 + 后续验证（FC 状态变更 3 + Worker E2E 6）= **23 项**。R8 错误地重复计数 | R8 Final Report L100 "2 个 FC 状态变更，但列出 FC-13/14/15 三项" | ✅ 已修复 | Final Report §四 |
| R1-12 | 禁止操作声称 20 项但仅列出 13 项 | **按原始任务书 §二 逐条执行**：14 项禁止操作逐项核实（删除多余项、补充遗漏项），无法证实的标记 NOT_VERIFIED | R8 Final Report L27-45 仅 13 类 + 结论 "全部 20 项" | ✅ 已修复 | Final Report §一.2 |
| R1-13 | 三份文件争夺"唯一可信来源"表述 | **明确范围**：Matrix = 唯一权威状态矩阵；Changelog = 修订记录；Final Report = 阶段执行记录。三者各有独立权威域，不重叠 | R8 三份文件均声称 "唯一可信来源" | ✅ 已修复 | 三份文件标题/末尾声明 |

---

## 二、修订边界

| 边界 | 遵守 |
|---|---|
| R8 原始三份文件 | ✅ **保留不覆盖**（R8_*.md 存在且未修改）|
| R7 原始三份文件 | ✅ 保留不覆盖 |
| 原始 Threat Model 内容 | ✅ 未修改，仅引用原始风险等级 |
| 原始调查事实 | ✅ 未改变 |
| 生产/测试/DB model/migration/config/Secret | ✅ 未触碰 |
| Git HEAD | ✅ 保持 45b773ba |
| 禁止操作全部 | ✅ 执行命令 0 次 |

---

## 三、R7→R8→R8-R1 版本演进

| 维度 | R7 | R8 | R8-R1 |
|---|---|---|---|
| EV-EXT-06 | 循环依赖 | 6A/6B 两层拆分 | 6A "无依赖"定义精确化 |
| DG-01 | 一关循环 | 三阶段拆分 + E 层条件 | PHASE-3 NOT_STARTED 显式化 + E 层独立授权 |
| A 层 | 模糊"启动 P0-A.3" | LIMITED vs FULL | 允许项精确 4 项 + 禁止项完整 |
| C 层 | 单一授权 | 三层拆分 (a)/(b)/(c) | 每层依赖链完整 + 7 项签署 |
| TH 风险评级 | 引 R6 Worker E2E | 引 Threat Model 但未定位行号 | **逐项引 Threat Model L60~L185** |
| EV-EXT-07 SQL | 一个不完整查询 | 补 pg_extension + available | **三个查询完整** + A/B 维度分离 |
| DG 统计 | 16 项计数矛盾 | 15 项声明但 PHASE 混合 | **DG 编号 vs 阶段 双口径** |
| FC-15 | 单一条件 | 三层独立 | 每层依赖链完整 |
| Gate 命名 | 混用 | A~G + Gate-0~6 | **拆两套：GATE（授权）+ REVIEW-CHECK（审查）** |
| OPEN ISSUE | 5 字段 | 9 字段 | 未变（正确）|

---

**本文件为 R8-R1 修订记录的唯一可信来源。Matrix 为权威状态源，Changelog 追溯修订，Final Report 记录执行。**
