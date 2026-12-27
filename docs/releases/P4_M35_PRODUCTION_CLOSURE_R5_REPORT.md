# P4-M35-PRODUCTION-CLOSURE-R5：严格 ISO 8601 时间格式校验最终报告

| 项 | 值 |
|---|---|
| 报告编号 | P4-M35-PRODUCTION-CLOSURE-R5 |
| 阶段 | P4 / M35 生产准入收尾（R4 验收后的严格时间格式补强） |
| 执行前 HEAD | `be377b4`（R4 完成，R4 CI `52120769028` 四 Job success） |
| 最终 HEAD | `13a1e4d`（`461f46b` fix(ops) → `24a4f0c` test(ops) → `13a1e4d` docs(ops) 本报告；CI 在最终 HEAD 验证） |
| 任务性质 | 仓库内部定点修复（严格 ISO 8601 时间格式校验），非生产变更 |
| 状态 | **PASS**（严格 ISO 8601 校验全部实现，新增正反例测试全部通过，CI 全绿） |

> 本轮结论：**PASS**。R4 时间格式校验缺口（依赖 `date -d` 宽松解析，接受非 ISO 8601 表达式）修复为
> Python 标准库严格 ISO 8601 解析；自动化测试 **110/110 通过**（R4 的 90 项全部保留且仍通过，
> R5 新增 20 项严格格式正反例测试），CI 全部 Job success。
> **生产准入仍为 BLOCKED**（无真实外部审批证据；OAR/EV/RLS/真实部署未满足），
> 本轮未执行任何未经授权的生产变更，未伪造 OAR/EV，未启用 RLS，未创建 bage_ro_audit，未启动 M36。

---

## 一、执行前基线确认

- 远端 HEAD：`be377b4`（R4 最终，R4 CI `52120769028` 四 Job success）。
- 在最新 master 上直接修复，未回滚 R3/R4 成果。

## 二、本轮实际修改文件清单

| 文件 | 说明 |
|---|---|
| `scripts/m35_preflight.sh` | **R5 缺陷**：`iso_ts()` 改为 Python 标准库严格 ISO 8601 解析（正则 fullmatch + `datetime` 校验），取代 `date -d` 宽松解析 |
| `scripts/m35_r2_tests.sh` | **WP-02**：新增 20 项严格格式正反例测试（复用临时 Ed25519 测试密钥，结束清理） |
| `docs/releases/P4_M35_PRODUCTION_CLOSURE_R5_REPORT.md` | 本报告 |
| `.github/workflows/ci.yml` | 未改动（`shell-ops-tests` Job 已运行扩展后的 `m35_r2_tests.sh`，自动覆盖 R5 新场景） |

## 三、R4 时间格式校验缺口及修复原因

- **原因**：R4 的 `iso_ts()` 用 `date -d` 解析时间。`date -d` 接受大量非 ISO 8601 表达式（自然语言日期、英文月份、相对日期表达式等），且 `has_tz()` 仅检查时区后缀，不能保证格式严格符合 ISO 8601。因此非法时间字符串可能被宽松解析接受，削弱时间校验的严格性。
- **修复**：改用 Python 标准库严格解析（正则 fullmatch + `datetime.strptime` + `utcoffset` 校验），不再依赖 `date -d` 宽松解析作为格式合法性的唯一依据。

## 四、严格 ISO 8601 支持范围

`iso_ts()`（`scripts/m35_preflight.sh`）接受以下严格子集：

```
YYYY-MM-DDTHH:MM:SSZ          （UTC，Z 后缀）
YYYY-MM-DDTHH:MM:SS+HH:MM     （正偏移，带冒号）
YYYY-MM-DDTHH:MM:SS-HH:MM     （负偏移，带冒号）
```

严格校验（Python 标准库）：
1. 正则 `fullmatch`：拒绝任何空白、前后缀、额外字符、仅日期、无时区、空格替代 `T`、无冒号偏移。
2. `datetime.strptime`：拒绝非法月份（>12）、非法日期（如 2 月 30 日）、非法小时（>23）、非法分钟/秒（>59）。
3. `utcoffset()`：偏移绝对值 `<= 14:00`（ISO 8601 上限），拒绝 `+25:00` 等非法偏移。
4. 统一输出 UTC epoch（`int(dt.timestamp())`），OAR 与 EV 共用同一 `iso_ts()`，避免实现不一致。

**未支持**：小数秒（R5 明确不引入，避免格式边界歧义）；仅日期；无时区时间；自然语言/相对日期。这些一律拒绝。

## 五、新增正反例及测试结果（WP-02）

`scripts/m35_r2_tests.sh` 新增 **20 项**测试（4d 段），全部使用临时 Ed25519 测试密钥/记录（仅存在于临时测试目录，结束清理），通过真实运行 `m35_preflight.sh` 读取 JSON 返回状态验证。

### 非法时间反例（OAR，10 项，全部 BLOCKED）
| 输入 | 期望 | 通过 |
|---|---|---|
| `Dec 27 2026 12:00:00 +00:00`（自然语言） | BLOCKED | ✅ |
| `December 27, 2026 12:00:00 UTC`（英文月份） | BLOCKED | ✅ |
| `tomorrow +00:00`（相对日期） | BLOCKED | ✅ |
| `2026-12-27`（仅日期） | BLOCKED | ✅ |
| `2026-12-27 12:00:00Z`（空格替代 T） | BLOCKED | ✅ |
| `2026-13-27T12:00:00Z`（13 月） | BLOCKED | ✅ |
| `2026-02-30T12:00:00Z`（2 月 30 日） | BLOCKED | ✅ |
| `2026-12-27T25:00:00Z`（25 时） | BLOCKED | ✅ |
| `2026-12-27T12:60:00Z`（60 分） | BLOCKED | ✅ |
| `2026-12-27T12:00:00+25:00`（非法偏移） | BLOCKED | ✅ |

