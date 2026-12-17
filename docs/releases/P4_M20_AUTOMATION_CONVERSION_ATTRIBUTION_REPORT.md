# P4-M20 自动化运行与业务转化关联闭环 交付报告

## 一、基线与提交

| 项目 | 值 |
| --- | --- |
| 授权基线 SHA | `81b87ba7fccad81ff261135cffb02afa263b2146`（已核对 origin/master 与本地一致，工作区干净） |
| 功能提交 SHA | `a26b7cdd546f4021852db1b73286815b13f56875`（feat(P4-M20): 建立自动化运行与业务转化的显式证据关联闭环） |
| CI 状态 | **三 Job 全部 success（Run `50062206022`，sha `3e59f98`）**：Backend Tests ✓、Frontend Checks ✓、Database Migrations ✓，详见「九、CI 状态」与「十五、R1 修复记录」 |
| 分支 | `master` |
| 已完成阶段（未回退） | P4-M07 ~ M16、M17、M18、M19、M20（含 R1） |

本阶段新增数据库迁移，Alembic 单 head 由 `0026` → `0027`（`0027_automation_conversion_link.py`）。

## 二、目标与证据链设计

**目标**：建立 M17 自动化运行与 M14 真实业务转化之间的**显式、可证明、可追溯**关联，让运营人员回答：哪些自动化规则产生了可观察转化、哪些转化有证据、哪些不可归因、关联覆盖率多少。

**核心约束（严格遵守）**：
- **显式证据才能建立关联**；禁止时间接近 / 相同标题 / 相同创建人 / 相似内容等弱关联猜测归因。
- **关联覆盖率 ≠ 转化率**；相关性 ≠ 因果关系。
- 不得修改 M16/M17 状态机、不得绕过 M07/M08/M10/M18 审批、不得自动投放广告 / 扣款 / 修改预算 / 自动批准、不得重构 M14 追踪归因系统。
- 不同 `attribution_model` 结果**禁止混合累加**。
- 分母为零返回 `null`（不得返回虚假 0%）。
- 同一转化不得重复计数。

**架构事实（决定性）**：M14 `TrackingEvent` 摄取路径（`tracking/ingest.py`）**不发布自动化事件**；M17 事件来自业务对象操作。M14↔M17 无直接桥接，唯一可证明桥梁是**共享业务对象**（`content_asset_id` / `campaign_id`）。

### 证据链（满足其一 + 品牌一致 + `is_conversion=True` + 时间顺序 转化事件时间 ≥ 运行开始时间）

| 路径 | 代码键 | 判定依据 |
| --- | --- | --- |
| E3 | `trigger_asset_shared` | 运行事件 `object_type=content_asset` 且 `object_id` = 归因 `content_asset_id` |
| E1 | `task_asset_shared` | 运行任务 `content_asset_id` = 归因 `content_asset_id` |
| E2 | `task_campaign_shared` | 运行任务 `campaign_id` = 归因 `campaign_id` |

证据链校验由 `_verify_evidence_chain` 统一执行；任何一条路径不满足即拒绝，**不猜测**。

## 三、数据模型（新增）

### `AutomationConversionLink`（`backend/app/models/automation_conversion.py`）

| 字段 | 类型/约束 | 说明 |
| --- | --- | --- |
| `id` | PK | 主键 |
| `brand_id` | FK `brands.id` ON DELETE CASCADE | 品牌隔离 |
| `automation_run_id` | FK `growth_automation_runs.id` ON DELETE CASCADE | 自动化运行 |
| `conversion_attribution_id` | FK `conversion_attributions.id` ON DELETE CASCADE | 转化归因（M14） |
| `conversion_event_id` | FK `tracking_events.id` ON DELETE CASCADE | 转化事件 |
| `conversion_definition_id` | FK `conversion_definitions.id` ON DELETE SET NULL（可空） | 转化定义 |
| `link_type` | String(40) | `trigger_asset_shared` / `task_asset_shared` / `task_campaign_shared` |
| `evidence` | JSONB（默认 dict） | 关联依据明细（触发对象、转化对象、事件等） |
| `evidence_source` | String(300)（默认 ""） | 证据来源说明 |
| `is_valid` | Boolean（默认 True） | 校验标志 |
| `created_by` | String(120)（默认 "system"） | 创建者（`user:<id>` / `apikey:<id>` / `system`） |
| `created_at` | DateTime(timezone=True) server_default now() | 创建时间 |

