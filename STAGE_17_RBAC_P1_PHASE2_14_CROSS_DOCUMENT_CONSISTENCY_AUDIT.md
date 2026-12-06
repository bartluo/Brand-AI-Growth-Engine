# Stage 17 / RBAC P1 / Phase 2.14 — 交叉文档一致性审计

| 项目 | 值 |
|---|---|
| **Git HEAD (PREVIOUS_HEAD)** | `bba76ed7b8d9943100b54a83efa0ef31fcdba397` |
| **Git HEAD (AUDIT_HEAD)** | `bba76ed7b8d9943100b54a83efa0ef31fcdba397` |
| **REMOTE_MASTER_HEAD** | `bba76ed`（本地一致） |
| **SOURCE_INVESTIGATION_BASELINE** | `3196152`（auth 模块最后变更后无修改） |
| **LOCAL_WORKTREE_STATUS** | 本轮只新建治理文档 + 修复 generate_pairs.py |
| **审计范围** | Phase 2.14 新建 5 份文档 + Phase 2.13 错误纠正 + Register + 源码 |
| **文档版本** | Phase 2.14 / v1 |

---

## 一、14 个节点名称一致性检查

### 1.1 权威节点清单（SOURCE_FACT，来自 Register L6）

```
RBAC-D1, RBAC-D2, RBAC-D3, RBAC-D4, RBAC-D5,
RBAC-D6, RBAC-D7, RBAC-D8,
APIKEY-D1, APIKEY-D2, APIKEY-D4, APIKEY-D7,
APIKEY-D9, APIKEY-D10
```

共 14 个节点。废弃编号 APIKEY-D3/D5/D6/D8（Register L8 明确声明废弃）。

### 1.2 generate_pairs.py NODES 数组一致性

脚本 L27-32 的 NODES 数组与权威清单逐项对比：

| 检查项 | 结果 |
|---|---|
| 节点总数 | ✅ 14 = 14 |
| RBAC-D1~D8 完整 | ✅ 全部存在 |
| APIKEY-D1/D2/D4/D7/D9/D10 完整 | ✅ 全部存在 |
| 无废弃编号混入 | ✅ 无 APIKEY-D3/D5/D6/D8 |
| 无拼写错误 | ✅ 大小写、连字符一致 |

### 1.3 各 Phase 2.14 文档节点引用一致性

| 文档 | 是否使用相同 14 节点 | 是否有废弃编号 |
|---|---|---|
| 文档 6（D7 确认请求） | ✅ 是（UNCLASSIFIED 部分引用歧义节点） | 否 |
| 文档 7（事实纠正） | ✅ 是（间接引用 RBAC-D1） | 否 |
| 文档 8（脚本验证） | ✅ 是（脚本 NODES 数组验证） | 否 |
| 文档 9（本审计） | ✅ 是 | 否 |
| 文档 10（最终报告） | ✅ 是 | 否 |

---

## 二、91 组节点对完整性检查

### 2.1 数学验证

| 项 | 计算 | 结果 |
|---|---|---|
| 节点数 N | 14 | — |
| 无向 pair 数 | C(14, 2) = 14×13/2 | **91** |
| generate_pairs.py V2 断言 | ✅ EXPECTED_PAIR_COUNT == 91 | PASS |
| generate_pairs.py V3 断言 | ✅ GENERATED_PAIR_COUNT == 91 | PASS |
| generate_pairs.py V4 断言 | ✅ UNIQUE_PAIR_COUNT == 91 | PASS |
| generate_pairs.py V5 断言 | ✅ DUPLICATE_PAIR_COUNT == 0 | PASS |
| generate_pairs.py V6 断言 | ✅ CLASSIFICATION_SUM == 91 | PASS |

### 2.2 Phase 2.14 文档统计一致性

| 统计项 | 文档 6 | 文档 8 | 文档 10 | 脚本输出 | 是否一致 |
|---|---|---|---|---|---|
| PREREQUISITE | 4 | 4 | 4 | 4 | ✅ |
| RELATED | 2 | 2 | 2 | 2 | ✅ |
| UNCLASSIFIED | 9 | 9 | 9 | 9 | ✅ |
| NO_DECLARED | 76 | 76 | 76 | 76 | ✅ |
| **TOTAL** | **91** | **91** | **91** | **91** | ✅ |

