# STAGE_17_T4_P3_PRODUCTION_READINESS_P0A2_THREAT_MODEL.md (REVISED)

**修订版本**：REVISED — P0-A.2 设计修订阶段
**日期**：2026-12-05
**约束**：只读分析，不修改任何代码/配置/数据
**修订原因**：P0-A.2 设计修订 R3.1-R3.5

---

## 一、威胁模型边界

| 维度 | 范围 |
|---|---|
| 攻击面 | 5 个 enqueue 入口 + 5 个 Worker 函数 + AuthContext + ResolvedUser |
| 信任边界 | HTTP Router → enqueue → Redis → Worker → DB |
| 假设 | Python 无包级访问控制；任何具备代码引入权的模块可 import 公开函数 |
| 排除 | 真实 JWT 破解、DB 直连攻击、Redis 未授权访问（假设网络隔离） |
| 事实标签 | 每项结论标记 FACT（源码/测试可证）、INFERENCE（合理推断但未实证）、UNKNOWN（无法从现有证据确定）、NOT_VERIFIED（源码路径存在但未真实端到端执行） |

---

## 二、TH-01 ~ TH-21 详细威胁分析

### TH-01：普通 Router 开发者误写 source="system"

| 字段 | 内容 |
|---|---|
| 攻击前提 | Router 开发者在实现新路由时写 `source="system"`（复制粘贴、误解 enqueue 签名） |
| 触发入口 | 新 Router 实现时的代码编写错误 |
| 现有代码行为 | FACT — queue.py L95/L124/L153/L182/L211 `if source == "user":` 仅对 user 做校验，system 源跳过 |
| 是否存在真实可达路径 | FACT — 是（Python 代码可随意改参数值） |
| 潜在影响 | INFERENCE — 该 Router 下所有任务绕过 `_verify_brand_access` + ResolvedUser.load() 反查 |
| 当前控制措施 | FACT — 无（代码 review 是唯一人工控制） |
| 当前控制是否有效 | NOT_VERIFIED — 人工 code review 不是技术控制，效果取决于审查者识别能力 |
| 风险等级 | High |
| 标签 | FACT / INFERENCE / NOT_VERIFIED |

### TH-02：普通内部模块直接调用 enqueue 并传 system — **细分四种子路径**

| 子路径 | 说明 | 可达性 | 影响 | 证据 |
|---|---|---|---|---|
| TH-02a 内部代码能够调用 system enqueue | 任意模块 `from app.worker.queue import enqueue_X; await enqueue_X(..., source="system")` | FACT — 完全可达 | 绕过所有 user 级授权 | 源码 queue.py 函数签名无访问控制 |
| TH-02b 内部代码能够伪造凭证（未来引入后） | 具备签发私钥的模块可签任意凭证 | NOT_VERIFIED（设计层） | 伪造可信身份 | 取决于非对称签名方案是否实施 |
| TH-02c 内部代码能够访问其他品牌 | system 源跳过 `can_access_brand()` | INFERENCE — 同一品牌下实体归属会被 Worker 校验，但**不知道其他品牌的 entity_id** | 跨品牌执行（先需要知道目标 entity_id） | Worker L277 比较 entity.brand_id，但 brand_id 是调用方传入 |
| TH-02d 内部代码能够执行本品牌但未授权操作 | 对本品牌 entity_id，system 源跳过 user 授权 | FACT — 完全可达 | 本品牌但未经用户意图的后台任务 | source="system" Worker 分支只 pass |

**TH-02 整体风险等级**：Critical（架构级开放 + 四种子路径）
**标签**：FACT(a, d) / INFERENCE(c) / NOT_VERIFIED(b)

### TH-03：普通用户通过 HTTP 参数影响 source

| 字段 | 内容 |
|---|---|
| 攻击前提 | Router 把 source 参数暴露为 HTTP query/path 参数 |
| 现有代码行为 | FACT — 当前 7 个 Router 都不传 source 参数（grep 结果） |
| 可达路径 | INFERENCE — 当前否，但架构允许未来有人暴露 |
| 风险等级 | Medium |
| 标签 | FACT / INFERENCE |

### TH-04：伪造 brand_id 执行其他品牌任务

