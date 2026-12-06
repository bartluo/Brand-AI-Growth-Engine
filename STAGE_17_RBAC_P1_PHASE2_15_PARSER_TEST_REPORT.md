# STAGE 17 — RBAC P1 — Phase 2.15 Parser Test Report

| Git 四元组 | 值 |
|---|---|
| PREVIOUS_PHASE_HEAD | `3e774b2553d4d977890a54213256dff663476524` |
| AUDIT_HEAD | `3e774b2553d4d977890a54213256dff663476524` |
| SOURCE_INVESTIGATION_BASELINE | `3196152` |
| 本轮工作树 | 初始干净 → 修改 `generate_pairs.py` + 新建 `test_generate_pairs.py` + 新建 10 份 md |

---

## 0. 测试概览

**测试框架**: pytest 9.1.1 (Python 3.12.7)
**测试文件**: `test_generate_pairs.py`（根目录，与 `generate_pairs.py` 同层）
**测试总数**: 20
**执行结果**: **20/20 PASSED**
**执行时间**: ~0.06s
**隔离声明**: 本测试只 import `generate_pairs` 模块，不连接数据库、不调用业务 API、不修改 `backend/` 下任何文件。

---

## 1. 测试分类总览

| 分类 | 覆盖测试 | 数量 |
|---|---|---|
| 解析正确性 | T1, T2a/T2b/T2c, T3, T4a/T4b | 7 |
| 失败关闭 | T5, T6, T10, T13, T14 | 5 |
| 边界 / 去重 / 分类 | T7, T8, T9, T12, T15 | 5 |
| 确定性 | T1b | 1 |
| 交叉 / 业务事实 | T11, T16 | 2 |
| **合计** | | **20** |

---

## 2. 逐项执行记录

### 2.1 解析正确性组

| 编号 | 描述 | 实际执行 | 退出码 | 结果 |
|---|---|---|---|---|
| T1 | 真实 Register 正常解析（NODE_COUNT=14, PAIR=91, PARSER_ERROR=0） | `gp.run(SOURCE_FILE)` | 0 | ✅ PASSED |
| T1b | 确定性 — 同一输入两次 run 输出完全一致 | `gp.run` × 2 对比 stats + results | 0 | ✅ PASSED |
| T2a | `NODE_COUNT` 常量锁定为 14 | `assert gp.NODE_COUNT == 14` | 0 | ✅ PASSED |
| T2b | `EXPECTED_PAIR_COUNT` = C(14,2) = 91 | `assert gp.EXPECTED_PAIR_COUNT == 91` | 0 | ✅ PASSED |
| T2c | 91 对完整覆盖所有 C(14,2) 组合 | `combinations(sorted(NODES),2)` 全量断言 | 0 | ✅ PASSED |
| T3 | 每条 RELATED 的 node_a/node_b 同时出现于原文 excerpt | 遍历 `result["related"]` 逐对断言 | 0 | ✅ PASSED |
| T4a | 每条 PREREQUISITE 的 prerequisite ≠ dependent（无自环） | 遍历 `result["prereq"]` | 0 | ✅ PASSED |
| T4b | 真实 Register PREREQUISITE_COUNT == 4 | Register 阻塞链声明 4 条，精确断言 | 0 | ✅ PASSED |

### 2.2 失败关闭组

| 编号 | 描述 | 实际执行 | 退出码 | 结果 |
|---|---|---|---|---|
| T5 | Register 文件过短（2 行）应触发 `sys.exit(2)` | 临时文件 2 行 → `pytest.raises(SystemExit)` | **2** | ✅ PASSED |
| T6 | 关联矩阵含非法节点 FAKE-D99 → 触发 `sys.exit(11)` | 临时构造 Register + 非法节点 → 解析错误 | **11** | ✅ PASSED |
| T10 | Register 路径不存在 → `sys.exit(1)` | `/nonexistent/path/to/register.md` | **1** | ✅ PASSED |
| T13 | §三 关联矩阵整个缺失 → `sys.exit(13)` 或 14 | 构造仅含 §四 的 Register → RELATED 计数不足 | **13** | ✅ PASSED |
| T14 | §三 存在但无有效 RELATED → `sys.exit(13)` | APIKEY-D4 行关联列为 `—` → RELATED=0 | **13** | ✅ PASSED |

### 2.3 边界 / 去重 / 分类组