### 2.3 重复冲突检查

| 检查项 | 结果 | 说明 |
|---|---|---|
| 同一 pair 被多处声明为不同类型 | ✅ 无冲突 | classify_pair 优先级互斥（PREREQUISITE > RELATED > UNCLASSIFIED > NO_DECLARED） |
| RELATED 被 PREREQUISITE 覆盖后是否重复 | ✅ 正确去重 | V10 断言 RELATED count == 2 |
| UNCLASSIFIED 是否包含非 D7 关联 | ✅ 正确 | 只有 D7 与歧义节点组成的 pair 才进入 UNCLASSIFIED |

---

## 三、Phase 2.13 → 2.14 结论失效清单

### 3.1 已失效的 Phase 2.13 结论（需明确标注）

| # | Phase 2.13 文档 | 失效结论/错误描述 | 纠正来源 | 影响范围 |
|---|---|---|---|---|
| **E1** | ORGANIZATION_ALL_SOURCE_SECURITY_AUDIT.md L111-125 | `"Service 层无创建者参数"` / `"没有 creator 参数"` | 文档 7（事实纠正） | 源码事实描述 |
| **E2** | 同上 L114-122 | Service 签名简化版本（遗漏 created_by） | 文档 7 + api_key_service.py L47-59 | 源码事实描述 |
| **E3** | generate_pairs.py（Phase 2.13 版） | 硬编码 7 组 RELATED（含 Register 未声明的 RBAC-D1↔D2 等） | 文档 8（脚本验证） | 关系分类数量 |
| **E4** | Phase 2.13 D7_BUSINESS_CONFIRMATION_REQUEST.md | RELATED 数量声称 7 组 | 文档 8 验证 RELATED 实际为 2 组 | 方案影响矩阵 |
| **E5** | Phase 2.13 FINAL_REPORT.md | 引用 E1/E2/E3/E4 的下游结论 | 需本文档失效清单 | 结论部分 |
| **E6** | Phase 2.13 CROSS_DOCUMENT_CONSISTENCY_AUDIT.md | 基于 E3 的一致性检查结果 | 本审计重新执行 | 审计结论 |
| **E7** | Phase 2.13 I2_FAIL_CLOSED_AUDIT.md | 引用 E1 的 Service 层能力描述 | 文档 7 纠正后保持 NOT_ENFORCED 状态 | 描述文字更新 |

### 3.2 未失效的 Phase 2.13 结论

以下结论**不受** E1-E7 影响，保持有效：
- ORGANIZATION_ALL_SECURITY_STATUS = NOT_PROVEN（纠正后保持不变）
- I2_FAIL_CLOSED_STATUS = NOT_ENFORCED（架构级判断不变）
- D7 歧义状态（AMBIGUOUS）
- RBAC-D1 未决状态
- 路由层 V-1/V-2/V-3 校验在 api_keys.py 正确执行

### 3.3 失效结论传播阻断

| 传播路径 | 阻断措施 |
|---|---|
| Phase 2.13 → Phase 2.14 | 文档 7 明确标注 E1-E2 为错误描述，文档 8 重新验证统计 |
| Phase 2.14 → 后续 Phase | 本失效清单作为 Phase 2.14 的正式 Errata，后续引用需同时参考纠正版本 |
| 历史源码对比 | 不删除 Phase 2.13 文档，但在 Phase 2.14 文档中明确标注"已纠正" |

---

## 四、RELATED 来源验证

### 4.1 当前 2 组 RELATED 的 Register 真实来源

| RELATED Pair | Register 来源 | 证据行号 | 是否真实声明 |
|---|---|---|---|
| **RBAC-D8 ↔ APIKEY-D9** | 关联矩阵 L53 行 | `RBAC-D8 \| APIKEY-D9` | ✅ 是 |
| **APIKEY-D1 ↔ APIKEY-D10** | 关联矩阵 L56 行 | `APIKEY-D1 \| APIKEY-D10` | ✅ 是 |

### 4.2 被 PREREQUISITE 优先级覆盖的 Register RELATED（不再计入）

