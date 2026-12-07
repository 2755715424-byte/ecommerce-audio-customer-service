import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from atguigu.agent.agent import create_ai_agent
from atguigu.app.routers import run, admin, help

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def lifespan(app: FastAPI):
    from atguigu.infrastructure.db import async_engine
    from atguigu.app.models.models import Base
    from sqlalchemy import text
    async with async_engine.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS listening_ai"))
        await conn.run_sync(Base.metadata.create_all)
    # 基于应用级别初始化了一个Agent对象，各个路由请求都能够使用到。
    app.state.agent = create_ai_agent()  # type:ignore
    yield  # 处理路由请求


app = FastAPI(title="Ecommerce AI Service", lifespan=lifespan)
app.include_router(run.router)
app.include_router(admin.router)
app.include_router(help.router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5174"
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)


@app.get("/health")
def health():
    from atguigu.common.settings import get_settings
    settings = get_settings()
    return {"status": "ok", "service": "ai-service", "baseline": "course-day11",
            "domain": settings.business_domain,
            # 这里只表示“配置了 key”，不代表 key 有效；有效性请运行 check_models.py。
            "llm_configured": bool(settings.llm_api_key),
            "jev_configured": bool(settings.typesafe_api_key)}
