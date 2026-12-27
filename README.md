# Brand AI Growth Engine

品牌 AI 可发现性与推荐增长系统。当前进度：**M01-M35 已完成（M07-M34 与 P4-M35-R1 已正式关闭）；M36 未启动**。
生产准入状态：**BLOCKED**——工程准备（P4-M35-PRODUCTION-CLOSURE-R1）已完成，真实生产部署验证条件已具备，
但外部证据（EV-EXT-01~07）、OAR 授权（OAR-4/5/6）、RLS 与真实生产部署/运行尚未完成（见 `docs/ops/PRODUCTION_BLOCKERS_AND_EXIT_CRITERIA.md`）。

系统通过持续采集公开信息、构建品牌知识资产、诊断 AI 平台表现，帮助品牌改善在 AI 回答中的可发现性。
系统只改善公开信息的可发现性，**不控制第三方模型的训练、索引或推荐结果，也不承诺收录时间**。

---

## 1. 技术栈

| 层 | 技术 |
|---|---|
| 前端 | Next.js 15.5（App Router）、TypeScript、Tailwind CSS、ECharts |
| 后端 | FastAPI、Pydantic v2、SQLAlchemy 2.x、Alembic |
| 数据库 | PostgreSQL 16 + pgvector（向量检索） |
| 队列/缓存 | Redis 7 + ARQ（异步任务） |
| 文档解析 | pypdf、python-docx、BeautifulSoup |
| 网页抓取与渲染 | httpx、Playwright（Chromium） |
| AI 平台测试 | OpenAI 兼容 Chat 适配器（火山方舟等）+ 人工录入通道 |
| GEO 内容 | 品牌知识检索、LLM 生成、事实核验、七维质量评分、人工审核与版本 |
| 信源与竞品 | 公开页面提及检查、信源历史、竞品档案、功能/AI 共现对比 |
| 增长主控 | 四模式 Agent、12 统一工具、优先级公式、人工审批、任务调度、n8n 工作流 |
| 管理后台 | 综合仪表盘、ECharts 可视化、加载/错误/空态、五类报告与三格式导出 |
| 安全与部署 | API Key 鉴权、SSRF 加固、生产 Compose、Nginx TLS、备份脚本、运维文档 |

## API 鉴权（阶段 9 新增）

生产在 `.env` 设置 `REQUIRE_API_KEY=true` 与 `API_KEYS`（逗号分隔多把），
所有 `/api/v1/**` 请求必须带 `X-API-Key`，无凭证返回 401；`/health`、`/ready`、`/docs` 公开。
浏览器端前端不内置静态 API Key，登录后统一使用 JWT `Authorization: Bearer` 鉴权（含自动刷新）；`X-API-Key` 仅保留给受控的服务端客户端。

## 生产部署

见 `DEPLOYMENT.md`、`docs/ops/deployment.md`、`docs/ops/PRODUCTION_BLOCKERS_AND_EXIT_CRITERIA.md`。
核心命令：

```powershell
# 部署前 preflight（工程检查 + 生产授权门禁；缺必要配置 fail-closed，不输出 Secret）
bash scripts/m35_preflight.sh --check all

docker compose -f docker-compose.prod.yml up -d
bash deployment/migrate.sh
bash deployment/backup.sh
```

> **生产准入仍为 BLOCKED**：工程配置可通过 preflight，但只要 OAR/RLS/外部证据未完成，
> 最终状态仍是 BLOCKED。真实生产部署须取得 OAR 授权，不得由工程准备代替。
| 向量 | 默认本地 Hashing 向量（离线可用），可切换 OpenAI 兼容 Embedding |
| 部署 | Docker Compose（数据库与缓存容器化，应用进程当前主机运行） |

## 2. 目录速览

```text
backend/          FastAPI 后端（app/ 内按 core/db/models/schemas/routers/adapters/knowledge/worker 分层）
frontend/         Next.js 管理后台（src/app 下 6 个页面）
workers/          ARQ Worker 启动入口
database/         数据库资产（规划目录）
docs/             中文设计文档与阶段验收报告
scripts/dev/      开发与端到端验收脚本
tests/fixtures/   测试夹具（明确标注的虚构数据，与业务数据隔离）
deployment/       部署资产（规划目录）
docker-compose.yml  PostgreSQL + Redis
```

## 3. 从零启动（约 15 分钟）

### 3.1 启动数据库与缓存

```powershell
# 在项目根目录
Copy-Item .env.example .env       # 首次需要，按需修改端口与密钥
docker compose up -d
docker compose ps                 # 两个容器应为 healthy
```

说明：本机 5432/6379 若被占用，compose 已映射到主机 **5434/6380**，`.env` 中保持一致即可。