**约束**：
- `UniqueConstraint("automation_run_id", "conversion_attribution_id", name="uq_automation_conversion_run_attribution")` —— **幂等**，同一运行对同一转化只一行。
- 索引：`ix_automation_conversion_brand_created(brand_id, created_at)`、`ix_automation_conversion_run`、`ix_automation_conversion_attribution`、`ix_automation_conversion_event`。
- **级联删除兼容**：M14 visitor 删除会删除 `ConversionAttribution`/`TrackingEvent`，M17 运行删除会删 `GrowthAutomationRun`，三者 FK 均 CASCADE，保证关联自动清除、不遗留失效证据。
- 常量 `LINK_TYPES`、`EVIDENCE_SOURCES`。

**迁移** `0027_automation_conversion_link.py`：`revision="0027"`, `down_revision="0026"`；upgrade 建表（含全部 FK/索引），downgrade 逆序 drop。

## 四、服务层（`backend/app/automation_conversion/service.py`）

| 函数 | 说明 |
| --- | --- |
| `link_run_to_conversion(db, auth, brand_id, run_id, attribution_id, *, created_by)` | 单对关联建立。幂等（已存在即返回）；校验运行/归因存在（404）、品牌一致（403）；证据链不成立抛 422 `LINK_EVIDENCE_INSUFFICIENT` |
| `build_links_for_run(db, auth, brand_id, run_id, *, attribution_model, created_by)` | 为单运行扫描候选归因（品牌+模型+时间顺序）并幂等写入，返回 `{run_id, linked, rejected}` |
| `build_links_for_brand(db, auth, brand_id, *, attribution_model, date_from, date_to, created_by)` | 批量构建，返回 `{brand_id, total_runs_scanned, runs_with_links, total_links_created}` |

- `_verify_evidence_chain`：核心证据校验（品牌一致、`is_conversion`、时间顺序、E3/E1/E2 依次判断）。
- `_run_trigger_object_id`：从运行事件取 `object_type=content_asset` 的 `object_id`（**PG_UUID 直接比较**）。
- `_evidence_source_for_link`：返回如 `"automation_event.object_id;conversion.content_asset_id"`。

## 五、统计查询（`backend/app/automation_conversion/analytics.py`）

复用 M19 口径工具：`resolve_window`（时间窗口校验，偏移 -720~840，MAX_WINDOW_DAYS=366）、`_rate`（**分母零返回 None**）、`TREND_GRANULARITIES`、`MAX_TREND_BUCKETS`、内存分桶模式。

| 函数 | 返回口径 |
| --- | --- |
| `overview` | `automation_runs_total`（运行 `created_at` 轴）、`runs_with_links`、`linked_tracking_events`=可归因转化（**按转化事件去重**）、`total_conversions`/`unattributed_conversions`（事件 `event_time` 轴，单一模型）、`total_links`、`linkage_coverage`（`_rate`）、`evidence_completeness`、`task_output.runs_with_task_output`、`unavailable_reasons`、`metric_notes`（口径说明）、`time_axes`（标注两条时间轴） |
| `rules` | 各规则 `automation_runs_total` + `linked_conversions`（去重转化事件）+ `runs_with_links` + `linkage_coverage`；`rule_names` 从 `GrowthAutomationRule` 查（已删除规则标注"（已删除规则）"） |
| `trends` | 内存分桶（day/week/month，按业务时区截断，**空桶显式 0**）；`attr_event_times` 用 `.distinct(conversion_event_id)` 去重 |
| `evidence` | 分页明细：`link_id`/`automation_run_id`/`rule_id`/`rule_name`/`run_status`/`conversion_attribution_id`/`conversion_event_id`/`conversion_definition_id`/`name`/`link_type`(+label)/`evidence`/`evidence_source`/`created_by`/`created_at`(_local)；支持 `rule_ids`/`definition_ids`/`link_type` 过滤 |
| `unattributed` | 该模型有归因的转化事件，排除已关联转化事件；`_classify_unattributed` 分类原因，返回 `items` + `reasons[{reason,label,count}]` + `metric_notes` |

