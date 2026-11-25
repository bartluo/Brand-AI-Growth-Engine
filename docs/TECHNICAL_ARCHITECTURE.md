# 技术架构设计

> 文档版本：v0.1（阶段 0 规划稿）
> 配套文档：数据库设计见 `DATABASE_DESIGN.md`，接口见 `API_DESIGN.md`

---

## 1. 技术选型总表

| 层 | 技术 | 版本基线 | 选型理由 |
|---|---|---|---|
| 前端 | Next.js（App Router）+ TypeScript + Tailwind + ECharts | Next 15 / TS 5 | 响应式后台、SSR 可选、图表生态成熟 |
| 后端 | FastAPI + Pydantic v2 + SQLAlchemy 2.x + Alembic | Python 3.12 | 异步支持、类型校验、迁移受控 |
| 数据库 | PostgreSQL + pgvector | PG 16 | 业务数据与向量同库，事务一致 |
| 缓存/队列 | Redis（缓存 + ARQ 队列 + 限流） | Redis 7 | 单一中间件兼顾队列、缓存、限流 |
| Worker | Python ARQ Worker（asyncio 原生） | 锁定版 | 与 FastAPI 同技术栈，轻量可观测 |
| 自动化 | n8n（Docker 自托管） | 最新稳定 | 跨系统编排、定时触发、人工审批节点 |
| 网页处理 | Playwright + BeautifulSoup + httpx | 锁定版 | 动态渲染 + 静态解析 + 异步 HTTP |
| 部署 | Docker + Docker Compose + Nginx | — | 单机可起步，后续可平移 K8s |

## 2. 系统总体架构图

```mermaid
flowchart TB
    subgraph 用户层
        UI[Next.js 管理后台]
        OPS[运维/审批人]
    end

    subgraph 接入层
        NGINX[Nginx 反向代理<br/>TLS / 限流 / 静态资源]
    end

    subgraph 应用层
        API[FastAPI 主服务<br/>模块 M01-M10 REST API]
        WORKER[Python Worker 集群<br/>ARQ 异步任务]
        N8N[n8n 自动化引擎<br/>定时/编排/审批流]
    end

    subgraph 适配层
        LLM[LLM 适配器]
        EMB[Embedding 适配器]
        SEARCH[搜索适配器]
        AIP[AI 平台测试适配器]
        BROWSER[Playwright 浏览器池]
    end

    subgraph 数据层
        PG[(PostgreSQL 16<br/>+ pgvector + RLS)]
        REDIS[(Redis 7<br/>队列/缓存/限流)]
    end

    subgraph 外部世界
        WEB[品牌官网/第三方网页]
        PLATFORMS[AI 平台/搜索/内容平台]
    end

    OPS --> UI
    UI --> NGINX --> API
    N8N -->|HTTP 触发/回调| API
    API --> REDIS
    REDIS --> WORKER
    API --> PG
    WORKER --> PG
    WORKER --> LLM & EMB & SEARCH & AIP & BROWSER
    API --> LLM & EMB
    BROWSER --> WEB
    AIP --> PLATFORMS
    SEARCH --> PLATFORMS
```

## 3. 前端架构

```mermaid
flowchart LR
    subgraph Next.js
        APP[App Router 页面] --> COMP[业务组件]
        COMP --> HOOK[数据 Hooks]
        HOOK --> CLIENT[统一 API Client<br/>fetch 封装/令牌刷新/错误归一]
        CLIENT -->|HTTPS + JWT| API[FastAPI]
        TYPES[TS 类型定义<br/>与 Pydantic 同步] -.-> HOOK
        ECHART[ECharts 封装组件] --> COMP
    }
```

要点：

1. 前端不直连数据库与第三方服务，只消费 `/api/v1`。
2. 统一 API Client 处理 JWT 注入、401 自动刷新、错误提示归一。
3. 所有仪表盘数字来自真实接口，无 Mock 兜底；接口未就绪时显示明确空态。
4. 表格、表单、看板组件化；长任务页面通过轮询任务状态接口或 SSE 展示进度。

