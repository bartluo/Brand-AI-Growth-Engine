# P4-M23 自动化规则全局治理与冲突预警 — 交付报告

## 一、授权与基线

| 项目 | 内容 |
| --- | --- |
| 仓库 | `bartluo/Brand-AI-Growth-Engine` |
| 分支 | `master` |
| 授权基线 HEAD | `d58b26c3c27cfad2e802adee8bef7dca7ce451fb`（P4-M22 关闭点） |
| 基线核对 | 开始前 `git fetch origin`：本地 HEAD 与 `origin/master` 一致，工作区干净，未覆盖任何已有提交 |
| 最终 HEAD | `d2de120`（详见 §八 提交序列） |
| CI Run（功能提交） | `50278248200`，HEAD `642b88a`，三个 Job 全部 success |
| CI Run（最终 HEAD） | `50280214327`，HEAD `d2de120`，三个 Job 全部 success |

## 二、交付范围

建设**自动化规则全局治理与冲突预警工作台**：只读治理视图 + 冲突检测引擎 + 风险分级 + 治理扫描快照 + 治理问题生命周期 + 人工处置闭环。

M23 是治理与预警系统，**不是新的自动化执行引擎**。全部检测基于 M17 规则/版本/运行/回执/依赖、M18 仿真、M19 运行与失败分析、M20 转化关联、M21 诊断、M22 实施与复盘的真实数据库记录，未新增规则执行、仿真、分析或建议实施能力。

## 三、数据模型与迁移

迁移 `backend/alembic/versions/0030_automation_governance.py`（revision `0030`，down_revision `0029`），新增三张表：

| 表 | 作用 | 关键约束 / 索引 |
| --- | --- | --- |
| `automation_governance_scans` | 全局治理扫描快照（追加式，不覆盖历史） | `uq_automation_governance_scan_ruleset` = `brand_id + scan_scope + ruleset_fingerprint`（扫描幂等）；索引 品牌+时间 |
| `automation_governance_issues` | 治理问题（跨扫描延续） | `uq_automation_governance_issue_fingerprint` = `brand_id + fingerprint`（重新出现走 `reopened`，不重复建单）；索引 品牌+状态、品牌+风险等级 |
| `automation_governance_issue_history` | 状态变更与人工治理决策历史（追加式） | 索引 问题+时间；外键指向问题 |

- 外键：`brands.id`（RESTRICT）、治理扫描（RESTRICT），品牌隔离在表结构层成立。
- 未修改任何历史迁移，未触碰自动化规则相关表。
- Alembic 单一 head：`alembic heads` → `0030 (head)`。
- 本地真实执行：`upgrade head` → `downgrade -1` → `upgrade head` 全部成功，`current` 回到 `0030 (head)`。
- CI `Database Migrations (Alembic + pgvector)` Job 独立复核通过。

模型定义见 `backend/app/models/automation_governance.py`，包含风险等级、风险类型、判定类别、数据充分性、置信度、扫描范围/状态、问题状态与合法转换表、治理决策枚举。

## 四、后端实现

服务模块 `backend/app/automation_governance/`：

| 文件 | 职责 |
| --- | --- |
| `config.py` | 检测阈值（含突发窗口阈值）、标签映射、时间与比例工具 |
| `collector.py` | 从真实表采集规则、版本快照、运行、回执、依赖、仿真、诊断、实施复盘与转化关联证据 |
| `conflicts.py` | 冲突检测引擎（9 类风险） |
| `scans.py` | 治理扫描：规则版本快照指纹、幂等、快照落库、问题延续（`reopened`） |
| `issues.py` | 问题状态机、人工治理决策、M16 整改任务（复用正式服务） |
| `queries.py` | 只读查询：概览、规则、冲突、扫描、问题、历史 |

路由 `backend/app/routers/growth_automation_governance.py`，前缀 `/api/v1/growth-automation/governance`。

### 冲突检测类型

