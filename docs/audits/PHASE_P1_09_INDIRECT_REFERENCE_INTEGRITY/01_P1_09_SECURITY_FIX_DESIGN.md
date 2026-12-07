# 01 · P1-09 安全修复设计

**任务编号：** `PHASE-P1-09-INDIRECT-REFERENCE-INTEGRITY-001`
**授权基线：** `abd6fdf287a0fba0b0cb77a9327e87a8278f6927`
**代码提交：** `1064766c868cbaa6de392891ea02a26aab67acc8`
**阶段范围：** P1-05 风险登记中的 U1 / U2 / U3（第三批低优先级间接引用完整性）

---

## 1. 风险确认

| 编号 | 端点 | 现状缺陷 | 安全后果 |
|---|---|---|---|
| P1-05-U1 | `POST /api/v1/facts` | 仅校验 Brand 与 Product 是否存在，未校验 `Product.brand_id == payload.brand_id` | 品牌 A 的事实可引用品牌 B 的产品 |
| P1-05-U2 | `POST /api/v1/knowledge/documents` | 仅做上传品牌授权，未校验 `Product.brand_id == brand_id` | 品牌 A 的知识文档可引用品牌 B 的产品，且会先产生文件 / 归档 / 入队副作用 |
| P1-05-U3 | `POST /api/v1/growth/strategies/generate` | 未读取 `diagnosis_id` 对应 `GrowthDiagnosis`，只依赖 UUID 合法 | 品牌 A 的策略可跨品牌绑定品牌 B 的诊断；`_persist()` 会先删除品牌 A 全部策略 |

三项风险均属于「间接引用完整性」问题：主体 `brand_id` 合法，但被引用的次级资源属于其他品牌。

## 2. 修复原则

1. 只修改三个授权路由文件；不修改模型、迁移、AuthContext、中间件、RBAC 通用逻辑、`resource_guard.py`、Worker、`strategy_generator.py`、`diagnoser.py`、前端。
2. 归属校验必须在任何业务写入与外部副作用之前完成。
3. 不存在 → 404；存在但品牌不一致 → 422。
4. 不使用数据库外键异常代替归属校验；不采信客户端传入的自然匹配。
5. 保持既有同品牌行为、`product_id=None` 行为、verified/source_url 规则、文件类型 / 20MB / 版本管理 / 入队协议、自动诊断与策略生成语义。

## 3. 修复设计

### 3.1 U1：`facts.create_fact`

**文件：** `backend/app/routers/facts.py` **L48-L54**

```text
if payload.product_id:
    product = db.get(Product, payload.product_id)
    if not product:                       -> 404（保持不变）
    if product.brand_id != payload.brand_id: -> 422
```

- Brand 不存在：保持 L46-L47 的 404。
- `product_id=None`：不进入校验分支，行为不变。
- 校验位于 verified/source_url 规则与 `BrandFact` 构造、`db.commit()` 之前。
- verified/source_url 既有规则保持不变。

### 3.2 U2：`knowledge.upload_document`

**文件：** `backend/app/routers/knowledge.py` **L17（导入 Product）**、**L59-L66**

```text
if product_id is not None:
    product = db.get(Product, product_id)
    if product is None:                -> 404
    if product.brand_id != brand_id:   -> 422
```

- 位置在 `_check_brand()` 与 Brand 存在性检查之后、`detect_doc_type()` / 同名旧文档查询与归档 / `brand_dir.mkdir()` / `file.read()` / `write_bytes()` / `KnowledgeDocument` 创建 / `db.commit()` / `enqueue_document_processing()` 之前。
- 跨品牌拒绝不产生目录、文件、文档记录、旧文档状态变更或入队调用。
- 保留 P0-04 的上传品牌授权语义，不通过 Worker 事后拒绝。

### 3.3 U3：`growth_m13.api_generate_strategies`

**文件：** `backend/app/routers/growth_m13.py` **L13（导入 ValidationError）**、**L75-L84**

```text
if diagnosis_id is not None:
    diagnosis = db.get(GrowthDiagnosis, diagnosis_id)
    if diagnosis is None:                -> 404
    if diagnosis.brand_id != brand_id:   -> 422
```

- 复用现有 `db: Session = Depends(get_db)` 依赖注入风格，不引入新的连接管理。
- 校验先于 `run_diagnosis()`、`generate_strategies()`（其内部 `_persist()` 会删除并重建该品牌策略）。
- 不修改策略算法、模板、优先级、输出结构，也不修改 `strategy_generator.py` / `diagnoser.py`。

## 4. 副作用顺序保证

| 风险 | 拒绝发生时，以下动作均不得发生 |
|---|---|
| U1 | `BrandFact` 构造、`db.add()`、`db.commit()` |
| U2 | 文件读取、旧文档归档、品牌目录创建、文件写盘、文档创建、数据库提交、Worker 入队 |
| U3 | 诊断计算、策略生成、删除既有策略、写入新策略 |

## 5. 非目标（本阶段明确不做）

- 不处理 U4-U11，不启动 P1-10。
- 不启动 RLS，不做全系统租户隔离重构。
- 不修改数据库模型、Alembic migration、外键、API Key 授权机制、Worker 通用逻辑。
- 不修改 P0/P1 历史测试与历史审计报告。
