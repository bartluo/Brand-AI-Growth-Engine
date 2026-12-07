# 01 项目当前完整状态报告

**任务编号**：PROJECT-FULL-AUDIT-001
**审计类型**：只读全量审计
**审计时间**：2026-12-07（Asia/Shanghai）
**审计基线 HEAD**：`0041885`（完整 SHA 见 07 证据索引）
**分支**：`master`（本地与 `origin/master` 一致）
**仓库**：`https://github.com/bartluo/Brand-AI-Growth-Engine.git`

> 本报告的所有结论均以 `git`、源码与本次实际执行结果为依据。凡是"文档声称"而非代码/执行可证明的内容，均单独标注。

---

## 一、当前仓库基线

| 项目 | 实测值 | 证据 |
|---|---|---|
| 当前 HEAD | `0041885` | `git rev-parse HEAD` |
| 远程 HEAD | 与本地一致 | `git rev-parse origin/master` |
| 提交总数 | 56 | `git rev-list --count HEAD` |
| Git 工作树 | 干净（审计开始前） | `git status --short` 为空 |
| 受版本控制文件 | 762 | `git ls-files` |
| 后端业务代码 | 约 13,336 行 Python | `backend/app/**/*.py` |
| 后端测试代码 | 约 4,185 行 Python | `backend/tests/**/*.py` |
| 前端代码 | 约 5,876 行 TS/TSX | `frontend/src/**` |
| Markdown 文档 | 350 个（其中 320 个在仓库根目录） | `git ls-files` |
| 数据库迁移 | 13 个，单 head `0013` | `alembic heads` |
| 后端 API | 118 个路径、139 个操作 | `app.openapi()["paths"]` |

**重要事实**：最后一次修改应用代码的提交是 `7b5a91e`（2026-12-06）；此后 24 个提交（`3196152`…`0041885`）**没有修改 `backend/app`、`backend/alembic`、`frontend` 下任何文件**，只新增/修改 Markdown 与治理脚本 `generate_pairs.py` / `test_generate_pairs.py`。这意味着最近一周大量"RBAC 修复"工作尚未落地为程序行为。

---

## 二、目录与模块清单

### 2.1 顶层结构

| 目录/文件 | 职责 | 实现程度 |
|---|---|---|
| `backend/app` | FastAPI 后端主代码 | 已实现，13k 行 |
| `backend/alembic` | 数据库迁移（0001–0013） | 已实现，单 head |
| `backend/tests` | 后端测试与诊断脚本 | 混合：226 个测试函数 + 4 个导入即执行的脚本 |
| `frontend` | Next.js 管理后台 | 已实现，19 个页面，可构建 |
| `workers` | Worker 启动入口（arq） | 薄封装，复用 `backend/app/worker/queue.py` |
| `e2e` | Playwright 浏览器验收与清理设施 | 已实现，但产物早于最后一次代码提交 |
| `docs` | 阶段 2–10 验收文档 | 16 个文件 |
| 仓库根目录 `*.md` | Stage 16/17、P0A2、R8、RBAC Phase 2 等治理文档 | 320 个文件，严重膨胀 |
| `docker-compose.yml` / `docker-compose.prod.yml` | 本地/生产编排 | 已实现，生产环境变量有 fail-closed 校验 |
| `.github/workflows/ci.yml` | CI（后端测试、迁移、前端检查） | 已配置，但后端测试 Job 当前失败 |

### 2.2 后端子模块

