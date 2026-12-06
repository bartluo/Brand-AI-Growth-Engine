# Stage 17 / RBAC P1 / Phase 2.15.1 — Baseline Audit

---

## Git 四元组

| 锚点 | 值 |
|---|---|
| BASELINE_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855`（Phase 2.15 推送点） |
| AUDIT_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855` |
| LOCAL_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855`（未 commit） |
| REMOTE_MASTER_HEAD | 未知（本轮不推） |

---

## 1. 工作树状态

| 维度 | 值 | 说明 |
|---|---|---|
| COMMIT_STATUS | NOT_COMMITTED | 本轮尚未创建 commit |
| PUSH_STATUS | NOT_PUSHED | 本轮不推 remote |
| LOCAL_WORKTREE_STATUS | generate_pairs.py 已修改 | 缩进算法 box-drawing 语义修复 + `\d+` 正则修复 |
| LOCAL_WORKTREE_STATUS | test_generate_pairs.py 已修改 | 新增 box-drawing 层级测试 + 扩展测试至 23 项 |
| 业务源码 backend/ 下改动 | **零** | 本轮只修改根目录治理脚本和测试，不触碰业务代码 |

---

## 2. 修改文件清单

| # | 文件 | 变更类型 | 变更内容摘要 |
|---|---|---|---|
| 1 | `generate_pairs.py` | 修改 | 1. `_tree_indent()` → `_tree_level()` 基于 `│` 计数 +1；2. 正则 `\d` → `\d+` |
| 2 | `test_generate_pairs.py` | 修改 | 新增 T21-T27 box-drawing 测试，修复 T10/T23b fixture，删除无效断言 |

---

## 3. 未变更清单

| 维度 | 数量 | 说明 |
|---|---|---|
| `backend/` 下 .py 文件 | **0** | 只读审计，零改动 |
| Alembic Migration | **0** | 无 DB Schema 变更 |
| backend 业务测试 | **0** | 不涉及业务逻辑变更 |
| Phase 2.15 及以前治理文档 | **0** | 历史冻结，Phase 2.15.1 作为增量补充 |

---

## 4. Phase 2.15 → 2.15.1 变更摘要

| 维度 | Phase 2.15 | Phase 2.15.1 | 影响 |
|---|---|---|---|
| 缩进算法 | `len(line) - len(line.lstrip())` | `line.count('│') + 1`（当存在 ├─/└─ 时） | 恢复二级父子关系 |
| 节点正则 | `RBAC-D\d\|APIKEY-D\d` | `RBAC-D\d+\|APIKEY-D\d+` | 支持 D10 两位数 |
| PREREQUISITE | 4 条（D7→APIKEY-D7 方向错误） | 4 条（D6→APIKEY-D7 修正） | APIKEY-D7 父节点纠正 |
| RELATED | 3 条 | 2 条 | APIKEY-D7↔D6 被 PREREQUISITE 覆盖 |
| UNCLASSIFIED | 9 条 | 10 条 | D7↔APIKEY-D7 歧义纳入 |
| NO_DECLARED | 75 条 | 75 条 | 不变 |
| 测试数量 | 20 项 | 23 项 | 新增 box-drawing 验证 |

---

## 5. 固定治理状态（原样保留）

```
RBAC_D7_SCOPE=AMBIGUOUS_PENDING_CONFIRMATION
D7_BUSINESS_DECISION=NOT_SIGNED
ORGANIZATION_ALL_SECURITY_STATUS=NOT_PROVEN
I2_FAIL_CLOSED_STATUS=NOT_ENFORCED
IMPLEMENTATION_AUTHORIZATION=NOT_AUTHORIZED
```

---

**审计时间戳**: 2026-12-06