| 编号 | 描述 | 实际执行 | 退出码 | 结果 |
|---|---|---|---|---|
| T7 | RELATED 对去重 — 不出现重复 pair | 遍历 `result["related"]` 检查 `norm_pair` 不重复 | 0 | ✅ PASSED |
| T8 | 最终 91 对每对只有一个 relation_type（无双重分类） | 遍历 `result["results"]` 建 dict，key 不重复 | 0 | ✅ PASSED |
| T9 | D7 歧义检测 + UNCLASSIFIED 精确 9 组 + 每组都含 RBAC-D7 | 遍历 results 过滤 `UNCLASSIFIED_PENDING_CONFIRMATION` | 0 | ✅ PASSED |
| T12 | 所有 `source_line_start` ≤ Register 实际最大行数 | 读 `result["register_lines"]` 后逐对断言 | 0 | ✅ PASSED |
| T15 | 五类之和精确等于 91 | `PREREQUISITE + RELATED + JOINT + UNCLASSIFIED + NO_DECLARED == 91` | 0 | ✅ PASSED |

### 2.4 交叉 / 业务事实组

| 编号 | 描述 | 实际执行 | 退出码 | 结果 |
|---|---|---|---|---|
| T11 | 真实 Register 必须解析出 `RBAC-D7 → RBAC-D1` 这条 PREREQUISITE | 断言 `("RBAC-D7","RBAC-D1") in prereq_pairs` | 0 | ✅ PASSED |
| T16 | 真实 Register RELATED 精确 3 组 + APIKEY-D1↔APIKEY-D10、APIKEY-D9↔RBAC-D8 必须出现 | 过滤 `relation_type=="RELATED"` 后精确断言 | 0 | ✅ PASSED |

---

## 3. 临时 Register fixture 安全性说明

测试文件使用 `_make_temp_register(content: str) -> str` 工具函数：

```python
fd, path = tempfile.mkstemp(suffix=".md", prefix="regtest_")
os.write(fd, textwrap.dedent(content).encode("utf-8"))
os.close(fd)
```

**安全属性**：
1. 使用 `tempfile.mkstemp` 在系统临时目录创建**唯一命名**文件，不污染仓库。
2. 每个测试用例内部 `try/finally` 块显式 `os.unlink(path)` 清理，不留残留。
3. 临时文件**仅被传入 `gp.run(path)` 读取**，测试结束即删除。
4. 不写入任何项目目录，不备份原始 Register。

**与业务测试隔离声明**：
- `test_generate_pairs.py` 只验证**治理脚本的解析逻辑**，不触发 `backend/` 下任何 API、数据库迁移或权限检查。
- 业务测试（`backend/tests/` 下）与本文件物理位置不同、依赖不同、目标不同——二者严格独立。
- pytest 收集时本文件位于仓库根目录，与 `backend/pytest.ini` 配置的测试路径无重叠。

---

## 4. 退出码速查

| 退出码 | 触发条件 | 测试覆盖 |
|---|---|---|
| 1 | Register 文件不存在 | T10 ✅ |
| 2 | Register 过短（<10 行） | T5 ✅ |
| 11 | §三 关联矩阵解析错误（表格行问题、非法节点） | T6 ✅ |
| 12 | §四 阻塞链解析错误 | — 未单独造例，但代码路径存在 |
| 13 | RELATED 解析数 < 2 | T13, T14 ✅ |
| 14 | PREREQUISITE 解析数 < 1 | T13（允许 13/14 任一） |
| 15 | 解析到的节点不在 NODES_SET 内 | — |
| 20 | 15 项断言全部验证失败 | —（正常路径不触发） |

**注意**：Phase 2.15 失败关闭路径比 Phase 2.14 更严格——解析错误不降级为 `NO_DECLARED_RELATIONSHIP`，直接非零退出。

---

## 5. 与 Phase 2.14 测试的关键差异

| 维度 | Phase 2.14 | Phase 2.15 |
|---|---|---|
| 测试目标 | 含硬编码常量的脚本 | Register 自动解析器 |
| RELATED 来源 | `REGISTER_RELATED` 硬编码 tuple | `parse_related_from_matrix(lines)` |
| PREREQUISITE 来源 | `REGISTER_PREREQUISITE` 硬编码 tuple | `parse_prerequisite_from_tree(lines)` |
| D7 歧义来源 | `D7_AMBIGUOUS_NODES` 硬编码列表 | `detect_d7_ambiguity(lines)` 从 L63 检测 |
| 失败关闭覆盖 | 未覆盖 exit 11/13 | **显式覆盖 exit 1/2/11/13** |
| 断言数量 | N/A | **15 项全部 PASS** |

---

**执行声明**: 本报告由 pytest `test_generate_pairs.py -v` 实际执行结果驱动，20/20 全部 PASS。测试隔离于业务测试，临时 fixture 安全清理。

*报告生成时间：2026-12-06*