**不可归因原因分类**（`UNATTRIBUTED_REASONS`，只依据数据事实，不猜测）：

| 原因 | 判定 |
| --- | --- |
| `no_object_reference` | 转化无内容资产/活动引用 |
| `no_matching_automation_run` | 有对象引用但无任何运行指向同一对象 |
| `time_order_insufficient` | 有同对象运行但转化发生早于所有候选运行 |
| `unknown` | 存在对象级候选但证据链校验未通过（不猜测具体原因） |

**模型隔离**：所有统计函数强制带 `attribution_model` 过滤；跨模型严格隔离。

## 六、新增 API 清单

统一前缀 `/api/v1/growth-automation`。`VIEW=[Depends(require_permission("content.view"))]`、`EDIT=[Depends(require_permission("content.edit"))]`。

| 接口 | 方法/权限 | 参数 | 说明 |
| --- | --- | --- | --- |
| `GET /analytics/conversions/overview` | GET / VIEW | `brand_id`, `attribution_model`(必填), `date_from`, `date_to`, `timezone_offset_minutes=480`, `rule_ids` | 转化关联总览 |
| `GET /analytics/conversions/rules` | GET / VIEW | 同上 + `page`, `page_size(1..100)` | 规则维度 |
| `GET /analytics/conversions/trends` | GET / VIEW | 同上 + `granularity=day\|week\|month` | 转化归因趋势 |
| `GET /analytics/conversions/evidence` | GET / VIEW | 同上 + `definition_ids`, `link_type`, `page`, `page_size` | 证据明细（可回溯） |
| `GET /analytics/conversions/unattributed` | GET / VIEW | 同上 + `page`, `page_size` | 不可归因转化 |
| `POST /analytics/conversions/links/build` | POST / EDIT | `brand_id`, `attribution_model` | **维护操作（非分析）**：只在证据链成立时建立关联，幂等 |

**写入策略**：分析 GET 全部纯只读（零写入）；关联构建走显式 POST 维护端点（EDIT 权限），服务端校验证据链后写入。满足授权"分析接口无写入 + 不修改 M17 状态机"。

## 七、前端工作台扩展（`GrowthAutomationPanel.tsx`）

在既有"运营分析"tab 内追加"7. 自动化规则 × 真实业务转化关联"区块：

| 子区块 | 数据来源 | 展示 |
| --- | --- | --- |
| 总览 | `overview` | 运行总数 / 有关联运行 / 关联覆盖率 / 证据完整度 / 关联记录数 / 可归因转化 / 总转化数 / 不可归因转化；口径说明与不可计算原因 |
| 规则维度 | `rules` | 各规则运行 / 有关联运行 / 覆盖率 / 可归因转化 |
| 转化归因趋势 | `trends` | 按日/周/月，总转化 / 可归因 / 不可归因 |
| 证据明细 | `evidence` | 规则（可跳详情）/ 运行 / 转化事件 / 证据类型 / 来源 / 创建人 / 创建时间 |
| 不可归因 | `unattributed` | 分类原因分布 + 明细（含内容资产/活动/时间/原因说明） |

