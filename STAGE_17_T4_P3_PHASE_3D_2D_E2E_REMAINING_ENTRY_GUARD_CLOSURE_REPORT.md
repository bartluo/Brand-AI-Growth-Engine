# Stage 17 / T4 / P3 / Phase 3D.2D
# 剩余 E2E 直接入口门禁闭环与入口级回归验证报告

> 任务编号：Stage 17 / T4 / P3 / Phase 3D.2D
> 前序：3D（独立 E2E 基础设施）→ 3D.1（隔离阻塞项调查）→ 3D.2A（外部 DB Host 显式拒绝门禁）→ 3D.2B（启动链路核查与模板纳管）→ 3D.2C（直接入口环境注入一致性与缺失配置保护）
> 本阶段三目标：① `recover_orphans.py` 正式入口补齐配置状态预检；② 四个正式入口的入口级纯内存回归测试；③ 全仓真实连接点最终审计。
> 全程未连接任何数据库、未操作容器、未运行真实浏览器 E2E、未执行任何 Git 写操作。静态审查结论一律不表述为真实运行时验证。

---

## 1. 任务信息与 Git 基线

### 1.1 基线四命令（FACT）

| 检查项 | 期望 | 实测 | 结论 |
|---|---|---|---|
| `git branch --show-current` | `master` | `master` | PASS |
| `git rev-parse HEAD` | `45b773ba…83b6` | `45b773ba0f0733ca12df2576ddf35191796b83b6` | PASS |
| `git diff --cached --name-only` | 空 | 无输出 | PASS（暂存区空） |
| `git status` tracked-modified | 历史 23 项保留 | 实测仍为 23 项 | PASS |

未触发停止条件。

---

## 2. 修改前工作区状态（FACT）

- tracked-modified 23 项：`.gitignore`（3D.2B 例外规则）+ `backend/app/auth/` 2 项 + `frontend/` 20 项，本阶段零改动、零暂存。
- 本阶段触碰文件全部位于 untracked 的 `e2e/` 内：

| 文件 | 操作 | tracked 状态 |
|---|---|---|
| `e2e/cleanup/recover_orphans.py` | 修改（仅 import + main 预检） | untracked |
| `e2e/cleanup/test_recover_orphans_guard.py` | 新增（4 用例，纯内存） | untracked |
| `e2e/infrastructure/test_entry_guard_regression.py` | 新增（8 用例，纯内存） | untracked |

未修改 `database_guard.py`、`verify_e2e_infra.py`、`verify_database_identity.py` 生产逻辑（仅复核）。

---

## 3. Phase 3D.2C 既有实现复核（Phase A，FACT）

重读 `database_guard.py` 与三个已接入入口，确认无回归：

| 复核点 | 证据（文件:行） | 结论 |
|---|---|---|
| `classify_deny_db_hosts_config` 存在 | database_guard.py L239 | PASS |
| `require_e2e_deny_hosts_configured` 存在 | database_guard.py L260 | PASS |
| UNSET / MALFORMED 抛 GuardError | require 函数内分支 | PASS |
| EMPTY / BLANK 独立状态 + `empty_list_note` | classify + require | PASS |
| CONFIGURED 返回归一化小写集合 | classify L239 | PASS |
| `assert_identity` 未被全局强制（仍可无 deny 键调用） | test S10 锁定 L356-360 | PASS |
| 显式 host 拒绝仍在白名单之前 | assert_identity 拒绝块为第 0 步 | PASS |
| 预检无连接/无 dotenv 副作用 | require 只读 env dict/os.environ | PASS |
| `_cli` 预检先于 `build_identity` | database_guard.py L453 → L454 | PASS |
| `verify_e2e_infra.main` 预检先于 build/connect | verify_e2e_infra.py L88 → L92/L97 | PASS |
| `verify_database_identity.main` 预检先于 owner 连接与 alembic | verify_database_identity.py L140 → L144/L148 | PASS |

**FACT：3D.2C 实现无回归，本阶段不重复实现分类器。**

---

## 4. `recover_orphans.py` 原始调用链（Phase B1，FACT）

修改前调用链（重读当前文件确认，非直接套用任务书行号）：

