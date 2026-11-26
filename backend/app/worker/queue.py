"""ARQ 队列配置与任务函数。"""
from __future__ import annotations

import logging

from arq import create_pool
from arq.connections import RedisSettings

from app.core.config import settings
from app.knowledge.pipeline import process_document as run_document_pipeline
from app.audits.pipeline import run_audit
from app.ai_visibility.pipeline import run_ai_test
from app.content_factory.pipeline import generate_asset_for_topic
from app.growth.orchestrator import run_agent

logger = logging.getLogger("worker.queue")


def get_redis_settings() -> RedisSettings:
    return RedisSettings.from_dsn(settings.redis_url)


async def enqueue_document_processing(document_id: str) -> None:
    """把文档处理任务投递到 Redis 队列。"""
    redis = await create_pool(get_redis_settings())
    try:
        await redis.enqueue_job("process_document", document_id)
    finally:
        await redis.aclose()


async def enqueue_website_audit(audit_id: str) -> None:
    """把官网审计任务投递到 Redis 队列。"""
    redis = await create_pool(get_redis_settings())
    try:
        await redis.enqueue_job("run_website_audit", audit_id)
    finally:
        await redis.aclose()


async def enqueue_ai_test(run_id: str) -> None:
    """把 AI 测试任务投递到 Redis 队列。"""
    redis = await create_pool(get_redis_settings())
    try:
        await redis.enqueue_job("run_ai_test_task", run_id)
    finally:
        await redis.aclose()


async def enqueue_content_generation(asset_id: str) -> None:
    redis = await create_pool(get_redis_settings())
    try:
        await redis.enqueue_job("generate_content_asset", asset_id)
    finally:
        await redis.aclose()


async def enqueue_agent_run(run_id: str) -> None:
    redis = await create_pool(get_redis_settings())
    try:
        await redis.enqueue_job("run_growth_agent", run_id)
    finally:
        await redis.aclose()


async def process_document(ctx: dict, document_id: str) -> dict:
    logger.info("收到文档处理任务: %s", document_id)
    return run_document_pipeline(document_id)


async def run_website_audit(ctx: dict, audit_id: str) -> dict:
    logger.info("收到官网审计任务: %s", audit_id)
    return await run_audit(audit_id)


async def run_ai_test_task(ctx: dict, run_id: str) -> dict:
    logger.info("收到 AI 测试任务: %s", run_id)
    return await run_ai_test(run_id)


async def generate_content_asset(ctx: dict, asset_id: str) -> dict:
    logger.info("收到内容生成任务: %s", asset_id)
    return await generate_asset_for_topic(asset_id)


async def run_growth_agent(ctx: dict, run_id: str) -> dict:
    logger.info("收到主控 Agent 运行: %s", run_id)
    # 编排器为同步实现，内部工具会用 asyncio.run 调异步管道，
    # 因此放到独立线程，避免与 arq 事件循环嵌套冲突。
    import asyncio

    return await asyncio.to_thread(run_agent, run_id)


class WorkerSettings:
    redis_settings = get_redis_settings()
    functions = [
        process_document,
        run_website_audit,
        run_ai_test_task,
        generate_content_asset,
        run_growth_agent,
    ]
    max_tries = 3
    job_timeout = 600
    retry_jobs = True
