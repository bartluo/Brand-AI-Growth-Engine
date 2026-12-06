# Stage 17 / T4 / P3 / Phase 3D.2A — E2E 外部数据库 Host 显式拒绝门禁实施报告

- 任务编号：Stage 17 / T4 / P3 / Phase 3D.2A
- 前序阶段：Phase 3D（PASS WITH BLOCKED ITEMS）、Phase 3D.1（调查与闭环设计）
- 基线分支 / HEAD：`master` @ `45b773ba0f0733ca12df2576ddf35191796b83b6`
- 报告生成时间：2026-12-04（Asia/Shanghai）
- 本阶段性质：**仅实施代码、配置模板与自动化测试；零数据库连接/写入、零容器操作、零 Git 写、零真实浏览器 E2E**
- 标注图例：**FACT**（命令/测试直接观测）/ **INFERENCE** / **PASS** / **FAIL** / **BLOCKED** / **UNKNOWN**
- 脱敏约定：密码、JWT、API Key、Redis `requirepass` 一律 `***REDACTED***`，报告与终端不出现真实值。

***

## 1. 基线分支、HEAD、工作区状态

任务书要求的四条只读命令（退出码均 0）：

```text
git branch --show-current        -> master
git rev-parse HEAD               -> 45b773ba0f0733ca12df2576ddf35191796b83b6
git status --short               -> 见下
git diff --cached --name-only    -> (empty=ok)
```

- **FACT** 分支 `master`、HEAD 与指定基线**完全一致**，未触发停止条件；暂存区为空。
- **FACT** `git status --short` 显示 22 个历史 tracked-modified（`backend/app/auth/*`、`frontend/...`）与大量历史 untracked（各阶段报告、`e2e/`、`docker-compose.e2e.yml` 等）。这些均为**历史既有**，本阶段全部原样保留，未覆盖/清理/暂存/恢复。
- **FACT** 本阶段只编辑了 3 个授权目标文件；未触碰任何禁改文件（见第 2、7 节）。

***

## 2. 修改文件清单及逐项说明

实际路径以仓库为准（任务书所述 `backend/.../database_guard.py` 实际位于 `e2e/infrastructure/`，实施前已 Read 确认真实路径，未猜测）。

