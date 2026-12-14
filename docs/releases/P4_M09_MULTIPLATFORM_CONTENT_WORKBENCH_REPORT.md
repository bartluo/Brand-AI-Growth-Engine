# P4-M09 — 多平台内容适配与分发工作台 交付报告

## 一、基线信息

| 项 | 值 |
| --- | --- |
| 授权基线 SHA | `405903c12c5c03173a0f5a642e1c39d9d7396b1b` |
| 实施提交 SHA | `463cd4e46315dc949834cffb90188cefc9dd65a8` |
| 最终功能 HEAD（代码） | `9d134b13552a2d106759391dfaa88784fda6f38e` |
| 交付报告提交 | 文档提交，见 `master` 最新 HEAD；不改动功能代码 |
| 分支 | `master` |
| 远程 master（开发前） | `405903c`（无更新，未回退任何提交） |
| Alembic head | `0015`（单一 head，上一 head `0014_publishing_wordpress`） |

## 二、新增与修改文件

### 新增

| 文件 | 说明 |
| --- | --- |
| `backend/app/models/platform_variant.py` | `ContentPlatformVariant`（平台主记录）+ `ContentPlatformVariantVersion`（不可变版本快照） |
| `backend/alembic/versions/0015_platform_variants.py` | 新建两张表及索引，down_revision = `0014` |
| `backend/app/content_factory/platform_variant_service.py` | 平台版本服务层：生成、批量生成、编辑新版本、历史、对比、审核状态机、导出 |
| `backend/app/schemas/platform_variant.py` | 请求/响应 Schema，请求体 `extra="forbid"` |
| `backend/app/routers/platform_adaptation.py` | `/api/v1/content/platform-adaptation` 路由 |
| `backend/tests/test_p4_m09_platform_adaptation.py` | M09 后端专项测试（15 项） |
| `frontend/src/app/content/PlatformAdaptationPanel.tsx` | 平台适配工作台面板（选平台/生成/预览/编辑/规则/审核/历史/对比/导出；规则检查按适配器真实对象结构 `checks{name:{pass,note,value,min,max}}` 渲染） |

### 修改

| 文件 | 说明 |
| --- | --- |
| `backend/app/models/__init__.py` | 注册两个新模型 |
| `backend/app/main.py` | 注册 `platform_adaptation` 路由 |
| `backend/app/content_factory/platform_adapter.py` | `_check_rules` 补齐段落长度、必要引用、免责声明、行动号召、话题标签、问答结构检查；缺失引用标记为缺失项 |
| `backend/alembic/versions/0012_api_key_scoping_audit_context.py` | 定点修复 downgrade 中 `col.name` 元组属性错误（全新库往返升级验证时暴露） |
| `frontend/src/app/content/page.tsx` | 内容详情新增「平台适配」Tab |
| `frontend/src/lib/api.ts` | 下载默认文件名补充 `txt`/`text`/`html` |
| `frontend/src/app/content/__tests__/content.page.test.tsx` | 新增 9 个 M09 用例，M08 用例保持通过 |

## 三、数据模型

`ContentPlatformVariant`（主记录，唯一键 `asset_id + platform`）

- `asset_id`（→ `content_assets`，CASCADE）、`brand_id`（→ `brands`，RESTRICT）、`platform`、`current_version`、`review_status`、`created_by`、`created_at`、`updated_at`。

`ContentPlatformVariantVersion`（不可变快照，唯一键 `variant_id + version`）

- `variant_id`、`asset_id`、`brand_id`、`platform`、`version`、`source_version`、`source_title`、`adapted_title`、`adapted_body`、`adapted_summary`、`platform_meta`、`rule_check`（JSONB）、`review_status`、`review_note`、`reviewed_by`、`reviewed_at`、`change_note`、`origin`（`generated` / `edited`）、`created_by`、`created_at`。

设计约束落地：