交互：
- **归因模型选择器**（`ATTRIBUTION_MODELS`：首次触达/最后非直接/最后触达/直接访问）——切换时重新加载全部 5 个只读端点。
- **"重建转化关联"按钮**（`POST /links/build`，EDIT 权限）——在证据链成立时建立关联；成功后刷新分析数据并提示扫描/建立结果。
- 全部数据来自真实接口，无虚构填充；只读角色（viewer）查看允许、构建拒绝；无品牌权限 → 403。

## 八、真实数据库测试（22+ 项场景）

新增 `backend/tests/test_p4_m20_automation_conversion_attribution.py`（**23 项**，全部真实数据库读写，非 Mock）：

| # | 场景 | 验证点 |
| --- | --- | --- |
| 1 | 合法 E3 关联 | 证据链成立、`link_type`/`evidence`/`evidence_source`/`created_by` 完整 |
| 2 | 证据不足拒绝 | 无共享对象 → 422 `LINK_EVIDENCE_INSUFFICIENT`；时间顺序不成立 → 422 |
| 3 | 跨品牌拒绝 | 运行/归因不同品牌 → 403 |
| 4 | 无效外键 | 运行/归因不存在 → 404 |
| 5 | 唯一约束 | 同一运行对同一转化只一行（DB IntegrityError） |
| 6 | 构建幂等 | 重复 `build_links_for_run` 不产生重复关联 |
| 7 | 同一转化不重复计数 | 两运行关联同一转化 → `total_links=2` 但转化数去重 `=1` |
| 8 | 多运行区分 | 有/无关联运行分开统计，`runs_with_links` 只计有关联 |
| 9 | 规则维度隔离 | 各规则独立统计，互不串扰 |
| 10 | 归因模型隔离 | 模型必填/非法 → 422；`first_touch`/`last_touch` 互不混合 |
| 11 | 分母零 NULL | 空数据 `linkage_coverage`/`evidence_completeness`=null + `unavailable_reasons` |
| 12 | 时区分桶 | UTC 前日 17 时 → 北京当日桶（业务时区正确性） |
| 13 | 不可归因原因分类 | `no_object_reference`/`no_matching_automation_run`/`time_order_insufficient` 各 1 |
| 14 | 证据明细可回溯 | 关联依据/来源/规则名/转化定义名完整 |
| 15 | 趋势序列正确性 | 空桶显式零、可归因/不可归因计数正确 |
| 16 | 访客删除级联 | 删除归因后关联自动清除 |
| 17 | 运行删除级联 | 删除运行后关联自动清除 |
| 18 | consent 拒绝 | M14 摄取层忽略 → 不进入统计分母 |
| 19 | 只读角色 | viewer 查看允许、构建 403 |
| 20 | 未授权访问 | 严格 RBAC 无凭证 → 401 |
| 21 | 品牌隔离 | 无权限 403；跨组织数据互不可见 |
| 22 | GET 无副作用 | 5 个 GET 前后 link/run/event/attribution 计数不变 |
| 23 | build 端点 | API 级证据校验 + 幂等 + 非法模型 422 |

**本地执行结果**：
- 迁移验证：`alembic upgrade head` → `alembic downgrade -1` → `alembic upgrade head` → `alembic heads`（单 head `0027`）全部通过。
- M20 专项：**23 项全部通过**（真实数据库）。
- 后端全量回归：**999 passed, 3 skipped, 0 failed**（含 M20 新增 23 项）。

## 九、CI 状态（如实记录）

| Job | Run `50036481429`（sha `343006e`） |
| --- | --- |
| Backend Tests (pytest) | **success**（5m34s，999 passed + 3 skipped） |
| Database Migrations (Alembic + pgvector) | **success**（56s，upgrade head / downgrade base / re-upgrade 单 head `0027`） |
| Frontend Checks (tsc + Vitest + Next build) | **success**（1m12s，tsc --noEmit ✓ + Vitest 503 passed + Next build ✓） |

