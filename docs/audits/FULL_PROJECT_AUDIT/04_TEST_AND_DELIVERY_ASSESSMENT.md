# 04 测试与交付能力评估

**审计基线**：`0041885`
**执行环境**：Windows 11 / Python 3.12（项目 `.venv`）/ Node 26（本机）/ PostgreSQL 5432 / Redis 6379
**原则**：只执行不修改业务代码、不写生产数据的检查；未执行的测试不记为通过。

---

## 一、测试体系盘点

### 1.1 后端

| 指标 | 实测值 |
|---|---|
| `backend/tests` 下 `test_*.py` 文件 | 36 |
| 含 `def test_` 的文件 | 32 |
| 测试函数总数 | 226 |
| pytest 可收集用例（排除损坏文件） | 241 |
| 纯脚本型 `test_*.py`（0 个测试函数） | 4：`test_p0a1_v1_asgi.py`、`test_p0a1_v2_integration.py`、`test_p0a1_v3_startup.py`、`test_p0a_security_fixes.py` |

**测试分布（按测试函数数量）**：

| 主题 | 代表文件 | 函数数 |
|---|---|---|
| 认证/RBAC/审计/API Key | `test_stage16_1_*`（6 个文件） | 48 |
| CORS 预检与暴露头 | `test_stage17_wave2_2*`、`wave2_3*` | 41 |
| Provider 稳定性 | `test_provider_stability.py` | 29 |
| M13 增长策略 | `test_m13_growth.py` | 19 |
| M12 内容策略 | `test_m12_*`（3 个文件） | 22 |
| M14 商业化 | `test_m14_production.py` | 6 |
| RISK-BE-1 角色 | `test_risk_be1_*` | 10 |
| 其他业务单元 | analyzer/chunker/embedding/... | 41 |

**没有专项测试的模块**：`commercial`（用量/成本）、`dashboard` KPI 聚合、`api_keys` 创建路径、`knowledge` 上传的品牌校验、`rbac` 角色写入边界、`audit_logs` 组织级可见性、Worker 真实端到端。

### 1.2 前端

| 指标 | 实测值 |
|---|---|
| 测试文件 | 12 |
| Vitest 用例 | 353 |
| 覆盖内容 | 登录页、受保护页面、路由守卫、侧边栏、API fetch/refresh/blob、JWT、logout、storage、Content-Disposition |

**CI 并未运行前端单测**：`.github/workflows/ci.yml:159-189` 只执行 `npx tsc --noEmit` 与 `npm run build`。

### 1.3 E2E

| 指标 | 实测值 |
|---|---|
| 套件 | 登录/刷新（E2E-01~05）、导出（06~10）、文件名（09）、ObjectURL（12） |
| 结果文件 | `e2e/artifacts/e2e_results.json`（14 项：13 PASS / 1 FAIL）、`auth_results.json`、`w23_browser_e2e_results.json` |
| 真实业务链路 | 仅覆盖认证与报表导出；**不覆盖**品牌创建→知识上传→AI 测试→内容生成→增长计划 |
| mock 比例 | 多个导出用例使用 route-mock，不等同真实后端 |
| 时效性 | 全部早于最后一次代码提交 `7b5a91e`，不能证明当前 HEAD |

---

## 二、实际执行结果

### 2.1 后端完整套件

**命令**：`pytest -q --ignore=tests/test_p0a1_v1_asgi.py`

**结果**：`241` 例，`217 passed`，`13 failed`，`11 errors`，`0 skipped`。

**不忽略损坏文件时**：收集阶段即 `Interrupted: 1 error during collection`，退出码 2，**0 个用例执行**。

**代表性失败/错误（均为已确认）**：

| 现象 | 归因 |
|---|---|
| `test_p0a1_v1_asgi.py` / `test_p0a1_v3_startup.py` 收集错误 | 脚本在模块导入时执行，调用 `client.get(None)`；`v3` 还会重载全局 config |
| `test_ssrf` 等在隔离运行通过、全量失败 | 全局 `settings` 被其他测试改成生产/严格模式 |
| `test_stage16_1_startup_policy.py::test_production_compliant_passes` 隔离也失败 | 该测试把 `app_env` 改为 production，但未覆盖 `POSTGRES_PASSWORD`，本地 `.env` 的 `bage_dev_password` 命中弱密码黑名单 |

### 2.2 后端逐文件隔离运行

| 结果 | 文件数 | 说明 |
|---|---:|---|
| 退出码 0（通过） | 31 | 多数业务单测与专项测试可独立通过 |
| 退出码 2（收集错误） | 2 | `test_p0a1_v1_asgi.py`、`test_p0a1_v3_startup.py` |
| 退出码 5（未收集到测试） | 2 | `test_p0a1_v2_integration.py`、`test_p0a_security_fixes.py` |
| 退出码 1（1 个失败） | 1 | `test_stage16_1_startup_policy.py`（环境耦合） |

**结论**：测试本身并非全部无效；主要问题是**收集缺陷 + 测试隔离缺失 + 环境耦合**，导致全量结果不可信。

### 2.3 前端

| 检查 | 结果 |
|---|---|
| `npx tsc --noEmit` | 通过（exit 0） |
| `npm run build` | 通过（exit 0） |
| `npm run test:unit` | **202 / 353 通过，151 失败** |

失败根因：本机 Node 26 暴露了实验性的 `localStorage` 全局且值为 `undefined`，覆盖了 happy-dom 的实现，报错 `Cannot read properties of undefined (reading 'clear')`。这不是产品逻辑失败，但说明：
- 单测强依赖运行环境；
- CI 固定 Node 22，且根本不跑单测；
- 当前没有"前端测试通过"的可信结论。