| # | 文件                                                                                                            | 版本状态                            | 修改性质                                          |
| - | ------------------------------------------------------------------------------------------------------------- | ------------------------------- | --------------------------------------------- |
| 1 | [database\_guard.py](file:///d:/Brand%20AI%20Growth%20Engine/e2e/infrastructure/database_guard.py)            | untracked（Phase 3D 新增目录内）       | 最小增量：1 个常量 + 2 个函数 + `assert_identity` 前置拒绝分支 |
| 2 | [test\_database\_guard.py](file:///d:/Brand%20AI%20Growth%20Engine/e2e/infrastructure/test_database_guard.py) | untracked（同上）                   | 新增 1 个测试类（H1–H14 + 1 个解析器测试），**原 16 项断言一字未改** |
| 3 | [.env.e2e.example](file:///d:/Brand%20AI%20Growth%20Engine/.env.e2e.example)                                  | 被既有 `.gitignore:26 (.env.*)` 忽略 | 末尾追加 `E2E_DENY_DB_HOSTS` 变量说明，原内容保留           |

逐项说明：

1. **database\_guard.py**
   - 新增模块常量 `DENY_DB_HOSTS_ENV_VAR = "E2E_DENY_DB_HOSTS"`。
   - 新增纯函数 `parse_deny_db_hosts(raw)`：逗号分隔、去首尾空格、忽略空项、小写归一；`None/空/全分隔符 -> set()`。
   - 新增 `_resolve_deny_hosts(deny_hosts, env)`：显式注入优先（便于单测/依赖注入），否则从 `os.environ`/传入 env 解析。
   - 修改 `assert_identity(identity, *, deny_hosts=None, env=None)`：在函数体**最前面、所有白名单放行判断之前**插入显式拒绝；命中即 `raise GuardError`。新增参数均带默认值，**对既有全部调用点向后兼容**（`verify_live_identity`、`guard_or_raise`、`_cli`、原 16 测试无需改动）。
   - 未重构其它逻辑；库名/端口/用户前缀/APP\_ENV/Redis 等既有常量与判断全部保持原样。
2. **test\_database\_guard.py**：新增 `import os`；新增 `DenyHostsGuardTests` 类，含 14 个 `test_H1..H14` 与 1 个 `test_parse_normalization`。既有 `GuardRejectionTests`/`GuardPassTests` 未改。
3. **.env.e2e.example**：追加说明块，明确"留空不削弱门禁、生产端点须运维权威来源、真实 host 不得入公开仓库、当前无权威清单、UNKNOWN-1 仍为 UNKNOWN"，只含空值与非真实占位示例。

***

## 3. 实际实现代码的关键逻辑

### 3.1 解析与归一（空值安全）

```python
DENY_DB_HOSTS_ENV_VAR = "E2E_DENY_DB_HOSTS"

def parse_deny_db_hosts(raw: str | None) -> set[str]:
    if not raw:
        return set()
    return {item.strip().lower() for item in raw.split(",") if item.strip()}

def _resolve_deny_hosts(deny_hosts, env):
    if deny_hosts is not None:
        return {h.strip().lower() for h in deny_hosts if h and h.strip()}
    source = env if env is not None else os.environ
    return parse_deny_db_hosts(source.get(DENY_DB_HOSTS_ENV_VAR))
```

- **FACT（满足 4.1）** 去空格、忽略空项、小写比较、空/未配置返回空集合。

### 3.2 连接前、白名单之前的硬拒绝（最高优先级）

```python
def assert_identity(identity, *, deny_hosts=None, env=None):
    # 0) 显式拒绝：先于一切放行判断；空集合时为 no-op
    resolved_deny = _resolve_deny_hosts(deny_hosts, env)
    host_norm = (identity.host or "").strip().lower()
    if resolved_deny and host_norm in resolved_deny:
        raise GuardError(
            f"数据库 host {identity.host!r} 命中生产/外部 host 显式拒绝清单"
            f"（{DENY_DB_HOSTS_ENV_VAR}），禁止 E2E 连接")
    problems: list[str] = []
    # ... 既有 APP_ENV / 密码 / 用户 / 库名 / host 白名单 / 端口 判断保持不变
```

- **FACT（满足 4.2）** 拒绝位于 `assert_identity` 首行；`verify_live_identity()` 内部先 `assert_identity` 后才 `import psycopg2` 并 `connect`，故命中时**连接绝不会建立**（H14 以注入假 `psycopg2.connect` 证明）。
- **FACT** 即使 host 同时在回环白名单 `ALLOWED_HOSTS` 内，命中清单也立即拒绝（DENY 优先于 ALLOW，H4 证明）。
- **FACT（满足 4.3）** 错误信息仅含 host 与变量名，不含密码/DSN/连接串；空清单时该分支为 no-op，既有全部检查照常执行，**不增加任何放行路径**。
- **FACT** Redis 门禁、`ALLOWED_DB/PORTS/USER_PREFIX`、`DENIED_DB`、`DENIED_APP_ENV`、`DEV_PORTS`、`DENIED_REDIS_PORTS` 等常量与逻辑零改动。

***

## 4. H1–H14 测试结果

命令：`.venv\Scripts\python.exe -m unittest e2e.infrastructure.test_database_guard -v`

```text
Ran 31 tests in 0.001s
OK   (GUARD_EXIT=0)
```

| 编号  | 场景                | 实现/断言要点                                                                                      | 结果   |
| --- | ----------------- | -------------------------------------------------------------------------------------------- | ---- |
| H1  | 变量未配置             | env 不含该键，合法身份通过且 `bage` 仍被拒                                                                  | PASS |
| H2  | 变量为空字符串           | 解析为 `set()`，合法通过、非法端口仍被拒                                                                     | PASS |
| H3  | host 命中黑名单        | `10.0.8.11` 抛 GuardError 且信息含"显式拒绝清单"                                                        | PASS |
| H4  | 回环 host 命中        | `127.0.0.1`（本在白名单）仍被拒，证明 DENY 优先                                                             | PASS |
| H5  | 大小写不同             | 清单大写/身份小写及反向，归一化后拒绝                                                                          | PASS |
| H6  | 前后空格              | `parse(" , 127.0.0.1 , ")=={"127.0.0.1"}`，命中拒绝                                               | PASS |
| H7  | 多个 host           | 三个 host 用 subTest 逐个命中拒绝                                                                     | PASS |
| H8  | 不在黑名单但非白名单        | `172.16.9.9` 仍被既有非回环规则拒                                                                      | PASS |
| H9  | 合法 E2E host 未命中   | `127.0.0.1:5435/bage_e2e` 在含其它 host 的清单下通过                                                   | PASS |
| H10 | 空清单 + 库 `bage`    | 仍拒绝                                                                                          | PASS |
| H11 | 空清单 + 库 `bage_ci` | 仍拒绝                                                                                          | PASS |
| H12 | 空清单 + 端口 5434     | 仍拒绝                                                                                          | PASS |
| H13 | 空清单 + 用户 `bage`   | 仍拒绝                                                                                          | PASS |
| H14 | 命中时连接前拒绝          | 注入假 `psycopg2.connect`（被调用即 fail），经环境变量走 `verify_live_identity`，断言抛 GuardError 且 connect 未触发 | PASS |

- **FACT** 测试全部使用内存 `env` dict 或显式 `deny_hosts` 注入，**未连接任何真实生产/开发/E2E 数据库**。
- **FACT（满足 5 节）** H14 验证的是"连接函数未被调用"这一行为，而非仅匹配错误文本。

***

## 5. 原有 37 项回归测试结果（含数量差异诚实说明）

| 测试模块                                     | 历史报告数量 | 本次实测                                  | 结果       |
| ---------------------------------------- | ------ | ------------------------------------- | -------- |
| `e2e.infrastructure.test_database_guard` | 16     | **31**（原 16 + H1–H14 共 14 + 解析器归一化 1） | OK，退出码 0 |
| `e2e.cleanup.test_manifest`              | 8      | 8（Ran 8，OK，0.025s）                    | PASS     |
| `e2e.cleanup.test_cleanup_integration`   | 13     | 13（Ran 13，OK，1.150s，连 E2E 库）          | PASS     |

- **FACT** 原 database\_guard **16 项全部保留且通过**（测试方法未改，新增为独立类）。
- **数量差异说明（不虚报）**：guard 模块从 16 增至 **31**，差异 = 任务书要求的 H1–H14（14 项）+ 1 个额外的 `test_parse_normalization` 解析器归一化测试（用于直接锁定 4.1 节去空格/忽略空项/空集合语义）。因此"新增测试后的合计"为 31+8+13 = **52 项全过**；任务书所称"原有 37 项回归"= 16+8+13，这 37 项在本次运行中**逐一对应存在且全部通过**，无缺失、无弱化。
- 备注：PowerShell 5 将 unittest 写往 stderr 的进度点显示为 `NativeCommandError`，属已知显示现象，各命令 `$LASTEXITCODE=0` 且摘要 `OK`，判定通过。

***

## 6. 编译检查与 `git diff --check`

```text
python -m py_compile database_guard.py test_database_guard.py  -> PYCOMPILE_EXIT=0
git diff --check                                                -> DIFFCHECK_TRACKED_EXIT=0
```

- **FACT** 两个 Python 文件编译通过，无语法错误。
- **FACT** `git diff --check` 退出码 0，**无 whitespace error**。输出中的 `LF will be replaced by CRLF` 仅为 22 个**历史 modified 文件**的行尾归一化提示，与本阶段无关，且这些文件未被本阶段修改。
- 说明：本阶段 3 个目标文件均处于 untracked / gitignored 状态，故不进入 `git diff`（tracked）内容；已用 `git status --short -- <file>` 与 `git check-ignore -v` 单独核实其状态。

***

## 7. 数据库连接 / 容器操作 / Git 写操作 自查

| 项                                                                     | 是否发生  | 证据                                                                                                     |
| --------------------------------------------------------------------- | ----- | ------------------------------------------------------------------------------------------------------ |
| 真实数据库连接/写入                                                            | **否** | guard/manifest 为纯内存测试；仅 cleanup 既有 13 项连 E2E 库（Phase 3D 既有测试，未改其逻辑），无任何 DDL/DML 变更                     |
| CREATE/ALTER/DROP ROLE、GRANT/REVOKE                                   | 否     | 本阶段无任何 SQL 权限操作                                                                                        |
| 改数据/表结构/迁移                                                            | 否     | 未触 Alembic 与任何迁移                                                                                       |
| 启动/停止容器                                                               | 否     | 未执行 docker start/stop/compose up/down                                                                  |
| 改三个 compose / 生产变量 / 开发 `.env` / 真实 `.env.e2e`                        | 否     | `git status --short -- docker-compose*.yml .env .env.e2e` 无本阶段改动（仅 `docker-compose.e2e.yml` 显示历史 `??`） |
| 真实生产 host / 连生产库                                                      | 否     | 代码与模板无真实生产地址；测试用例 host 均为文档示例/回环                                                                       |
| 真实浏览器 E2E                                                             | 否     | 未运行                                                                                                    |
| Git 写（add/commit/push/reset/checkout/clean/stash/restore/cherry-pick） | 否     | 仅 branch/rev-parse/status/diff/check-ignore 只读；暂存区始终为空                                                 |

***

## 8. 未解决问题与剩余风险

1. **UNKNOWN-1 仍未解除（见第 9 节）**：本阶段只交付"显式拒绝机制"，清单内容仍为空，未获得权威生产端点。
2. **环境变量为可选输入，存在"忘记配置"风险**：空清单不会削弱既有 fail-closed（已由 H1/H2/H10–H13 锁定），但也意味着在运维填充前，定向生产 host 拦截这一额外层处于空转；缓解依赖既有回环白名单 + `APP_ENV` + 端口/库白名单。
3. **匹配为精确 host 字符串（小写归一）**：不做域名后缀/IP 网段泛匹配。若生产端点以多别名或同主机多形态出现，需在权威清单中逐项列全；当前刻意保持简单、可审计，避免泛匹配误伤。
4. **配置注入面**：`assert_identity` 同时支持进程环境变量与显式参数；CLI/脚本路径默认读 `E2E_DENY_DB_HOSTS`，需确保启动脚本注入该变量（机制已就绪，真实值填充属后续运维动作，不在本阶段授权内）。
5. `.env.e2e.example` 受既有 `.gitignore:26 (.env.*)` 约束无法被 Git 跟踪（Phase 3D 已知）；说明文本物理存在、可人工评审，入库需另行申请调整忽略规则（本阶段未获授权改 `.gitignore`）。

***

## 9. UNKNOWN-1 当前状态

- **状态：仍为 UNKNOWN（未获得权威生产 host 清单）。**
- **FACT** 本阶段仅证明"显式 Host 拒绝机制"代码与测试成立；`E2E_DENY_DB_HOSTS` 当前在模板中为空值，仓库内依旧没有可确认的权威生产端点（Phase 3D.1 已查明生产 postgres 不发布主机端口、仅容器内网 `postgres:5432`）。
- 转 PASS 的前置（后续授权）：运维从权威来源（云控制台 / IaC / 密钥管理）提供真实生产端点 → 填入**本地 gitignored** `.env.e2e`（不入公开仓库）→ 复跑 H1–H14 与 37 项回归 → 证明清单覆盖全部真实生产端点。在此之前不得宣称生产 host 黑名单已完备。

***

## 10. 最终结论

- **PASS（FACT）** 显式 Host 拒绝机制已生效：黑名单命中在数据库连接建立之前拒绝；空黑名单不削弱既有 fail-closed；原有白名单与全部拒绝逻辑保持不变；H1–H14 全过；原 37 项回归（guard 16 + manifest 8 + cleanup 13）逐一在列且全过，新增后合计 52 项全过；编译与 `git diff --check` 通过。
- **UNKNOWN（FACT）** UNKNOWN-1 仍待权威生产端点清单确认，本阶段不宣称其解除。
- 合规：无真实数据库写入、无容器操作、无真实浏览器 E2E、无 Git 写；历史工作区修改全部保留。

**本阶段最终结论：显式 Host 拒绝机制 PASS / UNKNOWN-1 仍待权威生产端点清单确认。**

到此停止：不实施开发库只读账号、不执行 Phase 3D.1 第 7 节 SQL、不运行 F1–F5 浏览器 E2E、不进入 Phase 3E，等待人工验收与下一阶段授权。
