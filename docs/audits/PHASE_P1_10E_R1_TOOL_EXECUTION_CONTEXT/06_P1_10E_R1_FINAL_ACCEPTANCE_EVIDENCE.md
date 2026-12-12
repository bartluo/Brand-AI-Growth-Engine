# 06 P1-10E-R1 Final Acceptance Evidence

- 授权基线 SHA：`80578ee825c8a08ccc118a3bd4ef597a58876296`
- 实施提交 SHA：待首轮提交后回填
- CI：待回填

## 1. 验收清单

| # | 标准 | 状态 | 证据 |
| --- | --- | --- | --- |
| 1 | 生产无无 context 工具路径 | 已完成（代码） | `tools.py:438-468`；生产调用点见报告 03 |
| 2 | 17 工具全部经过统一授权服务 | 已完成（代码） | `tool_authorization.py:43/106/286`；`tools.py:450` |
| 3 | 缺 context fail-closed | 已完成（本地冒烟） | `call_tool` 返回“缺少可信 ToolExecutionContext” |
| 4 | 不存在只凭 payload.brand_id 授权 | 已完成（代码） | `_UNTRUSTED_PAYLOAD_KEYS`、资源品牌解析、测试 06/17/21 |
| 5 | 品牌/组织/权限码均有检查 | 已完成（代码） | `authorize_tool` |
| 6 | Worker 不丢原始主体和委托 | 已完成（代码，待 CI 测试） | `queue.py:756/764`；测试 10 含签名任务重放拒绝 |
| 7 | API Key 执行期重验 | 已完成（代码，待 CI 测试） | `reload_api_key_principal`；测试 08/09/23 |
| 8 | system 不再默认全品牌 | 已完成（代码，待 CI 测试） | `queue.py:744`；测试 13 |
| 9 | 递归不绕过 | 已完成（代码） | `executor.py:102`；`_guarded_impl` |
| 10 | 高风险授权先于写入/外部调用 | 已完成（代码，待 CI 测试） | `tools.py:450` 在 `IMPL` 前；测试 19/20 |
| 11 | 审批不可 payload 伪造 | 已完成（代码，待 CI 测试） | `executor.py:77`；`routers/growth.py:223-245`；测试 15 与 P1-08 T2 |
| 12 | 18+ 专项测试通过 | 待 CI | 24 项已收集，本地 DB 不可用 |
| 13 | 历史安全回归通过 | 待 CI | 迁移完成，未执行 |
| 14 | 全量后端测试通过 | 待 CI | 未执行 |
| 15 | 前端检查通过 | 待 CI | 本地无 npm/node |
| 16 | 迁移检查通过 | 待 CI | `alembic heads` 单 head；`alembic check` 待 DB |
| 17 | diff 无越界修改 | 待最终 diff 审查 | 见报告 05 文件清单 |
| 18 | CI head_sha 与最终提交 SHA 一致、Job success | 待回填 | Run ID/URL/head_sha 待回填 |

## 2. CI 证据

待首轮提交推送后回填：

- Run ID：
- URL：
- head_sha：
- Job 结果：

## 3. 最终 diff 审查

- 2026-12-12 完成未提交 diff 只读复核，发现并修复两项中等问题：
  - 审核接口请求体 `reviewer` 可覆盖审批主体：已改为认证身份写入（`routers/growth.py:223-245`）。
  - 签名任务在 run 结束前可并发重放：已增加行锁原子 fencing token 轮换（`queue.py:95`、`queue.py:747`）。
- 复核确认：生产 `call_tool` / `execute_task` / `run_agent` 均传可信上下文；`t_*` / `IMPL` 有 ContextVar 防绕过；payload 身份键被拒；system 默认拒绝；未见无关业务改动或删除历史安全检查。

## 4. 必答问题（当前代码状态，测试项以 CI 为准）

1. **17 个工具是否全部接入统一授权门？** 是，`IMPL` 17 项均经 `call_tool` → `authorize_tool` → guarded IMPL。
2. **哪些工具允许，哪些因缺少策略 fail-closed？** 17 个均有现有权限码策略；本轮无因缺策略而拒绝的工具。
3. **HTTP → Worker → 工具身份链是否完整？** 代码链完整：HTTP/Worker 工厂重建主体，orchestrator/executor/递归调用均传同一 context；行为证据待 CI 测试 01/10。
4. **是否还存在生产绕过入口？** 代码审查未发现；生产 3 处 `call_tool` 均显式传 context，`t_*`/`IMPL` 由 ContextVar 门禁保护。
5. **队列身份是否防伪造和重放？** 独立 HMAC 签名覆盖身份字段，TTL + job_id fencing 写入 run，Worker 执行前行锁轮换 token；行为证据待 CI 测试 08/09/10/11/13。
6. **API Key 撤销、过期、权限变化是否执行期处理？** 代码已实现逐次重验；行为证据待 CI 测试 08/09/23。
7. **全部专项测试和历史回归是否通过？** 本地未能执行；待 CI。
8. **最终 GitHub CI 是否与最终提交 SHA 完全匹配？** 待最终 CI 回填。

## 5. 未解决问题与风险

| 问题 | 风险等级 | 处理建议 |
| --- | --- | --- |
| 本地无 PostgreSQL/Docker，无法执行 DB 测试 | 中（环境） | 由 CI 的 postgres service 执行；验收人核对结果 |
| 本地无 Node/npm，无法执行前端检查 | 低（本轮未改前端） | 由 CI 的 `npm ci/test:unit/build` 覆盖 |
| 同一签名 job 的重复消费/ARQ 重试会被 fencing 轮换拒绝 | 低（可用性） | 本阶段优先防重放；确需重试由服务端重新签发新 `job_id` 并签名 |
| 报告提交与 CI head_sha 自指：报告需在 CI 后写入 CI 证据 | 低（流程） | 首轮提交验证代码；次轮提交回填 CI 证据并触发复核 CI，最终以复核 CI head_sha 为准 |

本阶段不宣布整个系统已实现完整多租户隔离，等待项目负责人独立验收。