| 模块 | 文件数 | 职责 | 实现程度 | 测试情况 | 已知风险 |
|---|---|---|---|---|---|
| `app/routers` | 21 | HTTP 路由层，118 路径/139 操作 | 已实现 | 部分覆盖 | 4 处品牌隔离缺口（见 03） |
| `app/auth` | 8 | JWT/API Key 认证、AuthContext、Resolver、品牌中间件、权限依赖 | 已实现 | 有专项测试 | 角色字符串提权、注册接管（P0） |
| `app/models` | 16 | SQLAlchemy 模型（用户/组织/品牌/RBAC/内容/增长等） | 已实现 | 间接覆盖 | 与迁移存在结构漂移 |
| `app/schemas` | 14 | Pydantic 请求/响应模型 | 已实现 | 间接覆盖 | 基本正常 |
| `app/growth` | 13 | M10/M13 增长诊断、计划、任务、复测 | 已实现 | 26 个测试函数 | 复测创建缺资源级隔离 |
| `app/content_factory` | 13 | M05 内容生成、质量评分、审核 | 已实现 | 有测试 | — |
| `app/audits` | 8 | M04 官网抓取与审计 | 已实现 | 有测试 | SSRF 防护有测试 |
| `app/ai_visibility` | 6 | M02/M08 AI 可见性测试 | 已实现 | 有测试 | — |
| `app/knowledge` | 5 | M03 知识库、分块、向量检索 | 已实现 | 有测试 | 上传入口缺品牌校验 |
| `app/adapters` | 5 | LLM/平台适配器 | 已实现 | 有稳定性测试 | 外部依赖需凭证 |
| `app/authority` | 2 | M06 权威信源 | 已实现 | 有测试 | — |
| `app/competitor` | 2 | M09 竞品情报 | 已实现 | 有测试 | — |
| `app/dashboard` | 3 | KPI 聚合与报告导出 | 已实现 | 有 E2E（历史） | — |
| `app/commercial` | 1 | 订阅/用量/成本 | 已实现 | 无专项测试 | 跨租户读取缺口 |
| `app/worker` | 2 | arq 队列与任务函数 | 已实现 | 有单元/集成脚本 | 真实 Worker 未在本轮验证 |
| `app/core` | 7 | 配置、日志、异常、审计、限流 | 已实现 | 部分覆盖 | 生产校验完整 |
| `app/db` | 2 | Session/连接 | 已实现 | — | — |
| `app/security` | 1 | 兼容层（旧 security.py 替代） | 已实现 | — | — |

### 2.3 前端模块

- 19 个页面：`dashboard`、`brands`、`products`、`facts`、`knowledge`、`audits`、`questions`、`ai-tests`、`ai-metrics`、`content`、`authority`、`competitors`、`growth`、`reports`、`search`、`audit-logs`、`login`、`register`、根页面。
- 统一 API 封装：`frontend/src/lib/api.ts`（JWT Bearer、401 单次刷新、singleflight、文件下载）。
- 页面级守卫：`frontend/src/components/protected-route.tsx`（前端 UX 守卫，明确声明不是安全边界）。
- 构建：本次实际执行 `npm run build` 成功（exit 0）。

---

## 三、真实业务链路（按代码还原）

### 3.1 系统整体架构

```mermaid
flowchart LR
    U[浏览器 Next.js 19 页面] -->|JWT Bearer| M[FastAPI BrandAccessMiddleware]
    M --> R[AuthContext Resolver]
    R --> DB[(PostgreSQL 16 + pgvector)]
    M --> RT[业务路由 20 个模块]
    RT --> DB
    RT -->|arq enqueue| Q[(Redis 队列)]
    Q --> W[arq Worker]
    W --> DB
    RT -->|LLM/抓取| X[外部平台/LLM]
    W -->|异步处理| DB
```

### 3.2 认证与品牌访问流程

```mermaid
flowchart TD
    A[请求进入] --> B{公开路径?}
    B -- 是 --> Z[进入路由]
    B -- 否 --> C{CORS 预检?}
    C -- 是 --> Z
    C -- 否 --> D[解析 JWT 或 API Key]
    D --> E{路径/Query/Body 中有 brand_id?}
    E -- 否 --> Z
    E -- 是 --> F{已认证?}
    F -- 否 --> G{rbac_strict?}
    G -- true --> H[401]
    G -- false --> Z
    F -- 是 --> I{super_admin?}
    I -- 是 --> Z
    I -- 否 --> J{ctx.brand_ids 包含该品牌?}
    J -- 否 --> K[403 RBAC_BRAND_ACCESS_DENIED]
    J -- 是 --> Z
```

**注意**：该流程只在 `brand_id` 能出现在路径前缀 `/api/v1/brands/`、Query 参数或 JSON 顶层 Body 时才生效。以下三类请求会绕过该中间件检查：

1. 路径中的品牌不属于 `/api/v1/brands/`（如 `/api/v1/usage/{brand_id}`、`/api/v1/content/m12/optimizations/{brand_id}`）；
2. `multipart/form-data` 上传（中间件只按 JSON 解析 Body）；
3. 资源 ID 形式（如 `task_id`），需要端点自行调用 `require_resource_brand`，部分端点未调用。