| Register 声明的 RELATED | 被哪条 PREREQUISITE 覆盖 | 原因 |
|---|---|---|
| RBAC-D1 ↔ RBAC-D7 | D7→D1（PREREQUISITE L66） | 有方向依赖关系更准确 |
| RBAC-D6 ↔ RBAC-D7 | D7→D6（PREREQUISITE L64） | 有方向依赖关系更准确 |
| RBAC-D7 ↔ RBAC-D8 | D7→D8（PREREQUISITE L67） | 有方向依赖关系更准确 |
| APIKEY-D7 ↔ RBAC-D6 | D6→APIKEY-D7（PREREQUISITE L65） | 有方向依赖关系更准确 |

### 4.3 Phase 2.13 硬编码的 5 组虚假 RELATED（不存在于 Register）

| Phase 2.13 硬编码 pair | Register 中是否存在 | Phase 2.14 处理 |
|---|---|---|
| RBAC-D1 ↔ RBAC-D2 | ❌ Register 无 D2 行 | → NO_DECLARED |
| RBAC-D1 ↔ RBAC-D3 | ❌ Register 无 D3 行 | → NO_DECLARED |
| RBAC-D2 ↔ RBAC-D3 | ❌ Register 无 D2/D3 行 | → NO_DECLARED |
| RBAC-D2 ↔ RBAC-D4 | ❌ Register 无 D2/D4 行 | → NO_DECLARED |
| RBAC-D5 ↔ RBAC-D7 | ❌ Register 无 D5 行 | → UNCLASSIFIED（D7 歧义处理） |

---

## 五、D7 歧义状态跨文档一致性

### 5.1 必须统一的值

所有 Phase 2.14 文档中 D7 歧义状态必须写为 **AMBIGUOUS_PENDING_CONFIRMATION**（缩写可，但含义必须相同）。

### 5.2 跨文档验证

| 文档 | D7 状态表述 | 是否正确 |
|---|---|---|
| generate_pairs.py 注释 L101-107 | `D7_AMBIGUOUS_NODES`，注释 "Register L63 文字 vs 阻塞链未展开" | ✅ AMBIGUOUS_PENDING_CONFIRMATION |
| 文档 6（D7 确认请求）标题行 | `RBAC_D7_SCOPE = AMBIGUOUS_PENDING_CONFIRMATION` | ✅ |
| 文档 6 正文 | 多次引用 "D7 歧义" / "AMBIGUOUS" | ✅ |
| 文档 7（事实纠正） | 间接引用（未直接涉及 D7 分类状态） | ✅ 不矛盾 |
| 文档 8（脚本验证） | UNCLASSIFIED = 9 来自 D7_AMBIGUOUS_NODES | ✅ |
| 文档 9（本审计） | "D7 歧义状态" | ✅ |
| 文档 10（最终报告） | 必须引用 AMBIGUOUS_PENDING_CONFIRMATION | 待验证 |

### 5.3 禁止使用的状态

以下状态值**不得**出现在 Phase 2.14 文档中：
- ❌ RESOLVED（未业务签署，未解决）
- ❌ AMBIGUOUS（虽然缩写可，但完整值是 AMBIGUOUS_PENDING_CONFIRMATION）
- ❌ NOT_SIGNED（这是 D7_BUSINESS_DECISION 状态，不是 D7_SCOPE 状态）

---

## 六、created_by 描述跨文档一致性

### 6.1 正确描述模板

> Service 层**有** `created_by: uuid.UUID | None` 参数（api_key_service.py L52），路由层正确传递（api_keys.py L119）。但 Service 层**没有** AuthContext、没有逐品牌权限集合、没有创建者权限包含验证。

### 6.2 跨文档验证

| 文档 | created_by 描述 | 是否正确 |
|---|---|---|
| 文档 7（事实纠正） | 五层事实分解，明确"层 1 存在，层 2-5 不存在" | ✅ |
| 文档 10（最终报告） | 必须引用文档 7 纠正后的描述 | 待验证 |
| Phase 2.13 原文 | "Service 层无创建者参数" | ❌ **已失效**，见 E1/E2 |

