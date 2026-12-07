import asyncio
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from atguigu.app.routers import chat, admin, realtime
from atguigu.app.worker.ai import AIWorker
from atguigu.app.worker.realtime import RealtimeWorker
from atguigu.app.worker.status import snapshot as worker_snapshot
from atguigu.common.settings import get_settings


async def lifespan(app: FastAPI):
    # 应用启动之前，先启动两个worker工作(AIWorker---轮询扫描turns表：请求AI Service；RealtimeWorker---扫描realtime_events表---事实推送数据)
    from atguigu.infrastructure.db import engine
    from atguigu.app.models.models import Base
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    tasks = [asyncio.create_task(AIWorker().start()), asyncio.create_task(RealtimeWorker().start())]

    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    # print("yyyyyyyy")  # 应用关闭之前执行


app = FastAPI(description="应用的FastAPI实例对象", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,  # type: ignore
    allow_origins=get_settings().cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)
app.include_router(chat.router)
app.include_router(admin.router)
app.include_router(realtime.router)


from atguigu.app.routers import events
app.include_router(events.router)

@app.get("/health")
async def health():
    workers = worker_snapshot()
    healthy = all(item["alive"] for item in workers.values())
    return {
        "status": "ok" if healthy else "degraded",
        "service": "customer-service",
        "baseline": "course-day10",
        "workers": workers,
    }
