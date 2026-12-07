# 03 · P1-06 实施审查

**授权基线：** `58f8ff12f43f6c7daf8dd77704a2ef0789764569`
**审查范围：** 本阶段实际改动文件、授权调用位置、副作用顺序与兼容性

---

## 1. 修改文件清单

| 文件 | 类型 | 说明 |
|---|---|---|
| `backend/app/routers/content.py` | 业务代码（2 处） | 导入 `assert_brand_access`；在 `generate_asset` 内新增资源级授权 |
| `backend/tests/test_p1_06_content_generate_isolation.py` | 新增测试 | T1/T2/T3/T3b/T4/T4b/T5/T6 共 8 项 |
| `backend/tests/security_audit/test_p1_05_attack_surface.py` | 历史证据测试（2 个函数） | R1 两项由“复现越权”翻转为“拒绝且无副作用”回归断言 |
| `docs/audits/PHASE_P1_06_CONTENT_GENERATE_ISOLATION/` | 新增报告 | 本目录 5 份报告 |

未修改：`middleware.py`、`AuthContext`、Resolver、API Key 解析、RBAC 角色/权限种子、
数据库模型、Alembic 迁移、ARQ 队列协议、`enqueue_content_generation`、其他业务路由、前端。

### 1.1 关于 P1-05 测试文件的必要修改（范围说明）

- **原因：** P1-05 的 R1 用例以“越权成功”为断言（非 403 + 资产 +1）。修复后若不翻转，
  全量测试必然失败，且无法证明“旧攻击方式现在被 403 拒绝”。
- **文件：** 仅 `backend/tests/security_audit/test_p1_05_attack_surface.py` 中的
  `test_content_generate_cross_brand_topic_creates_asset_jwt`（L257）与
  `test_content_generate_cross_brand_topic_creates_asset_api_key`（L284）。
- **影响：** 该文件其余 4 项（R2/R3/R4 与正向对照）未改动；断言方向为收紧（拒绝 + 无副作用），
  未删除、未 skip、未降低强度。
- 这是本阶段唯一的“清单外测试修改”，且与本风险直接相关。

---

## 2. 授权调用位置

`backend/app/routers/content.py`：

| 行 | 代码 | 作用 |
|---|---|---|
| L11 | `from app.auth.resource_guard import assert_brand_access, require_resource_brand` | 复用既有守卫 |
| L88 | `topic = db.get(ContentTopic, payload.topic_id)` | 取真实资源 |
| L89-90 | `if not topic: raise NotFoundError(...)` | 保持 404 语义 |
| **L93** | `assert_brand_access(ctx, topic.brand_id, "POST /content/assets/generate")` | **资源级授权** |
| L94-98 | 查询未完成资产 / 409 | 授权之后 |
| L103-117 | 创建 `ContentAsset` 并首次 `commit` | 授权之后 |
| L119-120 | `topic.status="generating"` 并 `commit` | 授权之后 |
| L121 | `await enqueue_content_generation(...)` | 授权之后 |

授权依据：数据库 `ContentTopic.brand_id`（非客户端输入）。
判定语义：`AuthContext.can_access_brand()`；`is_super_admin` 放行；匿名在 strict 下 401；
API Key 必须命中 `brand_ids` 作用域；无权限返回 403 并带 `X-RBAC-Error`。

---

## 3. 是否仍存在“先写库、后授权”

**否。** 在 L93 之前没有任何 `db.add`、`db.commit`、状态修改、AI/外部调用或入队。
L94 的 `SELECT` 为只读冲突检查，不产生副作用；越权请求在 L93 终止，L94 及之后不会执行。

逐项核对：

| 副作用 | 位置 | 是否在授权之前 |
|---|---|---|
| `ContentAsset` 创建 | L103-117 | 否 |
| `ContentTopic.status` 修改 | L119-120 | 否 |
| 异步任务入队 | L121 | 否 |
| 其他业务写入 | 无 | — |
| 外部 AI/第三方调用 | 无（仅入队） | 否 |

---

## 4. 兼容性审查

| 身份 | 预期 | 验证 |
|---|---|---|
| 同品牌 JWT 用户 | 202，正常生成 | T3 通过 |
| 同品牌 API Key | 202，正常生成 | T3b 通过 |
| org_admin（其组织品牌） | 由 `brand_ids` 命中放行 | 与 P0/P1-04 语义一致，未改 Resolver |
| 真实 super_admin | 跨品牌 202 | T4 通过 |
| 租户级 `role_code=super_admin` 伪造 | 403 | T4b 通过（P0 防护未削弱） |
| 匿名（开发宽松模式） | 保持历史兼容 | `assert_brand_access` 既有分支，未改变 |
| 匿名（生产 strict） | 401 | 未修改中间件与配置 |
| 不存在 topic | 404 | T5 通过 |
| 已有未完成资产 | 409 | T6 通过 |

响应模型、成功状态码（202）、错误码（404/409/403/422）、日志与异常处理器均未改变。

---

## 5. 变更范围核对

| 授权项 | 状态 |
|---|---|
| 仅修改 `content.py` | 是（2 处） |
| 新增 P1-06 测试文件 | 是 |
| 新增 P1-06 报告目录 | 是 |
| 未修改中间件/AuthContext/Resolver/API Key/RBAC | 是 |
| 未修改模型/迁移 | 是 |
| 未修改队列协议/入队授权语义 | 是 |
| 未修复 R2/R3/R4 | 是 |
| 未启动 RLS/P2 结构改造 | 是 |
| 未改前端 | 是 |

---

## 6. 审查结论

修复以最小改动把品牌授权前移到所有业务副作用之前，且复用既有授权基础设施；
未发现新增的越权读取/写入路径；未降低任何既有安全断言。
