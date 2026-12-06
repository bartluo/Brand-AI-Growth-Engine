# Stage 17 / RBAC P1 / Phase 2.9 — Decision Dependency Matrix (REVISED)

**HEAD 基线**：b6e3bbd
**修订日期**：2026-12-06
**修订原因**：Phase 2.8 审计发现循环依赖（D1/D7 双向、D1/D10 双向、D2/D3/D7 循环）

---

## 修复后的有向无环依赖图（DAG）

```
LEVEL 0（无前置 — 可先行签署）
  ├─ RBAC-D2  TeamMember 角色传递
  ├─ RBAC-D4  Team 跨组织（A=不允许）
  ├─ RBAC-D5  多组织默认 org（D=不设默认）
  ├─ RBAC-D8  无 brand_id fail-closed（A=拒绝）
  ├─ APIKEY-D2  super_admin API Key（B=不需要）
  ├─ APIKEY-D4  空白 permission_codes（A=保持）
  └─ APIKEY-D7  委托授权机制（A=不允许）

LEVEL 1（依赖 Level 0）
  ├─ RBAC-D3  UBP vs TeamMember 冲突优先级（依赖 D2）
  └─ APIKEY-D10  创建者删除 Key 行为（独立，但建议与 D1 共同决策）

LEVEL 2（最核心 — 不被任何业务决策阻塞，阻塞 D1/D6）
  └─ RBAC-D7  权限码三层分类 ⭐⭐⭐ 最核心

LEVEL 3（依赖 D7）
  ├─ RBAC-D1  org_admin 继承规则 ⭐（依赖 D7 定义继承的"权限集合"）
  └─ RBAC-D6  api_key.manage 作用域 ⭐（依赖 D7 确定 api_key.manage 归属 SYSTEM/ORG/BRAND）

LEVEL 4（依赖 D1）
  └─ APIKEY-D9  organization_all 行为

LEVEL 5（独立但建议与 D1/D10 共同）
  └─ APIKEY-D1  创建者降级 Key 跟随收缩

APIKEY-D1 / APIKEY-D10 修正说明：
  旧 Phase 2.8 声称 D1→D10→D1 循环 ❌
  Phase 2.9 修正：D1 和 D10 是**独立问题**
  - D1 问：创建者降级后 Key 是否跟随？
  - D10 问：创建者删除后 Key 是否 revoke？
  - 二者决策方向无关（一个处理用户状态变化，一个处理用户实体删除）
  → 无需串行，可并行或共同决策包

RBAC-D1 / RBAC-D7 修正说明：
  旧 Phase 2.8 声称 D1 和 D7 互相阻塞 ❌
  Phase 2.9 修正：
  - D7（三层分类）不依赖 D1（org_admin 继承规则）— D7 是最核心架构决策
  - D1 依赖 D7 — "继承全部品牌权限" 的前提是 D7 先定义"哪些权限属于品牌级"
  → 顺序：D7 先签 → D1 签署

---

## 14 项决策完整依赖表

| 决策 | 前置 | 被谁阻塞 | 推荐顺序 | 负责 | 当前 |
|---|---|---|---|---|---|
| **RBAC-D7** | **无** | **阻塞 D1, D6** | **Level 2 最核心** | 产品+架构+安全 | PENDING |
| RBAC-D2 | 无 | D3 | Level 0 | 产品 | PENDING |
| RBAC-D4 | 无 | — | Level 0 | 产品 | PENDING |
| RBAC-D5 | 无 | — | Level 0 | 产品+安全 | PENDING |
| RBAC-D8 | 无 | — | Level 0 | 安全 | PENDING |
| APIKEY-D2 | 无 | — | Level 0 | 安全 | PENDING |
| APIKEY-D4 | 无 | — | Level 0 | 产品 | PENDING |
| APIKEY-D7 | 无 | — | Level 0 | 安全+产品 | PENDING |
| RBAC-D3 | **D2** | — | Level 1 | 产品 | PENDING |
| **RBAC-D1** | **D7** | 阻塞 APIKEY-D9 | **Level 3（依赖 D7）** | 产品+安全 | PENDING |
| **RBAC-D6** | **D7** | — | **Level 3（依赖 D7）** | 产品+安全+架构 | PENDING |
| APIKEY-D9 | **D1** | — | Level 4 | 安全 | PENDING |
| APIKEY-D1 | **独立** | — | Level 5（与 D10 共同）| 产品+安全 | PENDING |
| APIKEY-D10 | **独立** | — | Level 1（与 D1 共同）| 产品+安全 | PENDING |

---

## 最优签署路径（Phase 2.9 修正版）

```
═══════════════════════════════════════════════════════════════════════════
第 1 批 — Level 0（7 项并行，无前置）
═══════════════════════════════════════════════════════════════════════════
├─ RBAC-D2（TeamMember 传递 — 推荐 A 是）
├─ RBAC-D4（Team 跨组织 — 推荐 A 不允许）
├─ RBAC-D5（多组织默认 org — 推荐 D 不设默认）
├─ RBAC-D8（fail-closed — 推荐 A 拒绝 403）
├─ APIKEY-D2（super_admin Key — 推荐 B 不需要）
├─ APIKEY-D4（空白 permission_codes — 推荐 A 保持）
└─ APIKEY-D7（委托授权 — 推荐 A 不允许）

═══════════════════════════════════════════════════════════════════════════
第 2 批 — Level 1（2 项并行，依赖 D2）
═══════════════════════════════════════════════════════════════════════════
├─ RBAC-D3（UBP vs TeamMember — 推荐 B UBP 优先，依赖 D2 签署）
└─ APIKEY-D10（创建者删除 — 推荐 A 自动 revoke，独立）

═══════════════════════════════════════════════════════════════════════════
第 3 批 — Level 2（⭐ 最核心 1 项，不被任何业务阻塞）
═══════════════════════════════════════════════════════════════════════════
└─ RBAC-D7（权限码三层分类 — 核心决策）

═══════════════════════════════════════════════════════════════════════════
第 4 批 — Level 3（2 项并行，依赖 D7）
═══════════════════════════════════════════════════════════════════════════
├─ RBAC-D1（org_admin 继承 — 推荐 C 混合）
└─ RBAC-D6（api_key.manage 作用域 — 推荐 D 分层）

═══════════════════════════════════════════════════════════════════════════
第 5 批 — Level 4+5（2 项并行，无前置）
═══════════════════════════════════════════════════════════════════════════
├─ APIKEY-D9（organization_all — 推荐 C 不允许无上下文，依赖 D1）
└─ APIKEY-D1（创建者降级 — 推荐 C 可选 mode，独立）
```

---

## 签署完成判定（不变）

```
14 项全部 = APPROVED
  AND
第一部分 10 项强制安全修复三方签署同意
  AND
第三部分 7 项技术设计双负责人确认
  ── THEN ──
第四部分正式实施授权可进入签署
```

---

**— 文档结束 —**
