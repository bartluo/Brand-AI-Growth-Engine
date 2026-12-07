# 02 · P1-09 攻击与回归测试报告

**授权基线：** `abd6fdf287a0fba0b0cb77a9327e87a8278f6927`
**代码提交：** `1064766c868cbaa6de392891ea02a26aab67acc8`
**专项测试文件：** `backend/tests/test_p1_09_indirect_reference_integrity.py`

---

## 1. 测试环境与安全闸门

- 使用真实 FastAPI 应用（`TestClient(app)`）与真实隔离 PostgreSQL（`127.0.0.1`）。
- `settings.app_env != "production"` 且 `settings.is_production is False`；数据库主机必须是 `127.0.0.1` / `localhost`，否则模块级 fixture 直接拒绝执行。
- 身份 / 组织 / 品牌 / 产品 / 诊断统一使用 `p1a9` 前缀；模块结束按依赖顺序物理清理。
- 文件上传测试使用 pytest `tmp_path` 独立临时目录（`monkeypatch settings.upload_dir`），结束清理。
- 不 mock 品牌授权与产品归属校验。仅：
  - U2：monkeypatch `app.routers.knowledge.enqueue_document_processing` 统计入队次数；
  - U3：monkeypatch `app.routers.growth_m13.run_diagnosis` / `generate_strategies` 统计调用次数。

## 2. 修复前攻击复现（基线 `abd6fdf` + 测试文件，未改业务代码）

执行：`pytest tests/test_p1_09_indirect_reference_integrity.py -q`

结果：**9 passed, 14 failed**（漏洞在基线上真实存在，不是测试伪造）。

| 用例 | 修复前实际结果 | 说明 |
|---|---|---|
| T2 跨品牌 `product_id` 创建事实 | **201 Created** | 事实被写入，`brand_id=A`、`product_id=B 产品` |
| T5 跨品牌拒绝后无新事实 | **201 Created** | 攻击内容被写入事实表 |
| T6 verified/source_url 规则 | 跨品牌仍 **201** | 附带 `source_url` 可绕过（实际无归属校验） |
| T8 跨品牌 `product_id` 上传文档 | **202 Accepted** | 文档落库并返回 `source_uri`，产生磁盘文件 |
| T9 不存在 `product_id` 上传 | **500 / IntegrityError** | 直接触发 `knowledge_documents_product_id_fkey` 外键异常 |
| T11 跨品牌拒绝后无新文档 | **202** | `KnowledgeDocument` 新增 |
| T12 旧同名文档状态不变 | **202** | 同名旧文档被归档，`doc_version=2` |
| T13 拒绝后无磁盘文件 | **202** | 品牌目录与新文件被写入 |
| T14 拒绝后 Worker 入队为 0 | **202** | 入队被调用 |
| T17 跨品牌 `diagnosis_id` | **200 OK** | 策略按跨品牌诊断写入 |
| T18 不存在 `diagnosis_id` | **200 OK** | 未读取诊断，静默接受 |
| T20 拒绝时不调用 `run_diagnosis` | **200** | 诊断被调用 |
| T21 拒绝时不调用 `generate_strategies` | **200** | 策略生成被调用 |
| T22 拒绝时保留品牌 A 既有策略 | **200** | 既有策略被删除并重建 |

修复前即通过的 9 项：T1、T3、T4、T7、T10、T15、T16、T19、T23（同品牌 / 无产品 / 自动诊断等正向行为）。

## 3. 修复后专项测试结果

执行：`pytest tests/test_p1_09_indirect_reference_integrity.py -q`
结果：**23 passed**

