# P1-10E 最终验收

## 1. 阶段信息

| 项 | 值 |
| --- | --- |
| 任务编号 | `PHASE-P1-10E-API-KEY-BRAND-OWNERSHIP-CLOSURE-001` |
| 授权基线 | `dad1c8bbc4099c6c663b911e304309f6137bc2b1` |
| 代码提交 | `6e2faeff3099fee0795255fbea17b08c68ac2056` |
| 报告提交 | 自引用限制：报告提交 SHA 无法写入自身内容，由最终执行报告与 GitHub Actions 记录提供 |
| 分支 | `master` |
| 代码提交 CI Run ID | `48569262816` |
| 代码提交 CI head_sha | `6e2faeff3099fee0795255fbea17b08c68ac2056` |
| 报告提交 CI Run ID | 报告推送后生成，由最终执行报告与 GitHub Actions 记录提供（不伪造自引用 SHA） |

## 2. 修改文件清单

```text
backend/app/routers/brands.py
backend/app/routers/api_keys.py
backend/tests/test_p1_10e_api_key_brand_ownership.py
backend/tests/test_fact_api.py   # 必要性测试适配，详见 03 报告
```

## 3. 验收门槛逐项核对

| 验收条件 | 证据 | 状态 |
| --- | --- | --- |
| T1-T15 全部通过 | 专项测试 15 passed | PASS |
| 原始 API Key 孤儿品牌路径被真实测试证明关闭 | T1：403，无新增 Brand；修复前为 201 + `org_id=null` | PASS |
| 非 super_admin JWT 不创建无组织品牌 | T3：无 `UserOrgMember` → 403 | PASS |
| 多组织用户不被随机分配 | T4：连续 3 次均 403 | PASS |
| brand_manager 无法铸造 org_admin Key | T6：403，无新 Key | PASS |
| API Key 不能提升自身角色 | T9：403，无新 Key | PASS |
| API Key 不能扩大品牌范围 | T10：403，无新 Key | PASS |
| API Key 不能创建 organization_all | T11：403，无新 Key | PASS |
| 合法 JWT 品牌创建兼容 | T2：201，组织归属与创建者授权正确 | PASS |
| super_admin 品牌创建兼容 | T5：201，`org_id=null` 保持既有语义 | PASS |
| API Key 认证/撤销/过期/品牌范围无回归 | T14 + 既有 API Key 测试 71 passed | PASS |
| 拒绝无副作用 | T13：ApiKey 总数不变，无半成品/明文泄漏 | PASS |
| 历史孤儿品牌只读盘点 | 142 条，全部 active，team_linked=0，未修改 | PASS |
| 全量后端测试 | 416 passed, 38 warnings, 170.09s | PASS |
| pytest collection | 416 tests collected, 0 errors | PASS |
| 未删除/跳过/xfail/降低断言 | 仅适配 `test_fact_api.py` helper 为真实 JWT，断言保留 | PASS |
| `git diff --check` | 通过 | PASS |
| 无授权范围外业务文件修改 | 仅 2 个业务路由 + 2 个测试文件 | PASS |
| 代码提交 CI 三 Job | Backend Tests / Database Migrations / Frontend Checks 全部 success | PASS |
| 报告提交 CI 三 Job | 报告推送后等待并核实 | 待报告 CI 完成 |

## 4. 代码提交 CI 证据

GitHub Actions Run：`48569262816`

| Job | 结论 |
| --- | --- |
| Backend Tests (pytest) | success |
| Database Migrations (Alembic + pgvector) | success |
| Frontend Checks (tsc + Next build) | success |

`head_sha`：`6e2faeff3099fee0795255fbea17b08c68ac2056`，与代码提交 SHA 完全一致。

## 5. 测试数字汇总

| 测试集合 | 结果 |
| --- | --- |
| P1-10E 专项（T1-T15） | 15 passed |
| API Key 既有 + Stage 16.1 + P1-10A | 71 passed |
| P0/P1 历史安全回归 | 145 passed |
| 完整后端测试 | 416 passed, 38 warnings, 0 failed, 0 skipped |
| pytest collection | 416 collected, 0 errors |

## 6. 历史孤儿品牌只读盘点

```json
{
  "orphan_total": 142,
  "by_team_and_status": [
    {"team_id": null, "status": "active", "count": 142}
  ],
  "team_linked": 0,
  "team_resolvable_org": 0
}
```

- 未回填 `org_id`；
- 未删除历史品牌；
- 未修改任何历史记录；
- 修复后历史孤儿品牌不能作为新品牌创建的降级成功路径，也不能被 API Key/无组织 JWT 复制。

## 7. 风险状态

### 本阶段已关闭

- **U10**：API Key 创建品牌产生 `Brand.org_id=NULL` 的归属缺陷。
- **U10 直接关联**：品牌级 `brand_manager` 铸造 `org_admin` API Key 的角色委派越权路径。

### 仍未完成（本阶段未处理）

- **U6**：Agent 工具层按 ID 查库缺少品牌校验。
- **U7**：`competitors._check_brand` 跳过 API Key 的防御纵深。
- **U8**：`POST /content/m12/fact-verify` 桩接口产品决策。
- **U9**：内部复测资源归属。
- **U11**：其他 P1-10 前置审计登记风险。

### 尚未启动

- **RLS**（行级安全）未启动。
- **P1-10F**（Worker API Key 身份与异步任务治理）未启动。
- **P1-10B / P1-10C / P1-10D / P1-10G** 未启动。

不得宣称整个系统租户隔离已经完成。

## 8. 残余风险

1. 多组织 JWT 目前无显式组织选择 API；本阶段按决策 fail-closed（403）。若产品需要多组织创建品牌，应作为独立设计变更授权。
2. 历史 `Brand.org_id IS NULL` 数据（142 条）保持原状，仅可读盘点；后续清理/归属迁移需单独授权。
3. `test_fact_api.py` 的 helper 已改为真实 JWT 创建品牌，测试运行会在开发库产生少量 `factapi_` 前缀数据；本阶段执行后已物理清理，不在 Git 中留下产物。
4. 本阶段只覆盖品牌创建归属与 API Key 委派边界，不构成完整租户隔离结论。

## 9. 停止条件

P1-10E 完成后立即停止，不进入 P1-10F、P1-10B、P1-10C、P1-10D、P1-10G 或 RLS。