## 4. FastAPI 后端分层架构

```mermaid
flowchart TB
    REQ[HTTP 请求] --> MW[中间件<br/>请求ID/租户上下文/审计]
    MW --> ROUTER[模块 Router]
    ROUTER --> SCHEMA[Pydantic Schema 校验]
    SCHEMA --> SERVICE[Service 业务层<br/>事务边界/权限判断]
    SERVICE --> ORM[SQLAlchemy 模型]
    SERVICE --> QUEUE[入队 ARQ 任务]
    SERVICE --> ADAPTER[Adapter 适配层]
    ORM --> DB[(PostgreSQL)]
    QUEUE --> REDIS[(Redis)]
    ADAPTER --> EXT[外部服务]
    SERVICE --> LOG[结构化日志 + audit_logs]
```

约束：

1. Router 只做参数校验与响应组装，不写业务逻辑。
2. 业务逻辑集中在 Service，天然构成事务与权限边界。
3. 跨模块调用只能 import 对方 Service，禁止跨模块操作 ORM。
4. 所有副作用操作（发布、官网改动建议外发）写入 `audit_logs` 并要求审批状态。
5. 统一异常处理器把业务异常映射为稳定的错误码结构（`code/message/request_id`）。

## 5. 数据库架构

1. PostgreSQL 16 + `pgvector` 扩展，业务数据与向量同库，依靠同事务保证一致性。
2. 所有业务表含 `brand_id`，并启用 RLS 策略：数据库连接设置 `app.brand_id` 会话变量后，策略自动过滤行。
3. 主键统一 `UUID`（`uuid_generate_v4()`）；时间统一 `TIMESTAMPTZ` 存 UTC。
4. 向量列 `embedding vector(1536)`（维度随 Embedding 适配器配置，迁移中显式声明），索引采用 HNSW。
5. 高频过滤字段建复合索引（如 `(brand_id, status, created_at DESC)`）。
6. 结构变更只通过 Alembic；迁移脚本必须可 `upgrade` 与 `downgrade`。

## 6. Redis 与任务队列架构

```mermaid
sequenceDiagram
    participant API as FastAPI
    participant R as Redis
    participant W as Worker
    participant DB as PostgreSQL
    participant A as Adapter

    API->>DB: 写入任务记录(queued)
    API->>R: ARQ enqueue(task_name, payload)
    W->>R: 拉取任务
    W->>DB: 状态 running + 心跳
    W->>A: 调用外部服务(超时/重试)
    alt 成功
        W->>DB: 写结果 + 状态 succeeded
    else 失败可重试
        W->>R: 指数退避重新入队
        W->>DB: 记录 attempt 与错误
    else 超过重试上限
        W->>DB: 状态 failed + 死信标记
    end
```

Redis 承担四类职责，使用不同 key 前缀隔离：

| 前缀 | 用途 | 示例 |
|---|---|---|
`arq:queue:*` | ARQ 任务队列 | 审计、向量化、发布 |
`arq:job:*` | 任务状态与结果 TTL | 前端进度查询 |
`cache:*` | 业务缓存（平台字典、配置） | 短 TTL，可主动失效 |
`ratelimit:*` | 外部调用限流计数器 | 滑动窗口 |

重试策略：指数退避（30s/2m/10m），最多 3 次；死信任务保留 payload 与错误链，支持人工一键重放。

## 7. n8n 自动化架构

```mermaid
flowchart LR
    CRON[定时触发器<br/>每日/每周] --> W1[调用后端 API 创建测试运行]
    WEBHOOK[Webhook 触发器<br/>任务完成回调] --> W2[条件路由]
    W2 -->|发现可见性缺口| W3[创建 growth_task]
    W2 -->|内容待发布| HUMAN[人工审批节点]
    HUMAN -->|批准| W4[调用发布接口]
    HUMAN -->|驳回| W5[写回驳回原因]
    W1 --> W6[汇总邮件/IM 通知]
    W3 --> W6
```

