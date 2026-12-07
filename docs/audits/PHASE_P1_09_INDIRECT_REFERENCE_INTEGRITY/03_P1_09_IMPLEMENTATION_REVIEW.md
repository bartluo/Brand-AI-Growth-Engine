# 03 · P1-09 实施审查

**授权基线：** `abd6fdf287a0fba0b0cb77a9327e87a8278f6927`
**代码提交：** `1064766c868cbaa6de392891ea02a26aab67acc8`
**提交信息：** `fix(security): enforce tenant integrity for indirect references`

---

## 1. 修改文件清单

| 文件 | 类型 | 变更 |
|---|---|---|
| `backend/app/routers/facts.py` | 业务修复 | `create_fact` 增加产品归属校验 |
| `backend/app/routers/knowledge.py` | 业务修复 | `upload_document` 增加产品归属校验（副作用之前） |
| `backend/app/routers/growth_m13.py` | 业务修复 | `api_generate_strategies` 增加诊断归属校验 |
| `backend/tests/test_p1_09_indirect_reference_integrity.py` | 新增测试 | T1-T23 攻击与回归用例 |

变更统计：4 files changed, 821 insertions(+), 5 deletions(-)。

## 2. 逐文件审查

### 2.1 `backend/app/routers/facts.py`（L48-L54）

- 仅在 `payload.product_id` 存在时读取 Product。
- Product 不存在保持 404（原语义）。
- `Product.brand_id != payload.brand_id` → `ValidationError`（422）。
- 校验位于 verified/source_url 规则（L55-L57）与 `BrandFact` 构造 / `commit`（L58-L62）之前。
- `product_id=None` 分支完全未改变。
- 未改变响应模型、201 状态码与 verified_at 写入逻辑。

### 2.2 `backend/app/routers/knowledge.py`（L17、L59-L66）

- 新增 `Product` 导入。
- 归属校验位于 `_check_brand()` 与 Brand 404 之后，`detect_doc_type()` 之前。
- 不读取文件内容，不查询同名旧文档，不创建目录，不写盘，不创建 `KnowledgeDocument`，不 commit，不入队。
- 未改变文件类型白名单、20MB 上限、同名版本归档、`source_uri`、`doc_version` 与入队参数。
- 拒绝路径不会触发“同名旧文档归档”副作用。

### 2.3 `backend/app/routers/growth_m13.py`（L13、L75-L84）

- 新增 `ValidationError` 导入。
- 函数增加 `db: Session = Depends(get_db)`，与同文件其他端点风格一致。
- `diagnosis_id` 存在时真实读取 `GrowthDiagnosis`：不存在 404，跨品牌 422。
- 校验位于 `run_diagnosis()` 与 `generate_strategies(persist=True)` 之前，因此拒绝时不会删除/重建品牌策略。
- `diagnosis_id=None` 分支保持原自动诊断流程；返回结构与策略算法未变。
- 未修改 `strategy_generator.py`、`diagnoser.py`。

## 3. 范围合规检查

| 约束 | 结论 |
|---|---|
| 未修改数据库模型 | 符合 |
| 未新增 / 修改 Alembic migration | 符合 |
| 未修改表结构 / 外键 | 符合 |
| 未修改 AuthContext / BrandAccessMiddleware / RBAC 通用逻辑 | 符合 |
| 未修改 `resource_guard.py` / API Key 授权 | 符合 |
| 未修改 Worker 通用逻辑 | 符合 |
| 未修改 `strategy_generator.py` / `diagnoser.py` | 符合 |
| 未修改前端 | 符合 |
| 未修改 P0/P1 历史测试与历史审计报告 | 符合 |
| 未修改 P1-05 风险登记表 | 符合 |
| 未启动 P1-10 / RLS | 符合 |

## 4. 提交前代码卫生

| 检查 | 结果 |
|---|---|
| `git diff --check` | 无空白错误（仅 Git 的 LF→CRLF 提示，不属于 diff 内容） |
| `git status --short`（提交前） | 仅 3 个授权路由 M + 1 个新增测试 `??` |
| `git diff --stat` | `facts.py +9/-2`、`growth_m13.py +13/-2`、`knowledge.py +10/-1` |
| 提交内容 | 4 files changed；无测试数据、临时日志、上传文件、密钥、本地环境文件 |

测试期间产生的 `.p1_09_*.log` / JUnit 文件已删除，未进入提交。

## 5. 语义保持审查

- 同品牌 Product 引用：T1 / T7 / T15 通过。
- 不关联 Product 的事实与文档：T4 / T10 通过。
- verified/source_url 规则：T6 通过。
- 自动诊断 + 策略生成：T19 通过。
- 同品牌历史诊断关联策略：T16 / T23 通过。
- 策略删除重建与输出结构：未修改相关代码；T16/T19 生成结果正常。
- API Key 品牌作用域、super_admin、org_admin：由 150 项历史安全回归覆盖。
