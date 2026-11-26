"""FastAPI 应用入口。"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import setup_logging
from app.core.security import APIKeyMiddleware
from app.routers import (
    ai_tests,
    authority,
    brands,
    competitors,
    content,
    dashboard,
    facts,
    growth,
    health,
    knowledge,
    products,
    questions,
    website_audits,
)


def create_app() -> FastAPI:
    setup_logging()
    app = FastAPI(
        title="Brand AI Growth Engine API",
        version="0.9.0",
        description="Brand AI Growth Engine 全模块 API（M01-M10）",
    )
    app.add_middleware(APIKeyMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    register_exception_handlers(app)
    app.include_router(health.router)
    app.include_router(brands.router)
    app.include_router(products.router)
    app.include_router(facts.router)
    app.include_router(knowledge.router)
    app.include_router(website_audits.router)
    app.include_router(questions.router)
    app.include_router(ai_tests.router)
    app.include_router(content.router)
    app.include_router(authority.router)
    app.include_router(competitors.router)
    app.include_router(growth.router)
    app.include_router(dashboard.router)
    return app


app = create_app()