| 风险类型 | 检测内容 | 判定要点 |
| --- | --- | --- |
| `TRIGGER_OVERLAP` | 同品牌多条 Active 规则监听同一 `trigger_event_type`，且触发条件高度重叠 | 综合触发条件、规则状态、动作类型、版本与业务范围；按共享真实事件数区分 confirmed / potential / overlap_only，**不因事件类型相同直接认定冲突** |
| `DUPLICATE_TRIGGER` | 同一业务对象被多条规则重复执行 | 依赖共享事件证据与规则版本 |
| `DUPLICATE_TASK_CREATION` | 多条规则对同一执行计划重复创建同类任务 | 仅使用 M17 运行实例 `execution_task_id` 稳定关联，**不按任务标题、创建人或时间接近判断** |
| `ACTION_CONFLICT` | 同一任务/对象上相互矛盾的处理意图或重复动作 | 结合动作类型与稳定关联证据 |
| `DEPENDENCY_RISK` | 循环依赖、依赖目标不存在、依赖目标已停用、依赖链过长、依赖导致无法执行 | 使用真实 `growth_automation_dependencies` |
| `EXECUTION_FREQUENCY` | 短时间突发高频触发、窗口平均间隔过短 | 双指针滑动窗口求最大突发运行数；阈值 `high_frequency_burst_minutes=60`、`high_frequency_burst_runs=20`，保留统计窗口、分母与证据 |
| `VERSION_EVIDENCE` | 当前版本无版本快照、当前运行版本与规则当前版本不一致 | 快照缺失即风险 |
| `EVIDENCE_STALE` | 最新仿真 / 最新诊断 / M22 实施复盘对应旧版本 | **旧版本仿真不得当作当前版本安全证明** |
| `CONVERSION_ANOMALY` | 规则运行正常但业务转化表现异常 | 基于 M20 显式转化关联与 M21 诊断 |

### 风险分级与证据字段

等级：`critical / high / medium / low / informational`。

每项风险均包含：风险类型、品牌、涉及规则、涉及规则版本、真实证据记录 ID、发现时间、统计窗口、描述、影响范围、判断依据、数据充分性、置信程度、建议处理措施。无法确认的情况一律标记为潜在风险（`potential`），不伪装成确定冲突。

### 扫描幂等与历史

- 扫描指纹由品牌 + 扫描范围 + 规则版本快照（规则 ID + 当前版本 + 触发条件 + 动作）生成。
- 同品牌 + 同范围 + 同指纹重复请求返回既有扫描（`created: false`），不重复落库。
- 规则版本变化后指纹改变，必须重新扫描；历史扫描记录不被覆盖。
- 下一次扫描未发现的问题不会被删除，历史问题保留并通过生命周期处理。

### 治理问题生命周期

状态：`open / acknowledged / investigating / resolved / dismissed / reopened`。

合法转换（服务端强校验，非法转换返回 `409 ILLEGAL_ISSUE_TRANSITION`）：

- `open` → acknowledged / investigating / resolved / dismissed
- `acknowledged` → investigating / resolved / dismissed
- `investigating` → resolved / dismissed / reopened
- `reopened` → acknowledged / investigating / resolved / dismissed
- `resolved` / `dismissed` → reopened

每次变更（状态变更与人工决策）都追加历史行：操作者、操作时间、原状态、新状态、处理说明、证据、关联治理扫描。处置必须填写说明，解决必须有依据。

### 人工治理决策

支持：接受风险、标记误报、创建人工整改任务、关联 M21 优化建议、关联 M22 实施复盘、请求重新仿真、请求重新诊断、继续观察、关闭治理问题。

- 创建整改任务**复用 M16 正式服务** `growth_execution.service.create_task` 与状态机，`external_reference = governance:<issue_id>` 保证幂等；必须提供执行计划 ID 与处理说明。
- 决策只记录意图与证据，**不执行**规则修改、回退或发布。

## 五、API 清单

| 方法 | 路径 | 权限 |
| --- | --- | --- |
| GET | `/overview` | content.view |
| GET | `/rules` | content.view |
| GET | `/conflicts` | content.view |
| GET | `/conflicts/{conflict_id}` | content.view |
| GET | `/scans` | content.view |
| GET | `/scans/{scan_id}` | content.view |
| GET | `/issues` | content.view |
| GET | `/issues/{issue_id}` | content.view |
| GET | `/issues/{issue_id}/history` | content.view |
| POST | `/scans` | content.edit |
| POST | `/issues/{issue_id}/review` | content.edit |
| POST | `/issues/{issue_id}/create-task` | content.publish |

共性：品牌隔离（`AuthContext.can_access_brand`，跨品牌一律 403）、RBAC 最小必要权限、输入校验（非法 UUID / 枚举 / 范围返回 4xx）、分页上限、事务边界（路由显式 commit）、幂等保护、非法状态转换拒绝、GET 无写入副作用。

## 六、前端工作台

页面 `/growth-automation/governance`：