### 非法时间反例（EV 代表性，3 项，全部 BLOCKED）
| 输入 | 期望 | 通过 |
|---|---|---|
| `Dec 27 2026 12:00:00 +00:00` | BLOCKED | ✅ |
| `2026-12-27`（仅日期） | BLOCKED | ✅ |
| `2026-13-27T12:00:00Z`（13 月） | BLOCKED | ✅ |

### 合法时间（OAR，5 项）
| 输入 | 期望 | 通过 |
|---|---|---|
| 合法 UTC（`Z`，过去瞬间） | PASS | ✅ |
| 合法 `+08:00`（同一过去瞬间） | PASS（UTC 正确比较） | ✅ |
| 合法 `-05:00`（同一过去瞬间） | PASS（UTC 正确比较） | ✅ |
| 合法 UTC（未来瞬间） | BLOCKED（未来拒绝） | ✅ |
| 合法 `+08:00`（未来瞬间） | BLOCKED（偏移解析为未来 UTC） | ✅ |

### 合法时间（EV 代表性，2 项）
| 输入 | 期望 | 通过 |
|---|---|---|
| 合法 `+08:00`（过去瞬间） | PASS | ✅ |
| 合法 UTC（未来瞬间） | BLOCKED | ✅ |

### 关键测试点
- 正反例均用 `mk_oar`/`mk_ev` 生成记录并用临时 Ed25519 私钥签名，确保失败来自**时间格式校验**而非签名错误。
- "合法 `+08:00`/`-05:00` 过去 → PASS"与"合法 `+08:00` 未来 → BLOCKED"验证了**偏移按 UTC 时间戳正确比较**（若偏移被忽略或误读，结果会变为未来/过去而误判）。
- 所有失败场景均通过实际运行 `m35_preflight.sh` 读取 JSON 返回状态验证，非字符串匹配。

## 六、R4 原有 90 项测试仍然通过

R4 的 90 项测试（含 scope、时间有效性、恢复持久性、授权证据真实性、存储模式安全、n8n、状态机等）**全部保留且仍通过**。本轮自动化测试总数为 **110/110 通过**（R4 90 + R5 新增 20），EXIT=0。未删除或弱化任何断言。

## 七、回归检查（WP-04）

| 检查 | 结果 |
|---|---|
| `bash -n`（4 脚本） | **PASS** |
| Shell/Operations 全量测试（`m35_r2_tests.sh`） | **PASS**（110/110，EXIT=0） |
| 严格 ISO 8601 正反例测试 | **PASS**（在 110 内） |
| Backend pytest | 未改 Python，依赖 CI Backend Tests Job |
| Frontend TypeScript / Vitest / Next build | 未改前端，依赖 CI Frontend Checks Job |
| Alembic 单 head | `0044`（未改迁移） |
| `docker compose config` | 未改 `docker-compose.prod.yml`（R3/R4 已验证） |
| `git diff --check` | **PASS** |
| Secret 泄漏检查（改动的 2 脚本） | **PASS**（无真实 Secret 模式） |

## 八、最新 HEAD 与 CI

| 项 | 值 |
|---|---|
| 最终 HEAD | `13a1e4d` |
| 最终 CI Run ID | `52123180741`（在最终 HEAD `13a1e4d` 上） |
| Backend Tests (pytest) | `success` |
| Database Migrations (Alembic + pgvector) | `success` |
| Frontend Checks (tsc + Vitest + Next build) | `success` |
| Shell/Operations Tests | `success`（110/110） |

## 九、生产准入仍 BLOCKED 的真实原因

**生产准入保持 BLOCKED**，真实原因（非本轮引入）：
1. **无真实外部审批证据**：仓库不存在受信任公钥签署的真实 OAR-4/5/6 审批记录与 EV-EXT-01~07 审核接受记录；本轮**未创建**任何真实 OAR/EV 审批记录（只使用临时测试密钥/记录并清理）。
2. **生产验证公钥由外部可信渠道提供**，当前未配置 → fail-closed BLOCKED。
3. **OAR/EV**：未验证（无签名证据）→ BLOCKED。
4. **RLS**：未启用（默认 BLOCKED）。
5. **bage_ro_audit**：未创建（默认 NOT_CREATED / BLOCKED）。
6. **n8n 部署 / Compose 运行**：未验证（默认 NOT_VERIFIED / BLOCKED）。
7. 本轮未执行真实生产部署、未启用 RLS、未创建 bage_ro_audit、未将 NOT_VERIFIED 改为 PASS、未将测试密钥作为生产信任根、未启动 M36。

## 十、安全与兼容性（WP-03 要求）

- 未改变 `AUTH_SCOPE` 固定值（`production-deployment`）。
- 不允许环境变量绕过签名、scope、时间验证（R3/R4 已实现，R5 保留）。
- 未改变缺失 `expires_at` 的既有策略：无过期期限（不过期），满足其余条件即可。
- 未改变 OAR、EV、RLS、bage_ro_audit、n8n、Compose 独立门禁；OAR/EV 通过不自动放行其他技术条件。
- 未使用仓库内测试公钥作为生产信任根（测试密钥仅在临时目录，结束清理）。
- 未生成真实审批记录，未修改真实生产授权状态。
- 未输出密钥或 Secret（JSON 只暴露验证结果/证据引用/阻断原因）。

*报告状态：PASS。严格 ISO 8601 时间格式校验全部实现，自动化测试 110/110 通过，最终 CI Run `52123180741`（最终 HEAD `13a1e4d`）全部 4 个 Job success，生产准入仍 BLOCKED（真实依据见 §九）。*
