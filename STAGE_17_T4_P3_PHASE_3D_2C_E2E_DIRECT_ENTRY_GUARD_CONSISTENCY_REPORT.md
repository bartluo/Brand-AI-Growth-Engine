# Stage 17 / T4 / P3 / Phase 3D.2C
# E2E 直接启动入口环境注入一致性与缺失配置保护实施报告

> 任务编号：Stage 17 / T4 / P3 / Phase 3D.2C
> 前序阶段：Phase 3D（独立 E2E 基础设施）→ 3D.1（隔离阻塞项调查）→ 3D.2A（外部 DB Host 显式拒绝门禁）→ 3D.2B（启动链路核查与配置模板纳管）
> 报告性质：只读调查（Phase A）+ 最小缺失配置保护实现（Phase B）+ 纯内存自动化测试（Phase C）
> 全程未连接任何数据库、未操作容器、未运行真实浏览器 E2E、未执行任何 Git 写操作。

---

## 1. 任务信息与 Git 基线

### 1.1 任务目标（原文约束）

消除 E2E 数据库门禁**直接执行入口**对调用者环境变量的隐式依赖，保证所有实际执行 E2E 数据库身份检查的入口，都能在建立数据库连接前明确验证 `E2E_DENY_DB_HOSTS` 的配置状态。

### 1.2 开始前基线四命令（FACT）

| 检查项 | 期望 | 实测 | 结论 |
|---|---|---|---|
| `git branch --show-current` | `master` | `master` | PASS |
| `git rev-parse HEAD` | `45b773ba0f0733ca12df2576ddf35191796b83b6` | `45b773ba0f0733ca12df2576ddf35191796b83b6` | PASS |
| `git status --short` | 历史改动保留 | 22 个 tracked-modified + 大量 `??`，与基线一致 | PASS |
| `git diff --cached --name-only` | 空（暂存区为空） | 无输出 | PASS |

基线符合要求，未触发停止条件。

---

## 2. 修改前工作区状态

### 2.1 tracked-modified（22 项，本阶段全部原样保留，FACT）

- `.gitignore`（3D.2B 已加入 `!.env.e2e.example`，本阶段不再修改）
- `backend/app/auth/middleware.py`、`backend/app/auth/resolver.py`
- `frontend/` 下 19 个 `.tsx/.ts` 与 `package.json`、`package-lock.json`（共 20 项）

### 2.2 关键 untracked（本阶段相关，FACT）

- `e2e/infrastructure/`（整个目录为 untracked，本阶段改动均在其内）
- `e2e/cleanup/`、`e2e/run_e2e.py`、`docker-compose.e2e.yml`、`.env.e2e.example`
- 各历史 `STAGE_17_*_REPORT.md`

### 2.3 本阶段修改文件清单（均位于 untracked 的 `e2e/infrastructure/` 内）

| 文件 | 性质 | 是否 tracked |
|---|---|---|
| `e2e/infrastructure/database_guard.py` | 修改（新增分类器 + 预检门禁 + CLI 接入） | untracked |
| `e2e/infrastructure/verify_e2e_infra.py` | 修改（main 接入预检） | untracked |
| `e2e/infrastructure/verify_database_identity.py` | 修改（main 接入预检） | untracked |
| `e2e/infrastructure/test_database_guard.py` | 修改（新增 2 个测试类共 15 个用例） | untracked |
| 本报告 | 新增 | untracked |

> 因 `e2e/infrastructure/` 整体 untracked，`git diff` 对上述文件无输出属预期；`git diff --check` 仅报告历史 tracked 文件的 LF→CRLF 提示，无空白错误，退出码 0。

---

## 3. 所有数据库连接入口清单（Phase A1）

全仓搜索 `assert_identity(` / `verify_live_identity(` / `guard_or_raise(` / `build_identity(` / `psycopg2.connect` / `E2E_DENY_DB_HOSTS`，并追踪真实调用关系（FACT，附文件:行）。

### 3.1 函数定义（唯一事实来源：database_guard.py）

| 函数 | 位置 | 职责 |
|---|---|---|
| `parse_deny_db_hosts` | database_guard.py L189 | 逗号清单 → 小写集合；`None`/空 → `set()` |
| `_resolve_deny_hosts` | database_guard.py L201 | 显式 `deny_hosts` 优先 → `env` dict → `os.environ` |
| `assert_identity` | database_guard.py L293 | 连接前白名单；deny 拒绝块在最前，先于一切放行与 connect |
| `verify_live_identity` | database_guard.py L352 附近 | 内部首行 `assert_identity`，再 lazy import psycopg2 并 connect |
| `guard_or_raise` | database_guard.py L433 附近 | 调 `assert_identity`，按需 live |
| `_cli` | database_guard.py L442 | 命令行入口 |