**历史沿革**：本阶段初（Run `50019119941`，attempt=3）三 Job 曾因 **GitHub Actions 账号计费问题**（官方注解 "recent account payments have failed or your spending limit needs to be increased"）导致 runner 无法分配而失败——已由账号所有者修复计费。随后真实代码问题逐步暴露并修复：

1. Run `50022058735`（计费修复后首次重跑）：Frontend 失败 → 暴露前端 TypeScript 类型错误（`conversion.unattributed` 空值），已修复（提交 `aee6a5b`）。
2. Run `50029776824`：tsc 通过，Vitest 11 个 M19 测试失败（`time_axes` 空值崩溃）→ 修复组件 `time_axes?.` 防御 + 测试 mock 补 conversions 桩（提交 `ad1f6cf`）。
3. Run `50032128275`：Vitest 仅剩 2 个 M19 既有断言因 M20 区块新增内容（"0.0%" 文本、错误文本多来源）冲突 → 适配断言定位（提交 `343006e`）。
4. **Run `50036481429`：三 Job 全部 success**，M20 完整实施验收达成。

**最终确认**：三 Job 全部 success，`Frontend Checks` 的 `tsc --noEmit`、`Vitest`（503 passed）、`Next.js production build` 均通过，前端验证从 NOT_VERIFIED 转为已验证。

## 十、授权合规性自检

| 授权约束 | 落实情况 |
| --- | --- |
| 显式证据才建立关联 | ✅ 仅 E3/E1/E2 共享对象 + 时间顺序 + 品牌一致 + `is_conversion` |
| 禁止弱关联猜测 | ✅ 无时间/标题/创建人/相似内容推断 |
| 关联覆盖率 ≠ 转化率 | ✅ 响应 `metric_notes` 显式说明两条口径 |
| 相关性 ≠ 因果关系 | ✅ 报告与代码均不声称因果 |
| 不改 M16/M17 状态机 | ✅ 只读 + 显式维护端点，不触碰状态机 |
| 不绕过 M07/M08/M10/M18 审批 | ✅ 关联建立不触发任何发布/审批 |
| 不自动投放/扣款/改预算/自动批准 | ✅ 无此逻辑 |
| 不重构 M14 归因系统 | ✅ 只读引用 `ConversionAttribution`，不修改 M14 |
| attribution_model 不混合 | ✅ 所有统计强制单模型过滤 |
| 分母零返回 null | ✅ `_rate` 返回 None，不返回虚假 0% |
| 同一转化不重复计数 | ✅ 按 `conversion_event_id` 去重（单一模型内） |
| 分析接口无写入 | ✅ 5 个 GET 纯只读（测试 #22 验证） |

## 十一、架构决策记录

1. **M14↔M17 无直接桥接**：tracking event 摄取不发布自动化事件；唯一可证明关联 = 共享业务对象 + 时间顺序。这是业务对象级证据（非"相同品牌"级弱关联——授权禁的是弱关联单独推断）。
2. **关联构建触发机制**：授权禁止分析 GET 写库、禁止改 M17 状态机 → 采用显式 POST 维护端点（EDIT 权限，幂等，服务端校验证据后写入）；5 个 GET 纯只读。
3. **幂等与去重**：`uq(run_id, attribution_id)` 唯一约束 + 存在即返回；统计去重按 `conversion_event_id`；跨模型严格隔离。
4. **源数据删除兼容**：FK CASCADE 保证 visitor 删除、转化删除后关联自动清除。

## 十二、已知现实约束

- **M17 `_create_task` 动作不透传 `content_asset_id`/`campaign_id`**（只传 task_type/title/description/priority/external_reference/owner/due_at）→ 真实数据中 E1/E2 证据路径覆盖有限，**E3（触发事件 `object_type=content_asset`）是当前主要可靠路径**。
- 因此**关联覆盖率可能偏低**——这是真实情况，授权明确"不得用虚假的转化数字填充空数据"。报告中如实呈现，不做人为拉升。

