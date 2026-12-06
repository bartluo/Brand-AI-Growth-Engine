# Stage 17 / T4 / P3 / Phase 3D.2B
# E2E Host 拒绝变量启动链路核查与配置模板纳管修复报告

> 阶段性质：**启动链路只读调查 + 最小配置文档修复 + 纯内存自动化测试**。
> 全程：不连接任何数据库、不操作任何容器、不运行真实浏览器 E2E、不执行任何 Git 写操作。
> 结论标签约定：**FACT**（有文件/命令实证）、**INFERENCE**（基于 FACT 的推断）、
> **UNKNOWN**（本阶段无法证明）、**PASS / FAIL / BLOCKED / N/A**。

---

## 1. 任务信息与基线

| 项 | 值 |
|---|---|
| 任务编号 | Stage 17 / T4 / P3 / Phase 3D.2B |
| 前序阶段 | Phase 3D / 3D.1 / 3D.2A |
| 基线分支 | `master` |
| 基线 HEAD | `45b773ba0f0733ca12df2576ddf35191796b83b6` |
| 工作目录 | `d:\Brand AI Growth Engine` |
| Python 解释器 | `.venv\Scripts\python.exe`（Python 3.12） |
| 本阶段目标 | ① 核查所有 E2E 启动入口是否实际加载并传递 `E2E_DENY_DB_HOSTS`；② 修复 `.env.e2e.example` 被 `.gitignore` 忽略的问题 |

**基线只读核对（任务书 2.1，FACT）**

- `git branch --show-current` → `master`，与基线一致。
- `git rev-parse HEAD` → `45b773ba0f0733ca12df2576ddf35191796b83b6`，与基线逐字符一致。
- `git diff --cached --name-only` → 空输出，**暂存区为空**。
- 任务全程未执行任何被禁止的 Git 写命令。

---

## 2. 修改前 Git 工作区状态

修改前 `git status --short` 快照（FACT，历史工作区原貌，本阶段全程未触碰其中任何历史项）：

- 历史 tracked-modified（22 个，均为前序阶段产物）：
  `.gitignore`、`backend/app/auth/middleware.py`、`backend/app/auth/resolver.py`、
  `frontend/package-lock.json`、`frontend/package.json`、
  `frontend/src/app/` 下 14 个 `page.tsx`、`frontend/src/lib/api.ts`、`frontend/src/lib/auth.ts`。
- 历史 untracked（大量 `??`）：各阶段 `STAGE_17_*_REPORT.md`、`STAGE_17_ROADMAP.md`、
  `docker-compose.e2e.yml`、`e2e/` 整个目录、`backend/scripts/`、`backend/tests/test_risk_be1_*`、
  `frontend/src/**/__tests__/`、`frontend/vitest.config.ts` 等。
- 其中 `.env.e2e.example` 在修改前**不在** `git status` 输出中——因为它被 `.gitignore` 命中，
  对 Git 完全不可见（这正是本阶段要修复的缺陷）。

**保护声明（FACT）**：本阶段未覆盖、删除、重命名、暂存、恢复任何历史文件；未运行任何清理命令。
除第 9 节列明的两个授权文件（`.gitignore` 修改、新增本报告）外，工作区其余内容字节级保持原状。

---

## 3. E2E 启动入口完整清单

通过 `Glob e2e/**/*.{ps1,py,bat,cmd,sh}`、根目录 `*.{ps1,bat,cmd,sh}`、全仓 `**/*.{bat,cmd}`、
以及对 `uvicorn|next start|next dev|start_backend|start_frontend` 的全仓检索枚举（FACT）。

### 3.1 自有 E2E 入口清单

