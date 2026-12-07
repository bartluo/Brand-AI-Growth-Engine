# Phase 2.15.3 — Baseline Audit（Git 基线与授权边界审计）

**阶段名称**：Dynamic Node Integrity & Strict Tree Parser Verification
**审计日期**：2026-12-07
**审计性质**：只读基线核对，未执行任何写操作 / commit / push / 分支切换

---

## 1. Git 九字段状态（执行前实测）

| 字段 | 实测值 |
|---|---|
| BASELINE_HEAD | `614a843007e2d4466aca0e59fcd2edfee1e80d34` |
| LOCAL_HEAD（执行前） | `614a843007e2d4466aca0e59fcd2edfee1e80d34` |
| REMOTE_MASTER | `git@github.com:bartluo/Brand-AI-Growth-Engine.git`（origin，master） |
| TARGET_BRANCH | master |
| WORKTREE_STATUS（执行前） | clean |
| WORKTREE_STATUS（本轮结束时） | 2 files modified（仅授权文件） |
| COMMIT_STATUS | NOT_COMMITTED（禁止 commit，等待工程负责人审查） |
| PUSH_STATUS | NOT_PUSHED（禁止 push） |
| AUDIT_TIMESTAMP | 2026-12-07（Asia/Shanghai） |

HEAD 提交元数据：
```
commit  = 614a843007e2d4466aca0e59fcd2edfee1e80d34
author  = bartluo
email   = 60322672+bartluo@users.noreply.github.com
date    = Thu Dec 3 13:04:20 2026 +0800
subject = docs(stage17): add Phase 2.15.2 parser structural validation evidence set
```

## 2. 本轮实际改动文件清单（授权范围内）

| # | 文件 | 类型 | diff（git diff --numstat） | SHA256（本轮结束时） |
|---|---|---|---|---|
| 1 | `generate_pairs.py` | 治理脚本（授权） | +691 / -514（总行数 1042） | `CAB18F446D1656E40C92F5122785C345C2BF784AB4A5A36B8D671F1215C06B48` |
| 2 | `test_generate_pairs.py` | 治理测试（授权） | +875 / -135（总行数 1049） | `05BB0DEE7572CC07495DEE4006A3FD0A6624258AB47E878BA2317414918AADD4` |

权威源 Register 未修改：
| 文件 | SHA256 |
|---|---|
| `STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md` | `C64D2ABC30CFB0844507097058D29917087F8B7AE1EC9189A5A7358D0F95E375` |

`git status --porcelain` 实测输出仅两行：
```
 M generate_pairs.py
 M test_generate_pairs.py
```
无 backend/、数据库、路由、中间件、前端、生产配置、Register 权威源的任何改动。临时诊断脚本均创建于系统 TEMP 目录并在验证后永久删除，未污染工作区。

## 3. 授权边界遵守声明

| 约束 | 遵守情况 |
|---|---|
| 仅允许修改两个治理脚本 | ✅ 工作区仅两个授权文件 modified |
| 禁止修改 backend/ 与业务实现 | ✅ 7 个 backend 文件仅只读复核（见专项审计，附 SHA256） |
| 禁止 git reset --hard / clean / 切分支 / commit / push | ✅ 全程未执行任何危险 Git 写操作 |
| 仅允许执行两个治理命令 | ✅ 仅运行 `python generate_pairs.py` 与 `python -m pytest -q test_generate_pairs.py`，未运行后端业务测试 / Migration / 生产操作 |
| 基线不一致必须停止 | ✅ HEAD 全程保持 `614a843`，未发生漂移 |

## 4. 固定治理状态（本阶段不得改变）

```
IMPLEMENTATION_AUTHORIZATION          = NOT_AUTHORIZED
RBAC_D7_SCOPE                         = AMBIGUOUS_PENDING_CONFIRMATION
D7_BUSINESS_DECISION                  = NOT_SIGNED
ORGANIZATION_ALL_SECURITY_STATUS      = NOT_PROVEN
I2_FAIL_CLOSED_STATUS                 = NOT_ENFORCED
BUSINESS_TEST_EXECUTED                = NO
GOVERNANCE_SCRIPT_TEST_EXECUTED       = YES
GOVERNANCE_SCRIPT_TEST_PASSED         = YES（70/70）
```

## 5. 基线审计结论

```
BASELINE_AUDIT = PASS
```
Git 基线真实、可追溯；改动严格限定在授权的两个治理文件；权威源与业务源码零改动。
