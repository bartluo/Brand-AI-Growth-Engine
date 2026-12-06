# Stage 17 / RBAC P1 / Phase 2.12 — Test History Reconciliation

**PREVIOUS_HEAD**：524c3f7
**权威源**：PHASE2_TEST_DESIGN.md（HEAD=b1bcaea 当前版本）+ Git 历史 diff
**日期**：2026-12-06
**核心发现**：TAK-12 历史编号复用

---

## TAK-12 历史版本核对（Git diff 证据）

通过 `git log -p -- PHASE2_TEST_DESIGN.md` 追踪，发现 TAK-12 经历了**重新定义但保留编号**的变更：

| 阶段 | Git Commit | TAK-12 含义 | 对应安全不变量 |
|---|---|---|---|
| **Phase 2 v1** | 5dbe791 | RolePermission 修改后旧 Key 的权限自动变化 | Session 生命周期 |
| **Phase 2.6** | b1bcaea（当前 HEAD）| **省略 permission_codes（Pydantic default_factory）** | APIKEY-D4 语义决策（非安全漏洞）|
| 编号复用 | — | **是** — TAK-12 编号从 Session 生命周期改为空白语义 | 不同 |

### 旧版 TAK-12 去向

Git diff 显示旧版 TAK-12 "RolePermission 修改后的旧 Key" 的测试内容：
```
> -### TAK-12: RolePermission 修改后的旧 Key
> +#### C 类：有品牌管理权限但试图创建高于自身上限的 Key（V-3）
```
**新版移除了旧 TAK-12**，但旧版测试内容的核心关注点（RolePermission 变更即时生效）在新版的 **强制安全修复部分** 提到了：
```
+| RolePermission 修改后的旧 Key | v2 未覆盖 | **TAK-12**（修改 RolePermission 表 → 旧 Key effective_perms 自动变化）|
```
但新版 TAK-12 的表格内容已经完全不同。

### Phase 2.12 结论

| 项目 | Phase 2.12 结论 |
|---|---|
| TAK-12 历史版本 | 旧版：Session 生命周期；新版：空白语义 — **编号复用** |
| 历史含义保留 | ❌ 旧版含义已被覆盖 |
| 新版含义 | ✅ F 类空白 permission_codes — 非安全漏洞 |
| 原始测试 SHA | 5dbe791（旧版） vs b1bcaea（当前）|
| 建议 | 在历史证据中保留旧版 TAK-12 的 Session 生命周期测试意图（可作为建议新增测试）|

---

## 当前正式版本 TAK-12 调用链（Phase 2.12 CODE_CONFIRMED）

| 层级 | 值 | 证据 |
|---|---|---|
| Request JSON | 字段省略 | — |
| Pydantic ApiKeyCreate.permission_codes | `[]`（default_factory）| api_keys.py L35 |
| api_keys.py L107 `if []:` | falsy → **跳过校验** | ✅ CODE_CONFIRMED |
| create_api_key 参数 | `[]` | api_keys.py L123 |
| Service L95 | `list([] or []) = []` | api_key_service.py L95 |
| DB record.permission_codes | `[]` | ✅ |
| api_key_service.py L122 `if []:` | falsy → else | ✅ |
| Runtime effective | `_role_permissions(body.role_code)` — **Key 绑定角色全量权限** | api_key_service.py L125 |

调用链完整，与 Phase 2.11 一致（源码未变）。

---

## 42 项测试历史编号审计

| 测试 ID | 历史版本 | 历史含义 | 当前版本 | 当前含义 | 是否编号复用 |
|---|---|---|---|---|---|
| T1~T15 | 5dbe791 | JWT 跨品牌隔离 | b1bcaea | 同 | 否 |
| **TAK-12** | **5dbe791** | **RolePermission 修改后旧 Key** | **b1bcaea** | **省略 permission_codes** | **是 ✅** |
| TAK-13 | 5dbe791 | JWT vs API Key 同品牌一致 | b1bcaea | 显式空数组 | **是** |
| 其他 TAK-* | 5dbe791 | 与 b1bcaea 一致 | b1bcaea | 同 | 否 |

---

## 测试状态（Phase 2.12）

| 状态 | 含义 | 本轮 |
|---|---|---|
| TEST_DESIGNED | 测试设计已存在 | ✅ VERIFIED_FROM_DOCUMENTS_ONLY（b1bcaea HEAD）|
| TEST_IMPLEMENTED | 测试代码已写入 | ❌ **NOT_VERIFIED** |
| TEST_AUTHORIZED | 执行授权已批准 | ❌ 0 项 |
| TEST_EXECUTED | 实际运行过 | ❌ **NOT_RUN**（全部 42 项）|
| TEST_PASSED | 执行后 PASS | ❌ NOT_VERIFIED |

---

**— 文档结束 —**