| # | 入口（路径） | 类型 | 是否加载 `.env.e2e` | 是否触达 DB 门禁 |
|---|---|---|---|---|
| E1 | [start_e2e_infra.ps1](file:///d:/Brand%20AI%20Growth%20Engine/e2e/infrastructure/start_e2e_infra.ps1) | PowerShell 基础设施启动 | 是（进程注入 + compose `--env-file`） | 是，第 68 行调用 guard CLI |
| E2 | [stop_e2e_infra.ps1](file:///d:/Brand%20AI%20Growth%20Engine/e2e/infrastructure/stop_e2e_infra.ps1) | PowerShell 基础设施停止 | 是（仅 compose `--env-file` 插值，第 31 行） | 否（不做主机侧 DB 连接/门禁） |
| E3 | [database_guard.py](file:///d:/Brand%20AI%20Growth%20Engine/e2e/infrastructure/database_guard.py)（`_cli`，第 358–382 行） | Python 门禁 CLI | 间接（读调用方进程 `os.environ`） | 是，本身即门禁 |
| E4 | [verify_e2e_infra.py](file:///d:/Brand%20AI%20Growth%20Engine/e2e/infrastructure/verify_e2e_infra.py) | Python 隔离自检（真实连接） | 间接（读 `os.environ`，第 28–32 行缺失即 GuardError） | 是，第 22–25 行 import guard |
| E5 | [verify_database_identity.py](file:///d:/Brand%20AI%20Growth%20Engine/e2e/infrastructure/verify_database_identity.py) | Python 迁移/身份校验（真实连接） | 间接（读 `os.environ`） | 是，第 40、111 行 `assert_identity` |
| E6 | [run_e2e.py](file:///d:/Brand%20AI%20Growth%20Engine/e2e/run_e2e.py) | 浏览器 E2E 总编排器 | **否** | **否**（不 import guard、不直连 DB） |
| E7 | [helpers.py](file:///d:/Brand%20AI%20Growth%20Engine/e2e/helpers.py) | 浏览器 E2E 共享助手 | 部分（仅读 `E2E_*_BASE`/`E2E_TEST_PASSWORD`，第 26–32 行） | 否（经后端 HTTP API，不直连 DB） |
| E8 | [docker-compose.e2e.yml](file:///d:/Brand%20AI%20Growth%20Engine/docker-compose.e2e.yml) | 容器编排声明 | 经 CLI `--env-file`（无内联 `env_file:` 键） | 否（容器内无 guard） |

### 3.2 E2E backend / frontend 启动入口：**N/A（当前阶段不存在）**

- **FACT**：`docker-compose.e2e.yml` 第 17–62 行只定义 `postgres` 与 `redis` 两个服务，
  **没有 backend / frontend / worker 服务**；第 13 行注释明确「Backend/Frontend 仅预留 8010/3001，本阶段不启动对应服务」。
- **FACT**：`start_e2e_infra.ps1` 第 8 行注释「不启动 backend / frontend / worker；本阶段只起 PG 与 Redis」。
- **FACT**：全仓检索 `uvicorn` / `next start` / `next dev` / `start_backend` / `start_frontend`，
  命中仅存在于开发文档与 `frontend/package.json` 的开发脚本，**无任何 E2E 专用 backend/frontend 启动脚本**。
- **FACT**：根目录 `Glob *.{ps1,bat,cmd,sh}` 无结果；全仓 `**/*.{bat,cmd}` 仅命中第三方依赖目录文件，无项目自有 E2E 启动器。
- 结论：任务书 A2 第 1、2 问所指的「E2E backend/frontend 启动入口」在当前代码基线中**尚不存在**，
  其环境变量传递链路标记为 **N/A**（非缺陷，属 Phase 3D 既定范围之外）。

---

## 4. `.env.e2e` 加载链路

仓库中**不存在 `dotenv` / `load_dotenv` 调用**（FACT：全仓 grep 仅命中 `.env.e2e` 字面量与变量名，
零 `load_dotenv` 命中）。`.env.e2e` 实际通过两条独立通道加载：

### 4.1 通道一：PowerShell 进程环境注入（主机侧 Python 门禁走此通道）

[start_e2e_infra.ps1](file:///d:/Brand%20AI%20Growth%20Engine/e2e/infrastructure/start_e2e_infra.ps1#L30-L42) 第 30–42 行（FACT，逐字逻辑）：

```powershell
# ---- 1) 读取 .env.e2e 到当前进程环境变量（不回显值）----
Get-Content $EnvFile | ForEach-Object {
    $line = $_.Trim()
    if ($line -and -not $line.StartsWith("#") -and $line.Contains("=")) {
        $idx = $line.IndexOf("=")
        $k = $line.Substring(0, $idx).Trim()
        $v = $line.Substring($idx + 1).Trim()
        if ($k -and -not $v.StartsWith("REPLACE_ME")) {
            Set-Item -Path ("Env:" + $k) -Value $v
        }
    }
}
```

- **FACT**：这是**通用 KEY=VALUE 循环，不是显式变量白名单**。任何非注释、含 `=`、键名非空、
  值不以 `REPLACE_ME` 开头的行，其键值都会经 `Set-Item Env:<K>` 写入当前 PowerShell 进程环境块。
- **FACT**：第 45–56 行的 `$required` 白名单只用于「必填校验」（缺失即 `Die`），
  **不参与注入过滤**；该清单不含 `E2E_DENY_DB_HOSTS` 不影响其被注入，只意味着它是可选项。
- **FACT**：第 68 行 `& $py ... database_guard.py` 以子进程方式启动 Python；
  子进程默认继承父 PowerShell 进程环境块，故第 39 行注入的全部变量对 guard 子进程可见。

### 4.2 通道二：Docker Compose `--env-file` 插值（容器侧）

- **FACT**：[start_e2e_infra.ps1](file:///d:/Brand%20AI%20Growth%20Engine/e2e/infrastructure/start_e2e_infra.ps1#L84) 第 84 行
  `docker compose -p $ProjectName -f $ComposeFile --env-file $EnvFile up -d`；
  [stop_e2e_infra.ps1](file:///d:/Brand%20AI%20Growth%20Engine/e2e/infrastructure/stop_e2e_infra.ps1#L31) 第 31 行同样构造 `--env-file`。
- **FACT**：`docker-compose.e2e.yml` 内**没有 `env_file:` 声明键**，仅在第 24–31、49、51 行用
  `${E2E_...:?required}` 形式引用被插值的变量；未被 compose 文件引用的变量（含 `E2E_DENY_DB_HOSTS`）
  不会进入容器。这是**预期设计**：拒绝清单是主机侧 guard 的运行时输入，容器内不运行 guard。

### 4.3 加载方式归类（回答 A2 第 4 问）

| 通道 | 机制 | 服务对象 |
|---|---|---|
| 主机侧 | PowerShell `Set-Item Env:` 进程注入（**非 dotenv**） | guard / verify 等 Python 子进程 |
| 容器侧 | Docker Compose CLI `--env-file` 插值（**非 compose `env_file:` 键**） | postgres / redis 容器初始化 |

---

## 5. `E2E_DENY_DB_HOSTS` 传递链路（端到端追踪）

### 5.1 完整调用链（FACT，逐跳带文件/行号）

```
.env.e2e 中一行：E2E_DENY_DB_HOSTS=prod-db.internal,...（本机 gitignored，仓库内为空模板值）
   │  start_e2e_infra.ps1 L32-L42 通用循环（无白名单过滤）
   ▼  Set-Item Env:E2E_DENY_DB_HOSTS（L39）→ 写入 PowerShell 进程环境块
   │  start_e2e_infra.ps1 L68 启动 Python 子进程（继承环境块）
   ▼
database_guard.py _cli() L367 build_identity() → L368 guard_or_raise()
   │  guard_or_raise L351 → assert_identity(identity)   # 未传 deny_hosts、未传 env
   ▼
assert_identity() L210 _resolve_deny_hosts(deny_hosts=None, env=None)
   │  L204-L206：deny_hosts is None 且 env is None → source = os.environ
   ▼  L206 parse_deny_db_hosts(os.environ.get("E2E_DENY_DB_HOSTS"))
parse_deny_db_hosts() L189-L197：逗号分隔、strip、忽略空项、小写归一；空值→set()
   ▼
assert_identity() L212-L216：resolved_deny 非空且 host_norm 命中 → 抛 GuardError
   （该判断位于函数最前，先于 L219 起的全部白名单，先于任何 psycopg2.connect）
```

### 5.2 关键代码事实（FACT）

- 常量名：[database_guard.py](file:///d:/Brand%20AI%20Growth%20Engine/e2e/infrastructure/database_guard.py#L36) 第 36 行
  `DENY_DB_HOSTS_ENV_VAR = "E2E_DENY_DB_HOSTS"`。
- 单点环境读取：第 205 行 `source = env if env is not None else os.environ`，
  第 206 行 `return parse_deny_db_hosts(source.get(DENY_DB_HOSTS_ENV_VAR))`。
  全模块仅此处读取该变量，**不存在第二处读取或改写**（grep 全仓确认）。
- 默认路径即进程环境：所有生产调用方——
  `_cli`（L367→L351→L210）、`verify_live_identity`（内部首行 `assert_identity(identity)`，不传 env）、
  `verify_database_identity.py` 第 40/111 行 `assert_identity(ident)`（不传 env）——
  均走 `env=None` 默认分支，即读真实进程 `os.environ`。
- 拒绝先于连接：拒绝块在 `assert_identity` 第 212–216 行，位于 `psycopg2` 延迟 import
  （`verify_live_identity` 内）与所有 `psycopg2.connect` 之前；H14 测试用注入假 `connect`
  断言其永不被调用（[test_database_guard.py](file:///d:/Brand%20AI%20Growth%20Engine/e2e/infrastructure/test_database_guard.py) H14）。

### 5.3 注入逻辑等价性实测（C1，纯内存，不触容器/数据库）

由于 PowerShell 注入循环无法在不启动容器、不跑真实启动脚本的前提下做端到端实测，
本阶段采用「逐字复制 L32–L42 循环体 + 合成输入（非真实 `.env.e2e`）」在独立 shell 进程内验证其解析语义（FACT）：

| 验证点 | 合成输入 | 实测结果 | 判定 |
|---|---|---|---|
| 多 Host 完整不截断 | `E2E_DENY_DB_HOSTS=prod-db.internal, pg-prod.example.local, 10.0.8.11` | 进程值完整保留三 host 与逗号/空格 | PASS |
| 普通变量并行注入 | `E2E_POSTGRES_DB=bage_e2e` | 正确注入 | PASS |
| REPLACE_ME 占位不覆盖 | `E2E_APP_PASSWORD=REPLACE_ME_demo_placeholder` | 未设置（L38 条件拦截） | PASS |
| 已存在变量不被 REPLACE_ME 覆盖 | 预置 `SYNTH_REPLACE_ME_VAR=PREEXIST` 后遇同名 REPLACE_ME 行 | 保留 `PREEXIST` | PASS |
| 空值变量 | `EMPTY_KEY=` | 被设为空字符串（与 `E2E_DENY_DB_HOSTS=` 空值同构） | PASS |
| 进程隔离 | 新 shell 复查合成变量 | `RESIDUAL_COUNT=0`，无泄漏 | PASS |

**边界声明**：上表证明的是「循环体逻辑本身」对该变量的处理正确性；
「真实 `start_e2e_infra.ps1` 在真实机器上把变量送入 guard 子进程」的端到端运行时实证，
因本阶段禁止操作容器/启动服务而标记 **UNKNOWN**（须待允许运行基础设施的阶段验证）。
两者结合静态调用链（5.1）已可高置信度证明链路设计无断点。

---

## 6. 启动入口覆盖率及遗漏项（A2 十问逐项作答）

| # | 任务书问题 | 结论 | 证据（文件/函数/行号） | 标签 |
|---|---|---|---|---|
| 1 | 哪些入口启动 E2E backend？ | 当前基线**不存在** E2E backend 启动入口 | compose 仅 pg/redis（L17–62）；start 脚本 L8 注释；全仓无 E2E uvicorn 启动器 | N/A |
| 2 | 哪些入口启动 E2E frontend？ | 当前基线**不存在** E2E frontend 启动入口 | 同上；预留端口 3001 仅见 compose L13 注释 | N/A |
| 3 | 哪些入口加载 `.env.e2e`？ | start 脚本（进程注入+compose）、stop 脚本（仅 compose 插值）；Python 侧经继承的进程环境间接读取 | start L32–42、L84；stop L31；verify_e2e L28–32 | FACT |
| 4 | 加载方式？ | 主机侧 PowerShell `Env:` 注入；容器侧 compose `--env-file`；**无 dotenv、无 compose `env_file:` 键** | start L39、L84；全仓零 `load_dotenv` 命中 | FACT |
| 5 | `E2E_DENY_DB_HOSTS` 是否真正进入 backend/guard 进程环境？ | 进入 guard 子进程：通用循环无白名单，注入后子进程继承；guard 默认读 `os.environ`。**backend 进程不存在** | start L32–42/L68；guard L205–206；H14 实证 os.environ 路径 | FACT（guard）/ N/A（backend） |
| 6 | 是否存在绕过标准脚本直接跑 Python 的入口？ | 存在：可直接 `python database_guard.py` / `verify_*.py`。但它们不自行加载 `.env.e2e`，缺变量时 guard 走 fail-closed（空 deny 集合仍有全套白名单），verify 脚本缺必填变量直接 GuardError | guard `_cli` L358–382；verify_e2e L30–31；README L38–45 要求先注入 | FACT |
| 7 | 是否有启动入口未加载该变量？ | 标准主机侧门禁入口均经同一进程环境，无遗漏；`run_e2e.py`/`helpers.py` 不读它但也不直连 DB、不 import guard，与 host 拒绝职责无关；compose 不把它传入容器属预期 | run_e2e 全文无 guard/DB 连接；helpers L26–32 仅 HTTP 配置 | FACT |
| 8 | `assert_identity()` 是否从运行进程环境读取？ | 是。生产调用均不传 `env`，`_resolve_deny_hosts` 默认取 `os.environ` | guard L204–206、L210；调用方 L351、verify_database L40/L111 | FACT |
| 9 | 是否存在被后续配置覆盖？ | 否。该变量全模块单点读取（L206），无第二次赋值；`build_identity`（L132）只读 `E2E_POSTGRES_*`/`APP_ENV`，不读不写 deny 变量；无任何代码改写 `os.environ[E2E_DENY_DB_HOSTS]`（仅测试 H14 临时写并在 finally pop） | grep 全仓 + guard L189–216 | FACT |
| 10 | 是否存在「只在模板定义、未进实际链路」？ | 否。模板变量经 4.1 通用循环注入、5.1 调用链直达拒绝判断；模板为空值时解析为 `set()`，语义为「不增加额外拒绝」，既有白名单照常 fail-closed | guard L191–193、L212；测试 H1/H2/H10–H13 | FACT |

### 6.1 覆盖率结论

- **门禁相关入口覆盖率：100%（PASS）**——所有实际执行连接前 host 判定的代码路径，
  其 `E2E_DENY_DB_HOSTS` 来源均可追溯到同一进程环境，而该环境由标准启动脚本的通用循环填充。
- **未发现变量传递缺陷（PASS）**：因此任务书 A3 授权的「最小修改启动脚本」**无需启用**，
  本阶段对任何启动脚本**零修改**。
- 残留 UNKNOWN：真实机器端到端注入运行时实证（禁容器约束所致），见第 13 节。

---

## 7. `.gitignore` 忽略规则分析

### 7.1 修复前实证（FACT）

```
$ git check-ignore -v .env.e2e.example
.gitignore:26:.env.*    .env.e2e.example
$ git check-ignore -v .env.e2e
.gitignore:26:.env.*    .env.e2e
```

- 命中规则：`.gitignore` 第 26 行通配规则 `.env.*`（位于「Wave 0 基线保护」段，第 25–28 行）。
- 同段第 27 行已有精确例外先例 `!.env.example`，证明「通配忽略 + 单文件否定」是本仓库既有成熟模式。
- 同规则保护的其他环境文件：`.env`（另有第 1 行独立规则）、`.env.local`、`.env.production`、
  `.env.e2e` 等——修复**不得**削弱对它们的保护。

### 7.2 规则顺序可行性（FACT + git 语义）

`.env.e2e.example` 位于仓库根目录，其父目录（根）未被任何规则忽略；
git 否定规则 `!` 对「父目录未被忽略的文件」可正常生效。在第 27 行 `!.env.example` 之后
追加同类否定规则即可，无需调整其他规则顺序。

---

## 8. `.env.e2e.example` 纳管修复

### 8.1 最小修复内容

在 [.gitignore](file:///d:/Brand%20AI%20Growth%20Engine/.gitignore) 第 27 行后精确新增一行（第 28 行）：

```diff
 .env.*
 !.env.example
+!.env.e2e.example
 *.tsbuildinfo
```

- 仅新增 1 行否定规则；未删除/修改 `.env.*` 通配保护；未放开任何其他 env 文件。
- `.gitignore` 本身是历史 tracked-modified 文件，本阶段仅在其工作区版本上追加这一行，未暂存。

### 8.2 修复后验证（FACT，B4 只读验证，未 `git add`）

| 验证命令 | 结果 | 判定 |
|---|---|---|
| `git check-ignore --no-index .env.e2e.example` | 退出码 **1**（无输出）= 不再被忽略 | PASS |
| `git check-ignore -v .env.e2e.example`（含否定匹配展示） | 输出 `.gitignore:28:!.env.e2e.example`，证明命中否定规则 | PASS |
| `git check-ignore -v .env.e2e` | 仍命中 `.gitignore:26:.env.*`（退出码 0，仍忽略） | PASS（实例仍受保护） |
| `git check-ignore -v .env .env.local .env.production` | 三者仍被忽略 | PASS（敏感 env 保护未削弱） |
| `git status --short -- .env.e2e.example` | 显示 `?? .env.e2e.example`（Git 已可见、未跟踪） | PASS |
| `git diff -- .gitignore` | 仅 `+!.env.e2e.example` 一行 | PASS（精确例外） |
| `git diff --cached --name-only` | 空 | PASS（未暂存） |

### 8.3 模板内容核查（B3，FACT）

[.env.e2e.example](file:///d:/Brand%20AI%20Growth%20Engine/.env.e2e.example) 本阶段**零修改**（3D.2A 已写好且满足全部要求）：

- **全占位、无真实凭据（PASS）**：所有口令/密钥字段均为 `REPLACE_ME_*` 形态
  （`E2E_POSTGRES_PASSWORD`、`E2E_OWNER_PASSWORD`、`E2E_APP_PASSWORD`、`E2E_REDIS_PASSWORD`、
  `E2E_JWT_SECRET`、`E2E_TEST_PASSWORD`，以及 `E2E_REDIS_URL` 内嵌占位密码）；无任何可连通真实值。
- **无真实生产 Host（PASS）**：`E2E_DENY_DB_HOSTS=` 为空；文件内唯一 host 清单出现在注释中且
  明确标注「非真实值，勿照抄」（`prod-db.internal, pg-prod.example.local, 10.0.8.11` 均为文档示例域名/保留段）。
- **B3 要求的五条说明已在 3D.2A 注释块全覆盖，不重复添加（PASS）**：
  显式拒绝清单说明、逗号分隔格式、「生产端点仅可来自运维权威来源、禁止臆造」、
  「空值不关闭既有 E2E 数据库白名单」（原文：「留空/未配置/全是分隔符 → 解析为空集合……
  绝不会削弱既有 fail-closed」）均已存在。
- **未错误暗示空清单=生产隔离完成（PASS）**：模板明确写明「在权威清单确认前，UNKNOWN-1 仍然是 UNKNOWN」。

---

## 9. 实际修改文件与逐项 Diff 说明

本阶段授权范围内实际落盘变更仅以下两项（FACT）：

| 文件 | 变更性质 | 具体 diff | 授权依据 |
|---|---|---|---|
| `.gitignore` | 修改（1 行新增） | 第 28 行新增 `!.env.e2e.example` | 任务书第七节授权项 1 / Phase B |
| `STAGE_17_T4_P3_PHASE_3D_2B_..._REPORT.md` | 新增（本报告） | 全文 | 任务书第七节授权项 5 |

**明确未修改的文件（零变更，FACT）**：

- `.env.e2e.example`：经核查已满足 B3 全部要求，按「已有说明不要重复添加」指示零修改。
- 所有 E2E 启动脚本（`start_e2e_infra.ps1`、`stop_e2e_infra.ps1`、`docker-compose.e2e.yml` 等）：
  Phase A 证明无传递缺陷，A3 最小修复未触发，零修改。
- `database_guard.py` / `test_database_guard.py`：3D.2A 产物，本阶段只读回归，零修改。
- `.env`、`.env.e2e`、任何生产配置、任何业务代码：零修改。
- 全部历史 tracked-modified 与 untracked 文件：保持原状。

`git diff --check` 退出码 0，无尾随空白/冲突标记等 diff 质量问题（仅有与本阶段无关的 LF→CRLF 提示）。

---

## 10. 自动化测试结果

### 10.1 C2 Guard 回归（纯内存，FACT）

命令：`.venv\Scripts\python.exe -m unittest e2e.infrastructure.test_database_guard -v`

结果：**Ran 31 tests … OK，退出码 0 → PASS（31/31，符合预期）**。
含原 16 项 + `DenyHostsGuardTests`（H1–H14 + 解析归一化），全程不连任何数据库。

### 10.2 C3 Manifest 回归（纯内存，FACT）

命令：`.venv\Scripts\python.exe -m unittest e2e.cleanup.test_manifest -v`

结果：**Ran 8 tests … OK，退出码 0 → PASS（8/8，符合预期）**。

### 10.3 C3 Cleanup 集成测试：**BLOCKED（本阶段禁止执行）**

命令 `.venv\Scripts\python.exe -m unittest e2e.cleanup.test_cleanup_integration -v` **本阶段未运行**。

连接行为证据（FACT，说明为何 BLOCKED）：

- 该文件 docstring 第 1 行即声明「对**运行中的 E2E PostgreSQL 做真实读写**」。
- [test_cleanup_integration.py](file:///d:/Brand%20AI%20Growth%20Engine/e2e/cleanup/test_cleanup_integration.py#L85) 第 85 行
  `cls.conn = psycopg2.connect(**cls.identity.psycopg2_kwargs())` 在 `setUpClass` 真实建连；
  含 13 个 `test_c*` 用例（c1_c3、c2、c4、c5、c6、c7a/b/c、c8a–e）。
- 尽管第 78 行有 `@unittest.skipIf(IDENTITY is None, ...)` 缺变量跳过逻辑，但任务书 C3 明确：
  只要该测试会连接真实 E2E 数据库，本阶段即不得执行。故标记 **BLOCKED（13 项未运行）**，
  不为追求全绿而连库、不修改其测试逻辑。

### 10.4 C1 启动链路测试

见第 5.3 节：以逐字循环 + 合成输入的纯内存等价验证替代（6 个验证点全 PASS），
未为测试重构启动系统、未新增测试文件；端到端运行时部分标 UNKNOWN。

### 10.5 C4 其他检查（FACT）

| 检查 | 命令 | 结果 |
|---|---|---|
| 语法编译 | `python -m py_compile e2e/infrastructure/database_guard.py` | 退出码 0，PASS（本阶段未改其他 Python 文件，无需扩展编译范围） |
| diff 质量 | `git diff --check` | 退出码 0，PASS |

---

## 11. 数据库 / 容器 / 服务 / 真实 E2E 未执行的证据

| 禁止类别 | 本阶段实际行为 | 证据 |
|---|---|---|
| 数据库连接（bage / bage_e2e / 生产） | 未建立任何连接；未运行任何带 `psycopg2.connect` 的脚本 | 仅运行 unittest 纯内存模块与 py_compile；cleanup 集成测试主动 BLOCKED |
| 账号/权限/DDL/DML/迁移 | 未执行 CREATE/ALTER/DROP ROLE、GRANT/REVOKE、任何 DDL/DML、alembic | 无相关命令调用；未运行 verify_database_identity `--run-migration` |
| 容器与服务 | 未执行任何 `docker compose up/down`、`docker start/stop/rm`、`volume rm`，未启停 PG/Redis/backend/frontend/worker | 全程命令仅含 git 只读、python unittest/py_compile、PowerShell 内存演算 |
| 真实浏览器 E2E / F1–F5 | 未运行 `run_e2e.py`、Playwright、任何浏览器套件 | 无相关进程；未创建任何 E2E 用户/组织/品牌/任务，未执行 cleanup |
| 生产 Host | 未尝试连通/验证任何生产地址，未臆造生产 host 写入代码或模板 | 模板 deny 清单保持空值，仅含注释化非真实示例 |

---

## 12. Git 操作与工作区保护声明

- 本阶段**仅使用只读 Git 命令**：`branch --show-current`、`rev-parse HEAD`、`status --short`、
  `diff`、`diff --check`、`diff --cached --name-only`、`check-ignore`。
- **未执行** `git add / commit / push / reset / checkout / clean / stash / restore / cherry-pick`
  中的任何一个（FACT：结束时 `git diff --cached --name-only` 仍为空）。
- 22 个历史 tracked-modified 与全部历史 untracked 项原样保留；未把任何历史文件纳入本阶段变更。
- `.env.e2e.example` 修复后虽对 Git 可见（`??`），但**未被暂存**，其正式纳管留待人工验收后的独立提交。
- 本阶段两个落盘变更（`.gitignore` 一行、本报告）均在任务书第七节授权范围内。

---

## 13. 未解决风险和 UNKNOWN 项

| 编号 | 项 | 状态 | 说明与解除条件 |
|---|---|---|---|
| UNKNOWN-1（延续 3D.1/3D.2A） | 权威生产数据库端点清单缺失 | **仍为 UNKNOWN，未解除** | 仓库无权威生产 host；`docker-compose.prod.yml` 的 postgres 无主机端口映射，仅容器内网 `postgres:5432`。须运维从云控制台/IaC/密钥管理提供真实端点后，才能在**本地 gitignored `.env.e2e`** 填写 deny 清单。本阶段不得、也未臆造 |
| UNKNOWN-2（本阶段新增） | 真实机器端到端注入运行时实证 | UNKNOWN | 禁容器约束下未跑真实 `start_e2e_infra.ps1`；现以静态调用链（5.1）+ 循环体等价实测（5.3）高置信度覆盖，待允许运行基础设施的阶段做一次端到端确认 |
| N/A-1 | E2E backend/frontend 启动入口 | N/A | 当前基线不存在（Phase 3D 仅 PG+Redis）；未来若新增，其环境注入须复用同一进程环境模式并重新核查 deny 变量传递 |
| BLOCKED-1（延续 3D.1） | 开发库无非管理员只读账号 | 仍 BLOCKED（本阶段不处理） | 属 Phase 3D.1 SQL 权限范畴，本阶段被明确禁止执行任何账号/权限变更 |

---

## 14. 最终结论

1. **E2E Host 拒绝变量启动链路：已核查，PASS。**
   所有实际执行 host 拒绝判定的代码路径，`E2E_DENY_DB_HOSTS` 均经
   「`.env.e2e` → start 脚本通用注入循环（无变量白名单）→ PowerShell 进程环境 →
   Python 子进程 `os.environ` → `_resolve_deny_hosts` → `assert_identity` 连接前拒绝」
   单一链路可达，单点读取、无覆盖、无绕过门禁的旁路；未发现传递缺陷，**启动脚本零修改**。
   真实端到端运行时实证受禁容器约束保留为 UNKNOWN-2。

2. **`.env.e2e.example` 模板纳管：已完成，PASS。**
   `.gitignore` 精确新增 `!.env.e2e.example` 一行；模板对 Git 可见且未暂存，
   `.env`/`.env.e2e`/`.env.local`/`.env.production` 等敏感文件保护未被削弱；
   模板全占位、无真实凭据/生产 host、安全说明齐备，模板本身零修改。

3. **自动化测试按实际结果判定：**
   guard 31/31 PASS、manifest 8/8 PASS（均纯内存）；py_compile 与 `git diff --check` PASS；
   cleanup 集成 13 项因需真实连接 E2E 库而 **BLOCKED（未执行）**；C1 以纯内存等价验证 PASS、
   端到端部分 UNKNOWN。

### 结论边界（不得越界宣称）

本阶段**不能**据此宣称：生产 Host 黑名单完整、UNKNOWN-1 已解除、E2E 数据库权限隔离已完成、
真实浏览器 E2E 已通过、F1–F5 已通过、Phase 3E 已获准。UNKNOWN-1 仍须等待运维权威端点清单。

**本阶段到此停止，不进入 Phase 3E，不执行 F1–F5，不创建数据库只读账号，
不执行任何 SQL 权限修改，不执行 Git add/commit/push，等待人工验收。**