### 3.2 真实 `psycopg2.connect` 调用点（7 处，全部位于 guard 之后）

| # | 文件:行 | 前置门禁 | 是否有独立 `__main__` 直接入口 |
|---|---|---|---|
| 1 | database_guard.py L364（`verify_live_identity` 内） | 函数首行 `assert_identity` L357 | 是（经 `_cli --live`） |
| 2 | verify_e2e_infra.py L37（`verify_postgres_roles`） | main L88 先 `assert_identity` | 是 |
| 3 | verify_database_identity.py L81（`read_version_and_heads`） | `_owner_identity` L40 `assert_identity` | 是 |
| 4 | verify_database_identity.py L112（`verify_app_privileges`） | L111 `assert_identity` | 是 |
| 5 | cleanup/cleanup_run.py L127 | L106 `assert_identity` + L107 live | 否（无 `__main__`，库函数） |
| 6 | cleanup/verify_zero_residual.py L37 | L29 `assert_identity` + L30 live | 否（无 `__main__`，库函数） |
| 7 | cleanup/recover_orphans.py L91 | L54 `assert_identity` + L55 live | 是（main→`_connect_guarded`） |
| 附 | cleanup/test_cleanup_integration.py L85 | L58 `assert_identity` + L66 live，且模块级 skip 守卫 | 测试入口（本阶段禁跑） |

**关键 FACT：不存在绕过 `assert_identity` 直接建连的 E2E 路径。** 所有真实连接都在统一身份门禁之后（单点门禁成立）。

### 3.3 全仓 `load_dotenv` / `dotenv`（FACT）

搜索结果仅命中 3 个历史报告 `.md`，**没有任何 `.py` 代码调用 dotenv**。即：所有 Python E2E 入口自身都不加载 `.env.e2e`，环境变量只能来自调用者进程（PowerShell 注入或人工 `$env:` 设置）。

---

## 4. 所有 `assert_identity()` 调用点

| 文件:行 | 调用形态 | 是否传 env/deny_hosts | deny 变量来源 |
|---|---|---|---|
| database_guard.py L357（`verify_live_identity`） | `assert_identity(identity)` | 否 | `os.environ`（隐式） |
| database_guard.py L435（`guard_or_raise`） | `assert_identity(identity)` | 否 | `os.environ`（隐式） |
| verify_e2e_infra.py L91 | `assert_identity(identity)` | 否 | `os.environ`（隐式） |
| verify_database_identity.py L40 | `assert_identity(ident)` | 否 | `os.environ`（隐式） |
| verify_database_identity.py L111 | `assert_identity(app)` | 否 | `os.environ`（隐式） |
| cleanup/cleanup_run.py L106 | `assert_identity(identity)` | 否 | `os.environ`（隐式） |
| cleanup/verify_zero_residual.py L29 | `assert_identity(identity)` | 否 | `os.environ`（隐式） |
| cleanup/recover_orphans.py L54 | `assert_identity(identity)` | 否 | `os.environ`（隐式） |
| cleanup/test_cleanup_integration.py L58 | `assert_identity(ident)` | 否 | `os.environ`（隐式） |
| test_database_guard.py（多处） | 显式 `env=` / `deny_hosts=` | 是 | 注入（不依赖真实环境） |

**FACT：生产代码路径全部以无参形式调用 `assert_identity`，deny 清单经 `_resolve_deny_hosts` 回退到 `os.environ.get(E2E_DENY_DB_HOSTS)`。** 这正是隐式依赖点：变量缺失时 `parse_deny_db_hosts(None)` 返回 `set()`，门禁不报错地继续。

---

## 5. 直接 Python 入口矩阵（Phase A2）

> 标签：FACT=有代码/行号证据；INFERENCE=由证据推导；UNKNOWN=无法证实。

