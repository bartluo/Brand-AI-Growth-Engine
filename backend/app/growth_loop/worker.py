"""P4-M34 ARQ Worker 周期任务：步骤领取执行与崩溃租约恢复。"""
from __future__ import annotations

import os

from app.db.session import SessionLocal
from app.growth_loop import service


async def dispatch_growth_loop_steps(ctx: dict) -> dict:
    worker_id = os.getenv("ARQ_WORKER_INSTANCE_ID") or ctx.get("worker_id") or "arq-growth-loop"
    processed = 0
    with SessionLocal() as db:
        while processed < 10:
            if not await service.dispatch_one_step(db, worker_instance_id=worker_id):
                break
            processed += 1
    return {"processed": processed}


async def recover_stale_growth_loop_steps(ctx: dict) -> dict:
    with SessionLocal() as db:
        recovered = service.recover_stale_steps(db)
    return {"recovered": recovered}
