# P4-M35-PRODUCTION-CLOSURE-R4：授权证据范围与时间校验补强最终报告

| 项 | 值 |
|---|---|
| 报告编号 | P4-M35-PRODUCTION-CLOSURE-R4 |
| 阶段 | P4 / M35 生产准入收尾（R3 验收后的授权证据补强） |
| 执行前 HEAD | `7988b5a`（R3 完成，R3 CI `52115847018` 四 Job success） |
| 最终 HEAD | `bebdb02`（`f7f89ac` fix(ops) → `3807460` test(ops) → `bebdb02` docs(ops) 本报告；CI 在最终 HEAD 验证） |
| 任务性质 | 仓库内部定点修复（授权证据 scope 校验 + 时间有效性补强），非生产变更 |
| 状态 | **PASS**（两个授权证据缺口全部修复，新增/更新测试全部通过，CI 全绿） |

> 本轮结论：**PASS**。R3 遗留的两个授权证据缺口（scope 未实际校验、时间未检查未来/无时区）全部修复，
> 自动化测试 **90/90 通过**（R3 的 71 项全部保留且仍通过，R4 新增 19 项 scope/时间/总门禁测试），
> CI 全部 Job success。
> **生产准入仍为 BLOCKED**（无真实外部审批证据；OAR/EV/RLS/真实部署未满足），
> 本轮未执行任何未经授权的生产变更，未伪造 OAR/EV，未启用 RLS，未创建 bage_ro_audit，未启动 M36。

---

## 一、执行前基线确认

- 远端 HEAD：`7988b5a`（R3 最终，R3 CI `52115847018` 四 Job success）。
- 在最新 master 上直接修复，未回滚 R3 成果。
- 重点文件：`scripts/m35_preflight.sh`、`scripts/m35_r2_tests.sh`、`docs/ops/PRODUCTION_BLOCKERS_AND_EXIT_CRITERIA.md`、`docs/releases/P4_M35_PRODUCTION_CLOSURE_R3_REPORT.md`。

## 二、本轮实际修改文件清单

| 文件 | 说明 |
|---|---|
| `scripts/m35_preflight.sh` | **R4 缺陷 A（scope）**：OAR/EV 记录必须含 `scope=production-deployment`，缺失/空/未知/其他用途一律 BLOCKED；scope 在签名验证的规范化 JSON 内，修改后签名失效 |
| `scripts/m35_r2_tests.sh` | **R4 缺陷 B（时间）**：审批/审核时间必须带明确时区、拒绝未来；`expires_at` 格式/时区/有效性校验、不得早于或等于审批/审核时间；时间比较统一 UTC 时间戳 |
| `scripts/m35_r2_tests.sh` | **WP-03**：新增 19 项 scope/时间/总门禁测试（复用临时 Ed25519 测试密钥，结束清理） |
| `docs/releases/P4_M35_PRODUCTION_CLOSURE_R4_REPORT.md` | 本报告 |
| `.github/workflows/ci.yml` | 未改动（`shell-ops-tests` Job 已运行扩展后的 `m35_r2_tests.sh`，自动覆盖 R4 新场景） |

## 三、R3 遗留问题及其原因

R3 已实现授权证据的 Ed25519 签名验证与受信任公钥机制，但验收发现两个遗留缺口：

### 缺陷 A：scope 字段未实际校验
- **原因**：`verify_oar_approval` / `verify_ev_acceptance` 虽然读取了记录的 `scope` 字段，但**从未校验其值**。任何 scope（缺失、空、未知、其他用途）都可通过，只要签名有效。这使得授权记录无法约束其适用范围（如误将 staging 记录用于生产准入）。
- **风险**：scope 形同虚设，授权门禁可能接受非生产用途的审批记录。

### 缺陷 B：时间有效性未检查未来/无时区
- **原因**：`approved_at` / `accepted_at` 仅通过 `date -d` 解析（宽松、可接受无时区字符串），**未检查未来时间**，也未要求明确时区。`expires_at` 未校验格式/时区，也未校验其晚于审批/审核时间。
- **风险**：未来时间的审批记录、无时区的时间字符串、`expires_at` 早于审批时间的畸形记录都可能被接受。

## 四、scope 验证实现（缺陷 A）