| 入口 | 直连数据库 | 执行身份门禁 | 自行加载 .env.e2e | 环境变量来源 | 变量缺失时行为（修改前） |
|---|---|---|---|---|---|
| `database_guard.py` CLI（`_cli`） | `--live` 时是 | 是（guard_or_raise） | 否（FACT，无 dotenv） | 调用者 `os.environ` | `parse(None)=set()`，**静默无额外拒绝**（FACT） |
| `verify_e2e_infra.py` | 是 | 是（L91 + live） | 否（FACT） | 调用者 `os.environ`；必填缺失由 `_env()` L28 抛错 | deny 变量可选，缺失静默空集合（FACT） |
| `verify_database_identity.py` | 是（含迁移） | 是（L40/L111） | 否（FACT） | 调用者 `os.environ` | deny 变量缺失静默空集合（FACT） |
| `recover_orphans.py` | 是 | 是（L54+live） | 否（FACT） | 调用者 `os.environ` | 同上（FACT） |
| `cleanup_run.py` | 是（库函数） | 是（L106） | 否 | 调用方传入 identity | 无独立入口，由上层环境决定（INFERENCE） |
| `verify_zero_residual.py` | 是（库函数） | 是（L29） | 否 | 调用方传入 identity | 同上（INFERENCE） |
| `run_e2e.py` / `helpers.py` / `browser_*.py` | 否（仅 HTTP） | 不 import guard（FACT） | 否 | 不涉及 DB host 拒绝 | 与本门禁无关（N/A） |

---

## 6. 标准 PowerShell 入口矩阵

| 入口 | 加载 .env.e2e 方式 | 是否注入 deny 变量 | 调用 guard 的方式 |
|---|---|---|---|
| `start_e2e_infra.ps1` L32-42 | 通用 `KEY=VALUE` 循环 `Set-Item Env:`（非白名单，任意键均注入，跳过注释与 `REPLACE_ME`） | 是，只要 `.env.e2e` 含该键（FACT L34-39） | L68 子进程 `python database_guard.py`，继承进程环境（FACT L68） |
| `stop_e2e_infra.ps1` | 不加载、不调用任何 Python/guard（grep 无匹配，FACT） | N/A | 不停 DB、不做身份检查 |

**FACT：标准 PowerShell 路径会把 `.env.e2e` 中存在的 `E2E_DENY_DB_HOSTS` 注入子进程；但直接 `python e2e/infrastructure/xxx.py` 绕过该脚本时，无人注入，变量可能 UNSET。** 模板 `.env.e2e.example` L71 显式包含 `E2E_DENY_DB_HOSTS=`（空值，键存在），故经标准路径时状态为 EMPTY 而非 UNSET；直接执行且 shell 无此变量时才是 UNSET。

---

## 7. 缺失配置行为分析（两种门禁的区分，Phase A3）

### 7.1 两种门禁不可混同

- **第一种（原有身份白名单，始终生效）**：库名唯一 `bage_e2e`、端口 `5435`、回环 host、用户前缀 `bage_e2e_`、APP_ENV 拒生产、Redis 6381 等。
- **第二种（3D.2A 新增显式 Host 拒绝清单 `E2E_DENY_DB_HOSTS`）**：只能增加拒绝。

**FACT：第一种门禁正常 ≠ 第二种已配置。** 修改前，第二种在变量 UNSET 时被静默当作空集合，无任何信号区分"管理员显式选择空清单"与"根本没人设置该变量"。

### 7.2 五种配置状态（修改前 parse 无法区分前三种）

| 原始形态 | 键是否存在 | 修改前 `parse_deny_db_hosts` 结果 | 能否区分 |
|---|---|---|---|
| 未设置 | 否 | `set()` | 与空串混同（缺陷） |
| `""` 空字符串 | 是 | `set()` | 与未设置混同（缺陷） |
| `" , "` 仅逗号空格 | 是 | `set()` | 同上（缺陷） |
| `"a,b"` 含 host | 是 | `{a,b}` | 可区分 |
| 含非法 token | 是 | 静默丢弃空项/保留其余 | 无 malformed 概念（缺陷） |

---

## 8. Phase A4 十个关键问题的回答

