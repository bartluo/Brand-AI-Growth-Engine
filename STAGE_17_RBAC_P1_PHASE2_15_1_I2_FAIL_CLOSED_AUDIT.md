# Stage 17 / RBAC P1 / Phase 2.15.1 — I2 Fail-Closed Audit

---

## Git 四元组

| 锚点 | 值 |
|---|---|
| BASELINE_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855` |
| AUDIT_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855` |
| LOCAL_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855`（未 commit） |

---

## 0. 执行摘要

I2 Fail-Closed 审计覆盖两层：
1. **治理脚本层** `generate_pairs.py`：Phase 2.15.1 实现了完整的失败关闭机制（8 个 exit code + 15 项断言），**已执行并通过** ✓
2. **业务源码层** `backend/`：**本轮未审计**（只读审查范围为 `api_keys.py` / `dependencies.py` / `api_key_service.py` 的组织事实）

**I2_FAIL_CLOSED_STATUS = NOT_ENFORCED**（保持不变）

---

## 1. 治理脚本层失败关闭（已实现并验证）

### 1.1 失败关闭 Exit Code 表

| Exit Code | 触发条件 | 类型 | Phase 2.15.1 状态 |
|---|---|---|---|
| 0 | 全部通过 | 正常 | 本次执行 exit 0 ✓ |
| 1 | Register 文件不存在 | FATAL-I/O | 已实现 |
| 2 | Register 行数 < 10 | FATAL-CORRUPT | 已实现 |
| 11 | §三 关联矩阵解析错误 | PARSE-ERROR | 已实现 |
| 12 | §四 阻塞链解析错误（含 box-drawing 异常） | PARSE-ERROR | 已实现 |
| 13 | RELATED 解析数 < 2 | DATA-DEGENERATE | 已实现 |
| 14 | PREREQUISITE 解析数 < 1 | DATA-DEGENERATE | 已实现 |
| 15 | 解析到未知节点（∉ NODES_SET） | INTEGRITY | 已实现 |
| 20 | 15 项断言中任一失败 | INTERNAL-CONSISTENCY | 已实现 |

### 1.2 Phase 2.15 → 2.15.1 失败关闭增强

| 增强点 | Phase 2.15 | Phase 2.15.1 |
|---|---|---|
| box-drawing 格式异常检测 | 未实现（缩进算法不识别 box-drawing 格式错误） | **已实现**（T23a 覆盖） |
| 二级父子关系验证失败 | 未检测到（因算法本身错误） | **已检测到**（T21 + box-drawing 语义） |
| 断言数量 | 15 | 15（A8 内容更新为正确方向） |
| 非法结构失败测试 | 0 | **2**（T23a/T23b） |

### 1.3 失败关闭覆盖矩阵

| 测试 | 覆盖 Exit Code | 隔离性 | Phase 2.15.1 |
|---|---|---|---|
| T5 | 2（文件过短） | tempfile | ✓ |
| T6 | 12（阻塞链坏节点） | tempfile | ✓ |
| T10 | 14（PREREQUISITE 太少） | tempfile | ✓ |
| T13 | 13（RELATED 太少） | tempfile | ✓ |
| T14 | 15（未知节点） | tempfile | ✓ |
| T23a | box-drawing 格式异常 | tempfile | ✓ 新增 |
| T23b | 不完整树结构 | tempfile | ✓ 新增 |
| 15 项 assert | 20（断言失败） | 直接 | ✓ |

---

## 2. 业务源码层失败关闭状态（未本轮审计）

| 组件 | 失败关闭维度 | 状态 |
|---|---|---|
| **路由层 api_keys.py** | super_admin 硬拒绝 | 已实现 ✓ |
| **路由层 api_keys.py** | require_permission 失败抛 403 | 已实现 ✓（L128 ctx.has_any_permission） |
| **路由层 api_keys.py** | organization_all → 同 org + org_admin 失败处理 | 已实现 ✓ |
| **Service 层 api_key_service.py** | role_code != super_admin 硬拒绝 | 已实现 ✓ |
| **Service 层 api_key_service.py** | organization_all 不允许 scoped_brand_ids | 已实现 ✓ |
| **Service 层 api_key_service.py** | AuthContext 失败关闭 | **NOT IMPLEMENTED** |
| **Service 层 api_key_service.py** | P_key_effective ⊆ P_creator_grantable 失败关闭 | **NOT IMPLEMENTED** |

---

## 3. 两层失败关闭分离说明

治理脚本层失败关闭 ≠ 业务源码层失败关闭：
- 治理脚本层保证 **Phase 2.15.1 分类结果的机械正确性**
- 业务源码层保证 **运行时 API 创建链路的安全边界**
- 两者**独立审计、独立结论**

---

## 4. 固定治理状态（原样保留）

```
RBAC_D7_SCOPE=AMBIGUOUS_PENDING_CONFIRMATION
D7_BUSINESS_DECISION=NOT_SIGNED
ORGANIZATION_ALL_SECURITY_STATUS=NOT_PROVEN
I2_FAIL_CLOSED_STATUS=NOT_ENFORCED
IMPLEMENTATION_AUTHORIZATION=NOT_AUTHORIZED
```

**I2_FAIL_CLOSED_STATUS=NOT_ENFORCED 说明**:
- 治理脚本层：**已实现并通过**（23 项测试 + 15 项断言）
- 业务源码层：**本轮未执行独立的 I2 失败关闭专项审计**
- 综合结论：保持 NOT_ENFORCED，需后续单独审计业务层

---

**审计时间戳**: 2026-12-06