## 十三、已知未验证事项（NOT_VERIFIED）

1. **CI 三 Job 验证**：**已验证通过**——Run `50036481429`（sha `343006e`）三 Job 全部 success（Database Migrations ✓、Backend Tests ✓、Frontend Checks ✓）。前期曾因 GitHub Actions 账号计费问题（官方注解 "recent account payments have failed or your spending limit needs to be increased"）导致 runner 无法分配，已由账号所有者修复计费后重跑并通过；过程中修复的 3 处前端问题（tsc 空值、`time_axes` 崩溃、M19 断言冲突）详见「九、CI 状态」。
2. **前端类型检查/构建**：**已验证通过**——CI Frontend Checks Job 的 `tsc --noEmit`、`Vitest`（503 passed）、`Next.js production build` 全部通过，前端 M20 工作台类型与构建均验证无误。
3. **大数据量性能**：仅以"SELECT 次数为常数"验证查询结构；生产数据量级实际耗时未做压测（本地与 CI 均为测试数据集）。
4. **E1/E2 证据路径在真实数据中的覆盖率**：取决于 M17 任务是否携带 `content_asset_id`/`campaign_id`；当前 `_create_task` 不透传，故 E1/E2 在真实数据中覆盖有限（已在「十二」说明）。

## 十四、交接说明

- **功能提交**：`a26b7cdd546f4021852db1b73286815b13f56875`（feat(P4-M20)），后续 3 个修复提交（`aee6a5b` tsc、`ad1f6cf` time_axes+桩、`343006e` M19 断言适配）与 R1 修复提交（`3e59f98`）累计至最终 HEAD `3e59f98`。
- **数据库迁移**：`0027`，单 head（R1 无新增迁移）。
- **本地验证**：M20 专项 32 项（含 R1 新增 9 项）通过；后端全量 1008 passed + 3 skipped；M19/M14/M16/M17/M18 回归通过；迁移 up/down/up + 单 head 通过。
- **CI 状态**：**三 Job 全部 success（Run `50062206022`，sha `3e59f98`）**：Backend Tests（pytest）✓、Frontend Checks（tsc + Vitest + Next build）✓、Database Migrations（Alembic + pgvector）✓。前期 M20 三 Job 曾因 GitHub Actions 账号计费问题失败（官方注解 "recent account payments have failed or your spending limit needs to be increased"，非代码问题），由账号所有者修复计费后重跑并通过；期间修复 3 处前端问题（详见「九、CI 状态」）。R1 修复详见「十五、R1 修复记录」。

## 十五、R1 修复记录（2026-12-17，P4-M20-R1 授权）

**授权**：仅修复 M20 关联覆盖率统计口径，不重新实施 M20、不重构已有模型/迁移/API/前端工作台。修复基线 `f046822`（工作区干净，已核对 origin/master 与本地一致）。

### 1. 原问题（时间窗口径错配）

文件：`backend/app/automation_conversion/analytics.py` 的 `overview()` 与 `rules()`。

- **分母**按 `GrowthAutomationRun.created_at` 统计窗口内运行数量（正确）。
- **分子**却通过 `_model_links()` 按 `TrackingEvent.event_time` 过滤关联记录后再统计运行数量（错误）。

两条时间轴错配导致关联覆盖率不可靠：
- 运行在窗口内、但转化事件时间在窗口外的关联被 **event_time 过滤错误排除** → 分子漏计；
- 运行在窗口外、但转化事件时间在窗口内的运行被 **错误计入** → 分子多计。

### 2. 修复后的统计口径（统一运行 cohort）

新增运行侧辅助查询（按 `run.created_at` 确定 cohort，与分母同轴）：