```text
__main__ L169 → main() L80
   argparse（--dry-run / --manifest / --apply）
   → _connect_guarded() L51
        → build_identity() L53
        → assert_identity(identity)   L55   连接前白名单
        → verify_live_identity(...)   L56   内部首行 assert 后 psycopg2.connect
   → psycopg2.connect(...)            L91   main 内 dry-run 第二次建连
   → _discover / 条件 DELETE / manifest 写入
```

- 真实 `psycopg2.connect`：L56（经 verify_live）与 L91（dry-run），均在 `assert_identity` 之后。
- CLI 错误返回约定：main 成功返回 0；`_connect_guarded` 抛 GuardError 时由 L165-167 捕获、打印 `[GUARD BLOCKED]` 并返回 3。
- 模块顶部 `import psycopg2`（L27）仅导入驱动，不产生连接；导入期无 DB 副作用，满足"测试模块导入不连库"。

**INFERENCE：预检应放在 `main()` 内 argparse 之后、`_connect_guarded()` 之前——这是任何连接与 DELETE 副作用之前的最早正式入口位置；放进库函数 `_connect_guarded` 会全局强制其库调用者，违反 B3。**

---

## 5. 具体修改与最小 Diff 说明（Phase B2）

### 5.1 import（recover_orphans.py L30-33）

仅在既有 `from database_guard import (...)` 中加入 `require_e2e_deny_hosts_configured`，未改其它导入。

### 5.2 main() 预检（recover_orphans.py L86-96）

在 `args = ap.parse_args()` 之后、`identity, live = _connect_guarded()` 之前插入：

```python
# Phase 3D.2D：在任何连接/删除副作用之前先显式确认 E2E_DENY_DB_HOSTS 配置状态。
try:
    require_e2e_deny_hosts_configured()
except GuardError as exc:
    print(f"[GUARD BLOCKED] {exc}", flush=True)
    return 3
```

设计符合性（FACT）：

1. 先于 L101 `psycopg2.connect` 与所有 DELETE/manifest 副作用。
2. UNSET/MALFORMED 复用既有 GuardError → 退出码 **3**，与现有 CLI 约定一致。
3. EMPTY/BLANK 由 require 放行（保留空集合语义与提示），CONFIGURED 进入原 `assert_identity` host 拒绝。
4. 仅包裹预检自身，**未改** `_connect_guarded`、`_discover`、删除顺序、manifest 与恢复逻辑。
5. 错误文本来自 require，仅含变量名与状态，**不含密码/DSN/凭据**。
6. 库函数 `_connect_guarded()` 签名与行为不变，纯内存测试与库调用者不被全局强制（B3）。

`assert_identity`/`verify_live_identity` 单点门禁原样保留，未删除未绕过。

---

## 6. 四个正式入口的测试矩阵（Phase C）

| 正式入口 | 测试文件:类 | UNSET | MALFORMED | EMPTY | CONFIGURED |
|---|---|---|---|---|---|
| `database_guard._cli()` | test_database_guard.py `DenyHostsEntryPointTests` E1-E5 | 拒绝/rc3 | 拒绝/rc3（E4） | 放行 rc0（E2） | 放行 rc0（E3） |
| `verify_e2e_infra.main()` | test_entry_guard_regression.py `VerifyE2EInfraEntryTests` | 拒绝/rc3 | 拒绝/rc3 | 放行 rc0 | 放行 rc0 |
| `verify_database_identity.main()` | test_entry_guard_regression.py `VerifyDatabaseIdentityEntryTests` | 拒绝/rc3 | 拒绝/rc3 | 放行 rc0 | 放行 rc0 |
| `recover_orphans.main()` | test_recover_orphans_guard.py `RecoverOrphansEntryGuardTests` | 拒绝/rc3 | 拒绝/rc3 | 放行 rc0（dry-run） | 放行 rc0（dry-run） |

合计本阶段新增 **12 个入口级用例**（4+4+4；`_cli` 的 4 态在 3D.2C 已建，本阶段保留并复用，不重复造）。

### 6.1 每入口四态结果（FACT，纯内存实测）

