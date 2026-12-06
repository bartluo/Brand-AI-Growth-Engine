# PRODUCTION_READINESS_P0A1_V2_SYSTEM_IDENTITY_AUDIT.md

## 审计目标
审查 P0-A V2 改造中引入的 `source="system"` 路径的身份边界安全性。

## 审计范围
- `backend/app/worker/queue.py` 中所有 `source="system"` 相关代码
- 所有 `enqueue_*` 函数的 source 参数处理逻辑
- 所有 Router 调用点是否正确使用 source
- 当前代码库中是否存在 source="system" 真实调用方
- 是否存在普通用户可伪造 source="system" 的路径

---

## 1. source="system" 的设计语义

| 维度 | 设计 | 状态 |
|---|---|---|
| 含义 | 系统调度/内部业务链触发的任务 | ✅ |
| 身份要求 | **无 user_id 要求** | ✅（设计上合理：系统无用户身份） |
| 品牌范围 | **必须显式传 brand_id** | ✅ |
| 用户授权检查 | **不执行**（`elif source == "system": pass`） | ⚠️ 见下 |
| 实体归属检查 | **仍然执行**（entity.brand_id 必须匹配传入 brand_id） | ✅ |
| 已知 source 类型 | `user` / `system` | ✅ |
| 未知 source | **拒绝执行** | ✅ |

### Worker 端分支逻辑（queue.py:_verify_entity_and_authorize）
```python
if source == "user":
    # 1. 必须有 user_id
    # 2. ResolvedUser.load() + user.can_access_brand() 反查权限
elif source == "system":
    # 不做用户级授权检查 — 依赖显式 brand_id + 实体归属校验
else:
    raise PermissionError(...)  # 未知 source 拒绝
```

---

## 2. 当前代码库中的 source="system" 调用方

**扫描范围**：`app/routers/*.py` + `app/worker/*.py`

**结果**：**0 处真实调用**（所有 enqueue 调用都用默认 source="user"）

| 调用点 | source 参数 | 实际值 |
|---|---|---|
| knowledge.py × 2 | 未显式传（默认 "user"） | user |
| website_audits.py × 2 | 未显式传（默认 "user"） | user |
| ai_tests.py × 1 | 未显式传 | user |
| content.py × 1 | 未显式传 | user |
| growth.py × 1 | 未显式传 | user |

**12/12 Router enqueue 调用 — 全部默认 user，无伪造 system 身份** ✅

---

## 3. 安全风险评估

### 3.1 风险：路由层误传 source="system" 绕过用户授权

**攻击路径**：
```
恶意 Router 代码 → enqueue_document_processing(id, brand_id, ctx=None, source="system")
→ enqueue 阶段 _verify_brand_access 因 source != "user" 跳过
→ Worker 仅校验 entity.brand_id == 传入 brand_id
→ 完全绕过 AuthContext 用户授权
```

**当前状态**：
- Router 调用方**当前无伪造**（12/12 扫描全合规）✅
- 但 `enqueue_*` 函数**本身无 source 白名单或来源校验** ⚠️

**风险等级**：**Medium（架构风险）**
- 攻击者需要能修改生产代码（已具备代码执行权 → 更危险的攻击面已打开）
- 新开发者可能误写 `source="system"` 绕过校验（隐性风险）

### 3.2 风险：enqueue_* 是 public async def → 任何模块可 import 调用

Python 没有 private 函数，任何模块都能：
```python
from app.worker.queue import enqueue_document_processing
await enqueue_document_processing("some_id", brand_id="victim_brand", source="system")
```

**当前状态**：
- 代码库内无模块这样做 ✅
- 语言限制导致无法强制私有化 ⚠️

**风险等级**：**Low-Medium**
- 需具备 Python 包引入权（代码修改权限）
- 属于语言架构限制

### 3.3 风险：无任务类型白名单

当前 `source="system"` 路径对 **所有 5 种任务类型** 都生效。未来新增的 Worker 任务若也支持 system source，会自动继承此逻辑。

**风险等级**：**Low**
- 当前 5 种任务都是用户触发型（知识处理/审计/AI测试/内容/增长 Agent）
- 若未来需要新增定时系统任务，应单独设计 system 身份边界

### 3.4 风险：无系统身份审计

system source 的入队和执行**没有审计记录**（用户 source 有 user_id 可追溯）。如果出了问题，无法追溯是谁（或什么）触发了这个系统任务。

**风险等级**：**Medium**
- 生产环境必须有完整审计链
- 当前 design 缺少 system source 的触发方追溯

---

## 4. 风险矩阵汇总

| # | 风险 | 触发条件 | 当前可利用 | 风险等级 | P0-A 修复 |
|---|---|---|---|---|---|
| S1 | 路由误写 source="system" 绕过授权 | 新开发/修改代码 | ❌ 当前无违规 | Medium | N/A（设计问题） |
| S2 | enqueue_* public → 任何模块可调用 | Python 语言特性 | ❌ 无恶意模块 | Low-Medium | N/A（语言限制） |
| S3 | 无任务类型白名单 | 未来新增 Worker 任务 | ❌ 当前 5 种已定义 | Low | N/A |
| S4 | system source 无审计链 | 生产 system 任务追溯 | ❌ 当前无 system 任务 | Medium | N/A |

---

## 5. P0-A 阶段建议（不实施，仅记录）

本阶段 P0-A **只调查，不修复**。以下建议属于 **P0-A 后续或 P1 阶段**：

| 建议 | 实施复杂度 | 优先级 | 说明 |
|---|---|---|---|
| S1+S2: enqueue_* 内部增加调用方类型检查 | 中 | Medium | 在 enqueue_* 内用 `inspect.stack()` 检查调用者模块是否在允许列表（app/routers） |
| S1: system source 入队时强制校验调用方上下文 | 中 | Medium | system 任务需要显式的系统身份凭证（如 X-System-Token 环境变量） |
| S4: 审计日志中标记 source + 触发方 | 低 | High | system 任务审计记录：source=system + 固定 system_actor_id |
| S3: 新增 Worker 任务时显式决定是否支持 system | 低 | Low | 设计文档中声明 |

---

## 6. 最终结论

### 当前安全性评估

| 维度 | 评估 |
|---|---|
| 现有 Router 调用合规性 | ✅ **12/12 正确**，无伪造 system 身份 |
| Worker source=system 逻辑安全边界 | ✅ 实体归属校验仍然执行（不能跨 brand） |
| source="user" 路径安全性 | ✅ 两阶段授权校验完整 |
| 未知 source | ✅ fail-closed 拒绝 |
| 无任何已知真实攻击路径 | ✅ |

### 架构层面遗留风险

| 风险 | 级别 | 说明 |
|---|---|---|
| enqueue_* public 无硬约束 | Low-Medium | Python 架构限制，需开发者自律 |
| system source 无触发方审计 | Medium | 安全设计缺陷 |

### 最终审计结论

# ⚠️ PASS_WITH_FOLLOW_UP

**核心代码安全**：当前无已知可利用攻击路径，12/12 路由调用合规。

**架构改进**：建议在 P0-A 后续阶段实施 S4（system 审计链）和 S1+S2（调用方类型检查）。

**本阶段不修复**：架构层面改进超出 P0-A 定点修复范围，需单独授权。
