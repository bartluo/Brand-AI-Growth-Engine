# Stage 17 / RBAC P1 — Phase 2.15.3 Final Report
## Dynamic Node Integrity & Strict Tree Parser Verification

**报告日期**：2026-12-07
**基线 HEAD**：`614a843007e2d4466aca0e59fcd2edfee1e80d34`（master，未 commit / 未 push）
**改动范围**：仅 `generate_pairs.py`、`test_generate_pairs.py` 两个授权治理文件 + 14 份治理文档
**最终结论（枚举值，二选一）**：

```
GOVERNANCE_CORRECTION_COMPLETED_PENDING_BUSINESS_CONFIRMATION
```

---

## 第 1 节 执行范围与授权边界

本阶段执行规格 17 个 STEP，严格限定在离线治理工具：
- 仅修改 `generate_pairs.py`（+691/-514，1042 行）与 `test_generate_pairs.py`（+875/-135，1049 行）；
- backend/、数据库、路由、中间件、RBAC/API Key 业务实现、前端、生产配置、权威 Register 全部零改动；
- 未执行 `git reset --hard` / `clean` / 切分支 / commit / push；HEAD 全程保持 `614a843`；
- 仅运行 `python generate_pairs.py` 与 `python -m pytest -q test_generate_pairs.py`，未运行后端业务测试 / Migration / 生产操作。

## 第 2 节 Git 基线与工作区证据（九字段）

| 字段 | 值 |
|---|---|
| BASELINE_HEAD | `614a843007e2d4466aca0e59fcd2edfee1e80d34` |
| LOCAL_HEAD | 同上（无漂移） |
| REMOTE | `git@github.com:bartluo/Brand-AI-Growth-Engine.git` |
| BRANCH | master |
| WORKTREE（前） | clean |
| WORKTREE（后） | 2 个授权脚本 modified + 14 份新文档 untracked |
| COMMIT | NOT_COMMITTED |
| PUSH | NOT_PUSHED |
| TIMESTAMP | 2026-12-07 Asia/Shanghai |

终值 SHA256：
- generate_pairs.py = `CAB18F446D1656E40C92F5122785C345C2BF784AB4A5A36B8D671F1215C06B48`
- test_generate_pairs.py = `05BB0DEE7572CC07495DEE4006A3FD0A6624258AB47E878BA2317414918AADD4`
- Register（未改）= `C64D2ABC30CFB0844507097058D29917087F8B7AE1EC9189A5A7358D0F95E375`

## 第 3 节 P0 技术要求落实

1. **动态节点双向一致性**：取消静态 NODES，节点全部动态提取；声明侧/决策表侧先保留序列、序列级查重（T61/T62/T66/T67/T70），通过后才转集合；双向差集 8 证据字段在真实 Register 全空（U4），任一不一致即 exit 21 阻断（T32/T59-T69）。
2. **序列先于集合**：8 类重复/碰撞场景全部在 set 转换前拒绝，不靠去重掩盖。
3. **先语法后解析器、实际字符列、10 字段、完整祖先路径**：源码头部先立语法规范 G1-G6；逐字符列位置分析（非 count("│")）；每节点 10 字段记录（U5）；G3 逐列校验 MIDDLE 祖先路径，LAST 父列不延续。
4. **T43-T58 独立拒绝测试 + 错误码断言**：非法连接符 ┌/┐/┬ 各自独立（T43/44/45），拒绝类同时断言具体 code 与退出码，relations==[] 无部分解析。
5. **失败关闭**：NODE_EXTRACTION / PARSER / TREE_VALIDATION 任一非 VALID 即在矩阵前 SystemExit（21/12 等固定码），无部分矩阵（T58/T58b）。
6. **禁静态/硬编码**：无静态 NODES、无硬编码 14/91，N 与 C(N,2) 全动态（T63 15→105、T64 5→10、U3）。
7. **修复 T1-T42、新增 T43-T70**：70 个测试全绿，ID 映射在 TEST_COVERAGE_MATRIX 诚实记录。
8. **分类互斥 + 证据可追溯 + D7 待确认**：优先级 PREREQ>RELATED>UNCLASSIFIED>NO_DECLARED，每对带 source_line；D7 维持 AMBIGUOUS。
9. **backend 只读复核**：7 文件零改动，NOT_PROVEN / NOT_ENFORCED 维持。
10. **14 份文档 + 九节报告**：全部落盘，日期 2026-12-07，含 Git 九字段、SHA256、错误码可达性诚实记录。

## 第 4 节 测试执行证据

```
python -m pytest -q test_generate_pairs.py
→ 70 passed in 0.16s，EXIT_CODE=0，STDERR 空，COLLECTED=70 / PASSED=70 / FAILED=0
python generate_pairs.py
→ EXIT_CODE=0，A1-A21 全 ✅，14 节点 / 91 对 / 4 PREREQ / 2 RELATED / 10 UNCLASSIFIED / 75 NO_DECLARED
```
70 测试分布：真实 Register 断言 15、树/格式/矩阵 12、严格树语法 26（含 b 后缀与 T57 纯函数）、动态完整性 12、纯函数单测 5。