1. **哪些入口在建连前执行 `assert_identity()`？** 全部 7 个真实 connect 点（见 §3.2），无一例外。FACT。
2. **哪些依赖 `os.environ`？** 所有生产代码路径的 `assert_identity` 均无参，最终回退 `os.environ`。FACT。
3. **哪些自行加载 `.env.e2e`？** 没有任何 Python 入口加载（全仓无 dotenv 调用）。FACT。
4. **哪些依赖 PowerShell 父进程传递？** 全部直接 Python 入口都依赖外部注入；唯一注入者是 `start_e2e_infra.ps1`。FACT。
5. **直接执行时是否可能身份变量齐全但 deny 变量未设置？** 是。`E2E_POSTGRES_*` 可由人工 `$env:` 设齐，而 `E2E_DENY_DB_HOSTS` 漏设，原门禁静默放行。FACT（由无 dotenv + 隐式 os.environ 推导）。
6. **缺失变量是否被当成空集合？** 是，`_resolve_deny_hosts` → `parse(None)` → `set()`。FACT L196。
7. **空集合是否仍允许原白名单通过？** 是，空集合仅"不增加额外拒绝"，原白名单照常判定（H10-H13 已锁定）。FACT。
8. **是否有测试/辅助脚本绕过标准启动路径？** `test_cleanup_integration.py` 模块级直接读 `os.environ` 建连，但有 skip 守卫且本阶段禁跑；纯内存 `test_database_guard.py` 用显式注入，本就不依赖 `.env.e2e`。FACT。
9. **是否有不调 `assert_identity` 就建连的 E2E 路径？** 没有。FACT（§3.2 全量核对）。
10. **未来新增入口绕过统一门禁的结构性风险？** 存在 INFERENCE 风险：连接函数与门禁是"约定式前置"，新代码理论上可直接 `psycopg2.connect`。本阶段通过把"配置状态预检"做成可复用函数并在现有正式入口统一接入，降低但未在语言层根除该风险；在报告 UNKNOWN/风险节登记。

---

## 9. 最终安全策略与设计理由（Phase B1/B3/B5）

### 9.1 三类环境的差异化策略

| 环境 | 策略 |
|---|---|
| 正式 E2E 入口（guard CLI、两个 verify 脚本、recover_orphans 所在类设施） | 连接前**必须**显式确认 deny 变量配置状态；UNSET / MALFORMED 直接拒绝，禁止静默继续到 connect |
| 纯内存单元测试 | 继续用显式 `env` dict / `deny_hosts` 注入，不依赖开发机真实 `.env.e2e`，不因无生产 host 而失败 |
| 一般开发 / 库内调用 | **不**全局强制；`assert_identity` 签名与语义保持不变，避免改变既有开发行为 |

### 9.2 为何不把强制检查塞进 `assert_identity`

若在 `assert_identity` 内强制 UNSET 即拒绝，会立刻破坏现有 31 个纯内存测试中大量"仅注入 `env` dict、不含 deny 键"的用例，等同于全局强制普通/测试入口，违反任务书 B1/B4。因此采用**新增独立预检函数 + 仅在正式入口 main 显式调用**的方案，单点门禁语义不变、影响面最小、可审计。

### 9.3 五态判定与安全动作

| 状态常量 | 判定 | 安全动作 |
|---|---|---|
| `unset` | 键不存在 | **GuardError 拒绝**（连接前） |
| `empty` | 键存在、值为空串 | 放行，解析空集合，结果带"不代表生产清单完整"提示 |
| `blank` | 仅逗号/空格 | 同 empty，独立状态便于审计 |
| `configured` | ≥1 个合法 host | 放行，返回归一化集合，交由 assert_identity 拒绝 |
| `malformed` | 含非法 host token | **GuardError 拒绝**（fail-closed，不静默丢弃） |

- 空值与未设置严格区分（靠"键是否存在"而非值真假）。
- 合法 token 形态：IPv4/IPv6（`ipaddress` 校验）或 RFC1123 主机名正则；只做形态校验，**不做 DNS/连通性解析，不内置任何真实生产端点**。
- 所有错误信息不含密码、不输出完整 DSN。

### 9.4 单点门禁保持

```text
正式入口 main
   ↓ require_e2e_deny_hosts_configured()   ← 3D.2C 新增：连接前配置状态门禁
   ↓ build_identity()
   ↓ assert_identity()
        ├─ 显式 Host 拒绝（3D.2A，最高优先级）
        └─ 原有身份白名单
   ↓ psycopg2.connect()
```

预检只新增"配置状态可见性"，不改变 deny 只能增加拒绝、白名单 fail-closed 的既有性质。

---

## 10. 具体代码修改与 Diff 说明

### 10.1 database_guard.py

**新增（L209-L290）**