### 3.2 准备 Python 环境并迁移数据库

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
$env:PYTHONPATH = "backend"
.\.venv\Scripts\python.exe -m alembic -c backend\alembic.ini upgrade head
```

迁移成功后，数据库中会出现 `brands / products / brand_facts / knowledge_documents / knowledge_chunks` 五张表，
并自动启用 `vector` 扩展与 HNSW 向量索引。

### 3.3 启动后端 API 与异步 Worker

```powershell
# 终端 A：API 服务（http://127.0.0.1:8000，文档 /docs）
$env:PYTHONPATH = "backend"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# 终端 B：Worker（消费文档解析/向量化任务）
$env:PYTHONPATH = "backend"
.\.venv\Scripts\python.exe -m arq app.worker.queue.WorkerSettings
```

健康检查：

```powershell
Invoke-RestMethod http://127.0.0.1:8000/ready
# 期望：status=ok，checks.postgres=ok，checks.redis=ok
```

### 3.4 启动前端

```powershell
cd frontend
npm install
npm run dev        # 开发模式，http://localhost:3000
# 或 npm run build 后 npm run start 使用生产模式
```

前端默认调用 `http://127.0.0.1:8000`，可用环境变量 `NEXT_PUBLIC_API_BASE` 覆盖。

## 4. 运行测试

```powershell
# 后端单元与接口测试（M01-M35 全量，1700+ 用例）
cd backend
$env:POSTGRES_PORT = "5434"; $env:REDIS_URL = "redis://127.0.0.1:6380"; $env:UPLOAD_DIR = "../storage/uploads"
..\.venv\Scripts\python.exe -m pytest

# 端到端验收（需先启动 API + Worker + 数据库）
cd ..
.\.venv\Scripts\python.exe scripts\dev\e2e_phase2.py
.\.venv\Scripts\python.exe scripts\dev\e2e_phase3.py
.\.venv\Scripts\python.exe scripts\dev\e2e_phase4.py
.\.venv\Scripts\python.exe scripts\dev\e2e_phase5.py
.\.venv\Scripts\python.exe scripts\dev\e2e_phase6.py
.\.venv\Scripts\python.exe scripts\dev\e2e_phase7.py
.\.venv\Scripts\python.exe scripts\dev\e2e_phase8.py
.\.venv\Scripts\python.exe scripts\dev\e2e_phase9.py
```

端到端链路：创建品牌 → 产品 → 事实 → 上传文档 → Worker 解析切块向量化 → 真实向量检索并返回来源。
完整结果分别写入 `storage/e2e_phase{2,3,4}_result.json`。

## 5. 配置说明（无任何硬编码密钥）

所有配置通过 `.env` 注入，仓库只提供 `.env.example`：

| 变量 | 用途 |
|---|---|
| `POSTGRES_*` | 数据库连接 |
| `REDIS_URL` | 队列与缓存 |
| `EMBEDDING_PROVIDER` | `local-hashing`（默认离线）或 `openai-compatible` |
| `EMBEDDING_BASE_URL / MODEL / API_KEY` | 切换外部 Embedding 时填写，代码不内置密钥 |
| `UPLOAD_DIR` | 上传文件存储目录 |
| `AUDIT_ALLOW_PRIVATE` | 仅本地验收抓 127.0.0.1 测试站时设 true；生产必须 false |

### 官网诊断（M04）

```powershell
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/v1/website-audits `
  -ContentType "application/json" `
  -Body '{"brand_id":"<品牌ID>","target_url":"https://example.com/","max_depth":1,"max_pages":10}'
Invoke-RestMethod "http://127.0.0.1:8000/api/v1/website-audits/history?brand_id=<品牌ID>"
```

抓取域名锁定入口 URL 根域；拦截私网/环回/保留地址；深度 0–3、页数 1–50 硬限制；
llms.txt 仅作实验性信号，不作为 AI 收录必要条件。

### AI 可见性测试（M02/M08）

```powershell
# 1) 灌入平台字典 + 200 条中英文问题模板（8 大分类）
.\.venv\Scripts\python.exe scripts\dev\seed_phase4.py <品牌ID>

# 2) 触发一次真实 API 测试（异步，返回 202）
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/v1/ai-tests/runs `
  -ContentType "application/json" `
  -Body '{"brand_id":"<品牌ID>","platform_code":"ark-doubao","question_limit":5}'

# 3) 查看结果、指标、趋势
Invoke-RestMethod "http://127.0.0.1:8000/api/v1/ai-tests/runs/<运行ID>/results"
Invoke-RestMethod "http://127.0.0.1:8000/api/v1/ai-tests/runs/<运行ID>/metrics"
Invoke-RestMethod "http://127.0.0.1:8000/api/v1/ai-tests/trends?brand_id=<品牌ID>"
```

