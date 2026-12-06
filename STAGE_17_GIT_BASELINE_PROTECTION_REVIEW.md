# STAGE 17 — Git 基线保护审查报告（GIT_BASELINE_PROTECTION_REVIEW）

> 性质：只读审查 + 规划。本报告生成过程中未执行任何 Git 写操作、未修改/删除任何代码或配置。
> 审查日期：2026-12-01（Asia/Shanghai）
> 范围：master 分支工作区现状、未提交内容归属、验收基线建立方式。
> 结论：**有条件可安全建立基线**，前置条件见第 7 节。未经负责人批准不得执行 add/commit/tag。

---

## 1. 工作区现状（实测，只读）

| 检查项 | 实测结果 |
|---|---|
| 当前分支 | `master` |
| 实际 HEAD | **`38eb568`**（提交信息：阶段 9 全系统联调与生产部署相关） |
| 指令给定 HEAD | `b02111b` —— `git cat-file -t b02111b` 返回 `fatal: Not a valid object name`，**本仓库不存在该对象** |
| 暂存区 | `git diff --cached --stat` 为空，无任何已 staged 改动 |
| 已跟踪改动 | 49 个文件（48 修改 + 1 删除），约 +1506 / −403 |
| 未跟踪 | 约 120 项（Stage16/17 文档、auth/security 新模块、迁移 0007–0013、测试、脚本、构建产物等） |
| 最近提交 | 38eb568(阶段9) → 83b9ec3(阶段8) → f7be439(阶段7) → 9ab15d0(阶段6) → bf908c6(阶段5) |

### 1.1 关键偏差（需负责人确认）

- 指令所述 HEAD `b02111b` 在本仓库不存在，实际 HEAD 为 `38eb568`。
- Stage 16.1.1 验收的全部工作（auth/rbac 重构、迁移 0007–0013、184 项测试）**尚未提交**，当前"工作树"才是事实基线；Git 历史最后提交停在阶段 9。
- 因此基线标签只能打在"把当前工作树按归属拆分提交后"的新 commit 上，无法打在 b02111b。

---

## 2. 文件归属分类（结合 diff 内容 / 调用关系，非仅凭文件名）

### A 类 — Stage 16.1.1 已验收的必要代码（必须进基线）

- 已跟踪修改（后端）：`backend/app/main.py`、`backend/app/core/config.py`、`backend/app/core/exceptions.py`、16 个 router、models（brand/content/growth/__init__）、adapters、growth 模块等。
- 已跟踪修改（前端）：`frontend/next.config.mjs`、约 15 个页面、`frontend/src/lib/api.ts`、layout/globals 等。
- 已跟踪修改（配置）：`.env.example`、`docker-compose.prod.yml`。
- 删除项：`backend/app/core/security.py` —— 已被未跟踪的 `backend/app/auth/` 包取代（jwt.py / password.py / middleware.py / dependencies.py / resolver.py / resource_guard.py / context.py / api_key_service.py）。
  - **删除与新增必须同批提交，否则 import 断裂、应用无法启动。**
- 未跟踪新增（后端）：整个 `backend/app/auth/`、`backend/app/security/`、`backend/app/core/{audit,rate_limit,security_headers}.py`、routers（auth/rbac/api_keys/audit_logs/commercial/content_strategy/growth_m13）、models（api_key/rbac/billing/content_strategy/growth_strategy）、迁移 0007–0013、content_factory、growth 新模块、commercial、adapters 新文件。
- 未跟踪新增（前端）：login/register/audit-logs 页、`frontend/src/middleware.ts`、`frontend/src/lib/auth.ts`、side-nav 等。

### B 类 — Stage 16.1.1 测试及验证脚本（进基线）

- 未跟踪测试：`backend/tests/conftest.py`、test_m12_*、test_m13_*、test_m14_*、test_provider_stability、6 个 test_stage16_1*、test_stage16_1_1_bidirectional_auth（合计构成 184 用例）。
- 已跟踪修改：`backend/tests/test_growth_priority.py`（断言由 12 工具增强到 17，属断言增强而非弱化）。
- `backend/scripts/` 需拆分：
  - 可进：可复用扫描器（scan_endpoint_permissions、export_endpoint_guard_matrix、audit_routes 等）。
  - 不应进：`_*.py / _*.json / _*.log / _*.xml` 临时证据；`verify_security_e.py`（**含硬编码脱敏静态 key `bage_cD…Dis`**，入库即泄露）。

### C 类 — 验收报告及归档文档（建议进基线，单独 commit）