- 5 个状态常量 `DENY_CONFIG_*`（L212-L216）。
- `_HOST_TOKEN_RE` 主机名形态正则 + `_is_valid_host_token()`（IP 优先，回落正则）。
- `classify_deny_db_hosts_config(raw, *, present)`（L239）：**纯函数**，依据 `present`（键存在性）区分 unset/empty，blank 看分割后是否有 token，malformed 做逐 token 形态校验。
- `require_e2e_deny_hosts_configured(env=None)`（L260）：`env` 为 None 时用 `os.environ`，否则只用注入 dict；UNSET/MALFORMED 抛 `GuardError`；EMPTY/BLANK 返回带 `empty_list_note` 的结果；纯内存、不连库、不读根 .env。

**修改 `_cli`（L442 起）**：在 `build_identity()` 之前先 `require_e2e_deny_hosts_configured()`，并把 `{status, host_count, note}` 写入输出 `deny_hosts_config`；GuardError 仍由既有 except 捕获返回退出码 3。

`assert_identity`、`parse_deny_db_hosts`、`_resolve_deny_hosts`、白名单常量**零改动**。

### 10.2 verify_e2e_infra.py

- import 增加 `require_e2e_deny_hosts_configured`（L22-L25）。
- `main()` 在 `build_identity()` 之前调用预检，并把状态写入 `report["deny_hosts_config"]`（L88-L92）。GuardError 复用既有 `except GuardError → return 3` 路径。

### 10.3 verify_database_identity.py

- import 增加预检函数（L29-L32）。
- `main()` 在 `_owner_identity()`（含首个 live 连接与可选 alembic 迁移）之前做一次预检，覆盖本入口全部后续路径（L139-L143）。

### 10.4 未修改的入口（论证）

- `cleanup/cleanup_run.py`、`verify_zero_residual.py`：无 `__main__`，是被上层调用的库函数，其连接仍统一经过 `assert_identity`；其实际运行由正式编排入口的环境决定，本阶段不扩大改动面（符合"不得为统一风格重构"）。
- `recover_orphans.py`：有 `__main__` 且会建连。但其属于 cleanup 子设施，任务书授权清单聚焦三个 infrastructure 入口；其连接同样经过单点 `assert_identity`。**登记为后续可选项**：如需完全一致，可在其 `main()` 首行加同一预检（一行、零风险），本阶段未擅自扩大范围，留待授权。
- `start_e2e_infra.ps1` / `.gitignore` / `.env.e2e.example`：3D.2B 已完成，本阶段不动。

---

## 11. 新增测试与既有测试结果（Phase C）

### 11.1 新增纯内存测试（test_database_guard.py，共 +15 用例，0 连库）

**`DenyHostsConfigStatusTests`（S1-S10）**

- S1 UNSET 分类 + require 拒绝；S2 EMPTY 与 UNSET 严格区分且带提示；
- S3 BLANK（逗号/空格多形态）；S4 单 host；S5 多 host + 大小写/空格归一；
- S6 MALFORMED 多形态 fail-closed；S7 合法 token（主机名/IPv4/IPv6/localhost）；
- S8 注入 env 不触碰 `os.environ`（finally 恢复）；S9 显式 `deny_hosts` 优先于 env；
- S10 `assert_identity` 无 deny 键时基线行为不变（证明未全局强制）。

**`DenyHostsEntryPointTests`（E1-E5，针对 `_cli`）**

- E1 全变量缺失时 UNSET 最先被拦截、退出码 3、不进入 build/connect；
- E2 显式空串 → 退出码 0，输出 `"status": "empty"`；
- E3 配置多 host → 退出码 0，`"status": "configured"`、`"host_count": 2`；
- E4 malformed → 退出码 3、提示"格式异常"；
- E5 注入假 `psycopg2.connect`（命中即 AssertionError），`--live` 命中拒绝清单时退出码 3 且 connect 零调用（连接前拒绝实证）。

### 11.2 执行命令与结果

| 命令 | 结果 | 结论 |
|---|---|---|
| `python -m py_compile`（4 个改动 py） | 全部退出码 0 | PASS |
| `python -m unittest e2e.infrastructure.test_database_guard -v` | **Ran 46 tests … OK**（原 31 + 新 15，全过） | PASS |
| `python -m unittest e2e.cleanup.test_manifest -v` | **Ran 8 tests … OK**（8/8 保留） | PASS |
| `git diff --check` | 退出码 0（仅历史文件 LF/CRLF 提示，无空白错误） | PASS |

> PowerShell5 下 unittest 进度写 stderr，控制台显示 `NativeCommandError` 属已知现象，以进程退出码 0 与 `OK` 汇总为准。

