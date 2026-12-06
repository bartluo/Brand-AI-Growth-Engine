# Stage 17 / RBAC P1 / Phase 2.10 — V-4 Security Proof Status

**PREVIOUS_HEAD**：17ac204
**AUDIT_HEAD**：待定
**SOURCE_INVESTIGATION_BASELINE**：3196152（auth 模块最后一次源码变化）
**调查日期**：2026-12-06

---

## ⚠️ Phase 2.10 与 Phase 2.9 结论差异

| 项 | Phase 2.9 声称 | Phase 2.10 核实 | 差异原因 |
|---|---|---|---|
| V-4 最终状态 | ✅ **PROVEN** | ⚠️ **CONDITIONAL_DESIGN_PROOF / IMPLEMENTATION_NOT_VERIFIED** | Phase 2.9 将"条件性设计证明"宣称成"当前源码已实现" — 实际源码尚未实施任何修复 |
| None 输入可达性 | Phase 2.9 声称"4 种输入" | None **不可达**（Pydantic `list[str] = Field(default_factory=list)` 拦截 JSON null）| Phase 2.9 未读 Pydantic 模型签名 |
| TAK-12/13 安全性质 | Phase 2.9 归入 V-4 漏洞 | 原始 TEST_DESIGN.md 明确标注 **F 类：非安全漏洞，语义模糊** | Phase 2.9 未读原始测试设计 |

---

## 一、源码事实（CODE_CONFIRMED — 基于 HEAD=17ac204 源码内容）

### 1.1 请求模型（api_keys.py L27-37）

```python
class ApiKeyCreate(BaseModel):
    permission_codes: list[str] = Field(default_factory=list)
```

**事实**：`default_factory=list` 语义
- 字段**完全省略**：Pydantic 生成 `[]`
- JSON body 传 `"permission_codes": null` → **Pydantic ValidationError 422**（None 不是 list[str] 类型）
- JSON body 传 `"permission_codes": []` → Pydantic 给 `[]`
- JSON body 传 `"permission_codes": ["a","b"]` → Pydantic 给 `["a","b"]`

**结论**：当前源码中，**None 输入不可达 Service 层**。实际只有 3 种输入路径。

### 1.2 创建路径（api_keys.py L87-128）

```python
def create_key(body: ApiKeyCreate, ctx: AuthContext):
    ...
    # L107-112 只校验 permission_codes 中的码存在于 Permission 表
    if body.permission_codes:
        from app.models import Permission
        valid = {p[0] for p in db.execute(select(Permission.code)).all()}
        bad = [c for c in body.permission_codes if c not in valid]
        if bad:
            raise HTTPException(status_code=400, detail=f"未知权限码: {bad}")
    
    create_api_key(..., permission_codes=body.permission_codes, ...)
```

**CODE_CONFIRMED**：
- `if body.permission_codes:` — **空列表 falsy，跳过整个校验块**
- 即使 permission_codes 非空，也**只校验码的存在性**，不校验创建者是否拥有这些码
- create_key 没有调用 `resolver.brand_role(bid)` 或任何创建者授权检查（**V-2/V-3/V-4 全部未修**）
- 没有 `_resolve_requester_org` 调用（**V-1 未修**）

### 1.3 Service 层存储（api_key_service.py L95）

```python
permission_codes=list(permission_codes or [])
```

**事实**：Service 参数签名是 `list[str] | None = None`（L55），允许 None 输入（内部调用兼容）。但当前唯一调用方 create_key 传的是 Pydantic 解析后的 body.permission_codes，**已经不可能是 None**。

### 1.4 运行时权限计算（api_key_service.py L120-125）

```python
role_perms = _role_permissions(db, record.role_code)
if record.permission_codes:
    effective = set(record.permission_codes) & role_perms
else:
    effective = set(role_perms)   # ← 空列表回退：Key 角色全量权限
```

**CODE_CONFIRMED — 当前运行时行为：**
| DB 中 record.permission_codes | 运行时 effective |
|---|---|
| `[]`（空列表） | `set(role_perms)` ← **Key 绑定角色的全量权限** |
| `["content.edit"]` | `{"content.edit"} ∩ role_perms` ← **交集裁剪** |

---

## 二、四种输入行为完整矩阵（Phase 2.10 重建）

| 输入形式 | 请求层（Pydantic）| api_keys.py L107 校验 | DB 存储 record.perm_codes | api_key_service.py L122 条件 | 运行时 effective | 安全结论 |
|---|---|---|---|---|---|---|
| 字段**省略** | default_factory → `[]` | `if []:` falsy → **跳过** | `[]` | `if []:` falsy → else 分支 | `set(role_perms)` ← 空列表回退 | ⚠️ 当前源码未校验 Key 角色等级 ≤ 创建者等级 |
| JSON 传 **null** | ❌ Pydantic 422 拦截 | N/A | N/A | N/A | N/A | 不可达 |
| 显式 **[]** | `[]` | `if []:` falsy → **跳过** | `[]` | `if []:` falsy → else 分支 | 同上 | 同上 |
| 显式 **非空列表** `["a","b"]` | `["a","b"]` | `if ["a","b"]:` truthy → 校验码存在（不校验创建者拥有）| `["a","b"]` | truthy → 交集 | `{"a","b"} ∩ role_perms` | ⚠️ 白名单未校验创建者是否拥有 |