- **UNSET**：四入口均返回失败（rc3）或抛 GuardError，且发生在 build/connect 之前。
- **MALFORMED**（值 `"bad host!"`）：四入口 rc3，提示"配置格式异常 / fail-closed"。
- **EMPTY**（值 `""`）：预检放行，rc0；测试显式断言 EMPTY 走通且审计状态明确（require 返回 `status=empty` 且带 `empty_list_note`，未伪装成生产清单完整）。
- **CONFIGURED**（`"prod-db.internal,10.0.8.11"`）：预检放行并进入下一层 fake 身份门禁，rc0。

EMPTY 审计明确性证据：3D.2C `test_S2_explicit_empty_kept_distinct_from_unset` 断言 `status=="empty"` 且 `empty_list_note` 非空；本阶段入口测试只验证预检放行，不填入任何猜测生产 host。

---

## 7. fake connect 与 fake Alembic 零调用证据（Phase C4，FACT）

全部用 `unittest.mock`（stdlib，无新依赖）注入，无真实驱动调用：

| 入口/场景 | 被 mock 的副作用 | 零调用断言 |
|---|---|---|
| `_cli` UNSET/MALFORMED（E1/E4） | `psycopg2.connect` | E5 以假 connect 命中即 `AssertionError`，实测 rc3、connect 零调用 |
| verify_e2e_infra UNSET/MALFORMED | `verify_live_identity`、`verify_postgres_roles`、`verify_redis`、`assert_redis_url`、`psycopg2.connect` | 全部 `assert_not_called()`，connect 零调用 |
| verify_database_identity UNSET/MALFORMED | `verify_live_identity`、`read_version_and_heads`、`verify_app_privileges`、`run_migration`、`subprocess.run`、`psycopg2.connect` | 全部 not_called；**alembic 子进程 `subprocess.run` 零调用、`run_migration` 零调用** |
| recover_orphans UNSET/MALFORMED | `_connect_guarded`、`psycopg2.connect` | 两者 not_called；无 `_discover`/DELETE/manifest |
| 各入口 EMPTY/CONFIGURED | 连接函数被 mock 为可控返回 | 真实 `psycopg2.connect` 断言 not_called；仅 mock 的身份门禁被调用一次（证明进入下一层） |

recover dry-run 的 EMPTY/CONFIGURED 用例中 `psycopg2.connect` 被替换为 fake（断言来自 fake 而非真实驱动），`_connect_guarded` 被 mock 一次以证明预检放行后到达身份门禁层。

### 7.1 测试隔离卫生（FACT）

- 两新文件均 `setUp/tearDown` 保存并恢复 `os.environ`，无跨用例污染。
- `vdi.main()`/`ro.main()` 含 argparse，用 `mock.patch.object(sys,"argv",[...])` 隔离 unittest 进程参数（首轮 vdi 4 用例因此失败，补 argv 后转 PASS——已修复，非生产代码问题）。
- 模块导入期不连库；不读 `.env`/`.env.e2e`；不新增第三方依赖。

---

## 8. 全仓真实数据库连接点最终审计矩阵（Phase D）

搜索 `psycopg2.connect` / `psycopg.connect` / `create_engine` / `sqlalchemy` / `verify_live_identity` / `assert_identity` / `require_e2e_deny_hosts_configured` / `__main__`。**FACT：全 E2E 目录无 sqlalchemy、无 create_engine、无 psycopg，仅 psycopg2，共 7 个真实 connect 点。**

| 文件 | 函数/入口 | 真实连接 | 身份门禁 | 配置预检 | 连接前顺序 | 分类 | 结论 |
|---|---|---|---|---|---|---|---|
| database_guard.py L364 | `verify_live_identity` | 是 | 首行 assert L357 | 由 `_cli` L453 保证 | 预检→assert→connect | 正式 CLI `_cli` | PASS |
| verify_e2e_infra.py L38 | `verify_postgres_roles` | 是 | main L93 assert | main L88 require | 预检→assert→live→connect | 正式 CLI main | PASS |
| verify_database_identity.py L82 | `read_version_and_heads` | 是 | L41 assert（_owner_identity） | main L140 require | 预检→owner→迁移→connect | 正式 CLI main | PASS |
| verify_database_identity.py L113 | `verify_app_privileges` | 是 | L112 assert | main L140 require（同进程一次覆盖） | 预检在前 | 正式 CLI main | PASS |
| recover_orphans.py L91（+L56 经 live） | `main`/`_connect_guarded` | 是 | L55 assert | **main L91 require（本阶段新增）** | 预检→assert→live→connect | 正式 CLI main | PASS（本阶段闭环） |
| cleanup_run.py L127 | 库函数（无 main/__main__） | 是 | L106 assert + L107 live | 无独立入口 | 调用者负责 | 库函数 | 见 §9 |
| verify_zero_residual.py L37 | 库函数（无 main/__main__） | 是 | L29 assert + L30 live | 无独立入口 | 调用者负责 | 库函数 | 见 §9 |
| test_cleanup_integration.py L85 | 集成测试 setUpClass | 是（真实） | L58 assert + L66 live | 模块级 skip 守卫 | — | 真实 DB 集成测试 | BLOCKED（禁跑） |