`scripts/m35_preflight.sh`：
1. 新增常量 `AUTH_SCOPE="production-deployment"`（生产准入统一适用范围），**不可被环境变量覆盖**（无任何 env 读取该值）。
2. `verify_oar_approval`：读取 `scope` 字段，`[ "$scope" = "$AUTH_SCOPE" ]` 不成立 → BLOCKED，detail 含实际 scope（`scope=${scope:-<空>}`）。
3. `verify_ev_acceptance`：相同 scope 约束。
4. **scope 在签名验证的规范化 JSON 内**：`verify_signed_record` 对完整记录做 `normalize_json`（sort_keys + 紧凑分隔符）后验签，scope 字段参与规范化，因此**修改 scope 后原签名必然失效**（已由测试验证）。
5. OAR 与 EV 执行相同的适用范围约束。

## 五、时间验证实现（缺陷 B）

`scripts/m35_preflight.sh` 新增/改造：
1. `has_tz()`：检测时间字符串是否带明确时区（`Z`/`z`/`±hh:mm`/`±hhmm`/`±hh`）。
2. `iso_ts()`：带时区 → 转 UTC 时间戳（`date -d ... +%s`），失败返回非 0。
3. `time_valid()`：要求带时区且可解析（拒绝无时区字符串）。
4. `is_future()`：时间戳 > 当前 UTC → 未来。
5. `expires_not_after_at()`：`expires_at` 时间戳必须严格晚于审批/审核时间。
6. `verify_oar_approval` / `verify_ev_acceptance`：
   - `approved_at`/`accepted_at` 必须 `time_valid`（带时区 ISO 8601），否则 BLOCKED；
   - 若 `is_future` → BLOCKED；
   - 若提供 `expires_at`：必须 `time_valid`、且 `expires_not_after_at`（晚于审批/审核时间）、且未过期（`is_expired`），否则 BLOCKED；
   - 时间比较统一用 UTC 时间戳（`date +%s`），避免本地时区差异。
7. **缺失 `expires_at` 的策略**：视为**无过期期限（不过期）**，满足其余条件即可判 PASS。该策略与 R3 原有语义一致，未静默改变授权语义；在报告中明确说明。
8. 保留 R3 已有的过期检查（`is_expired`），并增强为要求带时区。

## 六、新增测试场景及通过数量（WP-03）

`scripts/m35_r2_tests.sh` 新增 **19 项**测试（4c 段），全部使用临时 Ed25519 测试密钥/记录（仅存在于临时测试目录，结束清理，绝不作为生产信任根），测试实际运行脚本并检查返回状态。

### scope 测试（7 项）
| 场景 | 期望 | 通过 |
|---|---|---|
| OAR 缺失 scope | BLOCKED | ✅ |
| OAR 空 scope | BLOCKED | ✅ |
| OAR 错误 scope（staging-deploy） | BLOCKED | ✅ |
| EV 缺失 scope | BLOCKED | ✅ |
| EV 错误 scope（dev-deploy） | BLOCKED | ✅ |
| 正确 scope + 有效签名 | PASS | ✅ |
| 修改已签名记录的 scope（不重签） | 签名验证失败（BLOCKED） | ✅ |

### 时间测试（9 项）
| 场景 | 期望 | 通过 |
|---|---|---|
| 审批时间无时区 | BLOCKED | ✅ |
| 审核时间无时区 | BLOCKED | ✅ |
| 未来审批时间 | BLOCKED | ✅ |
| 未来审核时间 | BLOCKED | ✅ |
| `expires_at` 格式错误 | BLOCKED | ✅ |
| `expires_at` 早于审批时间 | BLOCKED | ✅ |
| `expires_at` 早于审核时间 | BLOCKED | ✅ |
| 已过期记录 | BLOCKED | ✅ |
| 正常有效时间 | PASS | ✅ |

### 总门禁测试（3 项）
| 场景 | 期望 | 通过 |
|---|---|---|
| 任一记录 scope 错误（签名仍有效） | 总门禁 BLOCKED | ✅ |
| 任一记录时间无效（签名仍有效） | 总门禁 BLOCKED | ✅ |
| 全部有效（scope+时间+签名）+ 技术状态满足 | READY | ✅ |

