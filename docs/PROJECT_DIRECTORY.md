# 项目目录结构设计

> 文档版本：v0.1（阶段 0 规划稿）
> 说明：代码标识符受 Python/Node 生态约束使用英文；面向用户的文档使用中文命名。

---

## 1. 顶层结构总览

```text
Brand AI Growth Engine/
├── frontend/              # Next.js 管理后台
├── backend/               # FastAPI 主 API 服务
├── agents/                # AI Agent 编排与提示词资产
├── skills/                # 项目内可复用 Skill（领域能力包，非 Codex 全局技能）
├── workers/               # Python 异步 Worker（队列消费）
├── workflows/             # n8n 工作流定义（JSON 导出件与版本管理）
├── database/              # 数据库相关：初始化 SQL、RLS 策略、种子说明
├── scripts/               # 本地开发、运维、数据修复脚本
├── docs/                  # 全部中文设计文档与阶段验收报告
├── deployment/            # Docker、Nginx、环境模板等部署资产
├── tests/                 # 跨服务端到端测试与测试夹具
├── .env.example           # 环境变量样例（唯一允许出现"键名"的地方）
├── .gitignore
├── docker-compose.yml
└── README.md              # 中文安装、启动、测试、部署说明
```

## 2. 各目录职责说明

### 2.1 `frontend/` — 管理后台

Next.js 15（App Router）+ TypeScript + Tailwind CSS + ECharts。只负责展示与交互，所有业务数据来自后端真实接口，不直连数据库。

```text
frontend/
├── src/
│   ├── app/               # 路由页面（品牌、审计、知识、内容、任务、报告）
│   ├── components/        # 通用组件与业务组件
│   ├── lib/               # API Client、鉴权封装、图表配置
│   ├── types/             # 与后端 Pydantic 模型对应的 TS 类型
│   └── styles/            # Tailwind 与全局样式
├── package.json
├── tailwind.config.ts
└── tsconfig.json
```

### 2.2 `backend/` — FastAPI 主服务

按业务模块垂直分层，模块之间只能通过服务层（Service）互调，禁止跨模块直接操作对方数据表。

```text
backend/
├── app/
│   ├── main.py                    # 应用工厂、路由挂载、生命周期
│   ├── core/                      # 配置、日志、安全、异常、中间件
│   │   ├── config.py              # Pydantic Settings，读取环境变量
│   │   ├── logging.py
│   │   ├── security.py            # JWT、密码哈希
│   │   ├── exceptions.py
│   │   └── middleware.py          # 请求 ID、租户上下文、审计钩子
│   ├── db/                        # SQLAlchemy 引擎、会话、基类
│   ├── adapters/                  # 外部服务适配层
│   │   ├── llm/                   # 大模型供应商适配器
│   │   ├── embedding/             # Embedding 适配器
│   │   ├── search/                # 搜索服务适配器
│   │   ├── ai_platform/           # AI 平台测试适配器
│   │   └── browser/               # Playwright 浏览器池封装
│   ├── modules/                   # 十大业务模块（M01–M10）
│   │   ├── brands/                # 每个模块内含 schemas / models /
│   │   ├── knowledge/             # service / router 四件套
│   │   ├── audits/
│   │   └── ...
│   ├── integrations/              # 队列、Redis、对象存储客户端
│   └── utils/                     # 纯函数工具（文本清洗、哈希等）
├── alembic/                       # 迁移脚本与版本表
│   ├── versions/
│   └── env.py
├── tests/                         # 后端单元测试与接口测试
├── pyproject.toml
└── Dockerfile
```

模块四件套约定：`models.py`（ORM）、`schemas.py`（Pydantic 入参出参）、`service.py`（业务逻辑）、`router.py`（HTTP 路由）。

### 2.3 `agents/` — AI Agent 资产

存放 Agent 的编排定义与提示词，提示词与代码分离、带版本号，便于回滚与 A/B。

```text
agents/
├── orchestrator/          # 多步任务编排器（研究、审计、内容、复测四类 Agent）
├── prompts/               # 系统提示词、核查提示词、抽取提示词（YAML/Markdown）
├── policies/              # 安全策略：不可信内容隔离、输出校验规则
└── README.md
```

### 2.4 `skills/` — 领域能力包

项目级 Skill，把可复用的领域流程封装成自包含能力包（例如"官网爬虫诊断流程""AI 平台提问实验流程"），每个包含 `SKILL.md` 说明、输入输出契约与示例。与用户全局 Codex 技能互不干扰。

### 2.5 `workers/` — Python Worker

消费 Redis 队列的异步执行进程，与后端共享同一套 SQLAlchemy 模型和 Adapter，独立部署、独立扩缩容。

```text
workers/
├── app/
│   ├── main.py            # Worker 启动入口（ARQ Worker）
│   ├── tasks/             # 任务函数（审计、采集、向量化、发布、复测）
│   ├── registry.py        # 任务名 → 处理函数注册表
│   └── retries.py         # 退避重试与死信策略
├── pyproject.toml
└── Dockerfile
```

### 2.6 `workflows/` — n8n 工作流

n8n 流程以 JSON 导出件纳入 Git 版本管理，禁止只在 n8n 界面手改不留痕。

```text
workflows/
├── exports/               # n8n 导出的流程 JSON
├── docs/                  # 每个流程的中文说明（触发条件、节点、失败处理）
└── README.md
```

### 2.7 `database/` — 数据库资产

```text
database/
├── init/                  # 首次初始化 SQL（扩展 pgvector、uuid-ossp）
├── rls/                   # 多品牌行级安全策略脚本与说明
├── seeds/                 # 仅允许字典类种子（AI 平台字典、任务状态字典）
└── ERD/                   # 数据关系图源文件与导出图
```

注意：表结构变更只走 Alembic，本目录不放业务表建表语句。

### 2.8 `scripts/` — 脚本

```text
scripts/
├── dev/                   # 本地初始化、起服务、灌字典种子
├── ops/                   # 队列清理、任务重放、健康巡检
└── data_fix/              # 一次性数据修复脚本（必须带说明与回滚方案）
```

### 2.9 `docs/` — 中文文档

阶段规划、架构、数据库、API、验收报告、运维手册、ADR（架构决策记录）。

### 2.10 `deployment/` — 部署资产

```text
deployment/
├── docker/                # 各服务 Dockerfile 与镜像构建上下文
├── nginx/                 # 反向代理配置、限流、TLS 样例
├── env/                   # .env 模板分环境（dev/staging/prod 示例）
└── compose/               # docker-compose 覆盖文件（仅基础设施/全量等）
```

### 2.11 `tests/` — 端到端测试

```text
tests/
├── e2e/                   # 真实容器内的端到端链路测试
├── fixtures/              # 测试夹具（样例 HTML、样例 AI 响应，明确标注非业务数据）
└── contracts/             # Adapter 契约测试（用录制的响应样本校验解析逻辑）
```

## 3. 命名与边界约定

1. Python 包、npm 包、环境变量、数据库表名使用英文蛇形/烤串命名；文档使用中文。
2. 表名统一复数蛇形（如 `knowledge_chunks`），外键统一 `<单数表名>_id`。
3. 模块间调用只经 Service 层与 Pydantic Schema，禁止跨模块 import 对方 ORM 写操作。
4. `docs/` 内每阶段产出一份中文验收报告，文件名形如 `阶段1验收报告.md`。
5. 任何含密钥的文件只允许存在 `.env.example`（无真值），真实 `.env` 被 `.gitignore` 强制忽略。
