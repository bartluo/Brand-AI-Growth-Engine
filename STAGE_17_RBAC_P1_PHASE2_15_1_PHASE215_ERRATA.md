# Phase 2.15 Errata — Phase 2.15.1 勘误表

**项目：** Brand AI Growth Engine
**阶段：** Stage 17 / RBAC P1 / Phase 2.15.1
**勘误对象：** Phase 2.15 推送到 master 的治理文档（commit cd4df0dd）
**修正状态：** 语义级错误已在 Phase 2.15.1 治理脚本中纠正；文档描述在本文件勘误
**固定治理状态：** 保持不变（见 §六）

---

## §一 勘误总览

| # | 类别 | 错误描述 | Phase 2.15 原文 | Phase 2.15.1 修正 | 根因路径 |
|---|---|---|---|---|---|
| E1 | **阻塞链父子方向错误** | APIKEY-D7 的父节点被误判为 RBAC-D7，正确应为 RBAC-D6 | `D7→APIKEY-D7` | `D6→APIKEY-D7` | `generate_pairs.py::_tree_indent()` |
| E2 | **缩进算法根本性错误** | 用空格缩进推断层级，忽略 Unicode box-drawing 语义 | `len(line) - len(line.lstrip())` | `line.count('│') + 1` | `generate_pairs.py::_tree_indent()` |
| E3 | **regex 不支持两位数** | `\d` 只能匹配一位数字，`APIKEY-D10` 无法提取 | `r"(RBAC-D\d|APIKEY-D\d)"` | `r"(RBAC-D\d+|APIKEY-D\d+)"` | `generate_pairs.py::_node_label()` |
| E4 | **require_permission 源码描述错误** | 声称"只检查权限码是否存在"，实际有 `has_any_permission` 真实请求者权限检查 | Phase 2.15 ORGANIZATION_ALL_SOURCE_FACT_AUDIT.md 描述为"仅存在性验证" | L128 `ctx.has_any_permission(list(required_perms))` — 真实权限码检查 | Phase 2.15 源码审计 |
| E5 | **source_line 硬编码 63** | UNCLASSIFIED_PENDING_CONFIRMATION 证据行号固定为 63，不支持动态 Register | `src_line = 63` | `src_line = d7_line`（动态传入） | `generate_pairs.py::build_all_pairs()` |
| E6 | **RELATED 数量误差** | Phase 2.15 最终 RELATED 报告为 3 条，实际应为 2 条 | RELATED = 3 | RELATED = 2（APIKEY-D7↔RBAC-D6 被 PREREQUISITE 覆盖） | PREREQUISITE 优先级 > RELATED |
| E7 | **UNCLASSIFIED 数量误差** | Phase 2.15 报告 9 条 UNCLASSIFIED，实际应为 10 条 | UNCLASSIFIED = 9 | UNCLASSIFIED = 10（APIKEY-D7↔RBAC-D7 歧义） | APIKEY-D7 二级子节点未被 D7 直接声明 |
| E8 | **无效测试断言** | `assert "→" in result["results"][0].get("direction", "") or True` 永远通过 | test_generate_pairs.py T4 | Phase 2.15.1 已全部删除 | 测试设计问题 |

---

## §二 E1—E2 详细技术分析

### E1: APIKEY-D7 父节点方向错误

**Register 原文（L63-67）：**
```
RBAC-D7 三层权限分类（所有决策的前提）      ← L63, 根节点, level 0
  ├─ RBAC-D6 api_key.manage 作用域明确     ← L64, 无 │, level 1, 父 = L63
  │     └─ APIKEY-D7 创建者权限校验         ← L65, 1× │, level 2, 父 = L64  ← Phase 2.15 错！
  ├─ RBAC-D1 org_admin 继承规则             ← L66, 无 │, level 1, 父 = L63
  └─ RBAC-D8 无 brand_id fail-closed       ← L67, 无 │, level 1, 父 = L63
```

**Phase 2.15 错误：** L65 前导空格 = 6 个（`"  │     └─"`），与 L64 前导空格 = 2 个（`"  ├─"`）相比缩进更深，Phase 2.15 的缩进算法无法区分"不同缩进深度但同属一个兄弟分支"与"真正的层级差异"。

但更严重的根因是：Phase 2.15 的 `_tree_indent()` 函数**完全没有考虑 box-drawing 连接符**。`│` 不是普通空格，它表示"这个分支中间还有节点"。L65 有 1 个 `│`，表示它是 `├─ RBAC-D6`（L64）的子节点，而不是 `RBAC-D7` 的直接子节点。

**语义对比图：**

```
Phase 2.15 错误理解:
RBAC-D7
├── RBAC-D6        ← 兄弟
├── APIKEY-D7      ← 兄弟（错误！）
├── RBAC-D1
└── RBAC-D8

Phase 2.15.1 正确理解:
RBAC-D7
├── RBAC-D6
│   └── APIKEY-D7  ← D6 的子节点（正确！）
├── RBAC-D1
└── RBAC-D8
```

### E2: box-drawing 语义 vs 缩进推断

**Phase 2.15 算法（错误）：**
```python
def _tree_level(line):
    return len(line) - len(line.lstrip())  # 仅计算前导空格
```

问题：
- `"  ├─ RBAC-D6"` → 前导空格 2 → level 1
- `"  │     └─ APIKEY-D7"` → 前导空格 0 个（`lstrip()` 移除所有空格，`│` 是非空白，保留）→ level 0
- 错误地认为 APIKEY-D7 和 RBAC-D7 同层