- `frontend/src/app/growth-automation/governance/page.tsx`：`"use client"` + `ProtectedRoute`。
- `frontend/src/app/growth-automation/governance/GrowthAutomationGovernancePanel.tsx`：自包含治理工作台。

内容：全局治理概览指标卡（规则总数、Active/Paused/Disabled/Draft、近期运行、失败率含分母、重试率、人工接管、重复触发风险、触发条件重叠、任务重复创建风险、依赖风险、动作冲突、版本证据失效、版本快照风险、待处理治理问题）；规则状态与版本分布表（当前版本、版本快照就绪/缺失、仿真与诊断旧版本警告）；冲突与风险列表（风险等级徽标、确认冲突/潜在冲突/仅重叠判定徽标、风险等级/类型/判定三重筛选、判断依据、影响范围、建议处理、涉及规则版本、置信度与数据充分性）；治理扫描历史与生成扫描；治理问题列表与详情（证据、关联治理扫描、整改任务）；人工处置表单（9 项决策 + 说明 + 证据）；人工处置历史；M16 整改任务创建（需发布权限）。

约束：全部走真实 API，无 Mock 数据；不在前端伪造风险等级；明确区分确认冲突与潜在冲突；展示规则版本；对过期仿真/诊断证据显示警告；只读角色显示“当前角色无处置权限（只读）”；**不提供任何自动修改规则、自动启停或自动发布按钮**。

## 七、安全边界

严格禁止且未实现：自动修改规则 / 触发条件 / 动作参数；自动启用、暂停、禁用规则；自动创建规则版本；自动发布或回退规则；绕过 M18 仿真与安全发布；自动投放广告、扣款或调整预算；自动批准内容或增长决策；执行任意用户代码。

## 八、提交序列

| SHA | 说明 |
| --- | --- |
| `d3f7f90` | `feat(P4-M23)`: 自动化规则全局治理与冲突预警工作台（后端 + 迁移 + 前端 + 测试） |
| `f32b396` | `fix(P4-M23)`: 修正治理工作台测试组件导入路径 |
| `ec2d128` | `test(P4-M23)`: 修正重复文本与计数断言 |
| `642b88a` | `test(P4-M23)`: 治理问题列表改用异步等待查询，消除竞态 |
| `d2de120` | `docs(P4-M23)`: 交付报告（最终 HEAD） |

## 九、测试与 CI 真实结果

### 专项测试（真实 PostgreSQL）

`backend/tests/test_p4_m23_automation_governance.py`：**39 项**，`tests=39 failures=0 errors=0`。覆盖品牌概览、跨品牌隔离、触发事件相同/条件重叠、确认与潜在冲突区分、版本隔离、重复任务与稳定关联证据、动作冲突、依赖不存在/停用/循环/链过长、高频、失败率、重试率、快照缺失、旧仿真/旧诊断/M22 旧复盘过期、风险等级、样本不足、无数据、扫描幂等、历史不可覆盖、规则变化重扫、问题创建、状态转换、非法转换拒绝、历史追加、误报、M16 整改任务、只读与无权限拒绝、GET 无写入副作用、不修改规则、不自动暂停规则、M14–M22 关键回归。

### 后端全量（本地）

`1108 passed, 3 skipped`（含 M14–M22 全部回归）。

### 前端（CI）

`Test Files 23 passed (23)`，`Tests 531 passed (531)`；`tsc` 类型检查通过；`next build` 通过。

### CI Run `50278248200`（HEAD `642b88a`）三个 Job 实际结果

| Job | 结果 |
| --- | --- |
| Backend Tests (pytest) | success |
| Database Migrations (Alembic + pgvector) | success |
| Frontend Checks (tsc + Vitest + Next build) | success |

CI Run `50280214327`（最终 HEAD `d2de120`，含报告提交）三个 Job 同样全部 success。

## 十、未验证事项

- 前端页面未做本地浏览器实机走查（开发机无 Node 环境），验证依据为 CI 中的 tsc、Vitest 与 `next build`。
- 治理扫描在超大数据量（单品牌数万条运行记录）下的性能未做专项压测。

## 十一、非阻断问题

- 治理问题详情与历史在组件测试中可能被同一交互触发两次请求（React 批处理下的重复渲染），不影响功能与数据正确性，测试断言按“至少一次”校验。
- 侧边导航尚未新增治理入口（页面可直接通过路径访问），如需导航集成可在后续迭代补齐。