| 字段 | 内容 |
|---|---|
| 攻击前提 | 知道 entity_id + 伪造其他 brand_id |
| 现有代码行为 | FACT — Worker L277 `entity.brand_id != expected → fail` |
| 可达路径 | FACT — 否（Worker 实体归属检查生效） |
| 当前控制是否真实执行 | **NOT_VERIFIED** — 源码路径存在，但 PostgreSQL 密码未知 + GrowthRetest 表空，Worker 未真实执行验证 |
| 风险等级 | Low（源码级防护存在） |
| 标签 | FACT / NOT_VERIFIED |

### TH-05：无用户权限的调用方利用 system 分支执行任务

| 字段 | 内容 |
|---|---|
| 攻击前提 | 调用方知道**同一 brand 下的合法 entity_id**，但本无权限操作该 brand |
| 现有代码行为 | FACT — system 源跳过 enqueue 校验 + Worker entity.brand_id 匹配（传入的 brand_id 和 entity.brand_id 同 brand → 通过）+ Worker system 分支 pass → 任务执行 |
| 可达路径 | FACT — 是 |
| 风险等级 | Critical |
| 与 TH-13 区别 | TH-05 = 无权限调用方利用 system 分支；TH-13 = **可信 system 身份自身缺乏 scope 约束** |
| 标签 | FACT |

### TH-06：任务入队后实体归属发生变化

| 字段 | 内容 |
|---|---|
| 攻击前提 | 实体入队后被迁移到其他 brand |
| 现有代码行为 | FACT — Worker 重新 SessionLocal() 读 entity → entity.brand_id != expected → fail |
| 源码路径 | queue.py L314/L352/L388/L424/L460 `db.get(Entity, entity_id)` → L277 比较 |
| 是否真实执行验证 | **NOT_VERIFIED** — 源码级可证，但 PostgreSQL 密码未知，Worker 未真实执行 |
| 风险等级 | Low（源码防护存在） |
| 标签 | FACT / NOT_VERIFIED |

### TH-07：用户权限撤销后 Worker 继续执行（user 源）

| 字段 | 内容 |
|---|---|
| 攻击前提 | 用户入队后被撤销 brand 权限 |
| 现有代码行为 | FACT — Worker 执行 ResolvedUser.load()（L288-289）重新反查 → can_access_brand()（resolver.py L141）重新判定 → 撤销后 fail-closed |
| 源码路径 | queue.py L286-295 调用 resolver.py L57-141 |
| 是否真实执行验证 | **NOT_VERIFIED** — ResolvedUser.load() 单元测试存在，但 Worker 内真实 DB 调用未执行（PG 密码未知） |
| 风险等级 | Low（源码防护存在） |
| 标签 | FACT / NOT_VERIFIED |

### TH-08：用户被禁用后 Worker 继续执行（user 源）

| 字段 | 内容 |
|---|---|
| 攻击前提 | user.status != "active" |
| 现有代码行为 | FACT — resolver.py L63 `user.status != "active" → load 返回空 accessible_brand_ids → can_access_brand() → False → Worker fail` |
| 源码路径 | resolver.py L62-65 |
| 是否真实执行验证 | **NOT_VERIFIED** — 源码级可证，Worker 内真实 DB 调用未执行 |
| 风险等级 | Low（源码防护存在） |
| 标签 | FACT / NOT_VERIFIED |

### TH-09：Worker 重试时跳过授权（system 源）

| 字段 | 内容 |
|---|---|
| 攻击前提 | max_tries=3 重试时重新走授权链 |
| 现有代码行为 | FACT — Worker 函数每次从头调用（arq 设计）→ system 分支还是 pass |
| 可达路径 | INFERENCE — 重试不绕过授权链，但授权链对 system 本身就不做检查 |
| 风险等级 | Medium（取决于 system 授权链） |
| 是否真实执行验证 | **NOT_VERIFIED** — arq 进程未启动，重试未真实执行 |
| 标签 | FACT / INFERENCE / NOT_VERIFIED |

### TH-10：历史 Redis 旧格式任务绕过新授权逻辑