- `_linked_run_ids_in_window(db, brand_id, start, end, attribution_model, rule_ids)`：返回窗口内（按 `run.created_at`）存在当前归因模型有效关联的运行 id 集合（去重）。
- `_linked_run_counts_by_rule(db, brand_id, start, end, attribution_model, rule_ids)`：按规则分组的窗口内关联运行数。

关键设计：
- **分子严格是分母子集**：只统计 `created_at` 位于窗口内的运行，不按转化事件时间过滤；
- **转化侧时间轴保留**：总转化数 / 可归因转化数 / 不可归因转化数 / 转化趋势 / 不可归因原因分布仍按 `TrackingEvent.event_time` 统计（`_model_links` 不变）；
- **归因模型隔离**：join `ConversionAttribution` 仅取当前 `attribution_model`；
- **品牌隔离 + 规则筛选**：`AutomationConversionLink.brand_id` 与 `GrowthAutomationRun.brand_id` 双重过滤；`rule_ids` 过滤保持；
- **分母为零返回 null**、**同一转化按 `conversion_event_id` 去重**、**关联覆盖率 ≠ 转化率** 均保持；
- `time_axes` 与 `metric_notes` 增强：明确"运行关联覆盖率以运行创建时间确定 cohort；转化指标以转化事件时间确定统计窗口"，前端既有渲染逻辑自动展示（无前端改动）。

### 3. 新增真实数据库测试（9 项，`backend/tests/test_p4_m20_automation_conversion_attribution.py::TestAnalyticsR1`）

| 编号 | 场景 | 验证点 |
| --- | --- | --- |
| test_r1_01 | 运行与转化都在窗口内 | 关联运行计入分子，覆盖率=1 |
| test_r1_02 | 运行在窗口内、转化事件在窗口外 | 运行仍按 cohort 计入分子；转化侧（event_time）不计（total_conversions=0） |
| test_r1_03 | 运行在窗口外、转化事件在窗口内 | 运行不计入当前窗口分子（分母=0 → 覆盖率 null）；转化侧正常计入 |
| test_r1_04 | 同一运行关联多个转化 | 运行分子只计一次；转化数按事件去重 |
| test_r1_05 | 同一转化关联多个运行 | 每个符合条件运行分别计分子；转化数去重 |
| test_r1_06 | 多规则 | 各规则分子/分母互不串扰 |
| test_r1_07 | 规则筛选（rule_ids） | 其他规则运行不计入 |
| test_r1_08 | 有转化但无运行 | 运行分母为零 → 覆盖率 null（非虚假 0%） |
| test_r1_09 | 综合场景 | 任何情况下 runs_with_links ≤ automation_runs_total |

全部使用真实数据库（PostgreSQL + Alembic `0027` 表结构），非 Mock。

### 4. 本地测试结果

- M20 专项测试文件：**32 项全部通过**（23 项原有 + 9 项 R1 新增）。
- M19 运营分析回归 + M14 / M16 / M17 / M18 关键回归：**全部通过**（180 项）。
- 后端全量：**1008 passed + 3 skipped，0 failed**。
- Alembic：单 head `0027`（R1 无新增迁移，无需升级/降级验证）。

### 5. 最终提交与 CI

- **R1 修复提交**：`3e59f98647d2e4e1ddf6355a6d30f701c556b523`（`fix(P4-M20-R1): 关联覆盖率分子统一按运行创建时间确定 cohort，与分母同轴，修复时间窗口径错配`），推送后远程 HEAD 与之一致。
- **改动文件**：`backend/app/automation_conversion/analytics.py`（+运行侧查询，修正分子口径）、`backend/tests/test_p4_m20_automation_conversion_attribution.py`（+TestAnalyticsR1 9 项）。前端零改动（响应字段兼容，`time_axes`/`metric_notes` 增强向后兼容）。
- **CI**：Run `50062206022`（sha `3e59f98`）—— **Backend Tests ✓（4m48s）**、**Frontend Checks ✓（53s）**、**Database Migrations ✓（1m2s）**，三 Job 全部 success。
