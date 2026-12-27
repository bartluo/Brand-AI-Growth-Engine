"""FastAPI 应用入口。"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.auth.middleware import AuthMiddleware, BrandAccessMiddleware
from app.core.audit import AuditMiddleware
from app.core.config import settings
from app.core.cors_error_headers import CorsErrorHeadersMiddleware
from app.core.exceptions import register_exception_handlers
from app.core.logging import setup_logging
from app.core.rate_limit import RateLimitMiddleware
from app.core.security_headers import SecurityHeadersMiddleware
from app.routers import (
    ai_tests,
    analytics,
    api_keys,
    audit_logs,
    auth,
    authority,
    brands,
    campaigns,
    commercial,
    competitors,
    content,
    content_calendar,
    content_strategy,
    dashboard,
    experiments,
    facts,
    growth,
    growth_automation,
    growth_automation_diagnostics,
    growth_automation_governance,
    growth_automation_governance_alerting,
    growth_automation_operations,
    growth_automation_optimization,
    growth_execution,
    growth_experiment_effect,
    growth_experiment_monitoring,
    growth_experiment_monitoring_policies,
    growth_experiment_monitoring_governance,
    growth_experiment_monitoring_implementation_verification,
    growth_loop,
    growth_m13,
    growth_performance,
    health,
    knowledge,
    monitoring,
    ops_security,
    platform_adaptation,
    products,
    publishing,
    questions,
    rbac,
    seo_optimization,
    tracking,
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
    # 下列代码是 add 顺序（先写先 add，位于栈更内层）；运行时经 build_middleware_stack
    # 反转包装后，真实请求方向（外→内）为：
    #   CorsErrorHeaders → Auth → BrandAccess → Audit → RateLimit → CORS → SecurityHeaders → route
    # 响应返回方向（内→外）与请求方向相反。
    # AuthMiddleware 必须最先执行，注入 request.state.current_user + brand_id。
    # BrandAccessMiddleware 在 Auth 之后执行，读取 current_user 做品牌隔离检查。
    # 严格 CORS 预检在 BrandAccess 中透传，向内由 CORSMiddleware 短路，不触达业务路由。
    # CorsErrorHeaders 位于最外层：仅对命中 settings.cors_origins 白名单的请求，给外层短路
    # （BrandAccess 401/403、RateLimit 429）的错误响应补 ACAO/ACAC/Vary，使合法跨源前端能
    # 读取状态码；不做授权判定、不扩大白名单。
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        # Wave 2.3 F-2：向跨域前端 JS 暴露附件文件名响应头，否则浏览器仅允许读取
        # CORS 安全列表头，response.headers.get("Content-Disposition") 会得到 null。
        # 仅暴露这一个必要头，不扩大 allow_origins / credentials / methods / headers。
        expose_headers=["Content-Disposition"],
    )
    app.add_middleware(RateLimitMiddleware)
    app.add_middleware(AuditMiddleware)
    app.add_middleware(BrandAccessMiddleware)   # 次外层：执行时 current_user 已被 Auth 注入
    app.add_middleware(AuthMiddleware)          # 注入 current_user
    app.add_middleware(CorsErrorHeadersMiddleware)  # 最外层：仅为白名单 Origin 的错误响应补 CORS 头

    register_exception_handlers(app)
    app.include_router(auth.router)          # M15 RBAC 登录/注册
    app.include_router(rbac.router)          # M15 RBAC 组织/团队/成员管理
    app.include_router(api_keys.router)      # 阶段 16.1：API Key 管理
    app.include_router(health.router)
    app.include_router(monitoring.router)   # P4-M35 运行监控（/live /metrics）
    app.include_router(ops_security.router) # P4-M35 运维与安全治理（仅 super_admin）
    app.include_router(brands.router)
    app.include_router(campaigns.router)      # P4-M11 增长活动工作台
    app.include_router(analytics.router)      # P4-M12 SEO/GEO 数据分析
    app.include_router(seo_optimization.router)  # P4-M13 SEO/GEO 内容优化闭环
    app.include_router(tracking.router)          # P4-M14 第一方行为追踪与转化归因
    app.include_router(growth_performance.router)  # P4-M15 增长表现分析与投入决策
    app.include_router(growth_execution.router)    # P4-M16 增长执行编排与任务闭环
    app.include_router(growth_automation.router)   # P4-M17 增长执行自动化与触发编排
    app.include_router(growth_automation_diagnostics.router)  # P4-M21 自动化规则效果诊断与优化建议
    app.include_router(growth_automation_optimization.router)  # P4-M22 优化建议实施验证与效果复盘
    app.include_router(growth_automation_governance.router)  # P4-M23 自动化规则全局治理与冲突预警
    app.include_router(growth_automation_governance_alerting.router)  # P4-M24 治理预警自动巡检与通知闭环
    app.include_router(growth_automation_operations.router)  # P4-M25 执行基础设施可观测性与故障恢复
    app.include_router(experiments.router)  # P4-M28 增长实验与 A/B 测试管理
    app.include_router(growth_experiment_effect.router)  # P4-M29 实验决策执行闭环
    app.include_router(growth_experiment_monitoring.router)  # P4-M30 实验运行监控与异常治理
    app.include_router(growth_experiment_monitoring_policies.router)  # P4-M31 实验监控策略治理
    app.include_router(growth_experiment_monitoring_governance.router)  # P4-M32 实验监控治理成效分析
    app.include_router(growth_experiment_monitoring_implementation_verification.router)  # P4-M33 实施追踪与效果复验
    app.include_router(growth_loop.router)  # P4-M34 增长闭环端到端集成
    app.include_router(products.router)
    app.include_router(facts.router)
    app.include_router(knowledge.router)
    app.include_router(website_audits.router)
    app.include_router(questions.router)
    app.include_router(ai_tests.router)
    app.include_router(content.router)
    app.include_router(content_strategy.router)
    app.include_router(content_calendar.router)
    app.include_router(platform_adaptation.router)
    app.include_router(authority.router)
    app.include_router(competitors.router)
    app.include_router(growth.router)
    app.include_router(growth_m13.router)
    app.include_router(dashboard.router)
    app.include_router(commercial.router)
    app.include_router(publishing.router)    # P4-M07-WP1：WordPress 发布
    app.include_router(audit_logs.router)    # 阶段 17：审计日志查询（仅 super_admin）
    return app


app = create_app()
