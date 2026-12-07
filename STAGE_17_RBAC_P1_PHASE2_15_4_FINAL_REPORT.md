# Stage 17 / RBAC P1 — Phase 2.15.4 Final Report
## Strict Grammar Closure & Authority Register Status Reconciliation

**报告日期**：2026-12-07
**最终结论（枚举值，二选一）**：

```
GOVERNANCE_CORRECTION_COMPLETED_PENDING_AUTHORITY_APPROVAL
```

---

## 第 1 节 执行范围与边界

- 仅修改 `generate_pairs.py`（+176/-49）、`test_generate_pairs.py`（+287/-0），新增 16 份 Phase 2.15.4 文档；
- backend/、数据库、路由、中间件、权限解析器、前端、生产配置、Register 正文零改动；
- 未 commit / push / reset / clean / 切分支；未进入 Phase 2.16；
- 仅运行授权的两条治理命令。

## 第 2 节 Git 审计四元组

| 字段 | 值 |
|---|---|
| AUDIT_BASELINE_SHA | `614a843007e2d4466aca0e59fcd2edfee1e80d34` |
| EXECUTION_HEAD_SHA | `f7ea77dc070ee6a41d4811a31a611a5af7647ce5` |
| LOCAL_HEAD_SHA | `f7ea77dc070ee6a41d4811a31a611a5af7647ce5`（未产生新提交） |
| REMOTE_HEAD_SHA | `f7ea77dc070ee6a41d4811a31a611a5af7647ce5` |
| WORKTREE_STATUS | 执行前 clean；结束后 2 个授权脚本 modified + 16 份文档 untracked |
| INDEX_STATUS | 执行前 clean |
| UNCOMMITTED_CHANGES | 有（未提交治理改动） |
| REMOTE_SYNC_STATUS | 远端未变；本地有未提交改动 |

终值 SHA256：generate_pairs.py `2B251D59…3227`；test_generate_pairs.py `F3DDB4A2…6C2B`；Register `C64D2ABC…E375`。

## 第 3 节 任务一：严格语法闭合

| 漏洞 | 修复 | 代码 |
|---|---|---|
| V1 根节点无锚定 | `_NODE_ID_RE.match(content, lead_spaces)`；失败 ROOT_PREFIX_ILLEGAL | `_parse_tree_line_strict` ROOT 分支 |
| V2 连接线后任意文本 | 吞 `─+` 与空格后必须锚定命中，否则 NODE_ID_NOT_ANCHORED | CHILD 分支 |
| V3 盒绘字符有限列表 | `_is_structure_char` 按 U+2500–257F / 2580–259F / 25A0–25FF 完整识别 | 模块级 |
| V4 无完整行消费 | 标签区白名单结构字符 → TRAILING_STRUCTURE；非白名单 → ILLEGAL_BOX_CHAR | ROOT/CHILD 分支 |
| 语法先于实现 | TREE_GRAMMAR_SPEC.md 先定稿，实现服从 | 文档 2 |

## 第 4 节 任务二：测试

```
python -m pytest -q test_generate_pairs.py
→ 95 passed，exit 0，stderr 空，0.22s（2026-12-07 12:16:41 +08:00）
```
- 历史 T1-T70 + U1-U5 全部回归通过（70 项）；
- 新增 T71-T95 共 25 项，全部真实执行、精确断言错误码、拒绝时 relations==[]、run() exit 12；
- 合法对照 T94（中文标签）/ T95（多层祖先）精确断言深度、continuation、ancestor_path；
- 诚实标注：`NODE_ID_NOT_SEPARATED` 有代码分支但无独立夹具，未计入覆盖。

## 第 5 节 任务三：权威 Register 状态勘误