### 8.1 浏览器/HTTP 类 `__main__`（N/A）

`run_e2e.py`、`browser_auth.py`、`browser_export.py`、`browser_cors_real.py`、`browser_wave2_3_exposed_headers.py`、`test_09_filename_unit.py` 等含 `__main__`，但**不 import database_guard、不建立任何 PostgreSQL 连接**（仅 HTTP/浏览器），与 host 拒绝门禁无关，标注 N/A。

---

## 9. 正式入口与库函数的边界说明（Phase D2/D3）

- **正式独立 CLI 入口（4 个，已全部闭环）**：`database_guard._cli`、`verify_e2e_infra.main`、`verify_database_identity.main`、`recover_orphans.main`。均在连接前执行配置预检 + 身份门禁，且各有入口级纯内存测试。
- **被调用的库函数（2 个）**：`cleanup_run.py`、`verify_zero_residual.py` 无 `__main__`/无 `main()`，不能被直接当脚本执行；其真实连接统一经过 `assert_identity`+`verify_live_identity`。它们的实际运行只能由上层编排（未来正式 runner）触发。
  - **UNKNOWN / 结构性风险 R1**：当前仓库内尚无调用这两个库函数的正式 runner，因此无法用代码证据证明"未来某个外部调用者一定先做配置预检"。本阶段不为此大规模重构（遵 D3），登记为风险；闭环方式建议：未来正式 cleanup runner 的 main 首行统一调用 `require_e2e_deny_hosts_configured()`。
- **纯内存单元测试**：`test_database_guard.py`、两新测试文件、`test_manifest.py` 均显式注入 env/mock，不依赖真实 `.env.e2e`，不被强制要求生产 host 清单。
- **真实 DB 集成测试**：`test_cleanup_integration.py`（13 项，L85 真实 connect）带模块级 skip 守卫，本阶段**禁止运行 = BLOCKED**；其 skip 不代表运行时已验证，单独标注，不得与纯内存 PASS 混同。

---

## 10. 自动化测试结果（Phase E）

| 命令 | 结果 | 结论 |
|---|---|---|
| `py_compile`（recover_orphans + 2 新测试 + 3 个复核文件） | 退出码 0 | PASS |
| `unittest e2e.infrastructure.test_database_guard` | **Ran 46 … OK**（原 31 + 3D.2C 15，断言一条未减） | PASS |
| `unittest e2e.infrastructure.test_entry_guard_regression` | **Ran 8 … OK**（本阶段新增） | PASS |
| `unittest e2e.cleanup.test_recover_orphans_guard` | **Ran 4 … OK**（本阶段新增） | PASS |
| `unittest e2e.cleanup.test_manifest` | **Ran 8 … OK** | PASS |
| `git diff --check` | 退出码 0（仅历史 tracked 文件 LF→CRLF 提示，无空白错误） | PASS |
| 新文件尾随空格人工检查 | 两文件均 0 行尾随空格 | PASS |

- Guard 原 31 项 + 3D.2C 15 项全部保留通过，未跳过/弱化任何断言。
- **禁止项**：`e2e.cleanup.test_cleanup_integration` 未运行（BLOCKED，真实连库）；未运行浏览器 E2E / F1-F5。
- PowerShell5 下 unittest 进度走 stderr 显示 `NativeCommandError` 为已知现象，以退出码 0 与 `OK` 为准。

---

