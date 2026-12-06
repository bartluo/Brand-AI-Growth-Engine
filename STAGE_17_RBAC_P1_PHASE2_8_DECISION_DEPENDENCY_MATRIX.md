# Stage 17 / RBAC P1 / Phase 2.8 — Decision Dependency Matrix

**HEAD 基线**：733000c
**源码调查基线**：3196152
**生成日期**：2026-12-06

---

## 依赖链（RBAC-D7 最核心，阻塞 6 项决策）

```
RBAC-D7 权限码三层分类 ────────────────────────── 🔴 最核心
  │ 定义 SYSTEM / ORGANIZATION / BRAND 三层
  │ 决定 api_key.manage 归属
  │ 决定所有权限码的唯一 scope
  ├─ RBAC-D6 api_key.manage 作用域
  │     └─ APIKEY-D7 委托机制（依赖 RBAC-D6）
  ├─ RBAC-D1 org_admin 继承规则
  │     ├─ APIKEY-D9 organization_all 行为（依赖 D1 答案）
  │     └─ 与 RBAC-D2/D3 共同影响 org_admin 下品牌权限
  └─ RBAC-D8 fail-closed（推荐 A）← 技术独立，可先行
```

---

## 依赖矩阵（全部 14 项）

| 决策 | 前置 | 阻塞 | 被谁阻塞 | 负责 | 当前 |
|---|---|---|---|---|---|
| **RBAC-D7** | 无 | RBAC-D1/D2/D3 签名（角色继承规则影响分类）| **阻塞 D6, D1, D7 本身, 全部实施** | 产品+架构+安全 | **PENDING** |
| **RBAC-D6** | RBAC-D7 | — | **被 D7 阻塞** | 产品+安全+架构 | PENDING |
| **RBAC-D1** | RBAC-D2/D3 | APIKEY-D9 解除 fail-closed | — | 产品+安全 | PENDING |
| **RBAC-D2** | 无 | RBAC-D3 冲突优先级 | — | 产品 | PENDING |
| **RBAC-D3** | RBAC-D2 | — | — | 产品 | PENDING |
| **RBAC-D4** | 无 | — | — | 产品 | PENDING |
| **RBAC-D5** | 无 | — | — | 产品+安全 | PENDING |
| **RBAC-D8** | 无 | — | 技术独立可先行 | 安全 | PENDING |
| **APIKEY-D7** | RBAC-D6 | — | **被 D6 阻塞** | 安全+产品 | PENDING |
| **APIKEY-D1** | APIKEY-D10 | — | — | 产品+安全 | PENDING |
| **APIKEY-D10** | APIKEY-D1 | — | — | 产品+安全 | PENDING |
| **APIKEY-D2** | 无 | — | — | 安全 | PENDING |
| **APIKEY-D4** | 无 | — | — | 产品 | PENDING |
| **APIKEY-D9** | RBAC-D1 | — | **被 D1 阻塞** | 安全 | PENDING |

---

## 阻塞链可视化（从下往上解除阻塞）

```
实施授权
  └─ 第四部分：正式实施授权签署
        └─ 全部前置条件满足
              ├─ 14 项业务决策 APPROVED ─────────────────────┐
              │   ├─ RBAC-D7 (最核心)                          │
              │   │   ├─ RBAC-D6 ── APIKEY-D7                  │
              │   │   └─ RBAC-D1 ── APIKEY-D9 ────────────────┤
              │   ├─ RBAC-D2/D3/D4/D5/D8（技术独立）             │
              │   └─ APIKEY-D1/D2/D4/D10                        │
              ├─ 10 项强制安全修复签署 ────────────────────────┤
              └─ 7 项技术设计确认 ─────────────────────────────┘

强制安全修复不依赖业务决策 — 可先行修复
业务决策必须按依赖顺序签署（D7 → D6/D1 → ... 其余）
```

---

## 并行 vs 串行签署策略

| 组 | 决策 | 关系 | 签署顺序 |
|---|---|---|---|
| **组 0**（技术独立，可先行）| RBAC-D2, D3, D4, D5, D8, APIKEY-D2, D4, D10 | 互相独立，无前置 | **可并行签署** |
| **组 1**（最核心）| **RBAC-D7** | 被组 0（D2/D3）轻微影响 | **单独优先签署** |
| **组 2**（被 D7 阻塞）| RBAC-D6 | D7 签署后才能决定 | **D7 后签署** |
| **组 3**（被 D1 阻塞）| APIKEY-D9 | D1 签署后才能解除 fail-closed | **D1 后签署** |
| **组 4**（依赖 D6）| APIKEY-D7 | D6 签署后 | **D6 后签署** |
| **组 5**（互锁）| APIKEY-D1, APIKEY-D10 | 互相前置 | **共同签署或并行** |
| **组 6** | RBAC-D1 | 被 D2/D3 轻微影响 | **D2/D3 后签署** |

**最优签署路径**：
```
第 1 批（并行 8 项）→ RBAC-D2, D3, D4, D5, D8, APIKEY-D2, D4, D10
第 2 批（核心 1 项）→ RBAC-D7
第 3 批（依赖 2 项）→ RBAC-D6, RBAC-D1
第 4 批（依赖 3 项）→ APIKEY-D7, APIKEY-D9, (APIKEY-D1 + D10 并行)
```

---

## 签署完成判定

```
全部 14 项 = APPROVED
  AND
第一部分 10 项强制安全修复 = 三方签署同意
  AND
第三部分 7 项技术设计 = 双负责人确认
  AND
安全负责人独立复核 = PASS
  AND
架构负责人设计一致性确认 = PASS
  ──────── THEN ────────
第四部分正式实施授权可以进入签署
```

---

**— 文档结束 —**
