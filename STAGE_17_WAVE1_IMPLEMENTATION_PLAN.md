# STAGE 17 — Wave 1 实施计划（T1 / T2 / T3）

> 性质：规划汇总。本计划仅整理已完成的只读设计审查结论，未修改任何代码/配置/Git/数据库，未轮换密钥。
> 审查日期：2026-12-01
> 配套文档：STAGE_17_GIT_BASELINE_PROTECTION_REVIEW.md、STAGE_17_T2_CI_DESIGN_REVIEW.md、STAGE_17_T1_SECRET_GOVERNANCE_DESIGN_REVIEW.md、STAGE_17_T3_REPORT_EXPORT_AUTH_DESIGN_REVIEW.md

---

## 1. Git 基线是否可以安全建立

**有条件可以。** 两个前置：

1. 负责人确认 HEAD 偏差——实际 HEAD 为 `38eb568`，指令中的 `b02111b` 在本仓库不存在；Stage 16.1.1 全部成果尚未提交，需按归属拆分提交后再打标签。
2. 先补 `.gitignore`（排除 tsbuildinfo、backups/、分享包、`backend/scripts/_*`），并确认 `.env*` 保持忽略、含密钥的 verify_security_e.py 不入库。

建 tag 前在干净检出重跑：pytest 184/0/0/0、alembic heads=current=0013、tsc 0 错、build 成功、git grep 无明文密钥。未批准前不做任何 Git 写操作。

## 2. T1 / T2 / T3 实施优先级

| 顺序 | 任务 | 优先级 | 理由 |
|---|---|---|---|
| 1 | T2 CI 流水线 | 最高（先行） | 零产品风险、不碰密钥与认证，先建门禁守护 184 基线 |
| 2 | T1 密钥与默认凭据治理 | 高（P1 安全） | 浏览器静态密钥与登录预填是最直接暴露面 |
| 3 | T3 报告导出鉴权 | 高 | strict 下功能实际不可用、默认配置下失防，但改动局部、风险低 |

## 3. 每项任务技术方案（摘要）

- **T2**：GitHub Actions 双 Job——pgvector 服务容器跑 alembic + pytest；Node 20 跑 tsc/build；无需 Secrets。
- **T1**：前端移除静态密钥与 X-API-Key 兜底、清空登录预填；后端契约不变；密钥轮换单独授权。
- **T3**：apiFetch + Blob 下载替代硬编码裸 `<a>`，零后端改动、零契约变更、零新权限。

## 4. 每项任务风险等级

| 任务 | 风险 | 主要风险点 |
|---|---|---|
| T2 | 低 | playwright/redis 是否需要待核实；仅新增 workflow |
| T1 | 中 | 下架密钥后未登录页面可能 401（排查认为无此页面）；密钥轮换不可逆 |
| T3 | 低–中 | 与 T1 共改 api.ts 易冲突；错误体被当文件下载 |

## 5. 任务之间依赖关系

- T2 无依赖，可独立最先。
- T1 与 T3 都修改 `frontend/src/lib/api.ts` → **必须串行或同批合并**，建议 T1 先、T3 紧随。
- 密钥轮换依赖 T1-A 下架并部署完成。
- Git 基线标签应在 Wave1 代码提交前先固化 16.1.1，避免新旧成果混杂。

## 6. 需要负责人确认的事项

1. 确认以当前工作树提交后建立 `STAGE_16_1_1_ACCEPTED_BASELINE`，放弃不存在的 b02111b。
2. 是否授权补 `.gitignore`（buildinfo / backups / 分享包 / `_*` 脚本）。
3. T1 是否采纳"前端彻底移除静态密钥、仅 JWT"；生产是否需要注册开关（另立审查）。
4. 是否授权对静态密钥 `bage_cD…Dis` 制定并择机轮换；该密钥是否曾随前端部署对外暴露（需查部署 bundle）。
5. T3 是否仅做前端方案 A；端点层纵深防御校验是否单列。
6. CI 目标平台确认是 GitHub Actions（仓库是否托管 GitHub 当前无远端信息，待核实）。

## 7. 推荐实施顺序（Wave 划分）

- **Wave 0（授权后）**：Git 基线固化（补 .gitignore → 分类提交 → 干净检出验证 → 打 annotated tag）。
- **Wave 1a**：T2 CI 落地并确认全绿。
- **Wave 1b**：T1 密钥/默认凭据下架。
- **Wave 1c**：T3 报告导出 Blob 改造。
- **独立授权项**：静态密钥轮换。

每个 Wave 完成后按 Stage 17 规则交付 A–F 六类报告（功能报告 / 文件变更清单 / 数据库报告 / 测试报告 / 安全报告 / 验收结论），并真实执行 `python -m pytest`（须保持 184 全绿）、`npx tsc --noEmit`、`npm run build`；结论仅允许 PASS / PASS WITH NOT IMPLEMENTED / FAIL。

---

**当前状态：设计审查与规划已完成，未开始任何编码。等待项目负责人逐项批准后方可进入实施。**

`STAGE 17 WAVE 1 DESIGN REVIEW COMPLETED — WAITING FOR OWNER APPROVAL`
