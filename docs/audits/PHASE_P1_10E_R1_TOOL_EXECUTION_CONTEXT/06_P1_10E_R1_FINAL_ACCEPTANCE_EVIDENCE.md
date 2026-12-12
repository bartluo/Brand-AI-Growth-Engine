# 06 P1-10E-R1 Final Acceptance Evidence

- 授权基线 SHA：`80578ee825c8a08ccc118a3bd4ef597a58876296`
- 实施提交 SHA：`03bfbc9b043dfb3787df9b516f886b62a0a27975`（实现）、`d6088bb0ddfe1d3df5ec196ab9584b40c346d06f`（CI 回归修复）、`f9d22b0fc40e8d339172ed997b426aee97c5713b`（拒绝语义断言对齐）
- 代码验证 CI：Run `48971536266`，head_sha `f9d22b0fc40e8d339172ed997b426aee97c5713b`，结论 `success`
- 最终提交：本报告所在的 docs 回填提交；其 head_sha 与提交 SHA 一致性在最终验收回答中给出（避免文档自指）

## 1. 验收清单

| # | 标准 | 状态 | 证据 |
| --- | --- | --- | --- |
| 1 | 生产无无 context 工具路径 | 已完成（代码） | `tools.py:438-468`；生产调用点见报告 03 |
| 2 | 17 工具全部经过统一授权服务 | 已完成（代码） | `tool_authorization.py:43/106/286`；`tools.py:450` |
| 3 | 缺 context fail-closed | 已完成（本地冒烟） | `call_tool` 返回“缺少可信 ToolExecutionContext” |
| 4 | 不存在只凭 payload.brand_id 授权 | 已完成（代码） | `_UNTRUSTED_PAYLOAD_KEYS`、资源品牌解析、测试 06/17/21 |
| 5 | 品牌/组织/权限码均有检查 | 已完成（代码） | `authorize_tool` |
| 6 | Worker 不丢原始主体和委托 | 已完成（代码 + CI） | `queue.py:757/765`；测试 10（含签名任务重放拒绝）通过 |
| 7 | API Key 执行期重验 | 已完成（代码 + CI） | `reload_api_key_principal`；测试 08/09/23 通过 |
| 8 | system 不再默认全品牌 | 已完成（代码 + CI） | `queue.py:724-726`；测试 13 通过 |
| 9 | 递归不绕过 | 已完成（代码 + CI） | `executor.py:112`；`_guarded_impl`；测试 14 通过 |
| 10 | 高风险授权先于写入/外部调用 | 已完成（代码 + CI） | `tools.py:450` 在 `IMPL` 前；测试 19/20 通过 |
| 11 | 审批不可 payload 伪造 | 已完成（代码 + CI） | `executor.py:74/87`；`routers/growth.py:227-245`；测试 15 与 P1-08 T2 通过 |
| 12 | 18+ 专项测试通过 | 通过（24 项） | CI Run `48971536266`，JUnit 计数 24，0 failure |
| 13 | 历史安全回归通过 | 通过 | 同 Run：P1-05 6 / P1-07 10 / P1-08 12 / P1-10B 24 / P1-10D 11 / P1-10E 15 / tenant 22 / growth_priority 6 / M13 19 / Stage16.1 50 / P0 closure 24 / risk BE1 14 |
| 14 | 全量后端测试通过 | 通过 | `516 passed, 60 warnings in 159.04s` |
| 15 | 前端检查通过 | 通过 | CI Job `Frontend Checks (tsc + Next build)` success |
| 16 | 迁移检查通过 | 通过 | CI Job `Database Migrations (Alembic + pgvector)` success（单 head、fresh upgrade、幂等重跑） |
| 17 | diff 无越界修改 | 已复核 | 未改 DB 模型/迁移、未改前端、未新增权限码；见报告 05 文件清单 |
| 18 | CI head_sha 与最终提交 SHA 一致、Job success | 通过 | 代码验证 Run `48971536266` = `f9d22b0…` 全 success；最终 docs 提交的复核 Run 见最终验收回答 |

## 2. CI 证据

代码验证 Run：

- Run ID：`48971536266`
- URL：https://github.com/bartluo/Brand-AI-Growth-Engine/actions/runs/48971536266
- head_sha：`f9d22b0fc40e8d339172ed997b426aee97c5713b`
- 结论：`success`
- Job 结果：`Backend Tests (pytest)` success、`Database Migrations (Alembic + pgvector)` success、`Frontend Checks (tsc + Next build)` success
- 测试统计：`516 passed, 60 warnings in 159.04s`（JUnit `pytest-report.xml` 0 failure）

过程 Run（本阶段回归定位，均已修复）：

- `48965669854`（`03bfbc9…`）：Backend Tests 失败 13 项 → 定位为拒绝语义/审批判定/错误消息/新配置缺失。
- `48971000538`（`d6088bb…`）：失败 2 项（专项 08/15 断言未对齐）→ 对齐断言。
- `48971536266`（`f9d22b0…`）：全部通过。

复核 Run（最终提交）：