### 关键测试点
- "修改已签名记录的 scope → 签名验证失败"验证了 scope 参与签名规范化（不是只改字段）。
- "任一记录 scope 错误/时间无效（签名仍有效）→ 总门禁 BLOCKED"：先构造全部有效并签名，再修改单条记录字段并**重新签名**（使签名仍有效），确认 scope/时间校验本身触发 BLOCKED（而非签名失效）。
- 所有失败场景均通过实际运行 `m35_preflight.sh` 读取 JSON 返回状态验证，非字符串匹配。

## 七、R3 原有恢复持久性测试仍通过

R3 的 71 项测试（含恢复持久性 9 项、授权证据真实性 16 项、存储模式安全、n8n、状态机等）**全部保留且仍通过**。本轮自动化测试总数为 **90/90 通过**（R3 71 + R4 新增 19），EXIT=0。

## 八、回归检查（WP-05）

| 检查 | 结果 |
|---|---|
| `bash -n`（4 脚本） | **PASS** |
| Shell/Operations 全量测试（`m35_r2_tests.sh`） | **PASS**（90/90，EXIT=0） |
| scope 与时间测试 | **PASS**（在 90 内） |
| Backend pytest | 未改 Python，依赖 CI Backend Tests Job |
| Frontend TypeScript / Vitest / Next build | 未改前端，依赖 CI Frontend Checks Job |
| Alembic 单 head | `0044`（未改迁移） |
| `docker compose config` | 未改 `docker-compose.prod.yml`（R3 已验证 7 必填变量 exit 0 / 无变量 fail-closed exit 1） |
| `git diff --check` | **PASS** |
| Secret 泄漏检查（改动的 2 脚本） | **PASS**（无真实 Secret 模式） |

## 九、最新 HEAD 与 CI

| 项 | 值 |
|---|---|
| 最终 HEAD | `bebdb02` |
| 最终 CI Run ID | `52119377382`（在最终 HEAD `bebdb02` 上） |
| Backend Tests (pytest) | `success` |
| Database Migrations (Alembic + pgvector) | `success` |
| Frontend Checks (tsc + Vitest + Next build) | `success` |
| Shell/Operations Tests | `success`（90/90） |

## 十、生产准入仍 BLOCKED 的真实原因

**生产准入保持 BLOCKED**，真实原因（非本轮引入）：
1. **无真实外部审批证据**：仓库不存在受信任公钥签署的真实 OAR-4/5/6 审批记录与 EV-EXT-01~07 审核接受记录；本轮**未创建**任何真实 OAR/EV 审批记录（只使用临时测试密钥/记录并清理）。
2. **生产验证公钥由外部可信渠道提供**，当前未配置 → fail-closed BLOCKED。
3. **OAR/EV**：未验证（无签名证据）→ BLOCKED。
4. **RLS**：未启用（默认 BLOCKED）。
5. **bage_ro_audit**：未创建（默认 NOT_CREATED / BLOCKED）。
6. **n8n 部署 / Compose 运行**：未验证（默认 NOT_VERIFIED / BLOCKED）。
7. 本轮未执行真实生产部署、未启用 RLS、未创建 bage_ro_audit、未将 NOT_VERIFIED 改为 PASS、未将测试密钥作为生产信任根、未启动 M36。

## 十一、安全与兼容性（WP-04 要求）

- 保留 R3 的外部受信任公钥输入机制（`--trusted-pubkey` / `--trusted-pubkey-file` / `BAGE_AUTH_TRUSTED_PUBKEY*`），缺失 fail-closed。
- 不信任仓库内置测试公钥（测试密钥仅在临时目录，结束清理）。
- 不允许 env APPROVED / ACCEPTED 绕过签名验证（R3 已实现，R4 保留）。
- 不输出私钥/密钥内容/Secret（JSON 只暴露验证结果/证据引用/阻断原因）。
- 保留 OAR、EV、RLS、bage_ro_audit、n8n、Compose 独立门禁；OAR/EV 通过不自动放行其他技术条件。
- 不改变当前真实生产阻断状态；不创建真实 OAR/EV 审批记录。

*报告状态：PASS。两个授权证据缺口（scope 未校验、时间未检查未来/无时区）全部修复，自动化测试 90/90 通过，最终 CI Run `52119377382`（最终 HEAD `bebdb02`）全部 4 个 Job success，生产准入仍 BLOCKED（真实依据见 §十）。*
