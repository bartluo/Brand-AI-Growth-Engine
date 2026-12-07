# P1-04 攻击复现与回归测试报告

**任务编号：** PHASE-P1-04-CONTENT-STRATEGY-TENANT-CLOSURE-001
**授权基线：** `dee0001c7db5d0f54eb88f9fcb08a47040bf8067`
**测试文件：** `backend/tests/test_p1_04_content_strategy_isolation.py`（新增 40 项）
**执行环境：** 本地回环隔离 PostgreSQL（`127.0.0.1`，`APP_ENV=dev`），身份前缀 `p1c4`，模块结束物理清理。

---

## 1. 先建攻击测试，再改业务代码

执行顺序：

1. 在未修改业务代码的基线 `dee0001` 新增测试；
2. 运行并复现越权；
3. 修改 `content_strategy.py`；
4. 同组测试复盘；
5. 运行指定回归与全量测试。

### 1.1 修复前运行结果（真实复现）

命令（工作目录 `backend/`）：

```
python -m pytest tests/test_p1_04_content_strategy_isolation.py -q
```

结果：**2 failed, 38 passed**。

| 失败用例 | 实际行为 | 安全含义 |
|---|---|---|
| `test_adapt_cross_brand_denied_no_side_effects` | 跨品牌适配请求实际调用 `adapt_to_platform`（监控桩抛出“越权适配不得调用适配引擎”） | 品牌 A 用户可读取品牌 B 资产正文并执行适配 |
| `test_adapt_api_key_cross_brand_denied` | 受限 API Key 跨品牌适配实际调用适配引擎 | API Key 品牌作用域被绕过 |

说明：

- 7 个 `brand_id` 接口的跨品牌攻击在修复前已由 `BrandAccessMiddleware` 拦截为 403，因此这些用例修复前即通过；本阶段为它们补充显式路由级守卫属于**防御纵深**，不改变既有结果。
- 修复前 `/adapt` 未产生 `ContentPlatformVersion` 的原因仅是测试桩在引擎调用阶段主动抛错中止，证明点在“引擎已被调用”；真实无桩请求会继续写库。

### 1.2 修复后运行结果

```
python -m pytest tests/test_p1_04_content_strategy_isolation.py -q
```

结果：**40 passed**。

---

## 2. 测试覆盖清单（40 项）

### 2.1 brand_id 接口矩阵（7 路由 × 4 类身份 = 28 项）

参数化路由：

- `GET /api/v1/content/m12/strategies`
- `POST /api/v1/content/m12/strategies/analyze`
- `POST /api/v1/content/m12/strategies/generate`
- `GET /api/v1/content/m12/clusters/analyze`
- `GET /api/v1/content/m12/clusters`
- `POST /api/v1/content/m12/clusters/analyze-and-save`
- `GET /api/v1/content/m12/gaps`

| 测试函数 | 断言 |
|---|---|
| `test_brand_endpoint_jwt_own_ok_cross_denied`（7 项） | 同品牌 200；其他组织品牌 403 |
| `test_brand_endpoint_super_admin_cross_ok`（7 项） | 真实 super_admin 跨品牌 200 |
| `test_brand_endpoint_anonymous_strict_401`（7 项） | `rbac_strict=true` 匿名 401 |
| `test_brand_endpoint_api_key_scope`（7 项） | Key 授权品牌 200；跨品牌 403 |

### 2.2 同组织未授权品牌（1 项）

`test_brand_endpoint_same_org_unallocated_brand_denied`：

- 构造同组织成员（`user_org_members.role_code=viewer`）+ 仅品牌 A 的 `content_editor` 直接授权；
- 品牌 A 读取 200；
- 同组织品牌 B 读取 403。

### 2.3 写入型接口越权无副作用（1 项）

`test_write_endpoints_cross_brand_no_side_effects`：

| 接口 | 副作用模型 | 断言 |
|---|---|---|
| `POST /strategies/generate?brand_id=victim` | `ContentStrategy`（先删后插） | 403 且 `ContentStrategy` 行数不变 |
| `POST /clusters/analyze-and-save?brand_id=victim` | `ContentCluster` + `ContentTopic` 更新 | 403 且 `ContentCluster` 行数不变 |

### 2.4 `/adapt` 专项（5 项）

| 用例 | 断言 |
|---|---|
| `test_adapt_own_brand_ok` | 200；适配引擎被调用 1 次；`ContentPlatformVersion` +1；原 `ContentAsset` 正文/状态不变 |
| `test_adapt_cross_brand_denied_no_side_effects` | 403；引擎未被调用；`ContentPlatformVersion` 不变；`asset.body` / `updated_at` 不变 |
| `test_adapt_api_key_cross_brand_denied` | 403；引擎未被调用；无新增适配版本 |
| `test_adapt_super_admin_cross_brand_ok` | 200；`ContentPlatformVersion` +1 |
| `test_adapt_missing_asset_404` | 不存在 asset → 404 |

授权依据：`ContentAsset.brand_id` 数据库真实值；请求体只提供 `asset_id`，客户端无法提交 brand_id。

### 2.5 已有 asset 资源守卫回归（4 项）

参数化：`POST /fact-verify/{asset_id}`、`GET /assets/{asset_id}/platforms`、`POST /assets/{asset_id}/track`、`GET /assets/{asset_id}/performance`。

断言：跨品牌 403；`/track` 越权请求不新增 `ContentPerformance`。

### 2.6 P1-01 优化建议回归（1 项）

`test_optimizations_cross_brand_regression`：同品牌 200，跨品牌 403。

---

## 3. 指定回归测试

### 3.1 P1-04 专项

```
python -m pytest tests/test_p1_04_content_strategy_isolation.py -q
```

结果：**40 passed**。

### 3.2 P1-01 至 P1-03

```
python -m pytest tests/test_p1_tenant_isolation.py -q
```

结果：**22 passed**（全部保持）。

### 3.3 P0 安全回归

```
python -m pytest tests/test_p0_security_closure.py -q
```

结果：**24 passed**。

### 3.4 API Key 回归

```
python -m pytest tests/test_stage16_1_api_key_security.py -q
```

结果：**13 passed**。

> 上述三类合并执行（22+24+13=59）退出码 0。

### 3.5 全量后端测试

```
python -m pytest -q
```

| 时点 | 收集数 | 结果 |
|---|---|---|
| P1-04 修复前基线 | 287 | 全部通过 |
| P1-04 修复后 | 327（287 + 40） | 全部通过，退出码 0 |

无删除、无跳过、无降低断言。

### 3.6 pytest 收集检查

```
python -m pytest --collect-only -q
```

结果：**327 项，无 collection error**。

---

## 4. 测试质量声明

- 所有攻击用例均验证真实 HTTP 状态码 + 真实数据库行数/字段变化；
- 未使用 `assert True` / `or True` / 跳过；
- 仅在“验证引擎是否被调用”时使用监控桩，且同时校验数据库副作用，不以 mock 代替授权验证；
- 未修改任何既有测试断言。

---

## 5. CI 验证

CI run ID、head SHA 与三个 Job 结论见 `05_P1_04_EVIDENCE_INDEX.md` 第 4 节（以当前代码提交为准，不使用旧提交记录替代）。
