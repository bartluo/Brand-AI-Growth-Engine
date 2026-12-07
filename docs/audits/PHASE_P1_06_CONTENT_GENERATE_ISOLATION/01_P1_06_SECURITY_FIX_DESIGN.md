# 01 · P1-06 安全修复设计（内容生成跨品牌写入闭环）

**任务编号：** PHASE-P1-06-CONTENT-GENERATE-TENANT-ISOLATION-001
**风险编号：** P1-05-R1（P1）
**授权基线：** `58f8ff12f43f6c7daf8dd77704a2ef0789764569`
**修复接口：** `POST /api/v1/content/assets/generate`

---

## 1. 原始漏洞

`generate_asset()` 只凭请求 body 的 `topic_id` 从数据库读取 `ContentTopic`，
随后直接以 `topic.brand_id` 创建 `ContentAsset`、提交事务、修改选题状态、再次提交，
最后才调用 `enqueue_content_generation()`。品牌授权只存在于入队函数的
`_verify_brand_access` 中，即：**先写库、后授权**。

攻击者只需拥有自身品牌的 `content.edit` 权限，并获知他品牌任意 `topic_id`，
即可向受害品牌写入内容资产并污染选题状态。P1-05 已用真实 API 复现：
HTTP 500（入队阶段抛错）但 `ContentAsset` 已提交、`ContentTopic.status` 已变为 `generating`。

## 2. 原始执行顺序（修复前源码，`backend/app/routers/content.py`）

```text
L86  接收请求（require_permission content.edit + get_auth_context）
L88  topic = db.get(ContentTopic, payload.topic_id)
L89  不存在 → NotFoundError 404
L91  查询同 topic 未完成 ContentAsset
L97  冲突 → ConflictError 409
L100 创建 ContentAsset(brand_id=topic.brand_id)
L113 db.add + db.commit()          ← 第一次写入
L116 topic.status = "generating"
L117 db.commit()                   ← 第二次写入
L118 await enqueue_content_generation(...)  ← 这里才做品牌校验
```

缺失点：`L88` 取得 topic 后，未对 `topic.brand_id` 执行任何资源级品牌授权。

## 3. 授权缺失原因

1. `BrandAccessMiddleware` 只提取 `/api/v1/brands/` 路径 UUID、query `brand_id`、
   JSON body 顶层 `brand_id`；`topic_id` 属于间接资源 ID，不触发全局品牌校验。
2. `require_permission("content.edit")` 只表示“具备内容编辑能力”，不表示“可访问该品牌”。
3. 端点内未使用项目既有的 `assert_brand_access` / `require_resource_brand`。
4. 唯一存在的品牌校验位于入队函数，且发生在两次 `commit()` 之后。

## 4. 修复位置

| 项 | 内容 |
|---|---|
| 文件 | `backend/app/routers/content.py` |
| 导入 | L11：`from app.auth.resource_guard import assert_brand_access, require_resource_brand` |
| 调用点 | L93：`assert_brand_access(ctx, topic.brand_id, "POST /content/assets/generate")` |
| 位置约束 | 位于 topic 404 判定之后、`existing` 查询与任何 `db.add/commit` 之前 |

复用既有基础设施，不新增权限判断实现：

- `assert_brand_access`（`backend/app/auth/resource_guard.py` L26-48）：
  匿名 strict → 401；`is_super_admin` → 放行；其余必须命中 `ctx.can_access_brand()`，否则 403。
- 授权依据是数据库真实 `ContentTopic.brand_id`，不采信客户端输入。
- 与 P1-01（`optimizations/{brand_id}`）、P1-02（`retests/create?task_id=`）、
  P1-04（`/adapt` 按 `ContentAsset.brand_id`）使用同一授权语义。

## 5. 修复后执行顺序

```text
L86  接收请求（require_permission content.edit + get_auth_context）
L88  topic = db.get(ContentTopic, payload.topic_id)
L89  不存在 → NotFoundError 404
L93  assert_brand_access(ctx, topic.brand_id, ...)   ← 授权前移
        未认证(strict) → 401；越权 → 403（不泄露资源存在性以外的信息）
L94  查询同 topic 未完成 ContentAsset
L100 冲突 → ConflictError 409
L103 创建 ContentAsset(brand_id=topic.brand_id)
L117 db.commit()                    ← 授权通过后第一次写入
L119 topic.status = "generating"
L120 db.commit()
L121 await enqueue_content_generation(...)
```

**保证：** 越权请求在 L93 即终止，不会读取业务关联数据、不会创建资产、不会修改选题状态、
不会提交事务、不会调用入队。入队函数自身的授权语义保持不变（本阶段禁止修改）。

## 6. 与 P0/P1 既有基础设施的关系

| 阶段 | 机制 | 本阶段关系 |
|---|---|---|
| P0 | 中间件/Resolver/RBAC 身份边界 | 不修改；仅复用 `AuthContext` |
| P1-01~P1-03 | `assert_brand_access`、API Key 作用域 | 复用同一函数，不新增分支 |
| P1-04 | 内容策略 16 路由资源级授权 | `/adapt` 的“按 DB 真实 brand_id 授权”模式在本接口复用 |
| P1-05 | 审计发现 R1 | 本阶段仅关闭 R1，不处理 R2/R3/R4 |

## 7. 明确不在本阶段范围

- 不修改 `middleware.py`、`AuthContext`、Resolver、API Key 解析、RBAC 角色体系；
- 不修改数据库模型/迁移、ARQ 队列协议、`enqueue_content_generation` 授权语义；
- 不修复 R2（rbac 成员授权）、R3（成员撤销）、R4（审批跨品牌）；
- 不启动 RLS、不重构内容工厂、不改前端。