| 项 | 结论 |
|---|---|
| I-1 创建者可授予性 | `I1_SOURCE_ENFORCEMENT_STATUS = NOT_PROVEN` |
| I-2 organization_all D1 fail-closed | `I2_SOURCE_ENFORCEMENT_STATUS = NOT_ENFORCED` |
| Register 矛盾 | 已记录（§零 I-1/I-2 标注 ✅ 与源码事实不符） |
| 勘误提案 | 已完成（含原文、行号、前后差异、审批要求） |
| REGISTER 正文 | 未修改 |
| 业务决策 | 未更改，D7 仍 NOT_SIGNED |
| 附带发现 | Phase 2.15.3 文档记录的 backend SHA256 不可复现，本轮以实测为准 |

## 第 6 节 任务四：证据一致性

- 解析流程报告已按真实代码逐遍对应，并纠正 2.15.3 的"节点归属在第五遍"错误（实际在第一遍）；
- 所有执行记录含 COMMAND / TIMESTAMP / EXIT_CODE / COLLECTED / PASSED / FAILED / SKIPPED / STDOUT / STDERR / INPUT_SHA256，无 NOT_VERIFIED 项；
- 关系矩阵守恒：14 / 91 / 4 / 2 / 10 / 75 / 28·15·48，与历史一致；
- 输入非法时不生成矩阵（T43-T95 全部验证）。

## 第 7 节 验收标准 A-E

### A. 解析器
| 项 | 结果 |
|---|---|
| A01 根节点严格锚定 | PASS（T71/T72） |
| A02 子节点严格锚定 | PASS（T75-T78） |
| A03 连接线后无非法字符 | PASS（T75-T78/NODE_ID_NOT_ANCHORED） |
| A04 完整盒绘字符识别 | PASS（T79-T90） |
| A05 非法结构字符拒绝 | PASS（T79-T93） |
| A06 完整行消费 | PASS（T91/T92） |
| A07 祖先路径验证 | PASS（T49-T51/T95） |
| A08 非法输入失败关闭 | PASS（全部拒绝类 exit 12、relations==[]） |
| A09 合法中文标签接受 | PASS（T94） |
| A10 合法树语义不变 | PASS（真实 Register 91 对守恒） |

### B. 测试
| 项 | 结果 |
|---|---|
| B01 T1-T70 历史回归 | PASS（70/70） |
| B02 T71-T95 全部真实执行 | PASS（25/25） |
| B03 失败测试精确断言错误码 | PASS |
| B04 失败时无有效关系 | PASS |
| B05 测试报告与实际一致 | PASS |
| B06 无伪通过/永真/跳过伪装 | PASS（NODE_ID_NOT_SEPARATED 已诚实标注） |

### C. 数据完整性
| 项 | 结果 |
|---|---|
| C01 节点双向一致性 | PASS |
| C02 重复检测 | PASS |
| C03 未知节点拒绝 | PASS |
| C04 动态组合数 | PASS |
| C05 91 对守恒 | PASS |
| C06 关系互斥/唯一/可追溯 | PASS |

### D. 权威状态
| 项 | 结果 |
|---|---|
| D01 I-1 重新核实 | PASS |
| D02 I-2 重新核实 | PASS |
| D03 Register 矛盾明确记录 | PASS |
| D04 勘误提案完整 | PASS |
| D05 未经审批不改权威状态 | PASS |
| D06 D7 保持未签署 | PASS |
| D07 organization_all 保持 NOT_PROVEN | PASS |
| D08 I2 保持 NOT_ENFORCED | PASS |

### E. 治理
| 项 | 结果 |
|---|---|
| E01 16 份文档完整 | PASS |
| E02 文档与源码一致 | PASS |
| E03 Git 状态字段完整 | PASS |
| E04 无未授权业务源码修改 | PASS（git status 可证） |
| E05 无未授权提交与推送 | PASS |

**A01-E05 全部 PASS。**

## 第 8 节 边界与停止条件

- 本阶段只证明治理解析器严格化与源码事实暴露，不证明任何业务安全机制；
- 已停止：不进入 Phase 2.16，不修改 backend，不修改 Register 业务状态，不 commit / push；
- 等待工程负责人读取远程仓库进行独立审查。

## 第 9 节 结论

```
GOVERNANCE_CORRECTION_COMPLETED_PENDING_AUTHORITY_APPROVAL
```