- 根目录 `STAGE16_*.md`（约 44 份）、`STAGE_16_1_1_FORMAL_CLOSURE_REPORT.md`、SECURITY.md、MONITORING.md、BILLING_ARCHITECTURE.md、BACKUP_AND_RECOVERY.md、docs/阶段10*、DEPLOYMENT.md、OPERATIONS.md 修改。
- 不进：`STAGE_17_*` 规划文档（属下一阶段，非 16.1.1 验收物）。

### D 类 — Stage 17 已有文件（不进 16.1.1 基线，单独提交）

- `STAGE_17_CURRENT_STATE_DISCOVERY_REPORT.md`、`STAGE_17_ROADMAP.md`、本批 5 份 Wave1 设计审查文档。

### E 类 — 无法确定归属 / 不应进基线

- `frontend/tsconfig.tsbuildinfo`：构建产物，未跟踪且**未被 .gitignore 忽略**，应加入忽略而非提交。
- `.trae-html-share-packages/`、`stage14-full-inspection/`：大体积静态产物/分享包（含 echarts.min.js 等）。
- `backups/restore_test.sql`：数据转储，可能含真实数据，**严禁入库**。
- `scripts/backup_pg.sh`、`restore_pg.sh`：运维脚本，单独评估。
- 根 `.env`、`frontend/.env.local`：已被 `.gitignore`（第 19 行附近）忽略，含真实密钥，**必须保持忽略、确认不会被提交**。

---

## 3. 修改文件清单（已跟踪，摘要）

- 后端：main / config / exceptions / 16 router / 多 models / adapters / growth。
- 前端：next.config / 15 页面 / lib/api.ts / layout / globals。
- 配置：.env.example、docker-compose.prod.yml。
- 删除：core/security.py。
- 测试：test_growth_priority.py（断言增强）。
> 完整逐文件清单以 `git diff --name-only` 与 `git status --short` 实测输出为准（本报告不复制 120 行全量清单）。

## 4. 未跟踪文件清单（摘要分组）

- 后端新代码：auth/、security/、core 新中间件、新 router、新 model、迁移 0007–0013。
- 后端测试：conftest 与 stage16/m12/m13/m14 系列。
- 文档：STAGE16_*、STAGE17_*、SECURITY/OPS 类。
- 脚本/证据：backend/scripts/（含临时 `_*` 与含 key 的 verify_security_e.py）。
- 构建/杂项：tsconfig.tsbuildinfo、backups/、分享包、stage14 产物。

## 5. 必须进入 / 不应进入验收基线

- **必须进入**：A 类全部（含 security.py 删除与 auth/ 新增同批）、迁移 0007–0013、B 类测试、C 类验收文档。
- **不应进入**：含密钥的 `.env*` 与 verify_security_e.py、临时 `_*` 证据、构建产物 tsbuildinfo、数据转储 backups/、分享/巡检大体积静态包、D 类 Stage17 规划。

## 6. 推荐安全提交顺序（待批准后执行）

1. 先补 `.gitignore`：加入 `*.tsbuildinfo`、`backups/`、`stage14-full-inspection/`、`.trae-html-share-packages/`、`backend/scripts/_*`（此改动本身需单独批准）。
2. commit ①：后端 A 类代码 + security.py 删除 + auth/security 新增（同批，保证可运行）。
3. commit ②：迁移 0007–0013。
4. commit ③：B 类测试（提交前确认本地 184/184 全绿）。
5. commit ④：前端 A 类。
6. commit ⑤：C 类验收文档。
7. commit ⑥：D 类 Stage17 规划。
8. E 类不提交。

## 7. 标签建立方式与建标签前强制验证

- 标签：建议 annotated tag `STAGE_16_1_1_ACCEPTED_BASELINE`，打在上述提交完成后的 commit。
- 建标签前必须在干净检出上重新验证：
  1. `python -m pytest` = 184 passed / 0 failed / 0 error / 0 skipped；
  2. `alembic heads` 与 `alembic current` 均为 0013、单头无分叉；
  3. 前端 `npx tsc --noEmit` 退出 0、`npm run build` 成功；
  4. `git status` 确认无密钥文件、无构建产物被纳入；
  5. `git grep` 确认跟踪文件无 `bage_` 明文密钥。
- **当前未经批准，不执行任何 add / commit / tag。**

## 8. 待负责人确认

1. 接受"实际 HEAD=38eb568、b02111b 不存在"，以工作树提交后建立基线标签。
2. 是否授权补 .gitignore。
3. scripts 目录的纳入/排除边界（尤其 verify_security_e.py）。