等等不对——让我重新看。`len("  │     └─ APIKEY-D7") - len("  │     └─ APIKEY-D7".lstrip())` = len = 21，lstrip 后 = `"│     └─ APIKEY-D7"` len = 19，差值 = 2。OK 是 2。但 L64 `"  ├─ RBAC-D6"` lstrip 后 = `"├─ RBAC-D6"`，差值也是 2。所以 Phase 2.15 看到的是 L64 和 L65 前导空格都是 2 → 认为同层 → 都是 D7 的直接子节点。

**Phase 2.15.1 算法（正确）：**
```python
def _tree_level(line, top_indent=0):
    if '├─' not in line and '└─' not in line:
        return 0  # 根节点
    return line.count('│') + 1  # box-drawing 语义层级
```

- L64 `"  ├─ RBAC-D6"` → 无 │ → level 1
- L65 `"  │     └─ APIKEY-D7"` → 1× │ → level 2 → 父节点是上一层（level 1）最后节点 = RBAC-D6

**关键洞察：** box-drawing 字符 `│` 的数量直接编码了该分支的嵌套深度，与前导空格数量完全解耦。Unicode 规范定义了完整的 box-drawing 字符集（U+2500–U+257F），用于精确表达树形结构，Phase 2.15 忽略了这个语义层面。

---

## §三 E3 正则两位数修复

**Phase 2.15 regex：**
```python
r"(RBAC-D\d|APIKEY-D\d)"  # \d 只匹配 [0-9]，不支持两位数
```

**后果：** `APIKEY-D10` 只能匹配到 `APIKEY-D1`（`0` 被跳过），导致：
- 关联矩阵 L56 的 `APIKEY-D1 ↔ APIKEY-D10` 无法正确提取
- APIKEY-D10 被遗漏或错误归类

**Phase 2.15.1 regex：**
```python
r"(RBAC-D\d+|APIKEY-D\d+)"  # \d+ 匹配一位或多位数字
```

**验证：** 
```python
>>> re.match(r"(RBAC-D\d+|APIKEY-D\d+)", "APIKEY-D10 Foo Bar")
<re.Match object; span=(0, 12), match='APIKEY-D10'>
>>> re.match(r"(RBAC-D\d+|APIKEY-D\d+)", "RBAC-D7 三层权限")
<re.Match object; span=(0, 7), match='RBAC-D7'>
```

---

## §四 E4 require_permission 源码描述错误

**Phase 2.15 描述错误：**
> `require_permission("api_key.manage")` 只检查权限码是否存在，不检查请求者是否拥有该权限。

**Phase 2.15.1 重新审计（dependencies.py L112-135）：**
```python
def require_permission(*required_perms: str):
    async def _check(request: Request):
        ctx = get_auth_context(request)
        if not ctx.is_authenticated:
            if settings.rbac_strict:
                raise HTTPException(status_code=401)
            return True
        if ctx.is_super_admin:           # L126-127: super_admin 自动通过
            return True
        if not ctx.has_any_permission(list(required_perms)):  # L128: ← 真实权限检查！
            raise HTTPException(status_code=403, detail=f"缺少权限: 需要 {required_perms}")
        return True
    ...
```

**事实澄清：**
1. `require_permission` **确实调用** `ctx.has_any_permission(list(required_perms))`
2. `AuthContext.has_any_permission()` 检查请求者的 `permission_codes` 是否包含所需权限码
3. **Phase 2.15 此描述完全错误**
4. 但 Service 层 `create_api_key()` **仍然没有**逐品牌权限子集检查（见 ORGANIZATION_ALL_SOURCE_FACT_AUDIT.md）

---

## §五 其他勘误项

### E5: source_line 硬编码
Phase 2.15 `build_all_pairs()` 中 UNCLASSIFIED_PENDING_CONFIRMATION 的 `source_line` 固定为 63（Register 中 L63 的 D7 标题行号），当 Register 结构变化或在 fixture 测试中完全失效。Phase 2.15.1 改为从 `detect_d7_ambiguity()` 返回值动态传入。

### E6-E7: 统计误差
- RELATED 3→2：APIKEY-D7↔RBAC-D6 在 Phase 2.15 被当作 RELATED，但 Phase 2.15.1 正确识别为 PREREQUISITE（D6→APIKEY-D7），被 PREREQUISITE 优先级覆盖后不出现在最终 RELATED 中
- UNCLASSIFIED 9→10：APIKEY-D7 虽然在 §三 L51 明确关联 RBAC-D6，但 D7 的"所有决策的前提"泛化声明也覆盖了 APIKEY-D7，导致其同时属于"明确声明关联"和"歧义"两个语义域。Phase 2.15 漏算

### E8: 无效测试断言
Phase 2.15 `test_generate_pairs.py` 存在多条 `or True` 无效断言。Phase 2.15.1 全部删除并重写，新增 T21-T27 覆盖关键结构和异常情况。

---

## §六 固定治理状态（保持不变）

```
RBAC_D7_SCOPE=AMBIGUOUS_PENDING_CONFIRMATION
D7_BUSINESS_DECISION=NOT_SIGNED
ORGANIZATION_ALL_SECURITY_STATUS=NOT_PROVEN
I2_FAIL_CLOSED_STATUS=NOT_ENFORCED
IMPLEMENTATION_AUTHORIZATION=NOT_AUTHORIZED
```

---

## §七 Phase 2.15.1 纠正范围声明

本文件勘误的范围仅限：
- `generate_pairs.py`（治理脚本）
- `test_generate_pairs.py`（治理测试）
- Phase 2.15 审计文档中的**解析逻辑描述**和**源码事实描述**

**不涉及：**
- `backend/` 下任何业务源码修改
- 数据库 schema / Alembic migration
- 生产配置
- D7 业务范围决策
- 权限架构变更

所有业务逻辑和安全不变量的实现状态保持与 Phase 2.15 一致（未变、未验证、未签署）。