| 字段 | 内容 |
|---|---|
| 攻击前提 | Redis 存在 P0-A 之前入队的旧格式（str entity_id）任务 |
| 现有代码行为 | FACT — `_validate_job_params` L234 `isinstance(str) → PermissionError → fail-closed` |
| 源码路径 | queue.py L234-241 |
| Redis 中是否真有旧格式任务 | **UNKNOWN**（未连接生产 Redis） |
| 是否真实执行验证 | **NOT_VERIFIED** — fail-closed 逻辑源码级清晰，但未在真实 arq 执行 |
| 风险等级 | Low（源码防护存在） |
| 标签 | FACT / UNKNOWN / NOT_VERIFIED |

### TH-11：未授权任务类型被 system 身份执行

| 字段 | 内容 |
|---|---|
| 攻击前提 | 某个任务类型本应只允许 user 源，但被 system 源执行 |
| 现有代码行为 | FACT — 所有 5 类 Worker 函数共用 `_verify_entity_and_authorize`，无 per-task-type 差异化授权 |
| 可达路径 | FACT — 是 |
| 风险等级 | High |
| 标签 | FACT |

### TH-12：系统身份凭据泄露或被滥用（设计层）

| 字段 | 内容 |
|---|---|
| 攻击前提 | 未来引入的签名凭证被泄露 |
| 可达路径 | NOT_VERIFIED — 当前无凭证机制（设计层分析） |
| 风险等级 | High |
| 标签 | NOT_VERIFIED |

### TH-13：可信系统身份自身缺乏组织、品牌和操作范围约束

| 字段 | 内容 |
|---|---|
| 攻击前提 | 设计实施后，某个 system 身份被错误授予过宽范围 |
| 现有代码行为 | FACT — 当前无任何 brand/org/operation scope 限制 |
| 可达路径 | FACT — 完全可达（无限制） |
| 与 TH-05 区别 | TH-05 = 无权限调用方利用 system 分支；**TH-13 = 已有 system 身份自身 scope 过宽** |
| 风险等级 | Critical |
| 标签 | FACT |

### TH-14：任务执行失败后缺少完整审计

| 字段 | 内容 |
|---|---|
| 现有代码行为 | FACT — 只有 logger.warning 文本日志，无结构化审计表 |
| 可达路径 | FACT — 所有失败/拒绝都无结构化记录 |
| 风险等级 | Medium |
| 标签 | FACT |

### TH-15：多个系统任务并发执行时授权范围混淆

| 字段 | 内容 |
|---|---|
| 现有代码行为 | FACT — arq Worker 每个任务独立处理，无共享 Python 全局状态 |
| 源码级隔离 | FACT — Worker 函数参数 ctx + job_params 每次独立传入 |
| 是否真实执行验证 | **NOT_VERIFIED** — arq 进程未启动，并发隔离未真实观察 |
| 风险等级 | Low（源码防护存在 + arq 设计） |
| 标签 | FACT / NOT_VERIFIED |

---

### TH-16：签发权限被普通业务模块滥用（**新增**）

| 字段 | 内容 |
|---|---|
| 攻击前提 | 签发密钥存储在共享 settings 中，任何模块可 import 并调用签发 |
| 可达路径 | INFERENCE — 取决于密钥存储方式（env var → 理论上进程内所有代码可 access） |
| 现有代码行为 | NOT_VERIFIED — 未引入签发机制（设计层） |
| 风险等级 | Medium |
| 标签 | INFERENCE / NOT_VERIFIED |

### TH-17：签名密钥读取权限过宽（**新增**）

| 字段 | 内容 |
|---|---|
| 攻击前提 | SYSTEM_IDENTITY_SIGNING_KEY 作为 env var 可被任何 subprocess / 日志 / 错误栈捕获 |
| 可达路径 | INFERENCE — 取决于密钥管理方式（进程内 / 环境变量 / 专用密钥服务） |
| 风险等级 | High |
| 标签 | INFERENCE |

### TH-18：system 身份被暂停后，已入队任务仍执行（**新增**）

| 字段 | 内容 |
|---|---|
| 攻击前提 | SystemIdentity 状态改为 suspended 时，Redis 中已有该身份签发的任务 |
| 现有代码行为 | FACT — 当前无暂停机制；设计后 Worker 独立检查 issuer status="active" |
| 可达路径 | INFERENCE — 凭证短期有效（5 min）可缓解，但不消除 |
| 风险等级 | Medium |
| 标签 | FACT / INFERENCE |