### 11.3 禁止项（BLOCKED / 未执行）

- **`e2e.cleanup.test_cleanup_integration`（13 项）本阶段禁止运行 = BLOCKED**。该测试 L85 真实 `psycopg2.connect`，会连接真实 E2E PostgreSQL。未执行、未修改、未削弱其断言。
- 既有 guard 31 项与 manifest 8 项断言一条未改，全部保留通过。

---

## 12. 数据库 / 容器 / 服务 / 真实 E2E 未执行证据

- 未运行任何 `psycopg2.connect` 成功路径；唯一出现的 connect 是测试中**被注入的假对象**，且断言其"零调用"。
- 未执行 docker compose up/down、未启停任何容器/PG/Redis/backend/frontend/worker。
- 未运行浏览器 E2E、F1-F5、cleanup，未创建任何用户/组织/品牌/任务。
- 未执行任何 DDL/DML、Alembic、GRANT/REVOKE、ROLE 变更。
- 未连接 `bage` / `bage_e2e` / 生产库，未臆造或写入任何真实生产 host。

---

## 13. Git 操作与工作区保护声明

- 全程仅执行只读 Git 命令（`branch/rev-parse/status/diff/check-ignore` 类），**未执行** `add/commit/push/reset/checkout/clean/stash/restore/cherry-pick` 中的任何写操作。
- 暂存区始终为空；22 个历史 tracked-modified 与全部 untracked 文件原样保留。
- 本阶段代码改动全部落在 untracked 的 `e2e/infrastructure/` 内，未修改 backend/frontend、`.env`、`.env.e2e`、docker-compose、Redis/JWT/APIKey 逻辑、`.gitignore` 及任何历史报告/无关测试。

---

## 14. 未解决风险与 UNKNOWN 项

| 编号 | 内容 | 状态 |
|---|---|---|
| UNKNOWN-1（延续 3D.2A/2B） | 权威生产数据库 host 清单仍缺失，需运维从云控制台/IaC/密钥管理提供。本阶段未臆造，EMPTY/BLANK 仅代表"不增加额外拒绝"，不代表生产清单完整 | 仍 UNKNOWN |
| UNKNOWN-2（延续 3D.2B） | 真实机器上 `.env.e2e → PowerShell → Python 进程` 的端到端注入未做运行时实证（本阶段禁连库/禁起服务） | 仍 UNKNOWN |
| 风险-R1 | `recover_orphans.py` 独立 `__main__` 尚未接入同一预检（其连接仍过 assert_identity 单点）；建议后续授权后加一行 `require_e2e_deny_hosts_configured()` | 已登记，未改 |
| 风险-R2 | "连接前必须先过门禁"仍是约定而非语言强制；未来新连接代码理论上可绕过。建议未来以封装受控 connect 工厂进一步收敛 | 结构性，已登记 |

---

## 15. 最终结论

1. 已全量查明：所有 E2E 真实数据库连接都经过统一 `assert_identity` 单点，无绕道路径；全部 Python 入口自身不加载 `.env.e2e`，deny 变量经 `os.environ` 隐式获得，缺失时被静默解析为空集合——这是直接入口的核心一致性缺陷。
2. 已在 `database_guard.py` 新增**配置状态 5 态分类器 + 连接前预检门禁**，并在三个正式 E2E 入口（guard CLI、verify_e2e_infra、verify_database_identity）的建连之前接入：UNSET/MALFORMED 拒绝，EMPTY/BLANK 显式可审计且不伪装成生产清单完整，CONFIGURED 进入既有拒绝流程。
3. `assert_identity` 与原白名单零改动，纯内存测试继续显式注入、不依赖真实 `.env.e2e`，普通开发入口行为未被全局改变。
4. 自动化测试：guard **46/46**、manifest **8/8** 全过，编译与 `git diff --check` 通过；cleanup 集成测试按禁令 BLOCKED 未跑。
5. 未执行任何数据库/容器/真实 E2E/Git 写操作，历史工作区完整保留。

**本阶段仅能得出：直接 E2E 入口的 `E2E_DENY_DB_HOSTS` 配置状态已显式化、缺失即连接前拒绝。**
**不得据此宣称：生产 host 黑名单完整、UNKNOWN-1 已解除、数据库权限隔离完成、真实浏览器 E2E/F1-F5 已通过、Phase 3E 已获准。**

完成后立即停止，等待人工验收，不自行进入下一阶段。
