# P1-10D Topic 资源归属分析

**审计基线 HEAD：** `41b295efe11152c1486ca297e3140b3248dc6240`　**性质：** 只读审计

---

## 1. 数据模型事实

| 模型 | 文件:行 | 品牌归属字段 | 约束 |
|---|---|---|---|
| `ContentTopic` | `app/models/content.py:14-49` | `brand_id`（L20-22） | `NOT NULL`，FK → `brands.id`，`ondelete=RESTRICT` |
| `ContentAsset` | `app/models/content.py:52-93` | `brand_id`（L58-60） | `NOT NULL`，FK → `brands.id`，`ondelete=RESTRICT` |
| `ContentAsset` | 同上 | `topic_id`（L61-63） | **nullable**，FK → `content_topics.id`，`ondelete=SET NULL` |
| `ContentVersion` | `app/models/content.py:96-…` | 无 `brand_id` | 仅 `asset_id`（L102-104），品牌由父资产推导 |

推论：

- 资产与选题之间**没有数据库级"同品牌"约束**，只能靠应用层保证。
- `ContentVersion` 无品牌字段，越权写入只能通过 `asset_id` 间接归因。
- `ContentTopic.brand_id` 是权威归属，可作为资源级校验的可信来源。

---

## 2. `t_content_generate` 逐项核查（任务书 §4.2）

| # | 问题 | 结论 | 代码证据 |
|---|---|---|---|
| 1 | 是否通过 `topic_id` 查询真实 `ContentTopic`？ | 是 | `tools.py:202` `db.get(ContentTopic, uuid.UUID(payload["topic_id"]))` |
| 2 | 是否读取 `topic.brand_id`？ | 是（用于写资产） | `tools.py:206` `brand_id=topic.brand_id` |
| 3 | 是否验证 `topic.brand_id == payload.brand_id`？ | **否** | 函数体内无 `payload["brand_id"]` 引用 |
| 4 | 不一致时是否拒绝？ | **否**（无该分支） | 同上 |
| 5 | 能否用 Brand A 的 `payload.brand_id` 搭配 Brand A2 的 `topic_id`？ | **能**（工具层无拒绝） | `tools.py:200-216` |
| 6 | 能否用 Brand A 的 API Key 生成 Brand A2 的内容？ | 取决于调用路径：HTTP 路由**不能**（已修复）；工具层**无校验**，一旦被调用即可 | `content.py:93` vs `tools.py:200-216` |
| 7 | 是否存在 Topic 查询后、生成前归属校验缺失的路径？ | **存在**：Topic 读取 → 资产创建 → 生成，全程无归属校验 | `tools.py:202-215` |
| 8 | 是否在任何写入之前完成授权？ | **否**，没有任何授权步骤 | `tools.py:205` 首次写入前无守卫 |
| 9 | 是否有其他关联资源绕过 Topic 品牌归属？ | `product_id` 直接取自 `topic.product_id`，未做跨品牌校验；`topic.product_id` 本身由 DB 保证属于某产品，但产品是否属于同品牌无约束校验 | `tools.py:207` |
| 10 | 是否有通过 `product_id`/`asset_id` 间接读取其他品牌数据的路径？ | `build_generation_context` 以 `asset.brand_id` 为作用域检索（`pipeline.py:69-74`），因此不会读取其他品牌知识库；但若 `asset.brand_id` 与调用方品牌不一致，即形成"用他人品牌上下文生成"的越权 | `pipeline.py:69-74`、`app/content_factory/context.py` |

---

## 3. 生成流程与副作用顺序