- 一个原始内容可生成多个平台版本；同一平台可有多条历史版本，主记录只指向 `current_version`。
- 版本快照只插入不更新，历史不可覆盖；每次保存编辑都追加新版本。
- `source_version` 由服务端从 `ContentAsset.current_version` 读取写入，保留来源溯源。
- `brand_id` 一律取自 `ContentAsset.brand_id`，客户端无法指定。
- 删除原始内容时快照随 `asset_id` CASCADE 一并清理，不会产生孤儿错误关联；`brand_id` 为 RESTRICT，避免误删品牌。

## 四、新增 API（前缀 `/api/v1/content/platform-adaptation`）

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/platforms` | `content.view` | 七个平台规则（含长度、格式、引用/免责要求、`publish_connector`） |
| POST | `/assets/{asset_id}/variants/batch` | `content.edit` | 批量生成（注册顺序在 `{platform}` 之前） |
| POST | `/assets/{asset_id}/variants/{platform}` | `content.edit` | 单平台生成 |
| GET | `/assets/{asset_id}/variants` | `content.view` | 内容的平台版本列表 |
| GET | `/variants/{variant_id}` | `content.view` | 平台版本详情 |
| GET | `/variants/{variant_id}/versions` | `content.view` | 版本历史 |
| GET | `/variants/{variant_id}/versions/{version}` | `content.view` | 指定历史版本（只读） |
| PUT | `/variants/{variant_id}/versions` | `content.edit` | 编辑标题/正文/摘要 → 新版本 |
| GET | `/variants/{variant_id}/compare?base=&target=` | `content.view` | 版本对比 |
| POST | `/variants/{variant_id}/reviews` | `content.publish` | 提交/批准/驳回 |
| GET | `/variants/{variant_id}/export?format=&version=` | `content.view` | 导出 `markdown` / `txt` / `html` |

安全实现要点：

- 全部端点使用真实 `AuthContext` + `require_permission`。
- 资产按 `ctx.can_access_brand(asset.brand_id)` 校验，不可见时返回 404（不泄露存在性）。
- 平台版本按 `assert_brand_access(ctx, variant.brand_id)` 校验，跨品牌 403/404。
- 请求体 `extra="forbid"`：`brand_id`、`source_version`、`review_status`、`approved` 等伪造字段直接 422。
- 生成前置校验：原始内容必须为 `approved`（否则 409），正文为空 422，未知平台 422。
- 写操作记录 `created_by`（`user:<id>` / `apikey:<id>`）；错误响应不含令牌或身份明文。

## 五、七个平台的实际适配能力

生成复用既有 `adapt_to_platform()`，未重写适配器；仅补齐 `_check_rules` 缺失的检查项。

| 平台 | 输出格式 | 标题上限 | 正文目标 | 段落上限 | 必要引用 | 免责声明 | 行动号召 | 发布衔接 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 官网博客 | Markdown | 60 | 800–2000 | 200 | 需要 | 需要 | 需要 | WordPress（P4-M07 连接器） |
| 小红书 | 纯文本 | 20 | 300–800 | 100 | 不需要 | 不需要 | 需要 | 未接通 |
| 微信公众号 | Markdown | 30 | 800–2000 | 180 | 需要 | 需要 | 需要 | 未接通 |
| LinkedIn | 纯文本 | 150 | 300–1200 | 150 | 需要 | 不需要 | 需要 | 未接通 |
| 行业社区 | Markdown | 80 | 400–1000 | 250 | 需要 | 不需要 | 不需要 | 未接通 |
| FAQ 页面 | Markdown | 100 | 80–300 | 120 | 需要 | 不需要 | 不需要 | 未接通 |
| 产品知识页 | Markdown | 40 | 300–1200 | 180 | 不需要 | 不需要 | 需要 | 未接通 |

> 平台键名以 `PLATFORM_SPECS` 为准（FAQ 平台键为 `FAQ页面`），上表数值直接取自 `backend/app/content_factory/platform_adapter.py`。

规则检查（`rule_check`）输出结构：

```json
{
  "all_passed": false,
  "scope": "format_only",
  "checks": {
    "title_length": {"pass": true, "value": 12, "max": 60, "note": "标题长度"},
    "body_length": {"pass": false, "value": 120, "min": 800, "max": 2000, "note": "正文长度"},
    "paragraph_count": {"pass": true, "value": 3, "max": 50, "note": "段落数量"},
    "has_citations": {"pass": false, "note": "缺失来源标注段落（原文未提供引用）"}
  },
  "failed_checks": ["body_length", "has_citations"],
  "disclaimer": "规则检查仅验证平台格式与长度规范，不代表事实准确或已通过人工审核。"
}
```

- 原文缺少引用/免责声明时标记为 `missing`，显示缺失项，不虚构来源。
- `scope: "format_only"` 明确规则通过仅代表格式合规，**不等于事实准确，也不等于人工审核通过**。
- 适配结果不满足长度/规则时如实标记为未通过，不做静默放行；规则未通过时批准接口要求显式例外说明。

## 六、审核、版本与导出能力

### 审核状态机（服务端控制）

```
draft     --submit--> reviewing
reviewing --approve-> approved
reviewing --reject--> rejected
rejected  --submit--> reviewing
approved  （终态，不可再流转）
```

- 原始内容批准不会自动批准任何平台版本。
- 任何编辑保存都会生成新版本且 `review_status = draft`，不继承旧版本审核结论。
- 批准/驳回必须填写审核说明（否则 422）；规则未通过时批准需在说明中包含「例外」/`force`（否则 409）。
- 审核动作写入 `reviewed_by`、`reviewed_at`、`review_note`，形成可追溯记录。
- `PUBLISHABLE_VARIANT_STATUSES = {"approved"}`：未审核的平台版本不得进入发布流程。

### 版本与对比

- 历史列表按 `version` 倒序，标记 `is_current`；历史版本前端只读展示。
- 对比返回 `fields`（标题/摘要差异）、`body_diff`（unified diff，行级 `added`/`removed`/`unchanged`）、`rule_check_changed`、两侧 `review_status`。

### 导出

| 格式 | media_type | 文件名 |
| --- | --- | --- |
| `markdown` | `text/markdown; charset=utf-8` | `platform-variant-<id8>-v<n>.md` |
| `txt` | `text/plain; charset=utf-8` | `platform-variant-<id8>-v<n>.txt` |
| `html` | `text/html; charset=utf-8` | `platform-variant-<id8>-v<n>.html` |

- 文件名保持 ASCII，避免 HTTP 头 latin-1 编码失败。
- 官网博客版本导出的内容为 Markdown/HTML，可交给既有 P4-M07 WordPress 连接器发布；**本阶段未绕过发布审批闸门**。
- 小红书、微信公众号、LinkedIn 等六个平台未接通真实发布连接器，UI 与 API 均未声明已接通。

## 七、前端工作台

在 `/content` 内容详情新增「平台适配」Tab（`PlatformAdaptationPanel.tsx`）：

- 平台选择区（下拉，含格式与规则概要）。
- 生成单平台版本 / 批量生成全部平台（未批准内容按钮禁用并提示原因）。
- 平台版本列表：平台、审核状态、版本号、来源内容版本、规则通过情况。
- 平台预览 + 编辑器：标题、正文、摘要、变更说明，保存生成新版本。
- 规则检查结果：逐项通过/未通过/缺失及说明，并注明仅覆盖格式规范。
- 审核：提交审核 / 批准 / 驳回（批准驳回必填说明；无 `audit_content` 权限时禁用）。
- 版本历史（只读）、查看历史版本、版本对比（基准/目标选择 + diff 展示）。
- 导出 Markdown / 纯文本 / HTML（走 `apiFetchBlob` 鉴权下载）、复制正文。
- 加载、空状态、错误状态齐备；不硬编码适配结果，不在本地伪造持久化。

未改动 M08 列表、编辑器、版本历史、审核与 WordPress 发布流程。

## 八、测试结果

### 后端专项（`tests/test_p4_m09_platform_adaptation.py`）

`15 passed`，覆盖：

1. 七个平台规则列表
2. 单平台适配生成
3. 多平台批量生成
4. 未批准原始内容拒绝生成
5. 客户端伪造 `brand_id` / `source_version` / `approved` 拒绝
6. `source_version` 跟随原始内容版本
7. 编辑生成新版本
8. 版本对比
9. 审核状态机
10. 修改后审核状态重置
11. 规则未通过阻断静默批准
12. 审核权限不足
13. 跨品牌读取/编辑/审核/导出拒绝
14. 导出三种格式
15. WordPress 发布流程回归

### 后端全量

```
pytest（串行，本地回环 PostgreSQL）
tests = 715, failures = 0, errors = 0, skipped = 3
```

### Alembic

- `alembic heads` → `0015 (head)`（单一 head）
- `alembic current` → `0015 (head)`
- 全新数据库往返：`upgrade head` → `downgrade base` → `upgrade head`，三步均返回 0（`FRESH_OK`）

### 前端

| 检查 | 结果 |
| --- | --- |
| `tsc --noEmit` | 通过（0 错误） |
| Vitest 全量 | 13 个文件 / 378 项全部通过 |
| `/content` 页面测试 | 19 项全部通过（含 9 个 M09 用例） |
| `next build` | 生产构建成功，`/content` 11.8 kB / 首屏 128 kB |

M09 前端用例覆盖：平台选择、生成与预览、批量生成、编辑保存（断言请求体不含 `brand_id`/`review_status`/`source_version`）、规则检查失败项展示、审核必填说明与权限禁用、历史版本只读与对比、三种格式导出、空状态与错误状态。

## 九、CI

| 项 | 值 |
| --- | --- |
| CI Run ID | `49235715638`（`463cd4e`）、`49236400245`（`9fc5259`）、`49237266783`（最终功能 HEAD `9d134b1`） |
| 对应 HEAD | 最终功能 HEAD `9d134b13552a2d106759391dfaa88784fda6f38e` |
| Job 1 — Backend Tests (pytest) | success（三个 Run 均成功） |
| Job 2 — Frontend Checks (tsc + Next build) | success（三个 Run 均成功） |
| Job 3 — Database Migrations (Alembic + pgvector) | success（三个 Run 均成功） |

说明：最终功能 HEAD `9d134b1` 相对实施提交 `463cd4e` 的差异仅为「规则检查渲染改为适配器真实对象结构」的前端修正及其测试同步，对应 Run `49237266783` 三个 Job 全部成功。后续交付报告提交仅新增/修订 Markdown 文档，不改动功能代码。

## 十、NOT_VERIFIED

- 小红书、微信公众号、LinkedIn、行业社区、FAQ 页面、产品知识页的**真实发布连接器**不在本阶段范围，未实现也未验证；仅验证了内容适配与导出。
- WordPress 平台版本的真实发布仅复用 P4-M07 连接器的既有流程与回归测试，未在真实 WordPress 站点上对平台版本做端到端发布验证。
- 平台版本导出文件在第三方平台后台的最终渲染效果未做人工验收。
- 前端 E2E（浏览器真机）未运行，前端验证范围为 Vitest + `tsc` + `next build`。

## 十一、范围控制

本阶段未做：新增小红书/公众号/LinkedIn 真实连接器、重写 WordPress 连接器、重写内容生成引擎、重写 P1-10E-R1、重构 RBAC、新增微服务、重构内容工作台。既有 `ContentPlatformVersion`（M12 `/api/v1/content/m12/adapt`）保持原样，未改动其行为。