合规边界：优先官方 API；无官方 API 的平台只提供人工录入，不绕过登录/验证码/访问控制；
未配置凭证的平台在 `/platforms` 明确显示"未配置"，创建测试会被 422 拒绝，绝不展示伪造结果。
L0–L5 是项目内部分析标准，不代表任何 AI 平台官方评级。

### GEO 内容工厂（M05）

```powershell
# 1) 创建首批 40 篇内容规划（幂等）
.\.venv\Scripts\python.exe scripts\dev\seed_phase5.py <品牌ID>

# 2) 基于选题生成内容（202，Worker 会检索知识库并调用 LLM）
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/v1/content/assets/generate `
  -ContentType "application/json" -Body '{"topic_id":"<选题ID>"}'

# 3) 事实核验、审核流转、版本
Invoke-RestMethod -Method Post "http://127.0.0.1:8000/api/v1/content/assets/<资产ID>/fact-check"
Invoke-RestMethod -Method Post "http://127.0.0.1:8000/api/v1/content/assets/<资产ID>/submit"
Invoke-RestMethod -Method Post "http://127.0.0.1:8000/api/v1/content/assets/<资产ID>/approve" `
  -ContentType "application/json" -Body '{"note":"已人工核对来源"}'
Invoke-RestMethod "http://127.0.0.1:8000/api/v1/content/assets/<资产ID>/versions"
```

内容只能基于品牌事实、产品资料和知识文档生成；客户案例、数据、媒体报道、用户评价无来源时进入未核实项。
未经审核不能发布；存在未核实项时审核通过必须填写人工说明。第三方平台实际发布连接器属于后续 M07。

切换外部 Embedding 后，对已有文档调用 `/api/v1/knowledge/documents/{id}/reprocess` 即可重建向量。

## 6. 关键安全约定

1. 外部上传/抓取内容一律视为不可信输入，清洗阶段隔离疑似提示词注入指令。
2. 已验证事实（`review_status=verified`）必须提供来源链接，否则接口拒绝。
3. 文档删除为受控操作，产品删除为软删除（状态置 `discontinued`）。
4. 跨品牌数据隔离在表结构中预留 `brand_id`；**RLS 行级安全策略当前仍为 BLOCKED**（需 OAR 授权，见 `docs/ops/PRODUCTION_BLOCKERS_AND_EXIT_CRITERIA.md`）。

## 7. 文档索引

- `docs/PROJECT_OVERVIEW.md` 项目总览与合规边界
- `docs/TECHNICAL_ARCHITECTURE.md` 架构与 Mermaid 图
- `docs/DATABASE_DESIGN.md` 20 张表设计
- `docs/API_DESIGN.md` REST API 规划
- `docs/PROJECT_DIRECTORY.md` 目录职责
- `docs/DEVELOPMENT_ROADMAP.md` 阶段路线图
- `docs/阶段2验收报告.md` 本阶段验收结论
- `docs/阶段3验收报告.md` 官网技术诊断验收结论
- `docs/阶段4验收报告.md` AI 可见性与推荐测试验收结论
- `docs/阶段5验收报告.md` GEO 内容工厂验收结论
- `docs/阶段6验收报告.md` 权威信源与竞品情报验收结论
- `docs/阶段7验收报告.md` 主控 Agent 与自动化验收结论
- `docs/阶段8验收报告.md` 管理后台与数据可视化验收结论

### 主控 Agent 与自动化（M10）

```powershell
# 启动一次 Agent 运行（INIT/AUDIT/GROWTH/MONITOR）
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/v1/growth/runs `
  -ContentType "application/json" -Body '{"brand_id":"<品牌ID>","mode":"GROWTH","goal":"生成增长任务"}'
# 统一工具、增长任务、审批、报告
Invoke-RestMethod http://127.0.0.1:8000/api/v1/growth/tools
Invoke-RestMethod "http://127.0.0.1:8000/api/v1/growth/tasks?brand_id=<品牌ID>"
Invoke-RestMethod "http://127.0.0.1:8000/api/v1/growth/report?brand_id=<品牌ID>"
```

优先级 `Priority = Impact × Confidence × Urgency / Effort`（四维 1–5 分，保存评分依据）。
外部影响动作必须经 `approval_requests` 审批，未审批执行会被置为 blocked。
n8n 工作流位于 `workflows/n8n/`（8 个，仅调用真实 API），Skill 说明位于 `skills/brand-ai-growth/`。