```
t_content_generate(payload)                                   tools.py:200
├─ db.get(ContentTopic, uuid.UUID(payload["topic_id"]))       L202   读（无品牌过滤）
├─ if not topic: return _fail("选题不存在")                    L203-204
├─ ContentAsset(brand_id=topic.brand_id, topic_id=topic.id,
│               product_id=topic.product_id, …)               L205-213  DB 写入（未 commit）
├─ db.add(asset); db.commit()                                  L214-215  DB 提交 ①
└─ asyncio.run(generate_asset_for_topic(asset_id))            L216
     └─ pipeline.generate_asset_for_topic                      pipeline.py:56
        ├─ db.get(ContentAsset, asset_id)                      L58-60
        ├─ build_generation_context(brand_id=asset.brand_id…)  L69-74   外部 embedding + 品牌作用域检索
        ├─ status="generating" + commit                        L76-83   DB 提交 ②
        ├─ generate_content(...)                               L85      外部 LLM 调用（计费）
        ├─ 回写 body/quality/fact_check + commit               L97-108  DB 提交 ③
        └─ _snapshot(...) 插入 ContentVersion                  L109     DB 提交 ④
```

**副作用时间线：**

| 阶段 | 数据库 | 外部调用 | 授权检查 |
|---|---|---|---|
| 读取 Topic | 无写入 | 无 | **无** |
| 创建资产（①） | 新增 `ContentAsset` | 无 | **无** |
| 构建上下文 | 无 | embedding 服务 | **无** |
| 生成（②③④） | 更新资产 + 新增 `ContentVersion` | LLM 服务 | **无** |

结论：**不存在"拒绝发生在写入之前"的路径**，因为工具内没有任何拒绝分支（除 Topic 不存在）。
这与 P1-10B 已加固的三个工具形成明确反差：后者的 `_verify_resource_brand`
位于所有业务调用之前（`tools.py:104-117`）。

---

## 4. 与 HTTP 路由的正确实现对比

`POST /api/v1/content/assets/generate`（`app/routers/content.py:84-122`，成功响应 **202**）：

```python
@router.post("/assets/generate", response_model=AssetOut, status_code=202,   # content.py:84
             dependencies=[Depends(require_permission("content.edit"))])      # content.py:85
async def generate_asset(payload: GenerateFromTopic, db=..., ctx: AuthContext = Depends(get_auth_context)):
    topic = db.get(ContentTopic, payload.topic_id)                            # content.py:88
    if not topic: raise NotFoundError(...)                                    # content.py:89-90  → 404
    assert_brand_access(ctx, topic.brand_id, "POST /content/assets/generate") # content.py:93  ← 端点级品牌断言
    existing = ... .status.in_(["draft", "reviewing", "approved"])            # content.py:94-99
    if existing: raise ConflictError(...)                                     # content.py:100-101 → 409
    asset = ContentAsset(brand_id=topic.brand_id, ..., generation_meta={"status": "queued"})
    topic.status = "generating"                                               # content.py:119-120
    await enqueue_content_generation(str(asset.id), brand_id=asset.brand_id, ctx=ctx)  # content.py:121
```

该路由已具备四要素：权限码 + 端点级品牌断言 + 真实资源品牌 + 入队授权。
工具 `t_content_generate` 四要素**全部缺失**，且直接同步执行外部生成。

对照既有测试（`backend/tests/test_p1_06_content_generate_isolation.py`）的真实断言：
合法生成 **202**（T3 L267、T3b L291、T4 L310）、越权拒绝 **403**（T1 L226、T2 L249、T4b L338）、
选题不存在 **404**（T5 L355）、已有未完成资产冲突 **409**（T6 L380）。

---

## 5. Topic 归属结论

1. `ContentTopic.brand_id` 是可靠、非空的权威归属字段，具备做资源级校验的充分条件。
2. `t_content_generate` 读到了该字段，却只用于"写资产"，没有用于"判权"。
3. 资产品牌取自 Topic（而非 payload），因此**不会把资产写到攻击者声明的品牌下**；
   但会**在受害者品牌下新增资产、读取受害者品牌知识库、消耗受害者品牌额度的模型调用**。
4. 由于 `ContentAsset.topic_id` 可空且无同品牌约束，若未来有人把 `brand_id` 改成
   `payload["brand_id"]`，将直接产生"资产属于 A、选题属于 A2"的数据不一致；当前实现规避了该点，
   但仍未解决授权缺失。
