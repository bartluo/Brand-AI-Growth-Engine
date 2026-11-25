"""Worker 启动入口：python -m workers.main（容器内命令为 arq app.worker.queue.WorkerSettings）。

保留独立目录以符合项目目录规划；实际任务定义复用 backend/app/worker/queue.py。
"""
from __future__ import annotations

import asyncio

from arq import create_worker

from app.worker.queue import WorkerSettings


async def main() -> None:
    worker = await create_worker(WorkerSettings)
    await worker.async_run()


if __name__ == "__main__":
    asyncio.run(main())