边界约定：

1. n8n 只做**编排与触发**，不持有业务规则与密钥明文；密钥由 n8n Credentials 托管，后端再次校验签名。
2. 业务判定逻辑留在后端 Service，n8n 通过 REST API 调用，避免规则双写。
3. 流程 JSON 导出到 `workflows/exports/` 纳入 Git，界面改动后必须重新导出。
4. 人工审批节点与后端 `growth_tasks.approval_required` 双轨一致，审批动作写审计日志。

## 8. AI 模型适配器架构

```mermaid
classDiagram
    class LLMAdapter {
        <<interface>>
        +chat(messages, options) ChatResult
        +embed_texts(texts) list~vector~
    }
    class OpenAICompatibleAdapter
    class ArkAdapter
    class AdapterRegistry
    class RetryPolicy
    class RateLimiter
    LLMAdapter <|.. OpenAICompatibleAdapter
    LLMAdapter <|.. ArkAdapter
    AdapterRegistry --> LLMAdapter : 按配置选择
    LLMAdapter --> RetryPolicy
    LLMAdapter --> RateLimiter
```

设计要点：

1. 四类适配器统一接口：LLM、Embedding、Search、AIPlatform；新增供应商只实现接口并注册。
2. 供应商、模型名、base_url、超时、限流、密钥全部来自环境变量/配置表，代码不含密钥。
3. 统一能力：超时熔断、指数退避、令牌用量记录、请求/响应日志（脱敏）。
4. AI 输出视为不可信：结构化输出用 Pydantic 二次校验，事实类陈述必须带 `source_url` 才能入事实库。
5. Prompt Injection 防护：外部抓取内容以带分隔符的"引用材料"区块注入，系统提示声明其不可信，并对输出做指令泄漏检测。

## 9. 知识库与向量检索架构

```mermaid
flowchart LR
    DOC[文档/网页/事实] --> CLEAN[文本清洗与去噪<br/>BS4 + 规则]
    CLEAN --> HASH[内容哈希去重]
    HASH --> CHUNK[语义切块<br/>重叠窗口/表格保留]
    CHUNK --> EMB[Embedding 适配器]
    EMB --> VEC[(pgvector<br/>HNSW 索引)]
    CHUNK --> ROW[(knowledge_chunks)]
    Q[用户问题] --> QE[向量化]
    QE --> SEARCH[混合检索<br/>向量 + 关键词 + 品牌过滤]
    SEARCH --> RERANK[重排/引用拼装]
    RERANK --> ANSWER[带引用的回答]
```

1. 文档、切块、向量三层结构，重建向量不影响原文。
2. 检索强制带 `brand_id` 过滤，杜绝跨品牌串数据，并与 RLS 双重保证。
3. 混合检索：pgvector 余弦相似度 + PostgreSQL 全文检索，结果合并后重排。
4. 每次回答保留命中 chunk 与分数，支持溯源与效果评估。

## 10. Playwright 网页处理架构

```mermaid
flowchart TB
    TASK[审计/采集任务] --> POOL[浏览器池<br/>固定实例数/上下文隔离]
    POOL --> PAGE[无头浏览器页面]
    PAGE --> NAV[访问目标 URL<br/>超时/资源拦截]
    NAV --> RAW[原始 HTML + 渲染后 DOM + 响应头]
    RAW --> BS[BeautifulSoup 静态解析]
    BS --> RULES[规则引擎<br/>robots/meta/结构化数据/链接/性能]
    RULES --> REPORT[(website_audits.report JSONB)]
    POOL --> CLOSE[页面关闭/上下文销毁]
```

1. 浏览器实例池化复用，按品牌/任务隔离 Cookie 与上下文。
2. 拦截图片视频等非必要资源，控制审计耗时；默认超时 30 秒可配置。
3. 采集结果先落原始快照（对象存储/磁盘路径入库），解析可重放。
4. 遵守目标站 robots 与速率限制；禁止采集登录后内容。
5. Worker 内运行，容器镜像预装 Playwright 浏览器与系统依赖。

