# Stage 17 / RBAC P1 / Phase 2.11 — Test Fact Correction

**PREVIOUS_HEAD**：1a75f3e
**权威源**：PHASE2_TEST_DESIGN.md（HEAD=b1bcaea）§六 API Key 完整方案 §F 类 + api_keys.py L27-128 + api_key_service.py L47-137
**日期**：2026-12-06
**重点修正**：TAK-12 字段省略的完整调用链 + Phase 2.9 错误分类纠正

---

## 一、TAK-12 完整调用链事实（Phase 2.11 CODE_CONFIRMED）

测试场景：**创建请求字段省略 permission_codes**

| 层级 | 字段名 | 类型声明 | 值 | 证据 |
|---|---|---|---|---|
| Request JSON body | (省略) | — | — | 用户不提供该字段 |
| Pydantic ApiKeyCreate | `permission_codes` | `list[str] = Field(default_factory=list)` | `[]` | api_keys.py L35 |
| api_keys.py 路由函数参数 | `body.permission_codes` | Pydantic 解析后值 | `[]` | FastAPI 自动注入 |
| api_keys.py L107 校验 | `if body.permission_codes:` | Python truthy check | falsy → **跳过整个校验块** | api_keys.py L107 |
| api_key_service.py 调用参数 | `permission_codes=body.permission_codes` | 传参 | `[]` | api_keys.py L123 |
| api_key_service.py 函数参数 | `permission_codes` | `list[str] \| None = None` | `[]` | api_key_service.py L55 |
| Service L95 入库转换 | `list(permission_codes or [])` | Python 逻辑 | `list([] or []) = list([]) = []` | api_key_service.py L95 |
| DB record.permission_codes | ORM 字段 | JSON 数组 | `[]` | ✅ |
| 运行时 L122 判断 | `if record.permission_codes:` | Python truthy | `if []:` → falsy | api_key_service.py L122 |
| 运行时 L125 结果 | `effective = set(role_perms)` | role_perms = _role_permissions(db, record.role_code) | **Key 绑定角色的全量权限集合** | api_key_service.py L121-125 |

### TAK-12 完整调用链（7 层 → 统一结果）

```
省略字段 (JSON)
  → [] (Pydantic default_factory)
    → [] (api_keys.py body.permission_codes)
      → falsy → 跳过校验 (api_keys.py L107)
        → [] (create_api_key 参数)
          → list([] or []) = [] (api_key_service.py L95)
            → DB: []
              → falsy → effective = _role_permissions(body.role_code) (L122-125)
```

---

## 二、Phase 2.9 TAK-12 错误分类纠正

| 项 | Phase 2.9 错误 | Phase 2.11 纠正 | 原始设计证据 |
|---|---|---|---|
| TAK-12 分类 | ❌ 归入 V-4 安全漏洞 | ✅ **F 类：非安全漏洞，APIKEY-D4 语义模糊** | 原始 TEST_DESIGN.md（b1bcaea）L303 明确标注 "F 类：空白 permission_codes（非安全漏洞，语义模糊）" |
| TAK-13 分类 | 同上 | 同上 | 同上 |
| TAK-14 分类 | 同上（Phase 2.9 也误归了）| 同上 | 同上 |

**Phase 2.10 已正确纠正此分类**（直接从原始 TEST_DESIGN.md 逐项核实）。Phase 2.11 再次确认原始设计 F 类分组。

---

## 三、None 输入不可达确认（Phase 2.11 CODE_CONFIRMED）

| 场景 | 实际行为 | 是否可达 Service |
|---|---|---|
| 字段省略 | Pydantic default_factory → `[]` | ✅ 可达（值为 []）|
| JSON `"permission_codes": null` | Pydantic `list[str]` 类型不接受 null → **422 ValidationError** | ❌ **不可达** |
| JSON `"permission_codes": []` | Pydantic → `[]` | ✅ 可达 |
| JSON `"permission_codes": ["a","b"]` | Pydantic → `["a","b"]` | ✅ 可达 |

**结论**：当前源码中 `permission_codes` 字段**不可能以 None 值到达 Service 层**。仅 3 种输入可达。

### 历史文档中的"4 种输入"错误

| 文档 | 错误 | Phase 2.11 纠正 |
|---|---|---|
| Phase 2.9 V4_REPROOF.md | 声称"4 种输入（含 None）" | ✅ None 不可达（Pydantic 拦截）|
| Phase 2.10 V4_SECURITY_PROOF_STATUS.md | 正确纠正为"None 不可达，实际 3 种可达" | ✅ 保持 |

---

## 四、统一测试状态定义

| 状态 | 含义 | 本轮所有 42 项 |
|---|---|---|
| TEST_DESIGNED | 测试设计已存在 | ✅ 全部（T1~T15 + TAK-1~TAK-27）|
| TEST_IMPLEMENTED | 测试代码已写入 | ❌ NOT_VERIFIED |
| TEST_AUTHORIZED | 测试执行授权已批准 | ❌ 0 项 |
| TEST_EXECUTED | 测试实际运行过 | ❌ **全部 NOT_RUN** |
| TEST_PASSED | 测试执行后 PASS | ❌ NOT_VERIFIED |

**本轮**：TEST_IMPLEMENTED = NOT_VERIFIED；TEST_EXECUTED = NOT_RUN；TEST_PASSED = NOT_VERIFIED。

---

**— 文档结束 —**