## 第 5 节 错误码可达性诚实记录

- 15 个错误码可由纯文本树自然到达，均有独立拒绝测试并断言 code + exit 12；
- CYCLIC_PARENT_RELATION 仅能由合成 parent_map 触发，经纯函数 `detect_parent_cycle` 的 T57 覆盖；
- PARENT_NOT_FOUND、INCONSISTENT_BRANCH_COLUMN_DEPTH 在「延续列驱动深度」模型下被 G2/G3 先行覆盖，无干净文本构造，保留为防御兜底并在文档 3/5/12 如实标注，**未伪造触发**。

## 第 6 节 修复的缺陷（Errata 摘要）

E-1 正则词边界（T68）、E-2 大小写归一碰撞（T70）、E-3 测试全局污染 + fixture 数据（T35）、E-4 循环检测可测性抽纯函数（T57）、E-5 不可达防御码诚实标注、E-6 T50b 对照树 LAST/MIDDLE 父语义修正。修复后正确输入产出与 Phase 2.15.2 完全守恒，非法输入拦截更严。

## 第 7 节 只读安全复核结论（业务状态不变）

| 状态量 | 值 | 依据 |
|---|---|---|
| ORGANIZATION_ALL_SECURITY_STATUS | NOT_PROVEN | 仅有角色级 403 门，无 RBAC-D1 决策门；D1 未签署 |
| I2_FAIL_CLOSED_STATUS | NOT_ENFORCED | 创建者可授予性上限校验缺失，creator AuthContext 未注入 |
| RBAC_D7_SCOPE | AMBIGUOUS_PENDING_CONFIRMATION | 业务未签署 |
| D7_BUSINESS_DECISION | NOT_SIGNED | — |
| IMPLEMENTATION_AUTHORIZATION | NOT_AUTHORIZED | 未获实现授权 |
| BUSINESS_TEST_EXECUTED | NO | 未运行后端业务测试 |

7 个 backend 文件 SHA256 见 ORGANIZATION_ALL 审计，工作区证明零改动。

## 第 8 节 A01-A22 验收对照

| 验收项 | 要求 | 证据 | 结果 |
|---|---|---|---|
| A01 | 无静态 NODES | 模块级空集合 + 动态提取 | PASS |
| A02 | 无硬编码 14/91 | C(N,2) 动态，U3/T63/T64 | PASS |
| A03 | 序列查重先于集合 | extract_nodes A→F 顺序 | PASS |
| A04 | 双向一致性阻断 | T32/T59/T60/T65 + U4 | PASS |
| A05 | 8 证据字段 | U4 全空差集 | PASS |
| A06 | 规范化碰撞拒绝 | T70 | PASS |
| A07 | 未知编号识别 | T68 | PASS |
| A08 | 失败关闭 exit 21 | T58b 及节点拒绝组 | PASS |
| A09 | 先语法后解析 | 源码语法规范 G1-G6 | PASS |
| A10 | 实际字符列非缩进假设 | U1、APIKEY-D7 bc=8 | PASS |
| A11 | 10 字段节点记录 | U5 | PASS |
| A12 | 完整祖先路径 G3 | T49/T50/T51/T50b | PASS |
| A13 | 非法连接符独立测试 | T43/T44/T45 | PASS |
| A14 | 拒绝类断言错误码 | 全部 _assert_*_blocked | PASS |
| A15 | 无部分矩阵 | T58 relations==[] | PASS |
| A16 | 多根/重复/未知独立码 | T53/T55/T33 | PASS |
| A17 | 循环可测 | T57 纯函数 | PASS |
| A18 | 真实 Register 14/91 守恒 | T1/T9 + 回归 | PASS |
| A19 | D7 错误方向不出现 | T5/T7/A20 | PASS |
| A20 | 分类互斥闭合 | T2c/A15，4+2+10+75=91 | PASS |
| A21 | backend 零改动 + 状态维持 | git status + 只读审计 | PASS |
| A22 | 文档齐全且哈希/状态一致 | 14 份 + 跨文档审计 PASS | PASS |

**A01-A22 全部 PASS。**

## 第 9 节 结论与边界

本阶段治理工具的结构性修复已完成并由 70 个真实执行的测试验证，正确输入产出与历史守恒、非法输入被严格失败关闭。但这**仅证明离线治理脚本与解析器正确**，不证明任何业务安全机制：

```
GOVERNANCE_CORRECTION_COMPLETED_PENDING_BUSINESS_CONFIRMATION
```

后续仍需（不在本阶段授权内）：业务方签署 RBAC-D1/D7 等决策、实施 I2 创建者可授予性 fail-closed、补后端业务测试（BUSINESS_TEST_EXECUTED 置 YES）。

**本报告提交后停止，等待工程负责人独立审查；不自动进入 Phase 2.16，不 commit、不 push。**