## 11. 数据库 / 容器 / 真实 E2E 未执行声明

- 未成功建立任何真实 PostgreSQL 连接；测试中 connect 均为 mock/假对象，并对拒绝场景断言零调用。
- 未执行 Alembic 迁移（`run_migration`/`subprocess.run` 在拒绝场景断言零调用，未跑真实迁移）。
- 未执行任何 DDL/DML、GRANT/REVOKE、ROLE 变更、cleanup/recover 真实删除或 manifest 写入。
- 未 docker compose up/down、未启停容器/PG/Redis/backend/frontend/worker。
- 未运行浏览器 E2E、F1-F5，未创建任何用户/组织/品牌/任务。
- 未臆造或写入任何真实生产 host；EMPTY 不被表述为生产清单完整。

---

## 12. Git 工作区保护声明

- 全程仅只读 Git 命令；未执行 `add/commit/push/reset/checkout/clean/stash/restore/cherry-pick` 任何写操作。
- 暂存区始终为空；23 个历史 tracked-modified 与全部 untracked 文件原样保留。
- 本阶段代码改动全部落在 untracked 的 `e2e/` 内（1 改 2 新增 + 本报告），未触碰 backend/frontend、`.env`/`.env.e2e`/`.env.e2e.example`、docker-compose、`.gitignore`、迁移、Redis/JWT/APIKey 及其它 cleanup 业务逻辑。

---

## 13. 未解决风险与 UNKNOWN

| 编号 | 内容 | 状态 |
|---|---|---|
| UNKNOWN-1（延续） | 权威生产 DB host 清单仍缺失，待运维从云控制台/IaC/密钥管理提供；EMPTY/BLANK 仅表"不增加额外拒绝" | 仍 UNKNOWN |
| UNKNOWN-2（延续） | 真实机器 `.env.e2e→PS→Python` 端到端注入未做运行时实证（禁连库/禁起服务） | 仍 UNKNOWN |
| 风险-R1（本阶段细化） | `cleanup_run.py`/`verify_zero_residual.py` 为无独立入口库函数，未来外部 runner 是否预检无法在语言层强制；建议 runner main 统一加 require | 结构性，已登记未重构 |
| 风险-R2（延续） | "连接前先过门禁"仍为约定而非语言强制；未来新连接代码理论上可绕过，建议后续以受控 connect 工厂收敛 | 结构性，已登记 |
| BLOCKED | test_cleanup_integration 13 项真实连库，本阶段禁跑，skip ≠ 运行时验证 | BLOCKED |

---

## 14. 最终验收结论

1. **FACT/PASS**：`recover_orphans.py` 正式 CLI `main()` 已在任何连接/删除副作用之前接入 `require_e2e_deny_hosts_configured()`，UNSET/MALFORMED 按既有 GuardError 机制返回 rc3，EMPTY/CONFIGURED 与 3D.2C 策略一致；清理/删除/manifest/恢复逻辑零改动。
2. **FACT/PASS**：四个正式入口均具备入口级纯内存测试，覆盖 UNSET/MALFORMED/EMPTY/CONFIGURED 四态；拒绝场景以 mock 证明 connect 与 alembic 零调用。
3. **FACT/PASS**：全仓审计确认仅 7 个真实 psycopg2 连接点，全部经过 `assert_identity` 单点；4 个正式 CLI 入口配置预检全部闭环；2 个无入口库函数的调用者边界如实标注 UNKNOWN/风险，未夸大为语言层强制。
4. **PASS**：guard 46、manifest 8、新增入口测试 12 全过，编译与 diff check 通过；原断言无弱化。
5. 未执行任何数据库/容器/真实 E2E/Git 写操作，历史工作区完整保留。

**本阶段仅能证明：已知正式 E2E 独立执行入口均接入配置状态预检、已知真实连接路径均经身份门禁、入口级 UNSET/MALFORMED 拒绝经纯内存测试验证、白名单与 cleanup 业务逻辑不变。**
**不得据此宣称：生产 host 清单完整、UNKNOWN-1 解除、只读账号已建、权限隔离全部完成、真实浏览器 E2E/F1-F5 通过、Phase 3E 已授权。**

完成后立即停止，等待人工验收，不进入 Phase 3E。