### 3.3 品牌隔离与数据关系

```mermaid
erDiagram
    ORGANIZATION ||--o{ TEAM : has
    ORGANIZATION ||--o{ BRAND : owns
    TEAM ||--o{ BRAND : groups
    USER ||--o{ USER_ORG_MEMBER : belongs
    USER ||--o{ TEAM_MEMBER : joins
    USER ||--o{ USER_BRAND_PERMISSION : granted
    ROLE ||--o{ ROLE_PERMISSION : has
    BRAND ||--o{ FACT : contains
    BRAND ||--o{ KNOWLEDGE_DOCUMENT : contains
    BRAND ||--o{ WEBSITE_AUDIT : contains
    BRAND ||--o{ CONTENT_ASSET : contains
    BRAND ||--o{ GROWTH_RUN : contains
    BRAND ||--o{ API_KEY : scoped
```

- 隔离主键：业务表普遍带 `brand_id`。
- 数据库层**没有** RLS（迁移中检索不到 `ROW LEVEL SECURITY` / `CREATE POLICY`）。
- 隔离完全依赖应用层：`BrandAccessMiddleware` + `require_resource_brand` + 少量端点内 `_check_brand`。
- 应用层缺口已在 03 报告列为 P0/P1。

### 3.4 Worker / Queue 链路

```mermaid
sequenceDiagram
    participant R as 路由
    participant Q as Redis(arq)
    participant W as Worker
    participant D as PostgreSQL
    R->>R: _verify_brand_access(ctx, brand_id)
    R->>Q: enqueue_job(entity_id, brand_id, user_id, source)
    Q->>W: 取出任务
    W->>D: 重新读取实体并校验 brand_id/归属
    alt 校验失败
        W-->>Q: PermissionError（fail-closed）
    else 校验通过
        W->>D: 执行业务 Pipeline
    end
```

代码位置：`backend/app/worker/queue.py`。设计上具备入队校验、Worker 二次校验、旧任务 fail-closed。**本轮未启动真实 Worker 做端到端验证**，因此只能判定为"代码存在、未验证运行"。

---

## 四、核心功能完成度

状态定义：IMPLEMENTED / PARTIALLY_IMPLEMENTED / DOCUMENTED_ONLY / NOT_IMPLEMENTED / BLOCKED；验证状态：VERIFIED / UNVERIFIED / REGRESSION。

| 模块 | 功能 | 代码状态 | 验证状态 | 主要证据 |
|---|---|---|---|---|
| 用户系统 | 注册 | IMPLEMENTED | **REGRESSION（安全）** | `routers/auth.py:45-98`，可加入既有组织 |
| 用户系统 | 登录/刷新/me | IMPLEMENTED | VERIFIED（历史 E2E） | `auth.py`、`e2e/artifacts` |
| 认证 | JWT + API Key 双通道 | IMPLEMENTED | UNVERIFIED（CI 红） | `auth/middleware.py`、`api_key_service.py` |
| 权限 | 角色与权限码 | IMPLEMENTED | PARTIALLY | `models/rbac.py`、迁移 0011/0012 |
| RBAC | 组织/团队/品牌授权 | IMPLEMENTED | **REGRESSION（提权）** | `routers/rbac.py` |
| RBAC | `require_role` 授权语义 | IMPLEMENTED | **REGRESSION** | `auth/dependencies.py:89-110`，只比较 role_code |
| 品牌管理 | 创建/查询/更新 | IMPLEMENTED | VERIFIED（路径级） | `routers/brands.py` |
| 品牌隔离 | 路径/Query/JSON Body | IMPLEMENTED | PARTIALLY | `auth/middleware.py:153-207` |
| 品牌隔离 | 非标准路径/上传/资源 ID | PARTIALLY_IMPLEMENTED | **REGRESSION** | 见 03 报告 P0-03/P0-04/P1-01/P1-02 |
| 知识库 | 文档上传/检索/重处理 | IMPLEMENTED | PARTIALLY | `routers/knowledge.py` |
| 官网审计 | 抓取/评分/历史 | IMPLEMENTED | VERIFIED（单测） | `app/audits`、`test_robots/test_ssrf` |
| AI 可见性 | 测试运行/结果/指标 | IMPLEMENTED | VERIFIED（单测） | `app/ai_visibility` |
| 内容工厂 | 生成/核对/审核/发布 | IMPLEMENTED | VERIFIED（单测） | `app/content_factory` |
| 增长 Agent | 诊断/计划/任务/审批/复测 | IMPLEMENTED | PARTIALLY | `app/growth`、`routers/growth*.py` |
| 仪表盘/报告 | KPI、Markdown/CSV/JSON 导出 | IMPLEMENTED | VERIFIED（历史 E2E） | `routers/dashboard.py:55-65` |
| 商业化 | 套餐/用量/成本 | IMPLEMENTED | UNVERIFIED | `routers/commercial.py` |
| 审计日志 | 查询/统计 | IMPLEMENTED | UNVERIFIED | 仅 super_admin |
| Worker/Queue | 异步文档与审计任务 | IMPLEMENTED | UNVERIFIED | `worker/queue.py` |
| 前端 | 19 页面 + 守卫 + API 封装 | IMPLEMENTED | 构建通过；单测受 Node 版本限制 | `frontend/src` |
| 数据库 | 13 个迁移，单 head | IMPLEMENTED | 可升级；`alembic check` 失败 | `backend/alembic` |
| E2E | 登录/刷新/导出/CORS | IMPLEMENTED | **证据过期** | `e2e/artifacts` 早于 `7b5a91e` |