## 11. Docker 部署架构

```mermaid
flowchart LR
    subgraph 主机/Docker Compose
        NGINX[Nginx 容器<br/>80/443]
        FE[frontend 容器<br/>Next.js standalone 3000]
        BE[backend 容器<br/>Uvicorn 8000]
        WK[worker 容器<br/>可水平复制]
        N8N[n8n 容器 5678]
        PG[(postgres+pgvector 5432)]
        RD[(redis 6379)]
    end
    NGINX --> FE
    NGINX -->|/api/ /docs/| BE
    BE --> PG & RD
    WK --> PG & RD
    N8N --> BE
    VOL[数据卷<br/>pg_data / redis_data / snapshots] -.-> PG & RD
```

1. 一份 `docker-compose.yml` 起全栈，配置全部来自 `.env`（仓库只提供 `.env.example`）。
2. PG/Redis 仅暴露内网，不映射公网端口；Nginx 是唯一入口。
3. 后端与 Worker 共用同一镜像、不同启动命令，保证依赖一致。
4. 数据卷持久化数据库、Redis AOF、网页快照；升级前提供备份脚本。
5. 健康检查：后端 `/health`（进程存活）与 `/ready`（DB/Redis 连通）分别对接容器探针与 Nginx。

## 12. 核心业务流程图

### 12.1 AI 可见性审计闭环（M02 + M08 + M10）

```mermaid
sequenceDiagram
    participant N as n8n/定时
    participant A as FastAPI
    participant W as Worker
    participant P as AI平台适配器
    participant DB as PostgreSQL
    N->>A: 创建 ai_test_run
    A->>DB: 写入 run(queued)
    A->>W: 入队测试任务
    W->>P: 逐题提问(限流/超时)
    P-->>W: 原始回答
    W->>W: 提及识别/引用抽取/不可信校验
    W->>DB: 写 ai_test_results + citations
    W->>A: 触发增长分析
    A->>DB: 低于阈值则生成 growth_tasks
```

### 12.2 GEO 内容生产与审批流（M03 + M05 + M07）

```mermaid
stateDiagram-v2
    [*] --> 选题: 监测缺口/人工选题
    选题 --> 草稿: Agent 基于知识库生成
    草稿 --> 事实核查: 引用逐条比对来源
    事实核查 --> 待审批: 核查通过
    事实核查 --> 草稿: 存疑退回修改
    待审批 --> 已批准: 审批人通过
    待审批 --> 已驳回: 注明原因
    已批准 --> 发布中: Worker 调平台适配器
    发布中 --> 已发布: 回写外链
    发布中 --> 发布失败: 记录错误可重试
    已发布 --> [*]
    已驳回 --> [*]
```

### 12.3 增长任务全生命周期（M10 主线）

```mermaid
flowchart LR
    SIG[各模块信号] --> GEN[Growth Optimizer 规则引擎]
    GEN --> TASK[growth_tasks<br/>open]
    TASK --> CLAIM[负责人领取<br/>in_progress]
    CLAIM --> EXEC[人工/工作流执行]
    EXEC --> VERIFY[复测指标验证]
    VERIFY --> DONE[done + 效果记录]
    EXEC --> BLOCK[blocked 标注阻塞原因]
    BLOCK --> TASK
```

## 13. 安全与可观测性

1. 传输全程 TLS；JWT 短期访问令牌 + 刷新令牌；平台凭证加密存储。
2. RLS + 应用层品牌过滤双保险；后台所有写操作进 `audit_logs`。
3. 结构化 JSON 日志（含 `request_id`、`brand_id`、`task_id`），请求链路可串联。
4. 指标暴露：任务吞吐、失败率、外部 API 延迟、配额消耗，先写 `metrics_daily` 与日志，后续可接 Prometheus。
5. 外部输入统一在入口清洗；任何提示词模板不允许直接拼接未转义外部文本。