| 用例 | 断言要点 | 结果 |
|---|---|---|
| T1 同品牌产品创建事实 | 201；DB 中 `brand_id` / `product_id` 一致 | PASS |
| T2 跨品牌产品创建事实 | 422；事实总数、品牌 A、品牌 B、受害产品引用均不变 | PASS |
| T3 不存在产品 | 404；事实总数不变 | PASS |
| T4 无产品创建事实 | 201；`product_id` 为 null | PASS |
| T5 跨品牌拒绝后无新事实 | 422；按攻击内容查询无记录 | PASS |
| T6 verified/source_url 规则 | 缺 source_url → 422；同品牌带来源 → 201；跨品牌带来源 → 422 | PASS |
| T7 同品牌产品上传 | 202；文档品牌/产品一致；入队 1 次 | PASS |
| T8 跨品牌产品上传 | 422；文档总数不变；无文件；入队 0 | PASS |
| T9 不存在产品上传 | 404；无文档/文件/入队 | PASS |
| T10 无产品上传 | 202；`product_id` 为 null；入队 1 次 | PASS |
| T11 拒绝后无新文档 | 422；总数与品牌 A/受害产品计数均不变 | PASS |
| T12 旧同名文档不被归档 | 422；旧文档仍为 `ready`；同名文档仍仅 1 条 | PASS |
| T13 拒绝后无磁盘文件 | 422；上传目录无任何新增条目 | PASS |
| T14 拒绝后入队 0 | 422；入队 spy 长度 0 | PASS |
| T15 合法上传仍入队 | 202；入队 1 次且 `brand_id` 正确 | PASS |
| T16 同品牌诊断生成策略 | 200；策略落库且属于品牌 A | PASS |
| T17 跨品牌诊断 | 422；品牌 A 策略快照不变；诊断/策略函数 0 调用 | PASS |
| T18 不存在诊断 | 404；策略快照不变；0 调用 | PASS |
| T19 不传 diagnosis_id | 200；自动诊断生成策略，`diagnosis_id` 为 null | PASS |
| T20 拒绝时不调用 run_diagnosis | 422；`run_diagnosis` 调用 0 | PASS |
| T21 拒绝时不调用 generate_strategies | 422；`generate_strategies` 调用 0 | PASS |
| T22 拒绝时保留既有策略 | 422；两条既有策略记录（id/diagnosis/category/title/priority）完全不变 | PASS |
| T23 同品牌策略关联指定诊断 | 200；所有策略 `diagnosis_id == 请求 diagnosis_id` | PASS |

## 4. 数据库 / 文件系统副作用验证

- U1：跨品牌拒绝后按品牌与全表计数比对，且按攻击内容精确查询无泄漏。
- U2：跨品牌拒绝后同时验证 `KnowledgeDocument` 计数、旧文档 `status`、上传目录条目、入队 spy。
- U3：跨品牌拒绝后验证策略快照（含策略 ID），并统计 `run_diagnosis` / `generate_strategies` 调用次数；同品牌拒绝场景下既有策略未被删除。
- 所有攻击用例均包含同品牌正向对照与受害品牌真实资源。

## 5. 历史安全回归

执行：

```text
pytest tests/test_p0_security_closure.py \
       tests/test_p1_tenant_isolation.py \
       tests/test_p1_04_content_strategy_isolation.py \
       tests/test_p1_06_content_generate_isolation.py \
       tests/test_p1_07_rbac_brand_membership_isolation.py \
       tests/security_audit/test_p1_05_attack_surface.py \
       tests/test_p1_08_growth_approval_tenant_isolation.py \
       tests/test_stage16_1_api_key_security.py \
       tests/test_stage16_1_1_bidirectional_auth.py -q
```

结果：**150 passed**。P0、P1、P1-04、P1-05 攻击面、P1-06、P1-07、P1-08、API Key、Stage 16.1.1 均未回归。

## 6. 业务回归

执行：

```text
pytest tests/test_growth_priority.py \
       tests/test_growth_orchestrator.py \
       tests/test_m13_growth.py \
       tests/test_fact_api.py \
       tests/test_chunker.py \
       tests/test_embedding.py \
       tests/test_m12_fact_granular.py -q
```

结果：**42 passed**。

## 7. 全量测试与 collection

| 命令 | 结果 |
|---|---|
| `pytest`（全量，含新增 23 项） | **386 passed, 0 failed, 0 error, 0 skipped, 32 warnings in 146.08s** |
| `pytest --collect-only -q` | **386 tests collected in 0.91s，0 collection error** |

JUnit 复核：`tests=386, failures=0, errors=0, skipped=0`。

warnings 为仓库既有类别（SQLAlchemy `SADeprecationWarning`、`datetime.utcnow()` DeprecationWarning、jieba `SyntaxWarning`），本阶段未新增或放宽任何测试配置、断言或跳过标记。