### TH-19：授权范围收窄后，已入队任务仍执行（**新增**）

| 字段 | 内容 |
|---|---|
| 攻击前提 | 系统身份 brand_scope 被收窄时，已入队任务仍使用旧范围 |
| 现有代码行为 | INFERENCE — Worker 每次重新验证 scope，但**任务已入队时 scope 已写入 Redis** |
| 风险等级 | Medium |
| 标签 | INFERENCE |

### TH-20：正在执行的长任务无法及时取消（**新增**）

| 字段 | 内容 |
|---|---|
| 攻击前提 | Worker 正在执行 pipeline（可能耗时数分钟），此时身份被撤销 |
| 可达路径 | INFERENCE — 当前无取消机制（arq max_tries 只处理失败重试） |
| 风险等级 | Medium |
| 标签 | INFERENCE |

### TH-21：Redis 数据丢失或恢复后，nonce 状态不一致（**新增**）

| 字段 | 内容 |
|---|---|
| 攻击前提 | Redis 重启导致 SETNX 的 nonce 记录丢失 |
| 可达路径 | INFERENCE — Redis 非持久化时可能发生 |
| 风险等级 | Medium |
| 标签 | INFERENCE |

---

## 三、风险统计（修正后）

| 风险等级 | 数量 | 威胁编号 |
|---|---|---|
| **Critical** | 3 | TH-02（内部模块伪造）、TH-05（合法 entity + 伪造权限）、TH-13（可信 system 自身 scope 过宽） |
| **High** | 4 | TH-01（Router 误写）、TH-11（无任务白名单）、TH-12（凭证泄露）、TH-17（密钥权限过宽） |
| **Medium** | 8 | TH-03（HTTP 参数暴露）、TH-09（重试弱链）、TH-14（审计不足）、TH-16（签发滥用）、TH-18（暂停后已入队任务）、TH-19（scope 收窄后已入队任务）、TH-20（长任务无法取消）、TH-21（Redis nonce 丢失） |
| **Low** | 6 | TH-04 / TH-06 / TH-07 / TH-08 / TH-10 / TH-15 — 源码级防护存在，但均 NOT_VERIFIED（Worker 未真实执行） |
| **总计** | **21** | TH-01~TH-21。TH-02a~d 仅作为 TH-02 的子路径，不重复计数。

---

## 四、源码路径 vs 真实执行 — 关键区分

以下威胁的"已防护"结论**是源码级可证，但未真实 Worker 端到端执行**：

| 威胁 | 源码防护存在 | 真实执行验证 | 标签 |
|---|---|---|---|
| TH-04 伪造 brand_id | ✅ Worker L277 entity.brand_id 比较 | ❌ PG 密码未知 | NOT_VERIFIED |
| TH-06 实体归属变化 | ✅ Worker 重新读 DB + 比较 | ❌ PG 密码未知 | NOT_VERIFIED |
| TH-07 用户权限撤销 | ✅ ResolvedUser.load() + can_access_brand() | ❌ PG 密码未知 | NOT_VERIFIED |
| TH-08 用户禁用 | ✅ ResolvedUser.load() status 检查 | ❌ PG 密码未知 | NOT_VERIFIED |
| TH-10 旧格式任务 | ✅ isinstance(str) fail-closed | ❌ arq 未启动 | NOT_VERIFIED |
| TH-15 并发隔离 | ✅ arq 天然隔离（设计级） | ❌ arq 未启动 | NOT_VERIFIED |

**不得将 NOT_VERIFIED 的源码防护写成真实端到端 PASS**。

---

## 五、最终风险判定（REVISED）

# **SYSTEM_IDENTITY_NOT_ESTABLISHED**

**当前 0 处真实伪造调用方，不构成安全证明。**

Critical：3 项（全部 FACT 可达）
High：4 项
Medium：7 项
Low：6 项（**全部源码级防护，均 NOT_VERIFIED 真实 Worker 执行**）

所有 Low 级别威胁的"已防护"结论是源码可证，不是真实执行证。必须在 Worker 进程 + PostgreSQL 密码恢复后重新端到端验证。