---

## 三、安全不变量（设计声明）

```text
P_key_effective(bid) ⊆ P_creator_grantable(bid)

其中：
  P_key_effective(bid)     = api_key_service.py L122-125 运行时计算结果
  P_creator_grantable(bid) = _role_permissions(creator 在 bid 上的品牌角色)
```

**当前源码是否满足？** **不满足。**
- create_key 不校验 V-3（role_rank(body.role_code) ≤ role_rank(creator_brand_role)）
- create_key 不校验 V-4（body.permission_codes ⊆ creator_brand_perms）
- 空列表回退 → Key_perms = role_perms(body.role_code)，如果 Key 角色等级高于创建者，**Key_perms 可能超出 creator_perms**

---

## 四、修复方案（设计层 — 尚未实施）

### 4.1 V-3 + V-4 联合修复（设计声明，尚未实施）

```text
步骤 1（V-3 扩展）：当 permission_codes 为 None 或 [] 时
  - 取 key_perms = _role_permissions(db, body.role_code)
  - 取 creator_perms = _role_permissions(db, creator_brand_role)
  - 显式检查 key_perms.issubset(creator_perms)
  - 不成立 → raise HTTPException(400, "空白名单下 Key 权限超出创建者权限范围")

步骤 2（V-4 显式白名单）：当 permission_codes 非空时
  - 检查 body.permission_codes ⊆ _role_permissions(db, creator_brand_role)
  - 不成立 → raise HTTPException(400, "Key 权限码超出创建者可授权范围")
```

**CONDITIONAL_DESIGN_PROOF**：上述设计在数学上成立（独立于 RBAC-D7 等级包含假设）。即使等级高≠权限集合大，显式子集检查仍然有效。但此修复**尚未写入任何源码**，仅存在于设计文档中。

### 4.2 APIKEY-D4 选项重新分析（Phase 2.10）

| 选项 | 空白语义 | 运行时 Key_perms | 安全不变量 | Service 修改 | API Schema 修改 | 历史 Key 兼容 | 推荐 |
|---|---|---|---|---|---|---|---|
| **A. 保持当前** | 省略/None/[] → role_perms(Key) | role_perms(body.role_code) | ✅ 步骤 1 显式子集检查后成立 | 无 | 无 | ✅ 完全兼容 | ✅ **推荐** |
| **B. None=默认基线 / []=空权限** | None → 基线 / [] → empty | None: baseline / []: empty | ✅ 空权限是安全上限 | 改 L122-125 | 改 API Schema（区分 None vs []）| ❌ 历史 Key 行为变化 | 备选 |
| **C. 强制非空列表** | 空列表拒绝创建 | N/A（请求被拒）| ✅ 最严格 | create_key 加校验 | 文档明确 | ❌ 历史空列表 Key 可能被视为非法 | 备选 |
| **D. 空列表自动填充 creator_perms** | 空列表 → creator_perms | creator_perms ∩ role_perms(Key) | ✅ 自动满足 | create_key 加自动填充 | 文档明确 | ⚠️ 行为变化但安全 | 备选 |

**UNACCEPTABLE_FOR_SECURITY**：无。所有选项在修复 V-3+V-4 基础安全校验后都能满足安全不变量。APIKEY-D4 是**业务语义决策**，不是安全决策。

---

## 五、V-4 最终状态（Phase 2.10 重新声明）

| 状态 | 含义 |
|---|---|
| **CURRENT_CODE_BEHAVIOR** | create_key 不实施 V-3/V-4 任何校验（CODE_CONFIRMED，见 §一）|
| **PROPOSED_SECURITY_INVARIANT** | P_key_effective ⊆ P_creator_grantable — 正确（设计声明）|
| **CONDITIONAL_DESIGN_PROOF** | V-3 扩展显式子集检查 + V-4 显式白名单 — 数学上成立（独立于 RBAC-D7）|
| **IMPLEMENTATION_NOT_VERIFIED** | ✅ **最终状态** — 修复尚未写入源码，也未执行任何测试 |

**Phase 2.9 错误修正**：Phase 2.9 声称 V-4 "PROVEN" — 这是错误的。正确状态是 `CONDITIONAL_DESIGN_PROOF / IMPLEMENTATION_NOT_VERIFIED`。设计在数学上成立，但源码未实施 + 未测试。

---

## 六、Phase 2.9 其他错误修正

| Phase 2.9 错误 | Phase 2.10 纠正 |
|---|---|
| 声称 "4 种输入"（含 None）| None 在当前源码不可达（Pydantic 拦截）|
| TAK-12/13 归入 V-4 漏洞 | 原始 TEST_DESIGN.md 明确标注 **非安全漏洞，语义模糊** |
| V-4 最终状态 PROVEN | 正确状态 **CONDITIONAL_DESIGN_PROOF / IMPLEMENTATION_NOT_VERIFIED** |

---

**— 文档结束 —**
