# Stage 17 现状调查报告（STAGE_17_CURRENT_STATE_DISCOVERY_REPORT）

> 阶段：`STAGE_17_DISCOVERY_AND_PLANNING`（仅调查与规划，**未做任何代码改动**）
> 调查日期：2026-11-30（Asia/Shanghai，UTC+08:00）
> 前置基线：Stage 16.1.1 已正式关闭（[STAGE_16_1_1_FORMAL_CLOSURE_REPORT.md](file:///d:/Brand%20AI%20Growth%20Engine/STAGE_16_1_1_FORMAL_CLOSURE_REPORT.md)），基线代号 `STAGE_16_1_1_ACCEPTED_BASELINE`，184/184 测试通过、迁移 0013、守卫 134/134、隔离 16/16。
> 方法：只读盘点（3 个并行代码库探查 + 主代理关键事实复核），所有结论附文件依据，区分【已实现】【部分实现】【未实现】【缺陷/风险】。

---

## 0. 调查范围对照（指令 15 项）

README/架构文档、Git 状态/分支、目录、Backend 模块、Frontend 模块、DB 模型、API 路由、权限结构、已有功能、未完成任务、TODO、测试覆盖、规划文件——均已覆盖，结论见下文各节。

---

## 1. 系统已经具备 / 已完成的功能

### 1.1 后端业务能力（M01–M15 全部已落地并有测试）

| 业务域 | 模块 | 关键能力 | 主要位置 |
|---|---|---|---|
| 品牌/产品/事实 | M01 | 品牌、产品、品牌事实 CRUD | [routers/brands.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/brands.py)、products、facts |
| AI 可见性 | M02/M08 | AI 平台、问题库、测试运行、结果与引用、人工录入通道 | routers/ai_tests、questions；adapters/ai_platform |
| 知识引擎 | M03 | 文档解析（pypdf/python-docx）、分块、pgvector 语义检索 | knowledge/、adapters/embedding |
| 官网诊断 | M04 | 受限 BFS 爬虫、SSRF 防护、playwright 渲染（可降级 httpx）、评分 | audits/ |
| GEO 内容工厂 | M05 | 选题、内容资产、版本、审核流 | routers/content、content_factory/ |
| 权威信源 | M06 | 信源采集与核验 | authority/、routers/authority_sources |
| 竞品情报 | M09 | 竞品档案、快照、对比 | routers/competitors、models/competitor |
| 增长 Agent | M10 | 增长任务、Agent 运行、人工审批、任务日志 | routers/growth、growth/ |
| 内容策略 | M12 | 策略、聚类、缺口、平台版本、表现 | routers/content_m12 |
| 增长策略 | M13 | 诊断、策略、计划、计划项、复测、健康分 | routers/growth_m13 |
| 商业化 | M14 | AI 成本中心、预算、4 套餐配额（超限 429）、审计日志 | commercial/、models/billing |
| RBAC 多租户 | M15/Stage16 | 组织/团队/成员/6 角色 31 权限 82 映射、API Key 作用域、统一认证、审计 | auth/、routers/rbac、api_keys |

【已实现】队列：arq + Redis，5 类异步任务（文档/审计/AI 测试/内容/Agent），max_tries=3（[worker/queue.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/worker/queue.py)）。
【已实现】LLM 双轨适配器（OpenAI 兼容）、统一重试退避、成本归集、提示注入检测（security/prompt_injection）。
【已实现】离线向量化（jieba + HashingVectorizer，真实非假数据），pgvector cosine 检索。

### 1.2 前端能力

Next.js 15 App Router + React 19 + TS strict + Tailwind + echarts。**18 个路由页面全部已实现且接真实 API，无空壳页**：login、register、系统总览、dashboard、brands、products、facts、knowledge（轮询）、search、audits、questions、ai-tests、ai-metrics、content、authority、competitors、growth、reports、audit-logs（super_admin）。统一 API client [src/lib/api.ts](file:///d:/Brand%20AI%20Growth%20Engine/frontend/src/lib/api.ts)，含 token 主动刷新与 401 单飞重试。

### 1.3 安全与多租户（Stage 16.1.1 已验收）

- 中间件链（外→内）：SecurityHeaders → CORS → RateLimit → Audit → BrandAccess → Auth → 路由。
- 双身份归一 `AuthContext`（JWT / X-API-Key / 匿名）；`ResolvedUser` 实时查库取权限，super_admin 标志来自 DB 而非 token。
- 三层守卫：端点级 `require_permission/role/authenticated`（183 处依赖、134/134 业务端点覆盖）+ 品牌上下文中间件 + 资源归属 `require_resource_brand/org`。
- 生产启动 fail-closed：缺 `RBAC_STRICT=true`、默认 JWT secret、env Key 全权等均拒绝启动。
- 审计：每请求一条 AuditLog（含 403），敏感参数脱敏，不记明文凭证。

---

## 2. 当前技术架构

- **后端**：FastAPI 0.115 + SQLAlchemy 2.0（同步 engine，连接池 10+20）+ Alembic 1.13 + Pydantic 2.9 + PostgreSQL 17（pgvector）+ Redis 7 + arq；Python 虚拟环境 `.venv`。入口 [app/main.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/main.py)，`create_app()` 挂载 20 个 router。
- **前端**：Next.js 15.5（App Router，文件即路由）+ React 19 + TS 5.7 strict + Tailwind 3.4 + echarts 5.5；无独立状态/路由/UI/请求库，无 Redux/Context。
- **部署**：docker-compose（dev：PG 5434 / Redis 6380）；docker-compose.prod（PG16+pgvector、Redis、backend、worker、frontend、Nginx TLS、pg_backup 每日备份留 30 天，强制 RBAC_STRICT/REQUIRE_API_KEY）。Dockerfile、migrate.sh、backup.sh、nginx.conf 齐备。
- **外围资产**：workflows/n8n（8 个工作流）、skills/brand-ai-growth（10 个 Skill）、storage/、backups/。
- **Git**：分支 `master`，HEAD `38eb568`（`b02111b` 经 Wave 0 复核确认在本仓库不存在，已订正为真实 HEAD `38eb568193323f2f78a70ad34a8fbcacd948a519`）；**工作树大量未提交改动（Stage 16.1.1 全部成果尚未 commit/tag）**。无 `.github`，**无 CI 流水线**。

---

## 3. 当前数据库结构

- **49 张表 / 15 个模型文件**，迁移 **13 个文件、线性链 0001→0013，current=head=0013**（无分叉）。
- 迁移里程碑：0001 M01/M03 → 0002 M04 → 0003 M02/M08 → 0004 M05 → 0005 M06/M09 → 0006 M10 → 0007 M12 → 0008 M13 → 0009 M14 → 0010 预算+注入检测 → 0011 RBAC 完整架构+种子 → 0012 APIKey 作用域+审计身份列 → 0013 APIKey brand_scope_mode。
- 多租户归属链：organizations → users / teams / team_members / user_org_members / user_brand_permissions；brands（属 org）→ 各业务表以 brand_id 外键归属。
- 隔离层级：当前为**应用层 + 中间件 + 资源守卫**；README 提及的 **DB 级 RLS 行级安全策略尚未启用**（文档标注"后续阶段启用"）。

---

## 4. 当前 API 结构

- **139 个端点 / 20 个 router**，统一 `/api/v1` 前缀。量级分布：auth(4)、rbac(15)、api-keys(3)、brands(4)、products(5)、facts(3)、knowledge(7)、website-audits(6)、questions(5)、ai-tests(9)、content(12)、content/m12(16)、authority-sources(5)、competitors(5)、growth M10(15)+M13(12，两文件共用 `/growth` 前缀)、dashboard(4)、commercial(3)、audit-logs(2)、health(4)。
- 公开端点仅限 health/ready、auth register/login/refresh、套餐 `/plans`；其余全部受认证/权限保护。
- 结构隐患：growth.py 与 growth_m13.py 共用同前缀（路径不冲突但维护风险）；`require_resource_org` 多 org 场景仅按单一 `ctx.org_id` 判定（源码注释自承局限）。

---

## 5. 当前前端页面与权限结构

### 5.1 页面（18 个，全部接线真实 API）

见 1.2。无"有 UI 未接线"页面；但**部分后端已预留权限码在前端无入口**：`create_org`、`manage_team`、`delete_brand`、`delete_product`、`delete_knowledge` 等 ActionCode 已定义却无按钮使用（[src/lib/auth.ts](file:///d:/Brand%20AI%20Growth%20Engine/frontend/src/lib/auth.ts)）。

### 5.2 权限的前端体现（仅展示层，真实权限在后端）

- 路由守卫 [src/middleware.ts](file:///d:/Brand%20AI%20Growth%20Engine/frontend/src/middleware.ts)：只校验 cookie 中 JWT 存在与 exp，**不校验角色**。
- 菜单级：`ROLE_MENUS`（6 角色）→ `canAccess` 过滤侧边栏；按钮级：25 个 ActionCode + `ACTION_ROLES` → `payloadCanAction()`，以 disabled+title 落地。
- 多租户：无组织切换器、无全局当前品牌 Context，靠每页品牌下拉（brand_id 作查询参数）；JWT 内 org_id/brand_ids 前端未消费；`fetchMe()`/MeResponse 已写但**全仓零调用（死代码）**。

---

## 6. 测试覆盖现状

- 后端 **28 个测试文件、175 个测试函数 → pytest 收集 184 个用例**（参数化展开），184/184 通过、0 skip。覆盖：M12(22)、M13(19)、provider 稳定性(29)、Stage16.1 安全(8 文件 48)、ssrf/scoring/robots/chunker/embedding/analyzer/metrics 等单元。
- 专项脚本（scripts/）：端点权限扫描、守卫矩阵导出、迁移校验、隔离/无副作用攻击测试、e2e 本地脚本。
- conftest：幂等 seed 固定 UUID 测试品牌 + 每测试重置限流器。
- **前端零测试**：无 jest/vitest/playwright，package.json 无 test 脚本，也无独立 tsc 脚本（仅 next lint）。

---

## 7. 未完成 / 部分实现 / 缺陷清单（按严重度）

### 7.1 已正式登记的 NOT IMPLEMENTED（非阻断，关闭报告第 11 节）

| 编号 | 事项 | 现状等效能力 | 缺失 |
|---|---|---|---|
| G1.15 | 成员角色变更 | POST .../members upsert 已承载新增+改角色 | 独立 PATCH/PUT 成员角色端点 |
| G3.8 | API Key 范围变更 | 吊销+重建，受双重门槛与审计约束 | 独立 Scope PATCH/PUT 端点 |

### 7.2 安全/配置风险（建议优先处理）

| 级别 | 问题 | 证据 |
|---|---|---|
| 高 | 前端 `.env.local` 把真实 API Key 标为 `NEXT_PUBLIC_API_KEY`，会被打包进浏览器、公开可见 | [frontend/.env.local](file:///d:/Brand%20AI%20Growth%20Engine/frontend/.env.local) 第 2 行（值已核实存在，报告不复述明文） |
| 高 | 登录页硬编码默认账号 `admin / Admin@2026!Secure` | login/page.tsx:13-14 |
| 中 | 报告导出链接写死 `http://127.0.0.1:8000` 且用 `<a href>` 直连，不带 JWT/API-Key，跨环境/鉴权场景失败 | reports/page.tsx:38 |
| 中 | 无 CI 流水线，184 测试与 tsc/build 全靠人工触发，基线回归无自动门禁 | 无 .github |
| 中 | 限流在 Redis 不可用时退化为进程内存，多 worker 下不准 | core/rate_limit.py |
| 低 | DB 级 RLS 未启用，隔离仅靠应用层（纵深防御缺一层） | README + 迁移 |
| 低 | 死代码：`fetchMe()` 零调用；后端 `require_brand_access` 遗留 `NotImplementedError` 死函数 | auth.ts、dependencies.py:138 |

### 7.3 功能缺口（文档承认未实现）

- 【未实现】**任务调度器**：retest 只写 `scheduled_at` 状态，无 cron/APScheduler 进程驱动（worker 仅 arq 即时任务）。
- 【未实现】**支付/账单**：Stripe、发票、对账、月度配额 reset cron、自助升级界面（BILLING_ARCHITECTURE.md）；brand 未绑 plan_id 时配额放行。
- 【未实现】**可观测性栈**：Prometheus exporter、Alertmanager、Grafana；**异地备份**（MONITORING / BACKUP 文档）。
- 【未实现】**M07 外部发布连接器**：仅 n8n 流程定义，无应用内连接器（platform-publisher SKILL）。
- 【部分实现】组织/团队管理前端入口缺失（后端 RBAC 完整，前端无管理页）；前端无组织切换器。
- 【部分实现】前端大量 `apiFetch<any>` 弱类型；setInterval 轮询卸载清理不统一。
- 【设计如此，非缺陷】不接真实支付、不控制第三方模型、不承诺收录、副作用强制人工审批。

---

## 8. 已有功能 vs 缺口的判断（回答"是否值得新开发"）

代码库成熟度高：M01–M15 后端闭环、18 前端页面全接线、安全基线已验收。**Stage 17 不应重复造已有功能**，重点应放在：① 补齐已登记/已暴露的安全与工程化短板；② 填补文档明确承认的运行时缺口（调度、可观测、前端管理入口、M07）；③ 在不触碰已验收 RBAC 的前提下做纵深增强。所有候选均须先做设计审查与影响分析（见 Roadmap）。

---

## 9. 调查局限与事实校验说明

- 本报告为静态只读盘点 + 一次新鲜基线回归（184/184）与 tsc（0 错），未做新的运行时渗透或负载测试。
- 端点数 139、表 49、测试 184 等数字来自路由/模型/JUnit 实际统计；不同工具对 docs/openapi 等系统路径口径略有差异（已在历史矩阵报告说明）。
- 未发现任何业务 stub、假数据或 TODO/FIXME 占位；`NotImplementedError` 仅存在于抽象基类契约与 1 处死函数。

---

## 10. 结论

当前系统处于"**功能闭环 + 安全基线已验收 + 工程化与运行时能力待补**"的阶段。Stage 17 候选方向、推荐顺序、复杂度/风险/并行与依赖关系，见配套 [STAGE_17_ROADMAP.md](file:///d:/Brand%20AI%20Growth%20Engine/STAGE_17_ROADMAP.md)。在负责人批准 Roadmap 前，不进行任何 Stage 17 编码。
