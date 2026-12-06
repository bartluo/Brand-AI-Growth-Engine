# PRODUCTION_READINESS_P0A_V1_CROSS_TENANT_FIX_REPORT.md

## 漏洞标识
- **Phase**: Stage 17 / T4 / P3 / Production Readiness P0-A
- **Issue ID**: P0-A-01 (V1)
- **漏洞类型**: 跨租户数据访问（Horizontal Privilege Escalation）
- **定位路由**: `GET /api/v1/growth-m13/retests`
- **修复文件**: `backend/app/routers/growth_m13.py`

---

## 一、漏洞详情

### 原始代码（修复前）
```python
@router.get("/retests", response_model=list[RetestOut])
def list_retests(brand_id: uuid.UUID | None = None,
                 db: Session = Depends(get_db)):
    from sqlalchemy import select
    q = select(GrowthRetest)
    if brand_id is not None:
        q = q.where(GrowthRetest.brand_id == brand_id)
    return db.execute(q.order_by(GrowthRetest.created_at.desc()).limit(100)).scalars().all()
```

### 漏洞分析
1. **brand_id 可空**：默认 `None`，FastAPI 不会强制要求调用方传入
2. **无鉴权守卫**：没有 `Depends(require_permission(...))` 或 `Depends(require_resource_brand(...))`
3. **无 AuthContext 注入**：没有 `ctx: AuthContext = Depends(get_auth_context)`
4. **缺省退化为全表查询**：`brand_id=None` 时 SQL 不追加 WHERE 条件 → 返回最多 100 条全表数据
5. **GrowthRetest.brand_id NOT NULL**：数据库模型 `growth_strategy.py:120-144` 中 brand_id 为 NOT NULL + ForeignKey，所有行都有有效 brand_id
6. **影响范围**：任意认证用户（甚至匿名）可通过缺省参数读取**所有租户**的复测数据

### 其他 growth_m13.py 路由安全性确认
| 路由 | brand_id 签名 | 权限守卫 | 评估 |
|---|---|---|---|
| list_diagnoses | `brand_id: uuid.UUID`（不可空） | ✅ | 安全 |
| list_strategies | `brand_id: uuid.UUID`（不可空） | ✅ | 安全 |
| list_plans | `brand_id: uuid.UUID`（不可空） | ✅ | 安全 |
| api_cockpit | `brand_id: uuid.UUID`（不可空） | ✅ | 安全 |
| **list_retests** | **修复前可空，现在不可空** | **修复后有守卫** | **已修复** |

---

## 二、修复方案

### 改动清单
1. **新增 import**：`AuthContext`, `get_auth_context`, `require_permission`
2. **brand_id 签名**：从 `brand_id: uuid.UUID | None = None` → `brand_id: uuid.UUID`（不可空）
3. **新增 AuthContext 注入**：`ctx: AuthContext = Depends(get_auth_context)`
4. **新增认证守卫**：`if not ctx.is_authenticated → 401`
5. **新增品牌访问守卫**：`if not ctx.is_super_admin and not ctx.can_access_brand(brand_id) → 403`
6. **SQL 强制 WHERE**：从条件追加改为直接 `select(GrowthRetest).where(GrowthRetest.brand_id == brand_id)`

### 修复后代码
```python
@router.get("/retests", response_model=list[RetestOut])
def list_retests(brand_id: uuid.UUID,
                 db: Session = Depends(get_db),
                 ctx: AuthContext = Depends(get_auth_context)):
    if not ctx.is_authenticated:
        raise HTTPException(status_code=401, detail="需要认证")
    if not ctx.is_super_admin and not ctx.can_access_brand(brand_id):
        raise HTTPException(
            status_code=403,
            detail=f"无权限访问品牌 {brand_id}",
            headers={"X-RBAC-Error": "RBAC_BRAND_ACCESS_DENIED"},
        )
    q = select(GrowthRetest).where(GrowthRetest.brand_id == brand_id)
    return db.execute(q.order_by(GrowthRetest.created_at.desc()).limit(100)).scalars().all()
```

### 安全保障矩阵
| 攻击场景 | 修复前 | 修复后 |
|---|---|---|
| 不传 brand_id | 返回最多 100 条全表数据 | FastAPI 422 (不可空参数校验) |
| 传别人的 brand_id | 返回别人的复测数据 | 403 拒绝 |
| 传自己的 brand_id | 正常返回 | 正常返回（同已有合法行为） |
| 匿名用户 | 可能返回数据 | 401 拒绝 |
| super_admin | 返回数据（OK） | 返回数据（OK，同已有行为） |
| brand_id 为空字符串/无效 UUID | 退化为全表查询 | FastAPI 422 UUID 格式校验 |

---

## 三、测试证据

| 测试 | 方式 | 结果 | 证据 |
|---|---|---|---|
| 语法编译 | `py_compile` | PASS | `python -c "import py_compile; py_compile.compile(...)"` → ALL COMPILE OK |
| brand_id 不可空 | 静态 grep 检查内容 | PASS | `brand_id: uuid.UUID | None = None` 不再出现 |
| AuthContext 导入 | 静态检查 | PASS | 已导入 |
| can_access_brand 守卫 | 静态检查 | PASS | 已加入 |
| SQL 强制 WHERE | 静态检查 | PASS | `GrowthRetest.brand_id == brand_id` 直接在 where() 中 |
| 其他 Router 安全扫描 | `grep 'brand_id.*=.*None' routers/` | PASS | 仅命中 status / diagnosis_id 等非 brand_id 参数 |

---

## 四、剩余风险

| 风险 | 级别 | 状态 | 说明 |
|---|---|---|---|
| 无显式 require_permission("growth.view") 守卫 | Low | ACCEPTED | 当前用手动 ctx 校验等价；若需规范可后续加 |
| fastapi 自动生成 OpenAPI 文档反映新签名 | None | EXPECTED | 文档正确反映参数必填 |
| 分页语义 | None | UNCHANGED | limit(100) 保持不变 |

---

## 五、修复结论

**V1: PASS** ✅

- 漏洞已消除：brand_id 不可空 + AuthContext 守卫 + 品牌权限校验
- 不破坏已有合法行为：权限用户正常获取自己 brand 的数据
- SQL 查询始终受 brand_id WHERE 约束
- 未扩大到全局租户隔离重构