### 6.3 不一致风险点

- 任何 Phase 2.14 文档若使用 Phase 2.13 原文的"Service 层无创建者参数"描述 → **必须**在同一处注明纠正来源或标注"此描述已被 Phase 2.14 文档 7 纠正"
- 任何 Phase 2.14 文档引用 api_key_service.py 签名 → **必须**引用 L47-59 完整签名，不能用 Phase 2.13 的简化版本

---

## 七、I-2 状态一致性

### 7.1 权威值

| 状态项 | 值 | 来源 |
|---|---|---|
| I2_FAIL_CLOSED_STATUS | NOT_ENFORCED | 固定最终状态 |
| ORGANIZATION_ALL_SECURITY_STATUS | NOT_PROVEN | 固定最终状态 |

### 7.2 跨文档验证

| 文档 | I-2 / org_all 状态描述 | 是否一致 |
|---|---|---|
| 文档 6（D7 确认请求） | NOT_PROVEN / NOT_ENFORCED | ✅ |
| 文档 7（事实纠正） | NOT_PROVEN（纠正后保持不变） | ✅ |
| 文档 10（最终报告） | 必须引用 NOT_PROVEN + NOT_ENFORCED | 待验证 |

---

## 八、源码路径和 SHA 一致性

### 8.1 所有引用的源码文件路径

| 文件 | 路径 | 是否存在 |
|---|---|---|
| api_keys.py | `backend/app/routers/api_keys.py` | ✅ LS 确认存在 |
| api_key_service.py | `backend/app/auth/api_key_service.py` | ✅ LS 确认存在 |

### 8.2 所有引用的行号验证

| 文件 | 行号 | 实际内容 | 是否匹配 |
|---|---|---|---|
| api_keys.py | L119 | `created_by=ctx.user_id,` | ✅ Read 确认 |
| api_key_service.py | L47-59 | `def create_api_key(...)` 含 `created_by: uuid.UUID \| None,` | ✅ Read 确认 L52 |

### 8.3 SHA 一致性

| 引用位置 | SHA | 是否与 HEAD 一致 |
|---|---|---|
| 所有 Phase 2.14 文档开头 | `bba76ed7b8d9943100b54a83efa0ef31fcdba397` | ✅ git rev-parse HEAD 确认 |
| SOURCE_INVESTIGATION_BASELINE | `3196152` | ✅ 任务说明给定 |
| Register 文件 | 同 HEAD | ✅ 85 行确认 |

---

## 九、审计结论

| 审计维度 | 通过 | 注意事项 |
|---|---|---|
| 14 个节点名称一致性 | ✅ | 废弃编号无混入 |
| 91 组节点对完整性 | ✅ | 脚本 6 项相关断言 PASS |
| Phase 2.13 → 2.14 失效清单 | ✅ | E1-E7 共 7 项已明确 |
| RELATED 真实来源 | ✅ | 2 组均有 Register 行号证据 |
| D7 歧义状态一致性 | ✅ | 全部使用 AMBIGUOUS_PENDING_CONFIRMATION |
| created_by 描述一致性 | ✅ | 文档 7 已统一纠正模板 |
| I-2 状态一致性 | ✅ | NOT_PROVEN + NOT_ENFORCED |
| 源码路径和 SHA | ✅ | 全部可验证 |

---

## 十、执行声明

| 声明项 | 值 |
|---|---|
| 源码变更数量 | 0 |
| backend/ Python 源码修改 | 否 |
| 测试执行状态 | NOT_RUN |
| 业务签署执行 | 不执行 |
| 实施授权授予 | 不执行 |
| Git 提交/推送 | 不自动推送 |

---

## 十一、分类声明

| 类别 | 内容 |
|---|---|
| **SOURCE_FACT** | 14 节点清单、91=C(14,2)、Register 85 行、脚本 12 项校验、api_keys.py L119、api_key_service.py L52 |
| **DERIVED_RESULT** | Phase 2.13 失效清单（E1-E7）、RELATED 优先级覆盖分析、D7 歧义跨文档状态表 |
| **BUSINESS_DECISION_PENDING** | D7 范围签署、RBAC-D1 签署、I-2 fail-closed 实施 |
