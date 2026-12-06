# Stage 17 / RBAC P1 / Phase 2.12 — Baseline Audit

**PREVIOUS_HEAD**：524c3f7013aeaf6d0c01a9ec33cb46cfb6266f4b
**REMOTE_MASTER_HEAD**：524c3f7013aeaf6d0c01a9ec33cb46cfb6266f4b（`git ls-remote origin refs/heads/master` 验证）
**AUDIT_HEAD**：待定（本轮结束时）
**DOCUMENT_REVISION_BASELINE**：524c3f7（Phase 2.12 修订依据）
**SOURCE_INVESTIGATION_BASELINE**：319615241cb33f961905653af0ec831e7060aab1（auth 模块最后一次源码变更后无修改）
**LOCAL_WORKTREE_STATUS**：干净（`git status --short` 无输出，本地执行验证）
**审计日期**：2026-12-06

---

## Git 提交链（Phase 2.6 → 2.12）

```
b1bcaea  Phase 2.6 v7 — declare_scope Depends + require_permission 回退删除
9dcafe8  Phase 2.6 — Scope + Resource Guard + Session + 权限子集
e7c78d9  Phase 2.5 — 清除 6 项虚构设计
01057a3  Phase 2.4 — 逐品牌创建者授权
6249fc9  Phase 2.3 — 最终 Remediation Design + 漏洞审计
8a984fd  Phase 2.2 — 双通道修复 + API Key 审计
2885896  Phase 2.1 — 六份交叉一致性修复
5dbe791  Phase 2 — 跨品牌隔离设计
3196152  文档起点 + auth 模块最后一次源码变更 ← SOURCE_INVESTIGATION_BASELINE
...
b6e3bbd  Phase 2.8 — 5 部分授权清单重构
17ac204  Phase 2.9 — HEAD cleanup
23f88e8  Phase 2.9 — 8 P0/P1 缺陷修复
1a75f3e  Phase 2.10 — V-4 状态纠正 + DAG + 测试编号
524c3f7  Phase 2.11 — DAG 权威重建 + V-4 双模式 + Scope 源码审计
524c3f7  PREVIOUS_HEAD = REMOTE_MASTER_HEAD ✅ 一致
```

---

## 本轮源码重读确认（未变化）

| 文件 | 最后修改 HEAD | Phase 2.12 重读 | 关键事实 |
|---|---|---|---|
| resolver.py | 3196152 | ✅ | L79-95 org_admin 注入全部品牌 + brand_roles[bid] = "org_admin" |
| api_keys.py | 3196152 | ✅ | L96-97 `ctx.role_code != "org_admin" → 403` 正确拦截；L87-89 拒绝 super_admin Key |
| api_key_service.py | 3196152 | ✅ | L113-116 organization_all 动态展开 Brand.org_id；L122-125 交集裁剪 |
| context.py | 3196152 | ✅ | 缺失 roles_by_brand / per_brand_permissions / auth_scope |
| middleware.py | 3196152 | ✅ | L81 `org_id = next(iter(resolved.org_roles), None)` |
| dependencies.py | 3196152 | ✅ | require_permission 用全局 permission_codes |
| resource_guard.py | 3196152 | ✅ | 只有 ctx.can_access_brand 品牌层隔离 |

**结论**：auth 模块自 3196152 后**无任何变更**。Phase 2.8/2.9/2.10/2.11 的所有源码事实在 Phase 2.12 仍然有效 → `INHERITED_EVIDENCE_REVALIDATED`。

---

**— 文档结束 —**