- 本报告所在的 docs 回填提交触发的 CI Run，其 `head_sha` 必须等于该提交 SHA；核对方法：`gh run list --branch master --limit 1 --json databaseId,headSha,url` 与 `git rev-parse HEAD` 比对。具体值记录在最终验收回答中，以避免文档引用自身 SHA。

## 3. 最终 diff 审查

- 2026-12-12 完成未提交 diff 只读复核，发现并修复两项中等问题：
  - 审核接口请求体 `reviewer` 可覆盖审批主体：已改为认证身份写入（`routers/growth.py:223-245`）。
  - 签名任务在 run 结束前可并发重放：已增加行锁原子 fencing token 轮换（`queue.py:95`、`queue.py:747`）。
- 复核确认：生产 `call_tool` / `execute_task` / `run_agent` 均传可信上下文；`t_*` / `IMPL` 有 ContextVar 防绕过；payload 身份键被拒；system 默认拒绝；未见无关业务改动或删除历史安全检查。
- 2026-12-12 CI 回归复核（首轮 13 项失败、次轮 2 项失败）确认并修正的偏差：
  - 执行器授权拒绝改为历史 blocked 语义，避免把历史 blocked 契约改成异常（`executor.py:51-60`）。
  - `task_execute` 审批判定以任务行 `requires_approval` / `APPROVAL_REQUIRED_ACTIONS` 为准，避免对非外部动作强制审批（`tool_authorization.py:400-422`）。
  - 资源主键 UUID 预校验、拒绝日志 WARNING 级别、system 主体前移、生产空队列密钥 fail-closed，均为收紧而非放松。
  - 未新增任何绕过分支，未降低 RBAC 严格模式。

## 4. 必答问题（结论均以 CI Run `48971536266` 为行为证据）

1. **17 个工具是否全部接入统一授权门？** 是。`IMPL` 17 项全部经 `call_tool` → `authorize_tool` → guarded IMPL（`tools.py:413/438-465`），测试 00/14 通过。
2. **哪些工具允许，哪些因缺少策略 fail-closed？** 17 个均有语义匹配的现有权限码策略，本轮无因缺权限码而拒绝的工具；运行期 fail-closed 的是上下文缺失/不可信、过期、source 越界、system 主体、payload 注入身份、主体失效、组织/品牌/权限码不满足、资源品牌不符、run/job fencing 缺失、审批缺失或主体不匹配。
3. **HTTP → Worker → 工具身份链是否完整？** 是。HTTP 由 `context_for_http` 重建（`routers/growth.py:168`），Worker 由 `context_for_worker` 重建（`queue.py:757/765`），orchestrator/executor/递归调用传同一 context；测试 01/10 通过。
4. **是否还存在生产绕过入口？** 代码审查与测试均未发现：生产 `call_tool` 调用点仅 orchestrator 2 处、executor 1 处，均显式传 context；直接 `t_*`/`IMPL` 被 `_IN_AUTHORIZED_DISPATCH` 拒绝（测试 14 通过）。
5. **队列身份是否防伪造和重放？** 是。独立 HMAC 签名覆盖身份/run/brand/有效期，TTL 校验，`job_id` fencing 写入 run，Worker 执行前行锁原子轮换；测试 08/09/10/11/13 通过。
6. **API Key 撤销、过期、权限变化是否执行期处理？** 是。每次工具调用前由 `reload_api_key_principal` 重读数据库并重算权限；测试 08/09/23 通过。
7. **全部专项测试和历史回归是否通过？** 通过。专项 24 项 + 历史安全回归（P1-05/07/08/10B/10D/10E/tenant/growth_priority/M13/Stage16.1/P0 closure/risk BE1）全部通过，全量 `516 passed`。
8. **最终 GitHub CI 是否与最终提交 SHA 完全匹配？** 代码验证 Run `48971536266` 的 head_sha 与提交 `f9d22b0…` 完全一致且三个 Job 全部 success；最终 docs 提交的复核 Run 在最终验收回答中给出（同规则核对）。

## 5. 未解决问题与风险

| 问题 | 风险等级 | 处理建议 |
| --- | --- | --- |
| 本地无 PostgreSQL/Docker，无法执行 DB 测试 | 已消除（由 CI 覆盖） | CI postgres service 已执行全量 516 项 |
| 本地无 Node/npm，无法执行前端检查 | 已消除（由 CI 覆盖） | CI `Frontend Checks` Job success |
| 同一签名 job 的重复消费/ARQ 重试会被 fencing 轮换拒绝 | 低（可用性） | 本阶段优先防重放；确需重试由服务端重新签发新 `job_id` 并签名 |
| 报告提交与 CI head_sha 自指：报告需在 CI 后写入 CI 证据 | 低（流程） | 代码验证 Run `48971536266`；最终 docs 提交的复核 Run 在最终验收回答中给出具体 Run ID 与 head_sha |
| 执行器授权拒绝返回 `blocked` 而非抛异常，历史调用方按状态字段判断 | 低（兼容性） | 与 P1-05/P1-08 历史断言一致；拒绝时仅写 `authorization_denied` 日志，无工具/外部调用 |

本阶段不宣布整个系统已实现完整多租户隔离，等待项目负责人独立验收。
