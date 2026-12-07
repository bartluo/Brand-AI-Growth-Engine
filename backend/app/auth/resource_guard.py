"""阶段 16.1.1：资源归属守卫依赖。

BrandAccessMiddleware 只负责"显式品牌上下文"（/brands/{id}、query/body brand_id）。
资源详情/操作路由（facts/{id}、products/{id}、documents/{id}、runs/{id} 等）
由本依赖按"资源 → 品牌 → 组织"链做归属校验：

1. 资源不存在 → 交端点 404（不泄露其他租户资源存在性）
2. 资源存在 → 校验 ctx.can_access_brand(resource.brand_id)
3. super_admin 放行；匿名（宽松模式）放行保持历史兼容
4. 已认证但品牌越权 → 403
"""
from __future__ import annotations

import uuid
from typing import Any, Callable

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.auth.dependencies import get_auth_context
from app.core.config import settings
from app.db.session import get_db


def assert_brand_access(ctx: AuthContext, brand_id, label: str = "") -> None:
    """统一品牌访问判定（P1-01 / P1-02 复用）。

    适用于品牌键来自 path/query 参数、但不在全局 BrandAccessMiddleware 提取范围内的
    资源路由（如 /content/m12/optimizations/{brand_id}、/growth/retests/create?task_id=）。

    - 未认证：strict → 401；宽松模式保留历史匿名兼容
    - super_admin → 放行
    - JWT / API Key → 必须命中 ctx.can_access_brand()，否则 403（不区分资源是否存在）
    """
    if not ctx.is_authenticated:
        if settings.rbac_strict:
            raise HTTPException(status_code=401, detail="需要认证")
        return
    if ctx.is_super_admin:
        return
    if not ctx.can_access_brand(brand_id):
        suffix = f"（{label}）" if label else ""
        raise HTTPException(
            status_code=403,
            detail=f"无权限访问品牌 {brand_id}{suffix}",
            headers={"X-RBAC-Error": "RBAC_BRAND_ACCESS_DENIED"},
        )


def require_resource_brand(
    model: Any,
    param_name: str,
    brand_attr: str = "brand_id",
) -> Callable:
    """返回 FastAPI 依赖：从 path 参数取资源 → 校验品牌归属。

    用法：
        @router.get("/facts/{fact_id}", dependencies=[Depends(require_resource_brand(BrandFact, "fact_id"))])
    """
    async def _check(
        request: Request,
        db: Session = Depends(get_db),
        ctx: AuthContext = Depends(get_auth_context),
    ) -> None:
        raw = request.path_params.get(param_name)
        if not raw:
            return
        try:
            rid = uuid.UUID(str(raw))
        except (ValueError, TypeError, AttributeError):
            return  # 非法 UUID 交给路由级 422 校验
        resource = db.get(model, rid)
        if resource is None:
            return  # 不存在 → 端点 404，不泄露存在性
        brand_id = getattr(resource, brand_attr, None)
        if brand_id is None:
            return  # 资源无品牌归属（如日志/版本），由父资源守卫负责
        # 宽松模式匿名放行（dev/旧测试兼容）；已认证身份一律校验
        if not ctx.is_authenticated:
            if settings.rbac_strict:
                raise HTTPException(status_code=401, detail="需要认证")
            return
        if ctx.is_super_admin:
            return
        if not ctx.can_access_brand(brand_id):
            raise HTTPException(
                status_code=403,
                detail=f"无权限访问该资源所属品牌 {brand_id}",
            )
    return _check


def require_resource_org(
    org_attr_getter: Callable[[Any], uuid.UUID | None],
    model: Any,
    param_name: str,
) -> Callable:
    """资源 → 组织归属校验（用于无 brand_id 但绑定 org 的资源，如 Organization）。

    用法：
        @router.get("/organizations/{org_id}", dependencies=[Depends(require_resource_org(lambda o: o.id, Organization, "org_id"))])
    """
    async def _check(
        request: Request,
        db: Session = Depends(get_db),
        ctx: AuthContext = Depends(get_auth_context),
    ) -> None:
        raw = request.path_params.get(param_name)
        if not raw:
            return
        try:
            rid = uuid.UUID(str(raw))
        except (ValueError, TypeError, AttributeError):
            return
        resource = db.get(model, rid)
        if resource is None:
            return
        org_id = org_attr_getter(resource)
        if org_id is None:
            return
        if not ctx.is_authenticated:
            if settings.rbac_strict:
                raise HTTPException(status_code=401, detail="需要认证")
            return
        if ctx.is_super_admin:
            return
        # org 归属：ctx.org_id 或可管理 org 集合包含目标 org
        if ctx.org_id == org_id:
            return
        # JWT 多 org 场景：org_roles 由 ctx.org_id 单一表示（resolver 取首个）
        # 当前统一以 ctx.org_id 为准，越权拒绝
        raise HTTPException(status_code=403, detail=f"无权限访问组织 {org_id}")
    return _check