---

## 五、真实运行能力（本次实测）

| 检查项 | 结果 | 说明 |
|---|---|---|
| 后端应用导入/启动 | 通过 | `from app.main import app` 成功 |
| `/health` | 通过 | 200 |
| `/ready`（Postgres + Redis） | 通过 | `{"status":"ok","checks":{"postgres":"ok","redis":"ok"}}` |
| Alembic 当前版本 | `0013` | `alembic current` |
| Alembic 单 head | 通过 | 仅 `0013` |
| `alembic check` | **失败** | 检测到模型与 DB 结构漂移（见 03 P1-06） |
| 后端完整测试 | **失败** | 收集阶段即中断，见 04 |
| 前端 `tsc --noEmit` | 通过 | exit 0 |
| 前端 `npm run build` | 通过 | exit 0 |
| 前端单元测试 | 本地 202/353 通过 | Node 26 的 `localStorage` 全局导致 151 失败，CI 未运行该套件 |
| E2E | 未执行 | 需要启动前后端、E2E 数据库与 Playwright；现有产物早于当前 HEAD |

**结论**：代码"能启动、能构建、能连库"，但"测试门禁不绿、隔离不成立、E2E 未覆盖当前 HEAD"。可运行 ≠ 可交付。

---

## 六、成熟度评分（0–5）

| 维度 | 分数 | 依据 |
|---|---:|---|
| 架构完整性 | 3 | 分层清晰、118 个 API、19 个页面；认证/隔离设计存在结构性缺陷 |
| 核心功能 | 3 | M01–M14 均有代码；关键业务链缺少当前 HEAD 的有效 E2E |
| 权限安全 | 1 | 存在 2 个 P0 身份/提权漏洞与 2 个 P0 跨租户读写漏洞 |
| 数据完整性 | 2 | 迁移链完整，但 `alembic check` 漂移、无 RLS、约束只在 DB 不在模型 |
| 测试质量 | 2 | 226 个测试函数存在，但 CI 收集失败、隔离污染、前端单测不在 CI |
| 稳定性 | 2 | 异常/日志/队列 fail-closed 设计尚可；Worker 与长链路未验证 |
| 前后端集成 | 3 | 前端可构建，历史 E2E 登录/导出通过；当前 HEAD 无有效 E2E |
| 后台任务 | 2 | arq 链路代码完整；真实 Worker 未启动验证 |
| 部署能力 | 3 | 生产 Compose 安全变量完整、迁移可执行；可观测性与演练缺失 |
| 可维护性 | 2 | 代码结构尚可，但 350 个 Markdown、单次 253 文件巨型提交、README 过期 |
| **综合** | **2.3 / 5** | 原型完成度高，安全与验证成熟度低，不具备交付条件 |

---

## 七、当前阶段判断

- 功能层面：已越过"原型"，达到"可演示的内部系统"。
- 安全层面：仍处于"设计已识别、代码未修复"的状态。
- 质量层面：测试资产很多，但门禁失效，不能作为交付证据。
- 结论：**当前不具备内部试用条件，更不具备正式交付条件。**