### 2.4 数据库与迁移

| 检查 | 结果 |
|---|---|
| `alembic current` | `0013`（head） |
| `alembic heads` | 单一 `0013` |
| `alembic upgrade head` | 已在本地库完成（当前版本即 0013） |
| 13 个迁移的 `downgrade` | 全部存在 |
| `alembic check` | **失败**，检测到模型与 DB 漂移（见 03 P1-06） |
| 回滚演练 | 未执行 |

### 2.5 CI 真实状态

| 项目 | 结果 |
|---|---|
| 最近 6 次 GitHub Actions | 全部 failure |
| HEAD 运行 `47751118099` | Backend Tests 失败（退出码 2，收集错误）；Database Migrations 通过；Frontend Checks 通过 |
| 前端单测 | 未配置 |
| E2E | 未配置 |

**结论**：仓库的主质量门禁长期红灯。

### 2.6 运行能力

| 检查 | 结果 | 证据 |
|---|---|---|
| 后端导入/启动 | 通过 | `from app.main import app` |
| `/health` | 200 | TestClient |
| `/ready` | 200，`postgres=ok`、`redis=ok` | TestClient |
| 前端生产构建 | 通过 | `npm run build` |
| 真实前后端联调 | 历史通过，当前未重跑 | E2E 产物 2026-12-03 |
| Worker 启动 | 未执行 | 需要 Redis + 迁移 + 任务参数 |
| 核心业务主线 | 未验证 | 无当前 HEAD 的 E2E |

---

## 三、测试缺口矩阵

| 模块 | 单元 | 集成 | API/权限 | E2E | 评价 |
|---|---|---|---|---|---|
| 认证/JWT | 有 | 有 | 有 | 历史有 | 基础较好 |
| RBAC/角色写入 | 部分 | 部分 | 有（但未覆盖提权路径） | 无 | **缺关键负例** |
| 品牌隔离 | 部分 | 部分 | 有（15 场景脚本） | 部分 | **未覆盖非标准路径/上传** |
| API Key | 有 | 有 | 有（未覆盖创建作用域） | 无 | 缺创建侧负例 |
| 知识库 | 有 | 有 | 有 | 无 | **上传入口无隔离测试** |
| 官网审计 | 有 | 有 | 部分 | 无 | 尚可 |
| AI 可见性 | 有 | 有 | 部分 | 无 | 尚可 |
| 内容工厂 | 有 | 有 | 部分 | 无 | 尚可 |
| 增长 Agent | 有 | 部分 | 部分 | 无 | 缺完整链路 |
| 商业化 | 无 | 无 | 无 | 无 | **空白** |
| 仪表盘/报表 | 部分 | 部分 | 部分 | 历史有 | 需当前 HEAD 重跑 |
| 审计日志 | 无 | 无 | 无 | 无 | 空白 |
| Worker/Queue | 有脚本 | 有脚本 | 部分 | 无 | 未真实运行 |
| 部署 | 无 | 无 | 无 | 无 | 无演练 |

---

## 四、交付能力评估

### 4.1 可运行性

| 能力 | 判断 |
|---|---|
| 后端能否启动 | 能（本地 dev） |
| 前端能否构建 | 能 |
| 数据库能否初始化 | 能（迁移到 0013） |
| Migration 能否执行 | 能；但模型与 DB 有漂移，回滚未演练 |
| Worker 能否启动 | 代码可导入；未实际启动验证 |
| 前后端能否真实交互 | 历史证据可，当前 HEAD 未验证 |
| 核心业务能否走通 | 不能确认 |

### 4.2 是否具备条件

| 判断 | 结论 | 理由 |
|---|---|---|
| 当前是否具备完整运行条件 | **部分具备** | 能启动/构建/连库；测试门禁与 E2E 不成立 |
| 是否具备内部试用条件 | **否** | P0-01/P0-02 可直接导致租户接管与提权 |
| 是否具备正式交付条件 | **否** | P0 未修复、CI 红、无当前 E2E、无 RLS 兜底 |

---

## 五、评分依据（0–5）

| 维度 | 分数 | 依据 |
|---|---:|---|
| 架构完整性 | 3 | 分层与模块完整；认证/隔离设计存在结构缺陷 |
| 核心功能 | 3 | 118 API、19 页面；业务主线缺当前验证 |
| 权限安全 | 1 | 4 个 P0 级身份/隔离问题；文档已识别但未修 |
| 数据完整性 | 2 | 迁移链完整；`alembic check` 漂移；无 RLS |
| 测试质量 | 2 | 241 例资产存在；收集失败、隔离污染、前端无门禁 |
| 稳定性 | 2 | 异常/日志设计尚可；Worker 与长链路未验证 |
| 前后端集成 | 3 | 构建通过、历史 E2E 通过；当前 HEAD 未重跑 |
| 后台任务 | 2 | arq 设计完整；真实 Worker 未验证 |
| 部署能力 | 3 | 生产配置 fail-closed；无演练与可观测性证据 |
| 可维护性 | 2 | 代码结构尚可；350 份文档、巨型提交、README 过期 |
| **综合** | **2.3 / 5** | 原型完成，安全与验证不足 |

**综合判断**：项目处于"可演示原型 → 安全加固"之间，尚未跨过"可交付"门槛。距离正式交付的关键不是再加功能，而是把 4 个 P0 修掉、把 CI 变绿、把 E2E 与当前 HEAD 绑定。
