# Stage 17 / RBAC P1 / Phase 2.13 — Baseline Audit

**PREVIOUS_HEAD**：868b6191531d9edad83aa1090505ab12fc701d0f
**REMOTE_MASTER_HEAD**：868b6191531d9edad83aa1090505ab12fc701d0f（一致）
**AUDIT_HEAD**：待定（本轮结束时）
**SOURCE_INVESTIGATION_BASELINE**：319615241cb33f961905653af0ec831e7060aab1
**DOCUMENT_REVISION_BASELINE**：868b619
**LOCAL_WORKTREE_STATUS**：干净（`git status --short` 无输出，本地验证）
**审计日期**：2026-12-06

---

## 本轮核心任务 vs Phase 2.12 独立审查拒绝理由

| Phase 2.12 独立审查拒绝 | Phase 2.13 纠正 |
|---|---|
| 91 组节点对重复统计 + 分类冲突 | ✅ Python 脚本生成规范化对 + 优先级互斥分类 |
| org_all 证明未追踪 super_admin 分支 | ✅ api_keys.py L92-93 `if not ctx.is_super_admin` 完整追踪 |
| org_all 未证明创建者逐品牌权限约束 | ✅ 条件拆除 + 强制 NOT_PROVEN |
| D7 权威解释冲突未解决 | ✅ Register 三处声明交叉验证 + 优先级 |
| D7-D5 分类错误 | ✅ RELATED（关联矩阵 L50）|

---

## Git 提交链（Phase 2.6 → 2.13）

```
b1bcaea  Phase 2.6 v7 — declare_scope Depends
...
b6e3bbd  Phase 2.8 — 5 部分授权清单
23f88e8  Phase 2.9 — 8 缺陷修复
17ac204  Phase 2.9 — HEAD cleanup
1a75f3e  Phase 2.10 — DAG + 测试编号
524c3f7  Phase 2.11 — DAG 纠正 + V-4 双模式
868b619  Phase 2.12 — 91 组矩阵 + org_all 条件性证明
868b619  PREVIOUS_HEAD = REMOTE_MASTER_HEAD
```

---

## auth 模块源码变化检查

| 文件 | Phase 2.6 后修改 | Phase 2.13 重读 | 关键事实 |
|---|---|---|---|
| resolver.py | 3196152（无后续变更）| ✅ | L79-95 org_admin 继承 + L148-153 brand_role |
| api_keys.py | 3196152 | ✅ | **L92-93 super_admin 跳过 org_all 校验（Phase 2.13 新发现）** |
| api_key_service.py | 3196152 | ✅ | L55 无 creator 参数 + L113-116 动态展开 |
| context.py | 3196152 | ✅ | 缺失 per-brand 字段 |
| middleware.py | 3196152 | ✅ | L81 next(iter) bug |
| dependencies.py | 3196152 | ✅ | require_permission 全局并集 |
| resource_guard.py | 3196152 | ✅ | 只有品牌层隔离 |

---

**— 文档结束 —**
