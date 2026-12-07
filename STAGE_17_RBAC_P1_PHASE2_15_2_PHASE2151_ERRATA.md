# Phase 2.15.2 — Phase 2.15.1 Errata

**错误来源**：Phase 2.15.1（commit `eaa8716` 之前）  
**修正版本**：Phase 2.15.2（commit `eaa8716` 之后 — 本轮）  
**记录原则**：不删除 Phase 2.15.1 报告，本文件明确记录所有发现的错误

## 1. 树形父子关系错误

| Phase 2.15.1 错误 | Phase 2.15.2 正确 |
|---|---|
| `RBAC-D7 → APIKEY-D7` 被识别为直接父子 | `RBAC-D6 → APIKEY-D7` 才是直接父子 |
| 孙节点 `APIKEY-D7` 的父链解析错误 | continuation_cols 覆盖校验：D6 的 branch_col=2 必须出现在 APIKEY-D7 的 continuation_cols={2} 中 |

Phase 2.15.1 使用 `count('│') + 1` 推断层级，无法区分 `RBAC-D7`（L63 depth=0）与 `RBAC-D6`（L64 depth=1）哪个是 `APIKEY-D7`（L65 depth=2）的直接父节点。

## 2. 解析器结构验证缺失

Phase 2.15.1 没有以下验证：
- ❌ 多根节点检测
- ❌ 重复节点检测
- ❌ 父节点缺失检测
- ❌ continuation_cols 覆盖校验
- ❌ 非法层级跳跃检测
- ❌ 循环检测
- ❌ 断裂竖线检测
- ❌ 连接符位置检测
- ❌ 部分解析阻断

Phase 2.15.2 增加 14 条结构验证 + 失败关闭 exit 14。

## 3. 节点集合硬编码

Phase 2.15.1 使用静态 `NODES = ("RBAC-D1", ...)` 硬编码 14 节点。Register 新增节点时脚本仍报告 14/91。

Phase 2.15.2 改为动态提取：`extract_nodes(lines)` 从 Register L6 声明行 + §一/§二 决策表动态提取，节点增删均触发 exit 21。

## 4. T22/T23 测试范围不一致

| Phase 2.15.1 报告 | 实际执行 | Phase 2.15.2 处理 |
|---|---|---|
| T22 测试不同树形格式 | 只是换了 fixture 再跑一次真实 Register | 重写为 T24-T25 构造真正不同视觉格式 |
| T23 测试非法结构 | T23a 只删除 §三 / T23b 只删除 §四，没有真正测试非法连接符 | 重写为 T26-T31 构造真正非法树结构输入 |

## 5. 矩阵分组统计错误

| 指标 | Phase 2.15.1 错误 | Phase 2.15.2 正确 |
|---|---|---|
| RBAC 内部 | C(8,2) = 28 | 28 ✅ |
| APIKEY 内部 | C(6,2) = 15 | 15 ✅ |
| RBAC × APIKEY | **56** ✖ | **48** ✅ |
| 合计 | **99** ✖ | **91** ✅ |

Phase 2.15.1 把某些 UNCLASSIFIED RBAC-D7 对子误计入 cross 组导致多 8 对。

## 6. Git 四元组记录缺失

Phase 2.15.1 报告中：
- ❌ 未区分 BASELINE_HEAD vs LOCAL_HEAD vs REMOTE_MASTER_HEAD vs AUDIT_HEAD
- ❌ 未明确 WORKTREE_STATUS / COMMIT_STATUS / PUSH_STATUS
- ❌ 无法事后追溯当时真实 Git 状态

Phase 2.15.2 在 BASELINE_AUDIT.md 中明确记录所有 Git 状态。

## 7. 文件清单不完整 / 名称错误

Phase 2.15.1 某些报告：
- ❌ 计划创建的文件清单 ≠ 实际生成的文件清单
- ❌ 旧文件残留未清理（如 `_diag_fixture.py`、`_t.py`）
- ❌ 未检查文件是否真实存在

## 8. 其他小问题

| 问题 | 修正 |
|---|---|
| RELATED 表头跳过条件硬编码 `决策.*关联.*漏洞`（fixture 表头不含"漏洞"） | 改为 `_NODE_ID_RE.match(primary) is None` 跳过非节点编号行 |
| `/D1/D2` slash-prefixed bare numbers 范围展开正则不完整 | 增加 `re.sub(r"/D(\d+)", r"/APIKEY-D\1", line)` 预处理 |
| APIKEY-D10 未被提取（regex `\d` 不匹配 2 位数字） | `\d` → `\d+` |
| §一 §二 Markdown 表内 `**RBAC-D1**` bold cell 匹配用 `_NODE_ID_RE.match()` 失败 | 改为 `_NODE_ID_RE.search()` |

---

**重要**：本 Errata 不意味着 Phase 2.15.1 所有工作无效。以下部分仍然成立：
- Register 权威节点 14 个确认 ✅
- 91 对 C(14,2) 数学关系 ✅
- 13 份 Phase 2.15.1 治理文档（只读保留）✅
- Phase 2.15 引入的 resolve.py / rbac.py / dependencies.py / resource_guard.py 业务代码 ✅
- organization_all / I2 审计方向 ✅（Phase 2.15.2 只读复核确认相同结论）
