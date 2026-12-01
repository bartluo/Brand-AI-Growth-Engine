"""FastAPI 应用入口。"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.auth.middleware import AuthMiddleware, BrandAccessMiddleware
from app.core.audit import AuditMiddleware
from app.core.config import settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import setup_logging
from app.core.rate_limit import RateLimitMiddleware
from app.core.security_headers import SecurityHeadersMiddleware
from app.routers import (
    ai_tests,
    api_keys,
    audit_logs,
    auth,
    authority,
    brands,
    commercial,
    competitors,
    content,
    content_strategy,
    dashboard,
    facts,
    growth,
    growth_m13,
    health,
    knowledge,
    products,
    questions,
    rbac,
    website_audits,
)


def create_app() -> FastAPI:
    setup_logging()

    # 生产环境启动校验：配置不合格直接拒绝启动（fail-closed）
    prod_errors = settings.validate_production()
    if prod_errors:
        import logging
        logger = logging.getLogger("bage.startup")
        for err in prod_errors:
            logger.error("生产配置校验失败: %s", err)
        raise RuntimeError(
            "生产环境配置校验失败，拒绝启动：\n- " + "\n- ".join(prod_errors)
        )

    # 启动模式日志：只输出模式标志，绝不输出密钥值
    import logging
    startup_log = logging.getLogger("bage.startup")
    startup_log.info(
        "启动模式: app_env=%s rbac_strict=%s require_api_key=%s api_key_db=%s env_key_full=%s",
        settings.app_env, settings.rbac_strict, settings.require_api_key,
        settings.api_key_db_enabled, settings.env_api_key_full_access,
    )

    app = FastAPI(
        title="Brand AI Growth Engine API",
        version="1.0.0",
        description="Brand AI Growth Engine 全模块 API（M01-M15）",
    )
    # —— 中间件顺序（FastAPI/Starlette：后 add 的先执行请求）——
    # 文档：add_middleware 用 insert(0)，后加的在执行链最外层，请求进来最先到它。
    # 正确请求方向（外→内）：
    #   SecurityHeaders → CORS → RateLimit → Audit → BrandAccess → Auth → route
    # AuthMiddleware 必须最先执行，注入 request.state.current_user + brand_id。
    # BrandAccessMiddleware 在 Auth 之后执行，读取 current_user 做品牌隔离检查。
    # 所以 Auth 必须**最后** add（让它成为最外层），BrandAccess 倒数第二 add。
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(RateLimitMiddleware)
    app.add_middleware(AuditMiddleware)
    app.add_middleware(BrandAccessMiddleware)   # 次外层：执行时 current_user 已被 Auth 注入
    app.add_middleware(AuthMiddleware)          # 最外层：最先执行，注入 current_user

    register_exception_handlers(app)
    app.include_router(auth.router)          # M15 RBAC 登录/注册
    app.include_router(rbac.router)          # M15 RBAC 组织/团队/成员管理
    app.include_router(api_keys.router)      # 阶段 16.1：API Key 管理
    app.include_router(health.router)
    app.include_router(brands.router)
    app.include_router(products.router)
    app.include_router(facts.router)
    app.include_router(knowledge.router)
    app.include_router(website_audits.router)
    app.include_router(questions.router)
    app.include_router(ai_tests.router)
    app.include_router(content.router)
    app.include_router(content_strategy.router)
    app.include_router(authority.router)
    app.include_router(competitors.router)
    app.include_router(growth.router)
    app.include_router(growth_m13.router)
    app.include_router(dashboard.router)
    app.include_router(commercial.router)
    app.include_router(audit_logs.router)    # 阶段 17：审计日志查询（仅 super_admin）
    return app


app = create_app()
